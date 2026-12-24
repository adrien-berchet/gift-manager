/**
 * Loading States and Performance Feedback
 * Loading indicators for HTMX requests and form submissions
 */

(function(window) {
    'use strict';

    // =========================================================================
    // Configuration
    // =========================================================================

    // Labels come from the server-rendered window.GiftManager.i18n (English fallback)
    function i18nText(key, fallback) {
        return (window.GiftManager && window.GiftManager.i18n && window.GiftManager.i18n[key]) || fallback;
    }

    const config = {
        minLoadingDuration: 300, // Minimum time to show loading state
        inPlaceSpinnerDuration: 400, // Minimum time the spinner shows on a button saving in place
        savedFeedbackDuration: 1500, // How long a button shows "Saved" once the save succeeded
        skeletonCount: 3,        // Number of skeleton items
        loadingText: {
            default: i18nText('loading', 'Loading...'),
            submitting: i18nText('submitting', 'Submitting...'),
            saved: i18nText('saved', 'Saved')
        }
    };

    // =========================================================================
    // Skeleton Screen
    // =========================================================================

    const skeletonItem = `
        <div class="skeleton-list-item">
            <div class="skeleton skeleton-avatar"></div>
            <div class="skeleton-content">
                <div class="skeleton skeleton-text"></div>
                <div class="skeleton skeleton-text short"></div>
            </div>
            <div class="skeleton skeleton-actions">
                <div class="skeleton skeleton-button"></div>
                <div class="skeleton skeleton-button"></div>
            </div>
        </div>
    `;

    // =========================================================================
    // Loading State Management
    // =========================================================================

    class LoadingStateManager {
        constructor() {
            this.activeLoadings = new Map();
            this.formLocks = new Map(); // form -> function releasing its lock
            this.inPlaceFeedback = new WeakMap(); // button -> state to restore after the feedback
            this.init();
        }

        init() {
            this.setupHTMXIntegration();
            this.setupFormLoadingStates();
        }

        // HTMX Integration for automatic loading states
        setupHTMXIntegration() {
            // Before HTMX request
            document.body.addEventListener('htmx:beforeRequest', (e) => {
                const element = e.detail.elt;
                const target = e.detail.target;

                // Show loading state on the target element (only if target doesn't contain the triggering element)
                if (target && target !== element && !target.contains(element)) {
                    this.showContentLoading(target);
                }

                // Show button loading state if triggered by button
                if (element.tagName === 'BUTTON' || element.tagName === 'A') {
                    const noLoading = element.hasAttribute('data-no-button-loading') ||
                        (element.closest && element.closest('[data-no-button-loading]'));
                    if (!noLoading) {
                        this.showButtonLoading(element);
                    }
                }
            });

            // After HTMX request
            document.body.addEventListener('htmx:afterRequest', (e) => {
                const element = e.detail.elt;
                const target = e.detail.target;

                // Hide loading states
                if (target && target !== element && !target.contains(element)) {
                    this.hideContentLoading(target);
                }

                if (element.tagName === 'BUTTON' || element.tagName === 'A') {
                    this.hideButtonLoading(element);
                }
            });

            // Handle HTMX errors
            document.body.addEventListener('htmx:responseError', (e) => {
                const element = e.detail.elt;
                const target = e.detail.target;

                // Hide loading states on error
                if (target) this.hideContentLoading(target);
                if (element) this.hideButtonLoading(element);
            });
        }

        // Form submission loading states
        // Only a request issued by the form itself (or its submit button) locks
        // the form; background requests from descendants (hints, previews, ...) do not.
        setupFormLoadingStates() {
            document.body.addEventListener('htmx:beforeRequest', (e) => {
                const form = this.getSubmittedForm(e.detail.elt);
                if (!form || this.formLocks.has(form)) return;
                this.lockForm(form, this.getSubmitter(form, e.detail));
            });

            const unlock = (e) => {
                const form = this.getSubmittedForm(e.detail.elt);
                const release = form && this.formLocks.get(form);
                if (release) release(e.detail.successful === true);
            };
            ['htmx:afterRequest', 'htmx:responseError', 'htmx:sendError'].forEach((name) => {
                document.body.addEventListener(name, unlock);
            });
        }

        // Lock a form for the duration of its submission. The lock is released by
        // the request-completion events, or on page unload / after a fallback timeout.
        // A form marked data-keep-button-label saves in place: its button shows a spinner,
        // then "Saved", without ever changing size (see beginInPlaceFeedback).
        lockForm(form, submitter) {
            const noButtonLoading = form.hasAttribute('data-no-button-loading') ||
                (submitter && submitter.hasAttribute('data-no-button-loading'));
            const inPlace = form.hasAttribute('data-keep-button-label');
            if (submitter && !noButtonLoading) {
                if (inPlace) {
                    this.beginInPlaceFeedback(submitter);
                } else {
                    this.showButtonLoading(submitter, 'submitting');
                }
            }
            const restoreControls = this.disableFormControls(form, noButtonLoading ? null : submitter);
            form.classList.add('is-submitting');

            const release = (successful = false) => {
                window.removeEventListener('beforeunload', release);
                clearTimeout(timeoutId);
                restoreControls();
                form.classList.remove('is-submitting');
                if (submitter && !noButtonLoading) {
                    if (inPlace) {
                        this.endInPlaceFeedback(submitter, successful === true);
                    } else {
                        this.hideButtonLoading(submitter);
                    }
                }
                this.formLocks.delete(form);
            };
            window.addEventListener('beforeunload', release, { once: true });
            const timeoutId = setTimeout(release, 30000); // Fallback timeout
            this.formLocks.set(form, release);
        }

        // In-place save feedback: the button keeps the exact size it had (swapping its label
        // for a spinner would resize it and shift the page), shows a spinner while the request
        // runs, then a green "Saved" once it succeeded, then goes back to what it was.
        beginInPlaceFeedback(button) {
            this.resetInPlaceFeedback(button);
            const box = button.getBoundingClientRect();
            this.inPlaceFeedback.set(button, {
                html: button.innerHTML,
                className: button.className,
                style: button.getAttribute('style'),
                disabled: button.disabled,
                startedAt: Date.now(),
                timer: null
            });
            button.style.width = `${box.width}px`;
            button.style.height = `${box.height}px`;
            button.disabled = true;
            // The original label stays available to assistive technology
            button.innerHTML = '<i class="fas fa-spinner fa-spin" aria-hidden="true"></i>' +
                `<span class="visually-hidden">${button.innerHTML}</span>`;
        }

        endInPlaceFeedback(button, successful) {
            const state = this.inPlaceFeedback.get(button);
            if (!state) return;
            const wait = Math.max(0, config.inPlaceSpinnerDuration - (Date.now() - state.startedAt));
            state.timer = setTimeout(() => {
                if (!successful) {
                    this.resetInPlaceFeedback(button);
                    return;
                }
                button.disabled = state.disabled;
                button.className = state.className.replace(/\bbtn-(?!sm\b|lg\b)\S+/g, '').trim() + ' btn-success';
                button.innerHTML = '<i class="fas fa-check me-1" aria-hidden="true"></i>' +
                    `<span>${config.loadingText.saved}</span>`;
                state.timer = setTimeout(() => this.resetInPlaceFeedback(button), config.savedFeedbackDuration);
            }, wait);
        }

        resetInPlaceFeedback(button) {
            const state = this.inPlaceFeedback.get(button);
            if (!state) return;
            clearTimeout(state.timer);
            button.innerHTML = state.html;
            button.className = state.className;
            button.disabled = state.disabled;
            if (state.style === null) {
                button.removeAttribute('style');
            } else {
                button.setAttribute('style', state.style);
            }
            this.inPlaceFeedback.delete(button);
        }

        // The submit button that triggered the request (spinner target)
        getSubmitter(form, detail) {
            const submitSelector = 'button[type="submit"], input[type="submit"]';
            const triggering = detail.requestConfig && detail.requestConfig.triggeringEvent;
            const submitter = (triggering && triggering.submitter) || detail.elt;
            if (submitter && submitter.matches && submitter.matches(submitSelector) &&
                form.contains(submitter)) {
                return submitter;
            }
            return form.querySelector(submitSelector);
        }

        // Return the form submitted by a request element, or null for any other request
        getSubmittedForm(element) {
            if (!element) return null;
            if (element.tagName === 'FORM') return element;
            const isSubmit = element.matches('button[type="submit"], input[type="submit"]');
            return isSubmit ? element.closest('form') : null;
        }

        // Show skeleton loading in content areas
        showContentLoading(element) {
            if (!element || element.dataset.loadingActive) return;

            element.dataset.loadingActive = 'true';
            element.dataset.originalContent = element.innerHTML;

            element.innerHTML =
                `<div class="loading-skeleton">${skeletonItem.repeat(config.skeletonCount)}</div>`;
            element.classList.add('is-loading');

            // Store loading start time for minimum duration
            this.activeLoadings.set(element, Date.now());
        }

        // Hide content loading
        hideContentLoading(element) {
            if (!element || !element.dataset.loadingActive) return;

            const loadingStartTime = this.activeLoadings.get(element);
            const elapsedTime = loadingStartTime ? Date.now() - loadingStartTime : 0;
            const remainingTime = Math.max(0, config.minLoadingDuration - elapsedTime);

            const hideLoading = () => {
                element.classList.remove('is-loading');
                delete element.dataset.loadingActive;

                // Restore original content if no new content was loaded
                if (element.innerHTML.includes('loading-skeleton') && element.dataset.originalContent) {
                    element.innerHTML = element.dataset.originalContent;
                }

                delete element.dataset.originalContent;
                this.activeLoadings.delete(element);
            };

            if (remainingTime > 0) {
                setTimeout(hideLoading, remainingTime);
            } else {
                hideLoading();
            }
        }

        // Show button loading state
        showButtonLoading(button, loadingType = 'default') {
            if (!button || button.dataset.loadingActive) return;

            button.dataset.loadingActive = 'true';
            button.dataset.originalText = button.innerHTML;
            button.dataset.originalDisabled = button.disabled;

            button.disabled = true;
            button.classList.add('loading');

            const loadingText = config.loadingText[loadingType] || config.loadingText.default;
            const icon = this.getLoadingIcon(loadingType);

            button.innerHTML = `${icon}<span class="loading-text">${loadingText}</span>`;

            // Store loading start time
            this.activeLoadings.set(button, Date.now());
        }

        // Hide button loading state
        hideButtonLoading(button) {
            if (!button || !button.dataset.loadingActive) return;

            const loadingStartTime = this.activeLoadings.get(button);
            const elapsedTime = loadingStartTime ? Date.now() - loadingStartTime : 0;
            const remainingTime = Math.max(0, config.minLoadingDuration - elapsedTime);

            const hideLoading = () => {
                button.classList.remove('loading');
                button.disabled = button.dataset.originalDisabled === 'true';
                button.innerHTML = button.dataset.originalText || button.innerHTML;

                delete button.dataset.loadingActive;
                delete button.dataset.originalText;
                delete button.dataset.originalDisabled;

                this.activeLoadings.delete(button);
            };

            if (remainingTime > 0) {
                setTimeout(hideLoading, remainingTime);
            } else {
                hideLoading();
            }
        }

        // Disable every form control except the submitter (which shows its own
        // loading state); returns an idempotent function restoring them.
        disableFormControls(form, except = null) {
            const controls = Array.from(form.querySelectorAll('input, select, textarea, button'))
                .filter(control => control !== except);
            controls.forEach(control => {
                control.dataset.originalDisabled = control.disabled;
                control.disabled = true;
            });

            let restored = false;
            return () => {
                if (restored) return;
                restored = true;
                controls.forEach(control => {
                    control.disabled = control.dataset.originalDisabled === 'true';
                    delete control.dataset.originalDisabled;
                });
            };
        }

        // Get appropriate loading icon for different operations
        getLoadingIcon(type) {
            const icons = {
                default: '<i class="fas fa-spinner fa-spin me-2"></i>',
                submitting: '<i class="fas fa-paper-plane fa-pulse me-2"></i>'
            };
            return icons[type] || icons.default;
        }
    }

    // =========================================================================
    // Initialization and Public API
    // =========================================================================

    window.LoadingStates = {
        manager: new LoadingStateManager()
    };

})(window);
