/**
 * Accessibility and Keyboard Navigation Enhancement
 *
 * This module provides comprehensive accessibility features for modals and offcanvas panels:
 * - Focus trapping and restoration
 * - Visible focus indicators
 * - Keyboard shortcuts and navigation
 * - ARIA labels and screen reader support
 * - Dynamic content announcements
 */

// Server-rendered label (window.GiftManager.i18n) with an English fallback
function accessibilityLabel(key, fallback) {
    return (window.GiftManager && window.GiftManager.i18n && window.GiftManager.i18n[key]) || fallback;
}

class AccessibilityManager {
    constructor() {
        this.focusHistory = [];
        this.currentTrapContainer = null;
        // The edit and detail panels still opening, and the form field reached in each meanwhile
        this.openingPanels = new WeakSet();
        this.fieldsReachedWhileOpening = new WeakMap();
        this.init();
    }

    init() {
        this.setupFocusManagement();
        this.setupSkipLinkFocusTarget();
        this.setupKeyboardShortcuts();
        this.setupAriaSupport();
        this.setupScreenReaderAnnouncements();
    }

    /**
     * Focus Management for Modals and Panels
     * Implements focus trapping and restoration as per Requirements 10.1, 10.2
     */
    setupFocusManagement() {
        // Store original focus when modal/offcanvas opens
        document.addEventListener('show.bs.modal', (e) => {
            this.storeFocus();
            this.setupFocusTrap(e.target);
            this.trackOpening(e.target);
        });

        document.addEventListener('show.bs.offcanvas', (e) => {
            this.storeFocus();
            this.setupFocusTrap(e.target);
            this.trackOpening(e.target);
        });

        // Bootstrap focuses a panel once it has opened: a field the user reached while it slid
        // in (its form can load before the end of the slide on slow devices) gets the keyboard
        // back from setInitialFocus, or what they type next is lost
        document.addEventListener('focusin', (e) => {
            const panel = e.target.closest && e.target.closest('#editPanel, #detailPanel');
            if (panel && this.openingPanels.has(panel) && e.target.closest('form')) {
                this.fieldsReachedWhileOpening.set(panel, e.target);
            }
        });

        // Restore focus when modal/offcanvas closes
        document.addEventListener('hidden.bs.modal', (e) => {
            this.restoreFocus();
            this.removeFocusTrap();
        });

        document.addEventListener('hidden.bs.offcanvas', (e) => {
            this.restoreFocus();
            this.removeFocusTrap();
        });

        // Set initial focus when shown
        document.addEventListener('shown.bs.modal', (e) => {
            this.setInitialFocus(e.target);
        });

        document.addEventListener('shown.bs.offcanvas', (e) => {
            this.setInitialFocus(e.target);
        });
    }

    /**
     * Keep the main landmark visually quiet for programmatic focus, while still
     * confirming keyboard skip-link navigation landed in the right place.
     */
    setupSkipLinkFocusTarget() {
        const skipLink = document.querySelector('.skip-link[href="#main-content"]');
        const mainContent = document.getElementById('main-content');
        if (!skipLink || !mainContent) return;

        let skipLinkKeyboardActivated = false;

        skipLink.addEventListener('keydown', (event) => {
            if (event.key === 'Enter' || event.key === ' ') {
                skipLinkKeyboardActivated = true;
            }
        });

        skipLink.addEventListener('click', () => {
            mainContent.classList.toggle(
                'skip-link-focus-visible',
                skipLinkKeyboardActivated
            );
            skipLinkKeyboardActivated = false;
        });

        mainContent.addEventListener('blur', () => {
            mainContent.classList.remove('skip-link-focus-visible');
        });

        document.addEventListener('pointerdown', (event) => {
            if (event.target !== skipLink) {
                skipLinkKeyboardActivated = false;
                mainContent.classList.remove('skip-link-focus-visible');
            }
        });
    }

    /**
     * Store the currently focused element
     */
    storeFocus() {
        const activeElement = document.activeElement;
        if (activeElement && activeElement !== document.body) {
            // The entry of a menu is hidden once the menu has closed: come back to its button
            const menuButton = activeElement
                .closest('.dropdown-menu')
                ?.parentElement.querySelector('[data-bs-toggle="dropdown"]');
            this.focusHistory.push(menuButton || activeElement);
        }
    }

