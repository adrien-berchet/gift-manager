/**
 * Detail Views JavaScript for Modern UX Interface
 * Handles detail view buttons and panel interactions
 */

document.addEventListener('DOMContentLoaded', function() {
    // Server-rendered label (window.GiftManager.i18n) with an English fallback
    function i18n(key, fallback) {
        return (window.GiftManager && window.GiftManager.i18n && window.GiftManager.i18n[key]) || fallback;
    }

    // Handle detail view buttons
    document.addEventListener('click', function(e) {
        const detailButton = e.target.closest('[data-action="detail"]');
        if (detailButton) {
            e.preventDefault();
            handleDetailView(detailButton);
        }
    });

    /**
     * Handle detail view button clicks
     * @param {HTMLElement} button - The detail button that was clicked
     */
    function handleDetailView(button) {
        const detailUrl = button.dataset.detailUrl || button.getAttribute('href');
        if (!detailUrl) {
            console.error('Detail button missing data-detail-url attribute');
            return;
        }
        openDetailView(detailUrl);
    }

    /**
     * Open the detail modal on a detail URL, loading it fresh
     * @param {string} detailUrl - The URL of the detail partial
     */
    function openDetailView(detailUrl) {
        // Show loading state
        showOffcanvasLoading('detailPanel');

        // Show the detail modal (reuse existing instance to avoid duplicate backdrops)
        const detailPanel = document.getElementById('detailPanel');
        if (detailPanel) {
            detailPanel.dataset.currentUrl = detailUrl;
            const modalInstance = bootstrap.Modal.getOrCreateInstance(detailPanel);
            modalInstance.show();
        }

        // Load detail content via HTMX
        htmx.ajax('GET', detailUrl, {
            target: '#detailContent',
            swap: 'innerHTML',
            headers: {
                'HX-Request': 'true'
            }
        }).catch(function(error) {
            // The panel shows the error: see the htmx:sendError listener below
            console.error('Failed to load detail view:', error);
        });
    }
    window.GiftManager.openDetailView = openDetailView;

    /**
     * The URL of a request that loads the details, or null for any other request, such as
     * saving a form of the panel. htmx 1.9 puts the URL in requestConfig.path
     * (pathInfo.requestPath).
     * @param {CustomEvent} e - An htmx request event
     */
    function detailRequestUrl(e) {
        const config = e.detail.requestConfig || {};
        if (!e.detail.target || e.detail.target.id !== 'detailContent' ||
            (config.verb && config.verb.toLowerCase() !== 'get')) return null;
        return (e.detail.pathInfo && e.detail.pathInfo.requestPath) || config.path || null;
    }

    /**
     * Whether an htmx event is about the details the panel waits for: the user may have opened
     * others while this request was running
     * @param {CustomEvent} e - An htmx request event
     */
    function isCurrentDetailRequest(e) {
        const url = detailRequestUrl(e);
        return url !== null && url === document.getElementById('detailPanel')?.dataset.currentUrl;
    }

    // A late answer must not replace the details opened since: the date links of an event send
    // their own request, which htmx does not queue with the one of the next opening. A
    // date link becomes the current request as it is sent (htmx:beforeRequest listener below).
    document.addEventListener('htmx:beforeSwap', function(e) {
        if (detailRequestUrl(e) !== null && !isCurrentDetailRequest(e)) {
            e.detail.shouldSwap = false;
        }
    });

    // The promise of htmx.ajax does not reject on an HTTP error: rely on the events of htmx
    document.addEventListener('htmx:afterRequest', function(e) {
        if (e.detail.successful && isCurrentDetailRequest(e)) {
            hideOffcanvasLoading('detailPanel');
        }
    });
    ['htmx:responseError', 'htmx:sendError'].forEach(function(eventName) {
        document.addEventListener(eventName, function(e) {
            if (isCurrentDetailRequest(e)) {
                showOffcanvasError(i18n('loadDetailsFailed', 'Failed to load details. Please try again.'), 'detailPanel');
            }
        });
    });

    document.addEventListener('offcanvas:retry', function(e) {
        if (e.detail.panelId === 'detailPanel') {
            openDetailView(document.getElementById('detailPanel').dataset.currentUrl);
        }
    });

    /**
     * Handle action buttons within detail views
     */
    document.addEventListener('click', function(e) {
        const actionButton = e.target.closest('.detail-content [data-action]');
        if (actionButton) {
            const action = actionButton.dataset.action;

            switch (action) {
                case 'edit':
                    // app-shell.js loads the form for every edit button: loading it here too
                    // sent a second request whose late response replaced the form being filled
                    hideDetailModal();
                    break;
                case 'create':
                case 'share':
                    // app-shell.js opens the form, which replaces the detail modal until it closes
                    reopenDetailAfterForm();
                    hideDetailModal();
                    break;
                default:
                    // Delete and other actions are handled globally (app-shell.js)
                    break;
            }
        }
    });

    /**
     * Show the detail modal again, up to date, once the form panel opened from it closes
     * (saved or not). Nothing to do on a full detail page, where the modal is closed.
     */
    function reopenDetailAfterForm() {
        const detailPanel = document.getElementById('detailPanel');
        const editPanel = document.getElementById('editPanel');
        if (!detailPanel || !editPanel || !detailPanel.classList.contains('show')) return;
        const detailUrl = detailPanel.dataset.currentUrl;
        if (!detailUrl) return;
        editPanel.addEventListener('hidden.bs.offcanvas', function() {
            openDetailView(detailUrl);
        }, { once: true });
    }

    // A status changed from the detail modal may ask for a reaction (app-shell.js): the form
    // panel would open below the modal, so it replaces the modal until it closes
    document.addEventListener('reaction:prompt', function() {
        reopenDetailAfterForm();
        hideDetailModal();
    });

    /**
     * Close the detail modal, if open, before a form replaces it
     */
    function hideDetailModal() {
        const detailPanel = document.getElementById('detailPanel');
        if (detailPanel) bootstrap.Modal.getInstance(detailPanel)?.hide();
    }

    /**
     * Handle keyboard navigation in detail views
     */
    document.addEventListener('keydown', function(e) {
        // Only handle if the detail modal is open
        const openDetailPanel = document.querySelector('.modal.show#detailPanel');
        if (!openDetailPanel) return;

        switch (e.key) {
            case 'e':
            case 'E':
                if (e.ctrlKey || e.metaKey) {
                    e.preventDefault();
                    const editButton = openDetailPanel.querySelector('[data-action="edit"]');
                    if (editButton && !editButton.disabled) {
                        editButton.click();
                    }
                }
                break;
            case 'Delete':
                if (e.ctrlKey || e.metaKey) {
                    e.preventDefault();
                    const deleteButton = openDetailPanel.querySelector('[data-action="delete"]');
                    if (deleteButton && !deleteButton.disabled) {
                        deleteButton.click();
                    }
                }
                break;
        }
    });

    /**
     * Auto-refresh detail views when list updates
     */
    document.addEventListener('list:update', function(e) {
        if (e.detail && e.detail.source === 'inline_reaction') {
            return;
        }
        const openDetailPanel = document.querySelector('.modal.show#detailPanel');
        if (openDetailPanel) {
            // Find the current detail URL and refresh
            const currentUrl = openDetailPanel.dataset.currentUrl;
            if (currentUrl) {
                htmx.ajax('GET', currentUrl, {
                    target: '#detailContent',
                    swap: 'innerHTML',
                    headers: {
                        'HX-Request': 'true'
                    }
                }).catch(function(error) {
                    console.error('Failed to refresh detail view:', error);
                });
            }
        }
    });

    /**
     * Store current detail URL for refresh purposes
     */
    document.addEventListener('htmx:beforeRequest', function(e) {
        const url = detailRequestUrl(e);
        const detailPanel = document.getElementById('detailPanel');
        if (url && detailPanel) {
            detailPanel.dataset.currentUrl = url;
        }
    });

    /**
     * Dispose all active tooltip instances and remove any orphaned tooltip DOM nodes.
     */
    function disposeAllTooltips() {
        document.querySelectorAll('[data-bs-toggle="tooltip"]').forEach(function(el) {
            const instance = bootstrap.Tooltip.getInstance(el);
            if (instance) instance.dispose();
        });
        // Remove stray tooltip DOM elements left in <body>
        document.querySelectorAll('.tooltip').forEach(function(el) { el.remove(); });
    }

    /**
     * Initialize detail view enhancements
     */
    function initializeDetailViews() {
        // Initialize tooltips for action buttons — dispose first to avoid duplicate instances
        const tooltipElements = document.querySelectorAll('[data-bs-toggle="tooltip"]');
        tooltipElements.forEach(element => {
            const existing = bootstrap.Tooltip.getInstance(element);
            if (existing) existing.dispose();
            new bootstrap.Tooltip(element);
        });
    }

    // Initialize on page load
    initializeDetailViews();

    // Dispose tooltips before HTMX replaces #detailContent or a self-refreshing detail page
    // shell (old elements leave orphan nodes). A refused swap keeps the old elements: their
    // tooltips stay, as only a swap creates them again.
    document.addEventListener('htmx:beforeSwap', function(e) {
        if (!e.detail.shouldSwap) return;
        const target = e.detail.target;
        if (target && (target.id === 'detailContent' || target.classList.contains('detail-page-shell'))) {
            disposeAllTooltips();
        }
    });

    // A gift history reloads in place (after an inline rating, for one): keep its list
    // scrolled where it was instead of jumping back to the newest gifts.
    const historyScrollTops = new WeakMap();
    document.addEventListener('htmx:beforeSwap', function(e) {
        if (!e.detail.shouldSwap) return;
        const target = e.detail.target;
        const history = target && target.querySelector('[data-gift-history]');
        if (history) {
            historyScrollTops.set(target, history.scrollTop);
        }
    });

    // Re-initialize after HTMX content swaps
    document.addEventListener('htmx:afterSwap', function(e) {
        const target = e.detail.target;
        if (target && historyScrollTops.has(target)) {
            const history = target.querySelector('[data-gift-history]');
            if (history) {
                history.scrollTop = historyScrollTops.get(target);
            }
            historyScrollTops.delete(target);
        }
        initializeDetailViews();
    });

    // Clean up any surviving tooltip DOM nodes when the detail modal finishes closing
    const detailPanelForTooltips = document.getElementById('detailPanel');
    if (detailPanelForTooltips) {
        detailPanelForTooltips.addEventListener('hidden.bs.modal', function() {
            disposeAllTooltips();
        });
    }
});
