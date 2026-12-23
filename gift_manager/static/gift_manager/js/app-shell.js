/**
 * Application shell: navbar offset, offcanvas/modal coordination, toasts,
 * HTMX form handling and the delete confirmation flow.
 */
(function () {
    const config = window.GiftManager || {};
    const i18n = config.i18n || {};
    const getCookie = window.GMUtils.getCookie;

    // Dynamically adjust body padding to match navbar height
    function adjustBodyPadding() {
        const navbar = document.querySelector('.navbar');
        if (navbar) {
            const navbarHeight = navbar.offsetHeight;
            document.body.style.paddingTop = navbarHeight + 'px';
        }
        // Keep content clear of the mobile bottom bar (display:none on desktop gives 0)
        const bottomNav = document.getElementById('bottom-nav');
        const bottomHeight = bottomNav ? bottomNav.offsetHeight : 0;
        document.body.style.paddingBottom = bottomHeight ? bottomHeight + 'px' : '';
    }

    // Adjust on page load
    document.addEventListener('DOMContentLoaded', adjustBodyPadding);

    // Adjust on window resize for responsive navbar
    window.addEventListener('resize', adjustBodyPadding);

    // Modern UX Interface Event System
    (function() {
        // Global event handlers for modal and offcanvas coordination

        // Modal event handlers
        document.addEventListener('modal:show', function(e) {
            const modal = new bootstrap.Modal(document.getElementById('confirmModal'));
            modal.show();
        });

        document.addEventListener('modal:close', function() {
            bootstrap.Modal.getInstance(document.getElementById('confirmModal'))?.hide();
        });

        // Offcanvas event handlers
        let lastOffcanvasCloseAt = 0;
        let lastListUpdateAt = 0;

        document.addEventListener('offcanvas:show', function(e) {
            const target = e.detail?.target || 'editPanel';
            const offcanvas = bootstrap.Offcanvas.getOrCreateInstance(document.getElementById(target));
            offcanvas.show();
        });

        document.addEventListener('offcanvas:close', function(e) {
            lastOffcanvasCloseAt = Date.now();
            const target = e.detail?.target || 'editPanel';
            const panel = document.getElementById(target);
            if (!panel) return;
            panel.dataset.skipUnsavedPrompt = 'true';
            if (window.UnsavedChanges?.clearUnsavedChanges) {
                window.UnsavedChanges.clearUnsavedChanges();
            }
            resetPanelLoadingState(target);
            const offcanvas = bootstrap.Offcanvas.getOrCreateInstance(panel);
            if (offcanvas) {
                panel.addEventListener('hidden.bs.offcanvas', function() {
                    delete panel.dataset.skipUnsavedPrompt;
                }, { once: true });
                offcanvas.hide();
            }
        });

        // List update event handler
        const refreshAfterSettle = new WeakSet();
        document.addEventListener('list:update', function(e) {
            lastListUpdateAt = Date.now();
            // Trigger HTMX refresh of list containers
            const listContainers = document.querySelectorAll('[data-list-container]');
            const settlingClass = htmx.config?.settlingClass || 'htmx-settling';
            listContainers.forEach(container => {
                // A container just swapped in by a previous refresh only gets its hx-trigger
                // listeners when htmx settles it: refresh it then, or the event is lost.
                if (container.classList.contains(settlingClass)) {
                    if (refreshAfterSettle.has(container)) return;
                    refreshAfterSettle.add(container);
                    container.addEventListener('htmx:afterSettle', function onSettle(event) {
                        // afterSettle bubbles: ignore swaps settling inside the container
                        if (event.target !== container) return;
                        container.removeEventListener('htmx:afterSettle', onSettle);
                        refreshAfterSettle.delete(container);
                        htmx.trigger(container, 'refresh');
                    });
                    return;
                }
                htmx.trigger(container, 'refresh');
            });
        });

        // The undoable change of the response being handled: the reaction prompt that the same
        // response opens offers its Undo, or else a toast does (the events of a response are
        // dispatched one after the other, at once)
        let pendingUndo = null;

        // Notification system
        document.addEventListener('showNotification', function(e) {
            const data = e.detail;
            const options = {};
            if (data.undo) {
                pendingUndo = data;
                setTimeout(function() {
                    if (pendingUndo !== data) return;
                    pendingUndo = null;
                    showUndoToast(data);
                });
                return;
            }
            if (data.link && data.link.url) {
                // A follow-up step (e.g. "Reveal to recipient") stays until the user closes it
                options.persistent = true;
                options.action = {
                    label: data.link.label,
                    onClick: function() {
                        loadFormInPanel(data.link.url, data.link.target || 'editPanel');
                    }
                };
            }
            showNotification(data.message, data.type || 'info', options);
        });

        function showUndoToast(data) {
            showNotification(data.message, data.type || 'info', {
                action: {
                    label: data.undo.label || i18n.undo,
                    onClick: function() {
                        submitUndo(data.undo);
                    }
                }
            });
        }

        // Revert a low-risk action: the server re-checks permissions and the plan's state.
        // Resolves to whether the server answered, even to refuse: trying again is then useless.
        function submitUndo(undo) {
            return fetch(undo.url, {
                method: 'POST',
                credentials: 'same-origin',
                headers: {
                    'Content-Type': 'application/x-www-form-urlencoded',
                    'HX-Request': 'true',
                    'X-CSRFToken': getCookie('csrftoken')
                },
                body: new URLSearchParams({ token: undo.token }).toString()
            })
                .then(function(response) {
                    if (!response.ok) {
                        return response.json().catch(function() { return {}; }).then(function(body) {
                            showNotification(body.error || i18n.genericError, 'error');
                            return true;
                        });
                    }
                    const events = parseHxTriggerEvents(response.headers.get('HX-Trigger'));
                    Object.keys(events).forEach(function(eventName) {
                        document.dispatchEvent(new CustomEvent(eventName, { detail: events[eventName] || {} }));
                    });
                    return true;
                })
                .catch(function(error) {
                    console.error('Could not undo the change:', error);
                    showNotification(i18n.genericError, 'error');
                    return false;
                });
        }

        // The Undo offered at the top of the edit panel while it asks for a reaction. The panel
        // keeps the keyboard and screen readers inside it, so a toast's Undo is out of reach there.
        let panelUndo = null;

        function showPanelUndo(data) {
            const notice = document.getElementById('editPanelUndo');
            const button = notice.querySelector('[data-panel-undo]');
            panelUndo = { data: data, submitted: false, saved: false };
            notice.querySelector('[data-panel-undo-message]').textContent = data.message;
            button.textContent = data.undo.label || i18n.undo;
            button.disabled = false;
            notice.hidden = false;
        }

        function clearPanelUndo() {
            const offer = panelUndo;
            panelUndo = null;
            const notice = document.getElementById('editPanelUndo');
            if (notice) notice.hidden = true;
            return offer;
        }

        // The panel no longer asks for the reaction: a toast offers the Undo a little longer,
        // unless it was used or the user confirmed the change by saving the reaction
        function movePanelUndoToToast() {
            const offer = clearPanelUndo();
            if (offer && !offer.submitted && !offer.saved) showUndoToast(offer.data);
        }

        document.addEventListener('click', function(e) {
            const button = e.target.closest('[data-panel-undo]');
            const offer = panelUndo;
            if (!button || !offer) return;
            button.disabled = true;
            offer.submitted = true;
            submitUndo(offer.data.undo).then(function(answered) {
                if (panelUndo !== offer) return;
                if (answered) {
                    clearPanelUndo();
                } else {
                    offer.submitted = false;
                    button.disabled = false;
                }
            });
        });

        // Before the events of the response, which may close the panel
        document.addEventListener('htmx:beforeOnLoad', function(e) {
            const xhr = e.detail && e.detail.xhr;
            if (panelUndo && xhr && xhr.status < 300 && e.target.id === 'relation-reaction-form') {
                panelUndo.saved = true;
            }
        });

        document.addEventListener('hidden.bs.offcanvas', function(e) {
            if (e.target.id === 'editPanel') movePanelUndoToToast();
        });

        // Undoing a "given"/"abandoned" action closes the reaction prompt it opened, even when
        // the form is still loading: it is closed as soon as it arrives
        let reactionPrompt = null;

        function closeEditPanel() {
            document.dispatchEvent(new CustomEvent('offcanvas:close', { detail: { target: 'editPanel' } }));
        }

        document.addEventListener('reaction:cancel', function() {
            if (reactionPrompt && !reactionPrompt.done) {
                reactionPrompt.cancelled = true;
                return;
            }
            const panel = document.getElementById('editPanel');
            if (panel && (panel.querySelector('#relation-reaction-form') || panel.querySelector('#relation-reveal-form'))) {
                closeEditPanel();
            }
        });

        // A warning that travels next to the success notification of the same response
        document.addEventListener('showWarning', function(e) {
            showNotification(e.detail.message, 'warning');
        });

        function escapeNotificationHtml(text) {
            return window.GMUtils.escapeHtml(text);
        }

        let toastCounter = 0;

        // Global notification function
        // options.action ({label, onClick}) adds a button, e.g. Undo, and makes the toast polite
        window.showNotification = function(message, type = 'info', options = {}) {
            const action = options.action;
            // Create toast notification
            const toastContainer = document.getElementById('toastContainer') || createToastContainer();

            // Several toasts can be created in the same millisecond (the messages of a page load)
            const toastId = 'toast-' + Date.now() + '-' + (toastCounter++);
            const iconClass = {
                'success': 'fas fa-check-circle text-success',
                'error': 'fas fa-exclamation-circle text-danger',
                'warning': 'fas fa-exclamation-triangle text-warning',
                'info': 'fas fa-info-circle text-info'
            }[type] || 'fas fa-info-circle text-info';

            const toastHtml = `
                <div id="${toastId}" class="toast align-items-center border-0" role="${action ? 'status' : 'alert'}" aria-live="${action ? 'polite' : 'assertive'}" aria-atomic="true">
                    <div class="d-flex">
                        <div class="toast-body d-flex align-items-center">
                            <i class="${iconClass} me-2"></i>
                            ${escapeNotificationHtml(message)}
                        </div>
                        ${action ? `<button type="button" class="btn btn-sm btn-link m-auto flex-shrink-0" data-toast-action>${escapeNotificationHtml(action.label)}</button>` : ''}
                        <button type="button" class="btn-close me-2 m-auto" data-bs-dismiss="toast" aria-label="${escapeNotificationHtml(i18n.close)}"></button>
                    </div>
                </div>
            `;

            toastContainer.insertAdjacentHTML('beforeend', toastHtml);
            const toastElement = document.getElementById(toastId);
            const toast = new bootstrap.Toast(toastElement, { autohide: !options.persistent, delay: 5000 });
            toast.show();

            const actionButton = toastElement.querySelector('[data-toast-action]');
            if (actionButton) {
                actionButton.addEventListener('click', function() {
                    actionButton.disabled = true;
                    toast.hide();
                    action.onClick();
                });
            }

            // Remove toast element after it's hidden
            toastElement.addEventListener('hidden.bs.toast', function() {
                toastElement.remove();
            });
        };

        if (window.GMUtils && typeof window.GMUtils.flushNotifications === 'function') {
            window.GMUtils.flushNotifications();
        }

        // Flash messages queued by the server (django.contrib.messages) are shown as toasts,
        // which disappear on their own; the page renders them as JSON in #flash-messages
        function showFlashMessages() {
            const data = document.getElementById('flash-messages');
            if (!data) return;
            let flashMessages = [];
            try {
                flashMessages = JSON.parse(data.textContent);
            } catch (error) {
                console.error('Unreadable flash messages', error);
            }
            flashMessages.forEach(function(item) {
                showNotification(item.message, item.type);
            });
        }

        if (document.readyState === 'loading') {
            document.addEventListener('DOMContentLoaded', showFlashMessages);
        } else {
            showFlashMessages();
        }

        function createToastContainer() {
            const container = document.createElement('div');
            container.id = 'toastContainer';
            container.className = 'toast-container position-fixed top-0 end-0 p-3';
            container.style.zIndex = '1055';
            document.body.appendChild(container);
            return container;
        }

        function isManagedForm(elt) {
            return elt && elt.tagName === 'FORM' && elt.dataset.formType;
        }

        function focusFirstFormError(container) {
            if (!container) return;
            const focusTarget = container.querySelector(
                '.form-error-summary, .is-invalid, .invalid-feedback, .errorlist, [aria-invalid="true"]'
            );

            if (focusTarget) {
                if (!focusTarget.hasAttribute('tabindex')) {
                    focusTarget.setAttribute('tabindex', '-1');
                }
                focusTarget.focus({ preventScroll: true });
                focusTarget.scrollIntoView({ block: 'nearest' });
            }
        }


        function resetPanelLoadingState(target) {
            const panel = document.getElementById(target);
            const loadingId = target === 'detailPanel' ? 'detailLoading' : 'offcanvasLoading';
            const contentId = target === 'detailPanel' ? 'detailContent' : 'offcanvasContent';
            const loading = document.getElementById(loadingId);
            const content = document.getElementById(contentId);

            if (panel) {
                panel.classList.remove('is-saving');
            }
            if (loading) {
                loading.classList.add('d-none');
            }
            if (content) {
                content.classList.remove('d-none');
            }
        }

        function parseHxTriggerEvents(headerValue) {
            if (!headerValue) return {};

            const trimmed = headerValue.trim();
            if (trimmed.startsWith('{')) {
                try {
                    return JSON.parse(trimmed);
                } catch (error) {
                    console.error('Could not parse HX-Trigger header:', error);
                    return {};
                }
            }

            return trimmed
                .split(',')
                .map((eventName) => eventName.trim())
                .filter(Boolean)
                .reduce((events, eventName) => {
                    events[eventName] = {};
                    return events;
                }, {});
        }

        // When each request started: htmx dispatches the HX-Trigger events of its response before
        // htmx:afterRequest, so the fallback below knows which of them already fired for it
        const requestStartedAt = new WeakMap();
        document.body.addEventListener('htmx:beforeRequest', function(e) {
            if (e.detail.xhr) requestStartedAt.set(e.detail.xhr, Date.now());
        });

        function dispatchManagedFormTriggerFallback(xhr) {
            const events = parseHxTriggerEvents(xhr.getResponseHeader('HX-Trigger'));
            const hasOffcanvasClose = Object.prototype.hasOwnProperty.call(events, 'offcanvas:close');
            const hasListUpdate = Object.prototype.hasOwnProperty.call(events, 'list:update');

            if (!hasOffcanvasClose && !hasListUpdate) return;

            // Compare with the start of this request rather than with the time the fallback runs:
            // on a slow device it ran long after the events had fired, and dispatched them again.
            // Closing the hidden panel a second time left it allowed to close without asking.
            const startedAt = requestStartedAt.get(xhr) || 0;
            window.setTimeout(function() {
                if (hasOffcanvasClose && lastOffcanvasCloseAt < startedAt) {
                    document.dispatchEvent(new CustomEvent('offcanvas:close', {
                        detail: events['offcanvas:close'] || {}
                    }));
                }

                if (hasListUpdate && lastListUpdateAt < startedAt) {
                    document.dispatchEvent(new CustomEvent('list:update', {
                        detail: events['list:update'] || {}
                    }));
                }
            }, 50);
        }

        // Backwards-compatible entry point for older partials. Current form partials use HX-Trigger.
        window.handleFormResponse = function(event) {
            const xhr = event.detail.xhr;
            const target = event.detail.target;

            if (xhr.status >= 200 && xhr.status < 300) {
                return;
            }

            if (xhr.status === 400 || xhr.status === 422) {
                focusFirstFormError(target);
            } else if (xhr.status === 403) {
                // Permission denied
                showNotification(i18n.permissionDenied, 'error');

            } else if (xhr.status >= 500) {
                // Server error
                showNotification(i18n.serverError, 'error');

            } else {
                // Other error
                showNotification(i18n.genericError, 'error');
            }
        };

        document.body.addEventListener('htmx:beforeSwap', function(e) {
            const xhr = e.detail.xhr;
            const elt = e.detail.elt;

            if (isManagedForm(elt) && (xhr.status === 400 || xhr.status === 422)) {
                e.detail.shouldSwap = true;
                e.detail.isError = false;
            }

            // A refused claim (409) or comment/group-gift action (422) answers with the fragment,
            // alert included: show it instead of dropping the response
            const target = e.detail.target;
            // Fragments marked data-swap-error-responses re-render their refused form the same way
            if (target && (target.id === 'relation-coordination' || target.id === 'relation-group-gift' ||
                target.hasAttribute('data-swap-error-responses')) &&
                (xhr.status === 409 || xhr.status === 422)) {
                e.detail.shouldSwap = true;
                e.detail.isError = false;
            }
        });

        // A form inside a [data-restore-focus] fragment replaces the whole fragment, and its
        // submit button is disabled while it saves, so the browser drops the keyboard focus. Give
        // it back to the button with the same id in the new fragment, else to its
        // [data-focus-fallback] element.
        let pendingFocusId = null;
        document.addEventListener('submit', function(e) {
            const form = e.target;
            if (!form.closest || !form.closest('[data-restore-focus]')) return;
            const submitter = e.submitter || document.activeElement;
            pendingFocusId = submitter && submitter.id ? submitter.id : '';
        }, true);

        document.body.addEventListener('htmx:afterSettle', function(e) {
            if (pendingFocusId === null) return;
            const fragment = e.target && e.target.closest && e.target.closest('[data-restore-focus]');
            if (!fragment) return;
            const focusTarget = (pendingFocusId && document.getElementById(pendingFocusId)) ||
                fragment.querySelector('[data-focus-fallback]');
            pendingFocusId = null;
            // A modal or panel that finished opening during the save has taken the focus itself
            const active = document.activeElement;
            const focusIsFree = !active || active === document.body ||
                (active.matches('.modal, .offcanvas') && active.contains(focusTarget));
            if (focusTarget && focusIsFree) {
                focusTarget.focus();
            }
        });

        // Handle form submissions with HTMX
        document.body.addEventListener('htmx:afterRequest', function(e) {
            const xhr = e.detail.xhr;
            const elt = e.detail.elt;

            // Check if this is a form submission (not a permission update)
            const isFormSubmission = isManagedForm(elt);
            const isPermissionUpdate = elt && elt.classList && elt.classList.contains('permission-select');

            if (isPermissionUpdate) {
                // Don't process as form submission
                return;
            }

            if (isFormSubmission) {
                if (xhr.status >= 500) {
                    // Server error
                    showNotification(i18n.serverError, 'error');
                } else if (e.detail.successful) {
                    dispatchManagedFormTriggerFallback(xhr);
                }
            }
        });

        document.body.addEventListener('htmx:afterSwap', function(e) {
            const xhr = e.detail.xhr;
            if (xhr && (xhr.status === 400 || xhr.status === 422) && isManagedForm(e.detail.elt)) {
                // outerHTML swaps leave target pointing at the detached old form.
                focusFirstFormError(e.detail.elt);
            }
        });

        // HTMX natively processes HX-Trigger headers and dispatches events.
        // No custom beforeSwap/afterSettle dispatch needed.

        // Initialize tooltips for quick action buttons
        function initializeTooltips() {
            const tooltipTriggerList = [].slice.call(document.querySelectorAll('[data-bs-toggle="tooltip"]'));
            tooltipTriggerList.map(function (tooltipTriggerEl) {
                return new bootstrap.Tooltip(tooltipTriggerEl);
            });
        }

        // Initialize tooltips on page load
        document.addEventListener('DOMContentLoaded', initializeTooltips);

        // Re-initialize tooltips after HTMX updates
        document.body.addEventListener('htmx:afterSwap', initializeTooltips);

        // Delete confirmation: the single code path used by buttons, grids, the
        // detail panel and swipe actions (via GiftManager.confirmDelete).
        const deleteConfirmation = (function() {
            const modalEl = document.getElementById('confirmModal');
            const titleEl = document.getElementById('confirmModalLabel');
            const defaultTitle = titleEl ? titleEl.textContent : '';
            let lastTrigger = null;
            let deleteInFlight = false;
            let actionLabel = i18n.confirm;

            function confirmButton() {
                return document.getElementById('confirmAction');
            }

            function setButtonLabel(btn, label) {
                btn.disabled = false;
                btn.textContent = label;
                btn.className = 'btn btn-danger';
            }

            function resetModal() {
                deleteInFlight = false;
                const btn = confirmButton();
                if (btn) {
                    setButtonLabel(btn, i18n.confirm);
                }
                if (titleEl) {
                    titleEl.textContent = defaultTitle;
                }
                if (window.GridUtils && window.GridUtils.resetDeleteButtonStates) {
                    window.GridUtils.resetDeleteButtonStates();
                }
            }

            function hideDetailPanel(trigger) {
                const detailPanel = document.getElementById('detailPanel');
                if (detailPanel && trigger && detailPanel.contains(trigger)) {
                    bootstrap.Modal.getInstance(detailPanel)?.hide();
                }
            }

            function failWith(status) {
                deleteInFlight = false;
                const btn = confirmButton();
                if (btn) {
                    setButtonLabel(btn, actionLabel);
                }
                showNotification(status === 403 ? i18n.deleteForbidden : i18n.deleteFailed, 'error');
            }

            function isPageDeletion(form) {
                const pageDelete = document.querySelector('[data-page-delete]');
                return Boolean(pageDelete) &&
                    new URL(pageDelete.href).pathname === new URL(form.action).pathname;
            }

            function submitDelete(btn) {
                const form = document.getElementById('deleteForm');
                if (!form) {
                    console.error('Delete form not found');
                    failWith(0);
                    return;
                }
                btn.disabled = true;
                btn.innerHTML = '<i class="fas fa-spinner fa-spin me-1"></i>' + i18n.deleting;
                // The page of the deleted object no longer exists: let the server redirect to
                // its list, also when the deletion was asked from the page's edit form
                if (typeof htmx === 'undefined' || isPageDeletion(form)) {
                    window.UnsavedChanges?.clearUnsavedChanges?.();
                    form.submit();
                    return;
                }
                deleteInFlight = true;
                htmx.ajax('POST', form.action, {
                    // htmx 1.9 merges `values` as a plain object: a FormData would be dropped,
                    // losing the leave intent and the new owner of a hand-over
                    values: Object.fromEntries(new FormData(form)),
                    swap: 'none',
                    headers: { 'HX-Request': 'true' }
                }).catch(function(error) {
                    console.error('HTMX request failed:', error);
                    failWith(0);
                });
            }

            // Failed delete requests re-enable the button instead of leaving a spinner.
            ['htmx:responseError', 'htmx:sendError'].forEach(function(eventName) {
                document.body.addEventListener(eventName, function(e) {
                    if (deleteInFlight) failWith(e.detail.xhr ? e.detail.xhr.status : 0);
                });
            });

            if (modalEl) {
                modalEl.addEventListener('hidden.bs.modal', function() {
                    resetModal();
                    if (lastTrigger && lastTrigger.isConnected) {
                        lastTrigger.focus({ preventScroll: true });
                    }
                    lastTrigger = null;
                });
            }

            /**
             * Load the delete confirmation for `url` into the shared confirm modal.
             * Always resolves; failures are reported with a toast.
             */
            function open(url, trigger) {
                if (!url) return Promise.resolve();
                // An item of a closed overflow menu cannot take focus back: use its toggle
                const menuToggle = trigger?.closest?.('.dropdown')?.querySelector('[data-bs-toggle="dropdown"]');
                lastTrigger = menuToggle || trigger || null;
                hideDetailPanel(trigger);
                return fetch(url, {
                    headers: {
                        'HX-Request': 'true',
                        'X-CSRFToken': getCookie('csrftoken')
                    }
                })
                .then(function(response) {
                    if (!response.ok) {
                        const error = new Error('HTTP ' + response.status);
                        error.status = response.status;
                        throw error;
                    }
                    return response.text();
                })
                .then(function(html) {
                    const body = document.getElementById('modalBody');
                    body.innerHTML = html;
                    // Each confirmation partial may name its own title and action button.
                    const meta = body.querySelector('[data-confirm-title], [data-confirm-label]');
                    actionLabel = (meta && meta.dataset.confirmLabel) || i18n.confirm;
                    if (titleEl) titleEl.textContent = (meta && meta.dataset.confirmTitle) || defaultTitle;
                    const btn = confirmButton();
                    if (btn) {
                        setButtonLabel(btn, actionLabel);
                        btn.onclick = function(e) {
                            e.preventDefault();
                            submitDelete(btn);
                        };
                    }
                    bootstrap.Modal.getOrCreateInstance(modalEl).show();
                })
                .catch(function(error) {
                    console.error('Error loading delete confirmation:', error);
                    showNotification(
                        error.status === 403 ? i18n.deleteForbidden : i18n.confirmationLoadFailed,
                        'error'
                    );
                });
            }

            return { open: open };
        })();
        window.GiftManager = window.GiftManager || {};
        window.GiftManager.confirmDelete = deleteConfirmation.open;

        document.addEventListener('click', function(e) {
            const button = e.target.closest('[data-action="delete"]');
            if (!button) return;
            e.preventDefault();
            deleteConfirmation.open(button.getAttribute('href') || button.dataset.deleteUrl, button);
        });

        // Clean up stale offcanvas state after fully hidden (only if Bootstrap missed cleanup)
        document.querySelectorAll('.offcanvas').forEach(function(offcanvasEl) {
            offcanvasEl.addEventListener('hidden.bs.offcanvas', function() {
                // Clean up is-loading class from content containers
                // (loading-states.js HTMX integration adds it but may not remove it
                // when form submission returns empty response and offcanvas closes)
                var contentContainers = offcanvasEl.querySelectorAll('.is-loading');
                contentContainers.forEach(function(el) {
                    el.classList.remove('is-loading');
                    delete el.dataset.loadingActive;
                });

                // Wait for Bootstrap to finish its own cleanup, then fix any leftovers
                setTimeout(function() {
                    if (!document.querySelector('.offcanvas.show')) {
                        document.querySelectorAll('.offcanvas-backdrop').forEach(function(backdrop) {
                            backdrop.remove();
                        });
                        document.body.classList.remove('offcanvas-open');
                        // A modal (re)opening right now has body.modal-open before .show
                        if (!document.querySelector('.modal.show') &&
                            !document.body.classList.contains('modal-open')) {
                            document.body.style.overflow = '';
                            document.body.style.paddingRight = '';
                        }
                    }
                }, 50);
            });
        });

        function processPanelForms(container) {
            htmx.process(container);

            const htmxForms = container.querySelectorAll('form[hx-post], form[hx-get]');
            htmxForms.forEach(form => {
                htmx.process(form);
            });

            if (window.FormInitializer) {
                const forms = container.querySelectorAll('form[data-form-type]');
                forms.forEach(form => {
                    window.FormInitializer.initForm(form);
                });
            }
        }

        function loadFormInPanel(formUrl, target = 'editPanel', options = {}) {
            if (!formUrl) return;

            if (!options.skipUnsavedCheck && window.UnsavedChanges?.confirmPanelReplacement) {
                const canLoad = window.UnsavedChanges.confirmPanelReplacement(target, function() {
                    loadFormInPanel(formUrl, target, { skipUnsavedCheck: true });
                });
                if (!canLoad) return;
            }

            if (target === 'editPanel') movePanelUndoToToast();
            showOffcanvasLoading(target);

            const panel = document.getElementById(target);
            const offcanvas = bootstrap.Offcanvas.getOrCreateInstance(panel);
            offcanvas.show();

            return fetch(formUrl, {
                headers: {
                    'HX-Request': 'true',
                    'X-CSRFToken': getCookie('csrftoken')
                }
            })
            .then(response => {
                if (!response.ok) {
                    throw new Error(`HTTP ${response.status}`);
                }
                return response.text();
            })
            .then(html => {
                const targetBody = target === 'detailPanel' ? 'detailContent' : 'offcanvasContent';
                const container = document.getElementById(targetBody);
                container.innerHTML = html;
                processPanelForms(container);
            })
            .catch(error => {
                console.error('Error loading form:', error);
                const errorMessage = error.message.includes('403')
                    ? i18n.permissionDenied
                    : i18n.loadFormFailed;
                showOffcanvasError(errorMessage, target);
            });
        }

        // Ask for a reaction rating right after a gift plan is marked given or abandoned
        document.addEventListener('reaction:prompt', function(e) {
            const promptUrl = e.detail && e.detail.url;
            if (promptUrl) {
                const prompt = { done: false, cancelled: false };
                reactionPrompt = prompt;
                const loading = loadFormInPanel(promptUrl, 'editPanel');
                // The unsaved-changes dialog may hold the prompt back: a toast then offers the Undo
                if (pendingUndo && loading) {
                    showPanelUndo(pendingUndo);
                    pendingUndo = null;
                }
                Promise.resolve(loading).finally(function() {
                    prompt.done = true;
                    // The plan was reverted meanwhile, so the server may answer with an error
                    // instead of the form: close the panel whatever it ended up showing
                    if (prompt.cancelled) closeEditPanel();
                });
            }
        });

        // Handle edit/create buttons
        document.addEventListener('click', function(e) {
            if (e.target.matches('[data-action="edit"]') || e.target.closest('[data-action="edit"]')) {
                e.preventDefault();
                const button = e.target.matches('[data-action="edit"]') ? e.target : e.target.closest('[data-action="edit"]');
                const editUrl = button.getAttribute('href') || button.dataset.editUrl;
                const target = button.dataset.target || 'editPanel';

                loadFormInPanel(editUrl, target);
            }
        });

        // Pages that cannot refresh their content in place reload once their own edit form,
        // opened from [data-reload-after-edit], is saved. A cancelled form must not reload the
        // page on a later update: list:update comes before the panel finishes hiding.
        const FOCUS_AFTER_RELOAD_KEY = 'focusAfterReload';
        let reloadAfterEdit = null;
        document.addEventListener('click', function(e) {
            const editButton = e.target.closest('[data-reload-after-edit] [data-action="edit"]');
            if (editButton) {
                reloadAfterEdit = editButton;
            }
        });
        document.getElementById('editPanel')?.addEventListener('hidden.bs.offcanvas', function() {
            reloadAfterEdit = null;
        });
        document.addEventListener('list:update', function() {
            if (!reloadAfterEdit) return;
            window.UnsavedChanges?.clearUnsavedChanges?.();
            try {
                sessionStorage.setItem(FOCUS_AFTER_RELOAD_KEY, reloadAfterEdit.id);
            } catch (error) {
                console.warn('The focus will not be restored after the reload:', error);
            }
            window.location.reload();
        });

        // The keyboard goes back to the edit button, as when the panel closes without a reload
        try {
            const focusId = sessionStorage.getItem(FOCUS_AFTER_RELOAD_KEY);
            if (focusId) {
                sessionStorage.removeItem(FOCUS_AFTER_RELOAD_KEY);
                document.getElementById(focusId)?.focus({ preventScroll: true });
            }
        } catch (error) {
            console.warn('The focus could not be restored after the reload:', error);
        }

        // Handle create buttons
        document.addEventListener('click', function(e) {
            if (e.target.matches('[data-action="create"]') || e.target.closest('[data-action="create"]')) {
                e.preventDefault();
                const button = e.target.matches('[data-action="create"]') ? e.target : e.target.closest('[data-action="create"]');
                const createUrl = button.getAttribute('href') || button.dataset.createUrl;

                loadFormInPanel(createUrl, 'editPanel');
            }
        });

        // Detail view buttons are handled by detail-views.js, which loads the content through
        // HTMX so that the partial's own hx-* elements (such as the gift history) get processed.

        // Helper functions for offcanvas loading states
        function showOffcanvasLoading(target) {
            const targetBody = target === 'detailPanel' ? 'detailContent' : 'offcanvasContent';
            const content = document.getElementById(targetBody);
            if (content) {
                content.innerHTML = `
                    <div class="loading-state">
                        <div class="loading-spinner"></div>
                        <p class="mt-3 text-muted">${escapeNotificationHtml(i18n.loading)}</p>
                    </div>
                `;
            }
        }

        function hideOffcanvasLoading(target) {
            // Loading is hidden when content is replaced
        }

        function showOffcanvasError(message, target) {
            const targetBody = target === 'detailPanel' ? 'detailContent' : 'offcanvasContent';
            const content = document.getElementById(targetBody);
            if (content) {
                content.innerHTML = `
                    <div class="error-state">
                        <div class="alert alert-danger" role="alert">
                            <i class="fas fa-exclamation-triangle me-2"></i>
                            ${message}
                        </div>
                    </div>
                `;
            }
        }

    })();

    // The edit panel title follows the form it shows ("Create Person", "Edit Gift", ...). Forms
    // carry their title in data-panel-title; this covers every way content reaches the panel.
    (function setupEditPanelTitle() {
        const panel = document.getElementById('editPanel');
        const content = document.getElementById('offcanvasContent');
        const titleText = panel && panel.querySelector('.offcanvas-title-text');
        if (!content || !titleText) return;

        const defaultTitle = titleText.textContent.trim();

        function syncTitle() {
            const marker = content.querySelector('[data-panel-title]');
            if (marker) {
                titleText.textContent = marker.dataset.panelTitle;
            } else if (content.querySelector('.loading-state')) {
                // Do not flash the previous form's title while the next one loads
                titleText.textContent = '';
            } else {
                titleText.textContent = defaultTitle;
            }
        }

        new MutationObserver(syncTitle).observe(content, { childList: true, subtree: true });
    })();
})();