    /**
     * Restore focus to the previously focused element
     */
    restoreFocus() {
        if (this.focusHistory.length > 0) {
            const elementToFocus = this.focusHistory.pop();
            if (elementToFocus && typeof elementToFocus.focus === 'function') {
                // Use setTimeout to ensure the modal/offcanvas is fully hidden
                setTimeout(() => {
                    // A refresh of the page may have replaced the element meanwhile
                    const target = elementToFocus.isConnected
                        ? elementToFocus
                        : elementToFocus.id && document.getElementById(elementToFocus.id);
                    if (target) target.focus();
                }, 100);
            }
        }
    }

    /**
     * Set up focus trapping within a container
     */
    setupFocusTrap(container) {
        this.currentTrapContainer = container;
        container.addEventListener('keydown', this.handleFocusTrap.bind(this));
    }

    /**
     * Remove focus trap
     */
    removeFocusTrap() {
        if (this.currentTrapContainer) {
            this.currentTrapContainer.removeEventListener('keydown', this.handleFocusTrap.bind(this));
            this.currentTrapContainer = null;
        }
    }

    /**
     * Handle focus trapping with Tab key
     */
    handleFocusTrap(e) {
        if (e.key !== 'Tab') return;

        const focusableElements = this.getFocusableElements(e.currentTarget);
        if (focusableElements.length === 0) return;

        const firstElement = focusableElements[0];
        const lastElement = focusableElements[focusableElements.length - 1];

        if (e.shiftKey) {
            // Shift + Tab: moving backwards
            if (document.activeElement === firstElement) {
                e.preventDefault();
                lastElement.focus();
            }
        } else {
            // Tab: moving forwards
            if (document.activeElement === lastElement) {
                e.preventDefault();
                firstElement.focus();
            }
        }
    }

    /**
     * Get all focusable elements within a container
     */
    getFocusableElements(container) {
        const focusableSelectors = [
            'input:not([disabled]):not([tabindex="-1"])',
            'select:not([disabled]):not([tabindex="-1"])',
            'textarea:not([disabled]):not([tabindex="-1"])',
            'button:not([disabled]):not([tabindex="-1"])',
            'a[href]:not([tabindex="-1"])',
            '[tabindex]:not([tabindex="-1"])',
            '[contenteditable="true"]:not([tabindex="-1"])'
        ].join(', ');

        return Array.from(container.querySelectorAll(focusableSelectors))
            .filter(el => this.isVisible(el));
    }

    /**
     * Check if an element is visible
     */
    isVisible(element) {
        const style = window.getComputedStyle(element);
        return style.display !== 'none' &&
               style.visibility !== 'hidden' &&
               element.offsetParent !== null;
    }

    /**
     * Note that a modal/offcanvas starts opening, forgetting any earlier opening
     */
    trackOpening(container) {
        this.openingPanels.add(container);
        this.fieldsReachedWhileOpening.delete(container);
    }

    /**
     * Set initial focus when modal/offcanvas is shown
     */
    setInitialFocus(container) {
        this.openingPanels.delete(container);

        // Open the side panels without scrolling their content or summoning a keyboard.
        // A detail panel is read-only: its first input (the comment box) must not take focus.
        if (container.id === 'editPanel' || container.id === 'detailPanel') {
            const reached = this.fieldsReachedWhileOpening.get(container);
            this.fieldsReachedWhileOpening.delete(container);
            const active = document.activeElement;
            if (active && active !== container && container.contains(active) && active.closest('form')) {
                return;
            }
            if (active === container && reached) {
                // Does nothing while a save disables or replaces it: app-shell.js then gives the
                // focus back once saved, as long as nothing else in the panel has taken it
                reached.focus({ preventScroll: true });
                return;
            }
            const focusTarget = container.querySelector('.btn-close') || container;
            focusTarget.focus({ preventScroll: true });
            return;
        }

        // Priority order for initial focus:
        // 1. Element with autofocus attribute
        // 2. First form input
        // 3. First button (excluding close button)
        // 4. Close button as fallback

        const autofocusElement = container.querySelector('[autofocus]');
        if (autofocusElement && this.isVisible(autofocusElement)) {
            autofocusElement.focus();
            return;
        }

        const firstInput = container.querySelector('input:not([type="hidden"]), select, textarea');
        if (firstInput && this.isVisible(firstInput)) {
            firstInput.focus();
            return;
        }

        const firstButton = container.querySelector('button:not(.btn-close)');
        if (firstButton && this.isVisible(firstButton)) {
            firstButton.focus();
            return;
        }

        const closeButton = container.querySelector('.btn-close');
        if (closeButton) {
            closeButton.focus();
        }
    }

