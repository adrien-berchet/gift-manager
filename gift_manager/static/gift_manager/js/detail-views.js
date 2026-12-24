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
                    // app-shell.js opens the form, which replaces the detail modal until it closes
                    reopenDetailAfterForm(actionButton);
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
     * (saved or not). A full detail page also has a .detail-content: only a button inside
     * the open modal counts.
     * @param {HTMLElement} button - The create button that was clicked
     */
    function reopenDetailAfterForm(button) {
        const detailPanel = document.getElementById('detailPanel');
        const editPanel = document.getElementById('editPanel');
        if (!detailPanel || !editPanel || !detailPanel.contains(button) ||
            !detailPanel.classList.contains('show')) return;
        const detailUrl = detailPanel.dataset.currentUrl;
        if (!detailUrl) return;
        editPanel.addEventListener('hidden.bs.offcanvas', function() {
            openDetailView(detailUrl);
        }, { once: true });
    }

    /**
     * Close the detail modal, if open, before a form replaces it
     */
    function hideDetailModal() {
        const detailPanel = document.getElementById('detailPanel');
        if (detailPanel) bootstrap.Modal.getInstance(detailPanel)?.hide();
    }

    /**
     * Handle expandable row functionality
     */
    document.addEventListener('click', function(e) {
        const expandButton = e.target.closest('[data-action="expand"]');
        if (expandButton) {
            e.preventDefault();
            handleExpandableRow(expandButton);
        }
    });

    /**
     * Handle expandable row toggle
     * @param {HTMLElement} button - The expand button that was clicked
     */
    function handleExpandableRow(button) {
        const row = button.closest('.expandable-row');
        if (!row) return;

        const detailsContainer = row.querySelector('.expandable-details');
        if (!detailsContainer) return;

        const isExpanded = detailsContainer.style.display !== 'none';

        if (isExpanded) {
            // Collapse
            detailsContainer.style.display = 'none';
            button.innerHTML = '<i class="fas fa-chevron-down"></i>';
            button.setAttribute('aria-expanded', 'false');
            row.classList.remove('expanded');
        } else {
            // Expand
            const detailUrl = button.dataset.detailUrl;
            if (!detailUrl) {
                console.error('Expand button missing data-detail-url attribute');
                return;
            }

            // Check if content is already loaded
            if (!detailsContainer.getAttribute('data-loaded')) {
                detailsContainer.innerHTML = '<div class="text-center p-3"><i class="fas fa-spinner fa-spin"></i> Loading...</div>';

                htmx.ajax('GET', detailUrl, {
                    target: detailsContainer,
                    swap: 'innerHTML',
                    headers: {
                        'HX-Request': 'true'
                    }
                }).then(function() {
                    detailsContainer.setAttribute('data-loaded', 'true');
                }).catch(function(error) {
                    console.error('Failed to load expandable content:', error);
                    detailsContainer.innerHTML = '<div class="text-center p-3 text-danger"><i class="fas fa-exclamation-triangle"></i> Failed to load content</div>';
                });
            }

            detailsContainer.style.display = 'block';
            button.innerHTML = '<i class="fas fa-chevron-up"></i>';
            button.setAttribute('aria-expanded', 'true');
            row.classList.add('expanded');
        }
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
     * Handle smooth animations for expandable content
     */
    function animateExpand(element) {
        element.style.height = '0px';
        element.style.overflow = 'hidden';
        element.style.transition = 'height 0.3s ease-out';

        // Force reflow
        element.offsetHeight;

        element.style.height = element.scrollHeight + 'px';

        element.addEventListener('transitionend', function handler() {
            element.style.height = 'auto';
            element.style.overflow = 'visible';
            element.removeEventListener('transitionend', handler);
        });
    }

    function animateCollapse(element) {
        element.style.height = element.scrollHeight + 'px';
        element.style.overflow = 'hidden';
        element.style.transition = 'height 0.3s ease-out';

        // Force reflow
        element.offsetHeight;

        element.style.height = '0px';

        element.addEventListener('transitionend', function handler() {
            element.style.display = 'none';
            element.style.height = 'auto';
            element.style.overflow = 'visible';
            element.removeEventListener('transitionend', handler);
        });
    }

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
        // Add expand buttons to expandable rows
        const expandableRows = document.querySelectorAll('.expandable-row');
        expandableRows.forEach(row => {
            const expandButton = row.querySelector('[data-action="expand"]');
            if (expandButton) {
                expandButton.setAttribute('aria-expanded', 'false');
                expandButton.setAttribute('title', 'Click to expand details');
            }
        });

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
    // shell (old elements leave orphan nodes)
    document.addEventListener('htmx:beforeSwap', function(e) {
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
