/**
 * Core Utilities for Gift Manager
 * Centralizes DOM, HTML escaping, URL sanitization, cookie/CSRF parsing, and notification dispatch.
 * Loads early in the page lifecycle (before other application scripts).
 */
(function (window, document) {
    'use strict';

    const replacements = {
        '&': '&amp;',
        '<': '&lt;',
        '>': '&gt;',
        '"': '&quot;',
        "'": '&#39;'
    };

    /**
     * Escape untrusted text for safe HTML insertion.
     * @param {*} value
     * @returns {string}
     */
    function escapeHtml(value) {
        return String(value ?? '').replace(/[&<>"']/g, character => replacements[character]);
    }

    /**
     * Escape untrusted text for safe HTML attribute insertion.
     * @param {*} value
     * @returns {string}
     */
    function escapeAttribute(value) {
        return escapeHtml(value);
    }

    /**
     * Sanitize a URL to prevent javascript: and protocol-relative (//) exploits.
     * Allows http(s), mailto, #, and same-origin relative URLs (/...).
     * @param {*} value
     * @returns {string}
     */
    function sanitizeUrl(value) {
        const url = String(value ?? '').trim();
        if (!url) return '';
        if (/^(https?:|mailto:|#)/i.test(url)) return url;
        if (url.startsWith('/') && !url.startsWith('//')) return url;
        return '#';
    }

    /**
     * Sanitize and attribute-escape a URL.
     * @param {*} value
     * @returns {string}
     */
    function safeUrl(value) {
        return escapeAttribute(sanitizeUrl(value));
    }

    /**
     * Get a cookie value by name.
     * @param {string} name
     * @returns {string|null}
     */
    function getCookie(name) {
        let cookieValue = null;
        if (document.cookie && document.cookie !== '') {
            const cookies = document.cookie.split(';');
            for (let i = 0; i < cookies.length; i++) {
                const cookie = cookies[i].trim();
                if (cookie.substring(0, name.length + 1) === (name + '=')) {
                    cookieValue = decodeURIComponent(cookie.substring(name.length + 1));
                    break;
                }
            }
        }
        return cookieValue;
    }

    /**
     * Retrieve CSRF token.
     * Prefers the csrftoken cookie (always in sync with the session across tabs).
     * Falls back to explicit form input or document form input.
     * @param {HTMLFormElement|null} [form=null]
     * @returns {string}
     */
    function getCsrfToken(form = null) {
        const cookieToken = getCookie('csrftoken');
        if (cookieToken) {
            return cookieToken;
        }
        if (form && typeof form.querySelector === 'function') {
            const input = form.querySelector('input[name="csrfmiddlewaretoken"]');
            if (input && input.value) {
                return input.value;
            }
        }
        const docInput = document.querySelector('input[name="csrfmiddlewaretoken"]');
        if (docInput && docInput.value) {
            return docInput.value;
        }
        return '';
    }

    const notificationQueue = [];

    /**
     * Dispatch or queue a notification. If app-shell's window.showNotification is already installed,
     * calls it directly. Otherwise, queues the notification until app-shell calls flushNotifications().
     * @param {string} message
     * @param {string} [type='info']
     * @param {Object} [options={}]
     */
    function showNotification(message, type = 'info', options = {}) {
        if (typeof window.showNotification === 'function' && window.showNotification !== showNotification) {
            return window.showNotification(message, type, options);
        }
        notificationQueue.push({ message, type, options });
    }

    /**
     * Drain any notifications queued before the full app-shell was initialized.
     */
    function flushNotifications() {
        if (typeof window.showNotification === 'function' && window.showNotification !== showNotification) {
            while (notificationQueue.length > 0) {
                const item = notificationQueue.shift();
                window.showNotification(item.message, item.type, item.options);
            }
        }
    }

    /**
     * Make Bootstrap close a modal asked to close while it is still opening.
     *
     * Bootstrap ignores hide() during the opening animation, which a quick click or a fast answer
     * on a slow device can hit: the modal then stays over the page. Every way to close a modal
     * ends in hide() (data-bs-dismiss, Escape, scripts), so patching it here covers them all:
     * the close waits until the modal has opened. Each opening starts afresh, so a close left
     * pending by an opening that never completed cannot close a later one.
     */
    function closeModalsAskedToCloseWhileOpening(Modal) {
        const { hide, toggle } = Modal.prototype;
        const opening = new WeakSet();
        const closeWhenOpened = new WeakSet();

        document.addEventListener('show.bs.modal', function(e) {
            const modal = e.target;
            closeWhenOpened.delete(modal);
            opening.add(modal);
            // Listeners added later may cancel the opening: Bootstrap reads that once they all ran
            queueMicrotask(function() {
                if (e.defaultPrevented) opening.delete(modal);
            });
        });
        document.addEventListener('shown.bs.modal', function(e) {
            opening.delete(e.target);
            if (closeWhenOpened.delete(e.target)) Modal.getInstance(e.target)?.hide();
        });

        Modal.prototype.hide = function() {
            if (!opening.has(this._element)) return hide.call(this);
            // The second click of a double-click lands on the backdrop that has just covered the
            // button: it does not ask to close
            const event = window.event;
            const onBackdrop = event?.type === 'click' && event.target === this._element;
            if (!onBackdrop) closeWhenOpened.add(this._element);
        };
        // Nor does a second press of the button that opens it
        Modal.prototype.toggle = function(relatedTarget) {
            if (!opening.has(this._element)) toggle.call(this, relatedTarget);
        };
    }

    if (window.bootstrap?.Modal) {
        closeModalsAskedToCloseWhileOpening(window.bootstrap.Modal);
    }

    const GMUtils = {
        escapeHtml,
        escapeAttribute,
        sanitizeUrl,
        safeUrl,
        getCookie,
        getCsrfToken,
        showNotification,
        flushNotifications
    };

    // Primary namespace
    window.GMUtils = GMUtils;

    // Attach to window.GiftManager namespace
    const app = (window.GiftManager = window.GiftManager || {});
    app.utils = GMUtils;
    app.escapeHtml = escapeHtml;
    app.escapeAttribute = escapeAttribute;
    app.sanitizeUrl = sanitizeUrl;
    app.safeUrl = safeUrl;
    app.getCookie = getCookie;
    app.getCsrfToken = getCsrfToken;

    // Backward-compatible globals
    if (typeof window.escapeHtml === 'undefined') {
        window.escapeHtml = escapeHtml;
    }
    if (typeof window.escapeAttribute === 'undefined') {
        window.escapeAttribute = escapeAttribute;
    }
    if (typeof window.sanitizeUrl === 'undefined') {
        window.sanitizeUrl = sanitizeUrl;
    }
    if (typeof window.safeUrl === 'undefined') {
        window.safeUrl = safeUrl;
    }
    if (typeof window.getCookie === 'undefined') {
        window.getCookie = getCookie;
    }
    if (typeof window.getCsrfToken === 'undefined') {
        window.getCsrfToken = getCsrfToken;
    }
    if (typeof window.showNotification === 'undefined') {
        window.showNotification = showNotification;
    }

})(window, document);