    /**
     * Keyboard Shortcuts and Navigation
     * Implements Requirements 10.3, 10.5
     */
    setupKeyboardShortcuts() {
        document.addEventListener('keydown', (e) => {
            // Escape key to close modals/panels
            if (e.key === 'Escape') {
                this.handleEscapeKey(e);
            }

            // Enter key for form submission
            if (e.key === 'Enter') {
                this.handleEnterKey(e);
            }

            // Arrow keys for navigation in lists
            if (['ArrowUp', 'ArrowDown'].includes(e.key)) {
                this.handleArrowNavigation(e);
            }
        });
    }

    /**
     * Handle Escape key to close modals/panels
     */
    handleEscapeKey(e) {
        // Find the topmost modal or offcanvas
        const openModal = document.querySelector('.modal.show');
        const openOffcanvas = document.querySelector('.offcanvas.show');

        if (openModal) {
            const modalInstance = bootstrap.Modal.getInstance(openModal);
            if (modalInstance) {
                modalInstance.hide();
                e.preventDefault();
            }
        } else if (openOffcanvas) {
            const offcanvasInstance = bootstrap.Offcanvas.getInstance(openOffcanvas);
            if (offcanvasInstance) {
                offcanvasInstance.hide();
                e.preventDefault();
            }
        }
    }

    /**
     * Handle Enter key for form submission
     */
    handleEnterKey(e) {
        const target = e.target;

        // Don't interfere with textarea or contenteditable elements
        if (target.tagName === 'TEXTAREA' || target.contentEditable === 'true') {
            return;
        }

        // If we're in a modal or offcanvas form
        const container = target.closest('.modal, .offcanvas');
        if (container) {
            const form = target.closest('form');
            if (form) {
                const submitButton = form.querySelector('button[type="submit"], .btn-primary:not(.btn-close)');
                if (submitButton && !submitButton.disabled) {
                    e.preventDefault();
                    submitButton.click();
                }
            }
        }
    }

    /**
     * Handle arrow key navigation in lists
     */
    handleArrowNavigation(e) {
        const target = e.target;

        // Only handle if we're on a list item or focusable element in a list
        const listItem = target.closest('.list-group-item, .table-row, [role="listitem"]');
        if (!listItem) return;

        const container = listItem.closest('.list-group, .table, [role="list"]');
        if (!container) return;

        const allItems = Array.from(container.querySelectorAll('.list-group-item, .table-row, [role="listitem"]'));
        const currentIndex = allItems.indexOf(listItem);

        let nextIndex;
        if (e.key === 'ArrowDown') {
            nextIndex = currentIndex + 1;
        } else if (e.key === 'ArrowUp') {
            nextIndex = currentIndex - 1;
        }

        if (nextIndex >= 0 && nextIndex < allItems.length) {
            e.preventDefault();
            const nextItem = allItems[nextIndex];
            const focusableElement = nextItem.querySelector('a, button, input, select, textarea, [tabindex]:not([tabindex="-1"])') || nextItem;
            focusableElement.focus();
        }
    }

    /**
     * ARIA Labels and Screen Reader Support
     * Implements Requirement 10.4
     */
    setupAriaSupport() {
        // Enhance existing elements with ARIA attributes
        this.enhanceInteractiveElements();

        // Set up dynamic content announcements
        this.setupDynamicAnnouncements();

        // Monitor for new content and enhance it
        this.observeNewContent();
    }

    /**
     * Enhance interactive elements with proper ARIA attributes
     */
    enhanceInteractiveElements() {
        // Enhance buttons without proper labels
        document.querySelectorAll('button:not([aria-label]):not([aria-labelledby])').forEach(button => {
            const text = button.textContent.trim();
            const icon = button.querySelector('i[class*="fa-"]');

            if (!text && icon) {
                // Button with only icon - add aria-label based on icon class
                const ariaLabel = this.getAriaLabelFromIcon(icon.className);
                if (ariaLabel) {
                    button.setAttribute('aria-label', ariaLabel);
                }
            }
        });

        // Enhance form controls
        document.querySelectorAll('input, select, textarea').forEach(control => {
            if (!control.getAttribute('aria-label') && !control.getAttribute('aria-labelledby')) {
                const label = control.closest('.form-group, .mb-3')?.querySelector('label');
                if (label && !label.getAttribute('for')) {
                    const id = control.id || `control_${Date.now()}_${Math.random().toString(36).substr(2, 9)}`;
                    control.id = id;
                    label.setAttribute('for', id);
                }
            }
        });

        // Enhance expandable elements
        document.querySelectorAll('[data-bs-toggle="collapse"]').forEach(toggle => {
            if (!toggle.getAttribute('aria-expanded')) {
                const target = document.querySelector(toggle.getAttribute('data-bs-target'));
                const isExpanded = target?.classList.contains('show') || false;
                toggle.setAttribute('aria-expanded', isExpanded.toString());
            }
        });

        // Enhance modal and offcanvas elements
        document.querySelectorAll('.modal, .offcanvas').forEach(container => {
            if (!container.getAttribute('aria-labelledby')) {
                const title = container.querySelector('.modal-title, .offcanvas-title');
                if (title) {
                    const titleId = title.id || `title_${Date.now()}_${Math.random().toString(36).substr(2, 9)}`;
                    title.id = titleId;
                    container.setAttribute('aria-labelledby', titleId);
                }
            }
        });
    }

    /**
     * Get appropriate ARIA label from Font Awesome icon class
     */
    getAriaLabelFromIcon(className) {
        const iconMap = {
            'fa-edit': ['edit', 'Edit'],
            'fa-pen': ['edit', 'Edit'],
            'fa-pencil': ['edit', 'Edit'],
            'fa-trash': ['delete', 'Delete'],
            'fa-times': ['close', 'Close'],
            'fa-plus': ['add', 'Add'],
            'fa-save': ['save', 'Save'],
            'fa-search': ['search', 'Search'],
            'fa-filter': ['filter', 'Filter'],
            'fa-sort': ['sort', 'Sort'],
            'fa-eye': ['view', 'View'],
            'fa-share': ['share', 'Share'],
            'fa-download': ['download', 'Download'],
            'fa-upload': ['upload', 'Upload'],
            'fa-print': ['print', 'Print'],
            'fa-copy': ['copy', 'Copy'],
            'fa-check': ['confirm', 'Confirm'],
            'fa-arrow-left': ['goBack', 'Go back'],
            'fa-arrow-right': ['goForward', 'Go forward'],
            'fa-chevron-up': ['expand', 'Expand'],
            'fa-chevron-down': ['collapse', 'Collapse'],
            'fa-info': ['information', 'Information'],
            'fa-warning': ['warning', 'Warning'],
            'fa-exclamation': ['alert', 'Alert']
        };

        for (const [iconClass, [key, fallback]] of Object.entries(iconMap)) {
            if (className.includes(iconClass)) {
                return accessibilityLabel(key, fallback);
            }
        }
        return null;
    }

    /**
     * Set up dynamic content announcements
     */
    setupDynamicAnnouncements() {
        // Create live region for announcements
        if (!document.getElementById('sr-live-region')) {
            const liveRegion = document.createElement('div');
            liveRegion.id = 'sr-live-region';
            liveRegion.setAttribute('aria-live', 'polite');
            liveRegion.setAttribute('aria-atomic', 'true');
            liveRegion.className = 'sr-only';
            document.body.appendChild(liveRegion);
        }

        // Monitor HTMX events for dynamic content changes
        document.body.addEventListener('htmx:afterSwap', (e) => {
            const target = e.detail.target;
            // A refused request swaps its errors in: they are not an update to announce
            if (!(e.detail.xhr?.status >= 400)) this.announceContentChange(target);
            this.enhanceNewContent(target);
        });

        // A request replaced by a newer one (hx-sync="this:replace") is aborted on purpose:
        // htmx reports it as unsuccessful, but it is not an error. Capture runs before htmx
        // aborts the request from its own listener on the element.
        const replacedRequests = new WeakSet();
        document.addEventListener('htmx:abort', (e) => {
            replacedRequests.add(e.target);
            queueMicrotask(() => replacedRequests.delete(e.target));
        }, true);

        // Monitor form submissions
        document.body.addEventListener('htmx:afterRequest', (e) => {
            if (!e.detail.successful && replacedRequests.has(e.detail.elt)) return;
            const triggerElement = e.detail.elt;
            if (e.detail.successful) {
                // htmx also calls a refused save successful when its form is swapped back
                // with the errors, which announce themselves
                if (e.detail.xhr.status >= 400) return;

                if (triggerElement.tagName === 'FORM') {
                    this.announceToScreenReader(accessibilityLabel('formSubmitted', 'Form submitted successfully'));
                } else if (triggerElement.closest('.modal, .offcanvas')) {
                    this.announceToScreenReader(accessibilityLabel('actionCompleted', 'Action completed'));
                }
            } else if (!this.isDetailLoad(e) && !triggerElement.closest('.offcanvas')) {
                // A request from a side panel already raises a toast (offcanvas_base.html)
                this.announceToScreenReader(
                    accessibilityLabel('genericError', 'An error occurred. Please try again.')
                );
            }
        });

        // Monitor Bootstrap events
        document.addEventListener('shown.bs.modal', (e) => {
            const title = e.target.querySelector('.modal-title')?.textContent;
            this.announceOpened(title, accessibilityLabel('dialog', 'Dialog'));
        });

        document.addEventListener('shown.bs.offcanvas', (e) => {
            const title = e.target.querySelector('.offcanvas-title')?.textContent;
            this.announceOpened(title, accessibilityLabel('panel', 'Panel'));
        });
    }

    /**
     * Whether an htmx request loads the detail panel, which shows its own alert when it fails
     */
    isDetailLoad(e) {
        const verb = e.detail.requestConfig?.verb || 'get';
        return e.detail.target?.id === 'detailContent' && verb.toLowerCase() === 'get';
    }

    /**
     * Announce that a modal or panel opened, by its kind while its title is still blank
     */
    announceOpened(title, kind) {
        const template = accessibilityLabel('titleOpened', '{title} opened');
        this.announceToScreenReader(template.replace('{title}', () => title?.trim() || kind));
    }

    /**
     * Announce content changes to screen readers
     */
    announceContentChange(target) {
        if (target.classList.contains('list-container') || target.closest('.list-container')) {
            this.announceToScreenReader(accessibilityLabel('listUpdated', 'List updated'));
        } else if (target.classList.contains('form-container') || target.closest('form')) {
            this.announceToScreenReader(accessibilityLabel('formUpdated', 'Form updated'));
        } else if (target.classList.contains('alert')) {
            const alertText = target.textContent.trim();
            this.announceToScreenReader(alertText);
        }
    }

    /**
     * Announce message to screen readers
     */
    announceToScreenReader(message) {
        const liveRegion = document.getElementById('sr-live-region');
        if (liveRegion) {
            liveRegion.textContent = message;

            // Clear after announcement to allow repeated messages
            clearTimeout(this.announcementTimer);
            this.announcementTimer = setTimeout(() => {
                liveRegion.textContent = '';
            }, 1000);
        }
    }

    /**
     * Observe new content and enhance it with accessibility features
     */
    observeNewContent() {
        const observer = new MutationObserver((mutations) => {
            mutations.forEach((mutation) => {
                mutation.addedNodes.forEach((node) => {
                    if (node.nodeType === Node.ELEMENT_NODE) {
                        this.enhanceNewContent(node);
                    }
                });
            });
        });

        observer.observe(document.body, {
            childList: true,
            subtree: true
        });
    }

    /**
     * Enhance newly added content with accessibility features
     */
    enhanceNewContent(container) {
        // Enhance interactive elements in the new content
        const buttons = container.querySelectorAll ? container.querySelectorAll('button:not([aria-label]):not([aria-labelledby])') : [];
        buttons.forEach(button => {
            const text = button.textContent.trim();
            const icon = button.querySelector('i[class*="fa-"]');

            if (!text && icon) {
                const ariaLabel = this.getAriaLabelFromIcon(icon.className);
                if (ariaLabel) {
                    button.setAttribute('aria-label', ariaLabel);
                }
            }
        });

        // Enhance form controls
        const controls = container.querySelectorAll ? container.querySelectorAll('input, select, textarea') : [];
        controls.forEach(control => {
            if (!control.getAttribute('aria-label') && !control.getAttribute('aria-labelledby')) {
                const label = control.closest('.form-group, .mb-3')?.querySelector('label');
                if (label && !label.getAttribute('for')) {
                    const id = control.id || `control_${Date.now()}_${Math.random().toString(36).substr(2, 9)}`;
                    control.id = id;
                    label.setAttribute('for', id);
                }
            }
        });
    }

    /**
     * Screen Reader Announcements Setup
     */
    setupScreenReaderAnnouncements() {
        // Announce loading states
        document.body.addEventListener('htmx:beforeRequest', (e) => {
            const trigger = e.detail.elt;
            if (trigger.closest('.modal, .offcanvas')) {
                this.announceToScreenReader(accessibilityLabel('loading', 'Loading...'));
            }
        });

        // Announce validation errors
        document.addEventListener('invalid', (e) => {
            const field = e.target;
            const message = field.validationMessage
                || accessibilityLabel('checkField', 'Please check this field');
            const template = accessibilityLabel('validationError', 'Validation error: {message}');
            this.announceToScreenReader(template.replace('{message}', () => message));
        }, true);

        // Announce successful operations
        document.body.addEventListener('htmx:afterSettle', (e) => {
            const successMessage = e.detail.target.querySelector('.alert-success');
            if (successMessage) {
                this.announceToScreenReader(successMessage.textContent.trim());
            }
        });
    }
}

// Initialize accessibility manager when DOM is ready
document.addEventListener('DOMContentLoaded', () => {
    window.accessibilityManager = new AccessibilityManager();
});
