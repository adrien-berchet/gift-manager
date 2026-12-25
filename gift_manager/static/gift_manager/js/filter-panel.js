/**
 * Filter Panel Component
 * Provides collapsible filter and sort functionality for Grid.js tables
 */

(function() {
    'use strict';

    /**
     * Initialize filter panel for a grid
     * @param {string} gridId - The ID of the grid container (without the # prefix)
     * @param {object} grid - The Grid.js instance
     * @param {Array} columns - The columns configuration array
     */
    function initFilterPanel(gridId, grid, columns) {
        const filterToggle = document.getElementById(gridId + '-filter-toggle');
        const filterContent = document.getElementById(gridId + '-filter-content');
        const filterPanel = document.getElementById(gridId + '-filter-panel');
        const listTools = document.getElementById(gridId + '-list-tools');
        const controlRoot = listTools || filterPanel || filterContent;
        const searchInput = document.getElementById(gridId + '-search');
        const sortOptionsContainer = document.getElementById(gridId + '-sort-options');
        const isInAdvancedTools = Boolean(filterPanel && filterPanel.closest('.advanced-list-tools'));

        if (!filterToggle || !filterContent) {
            console.warn('Filter panel elements not found for grid:', gridId);
            return;
        }

        // Detect when filter panel becomes sticky
        if (filterPanel) {
            initStickyDetection(filterPanel);
        }

        function syncFilterExpanded(isExpanded) {
            filterContent.classList.toggle('expanded', isExpanded);
            filterToggle.classList.toggle('active', isExpanded);
            filterToggle.setAttribute('aria-expanded', isExpanded ? 'true' : 'false');
        }

        function setDefaultState() {
            syncFilterExpanded(isInAdvancedTools);
        }

        // Set initial state
        setDefaultState();

        // Update on resize
        let resizeTimeout;
        window.addEventListener('resize', function() {
            clearTimeout(resizeTimeout);
            resizeTimeout = setTimeout(setDefaultState, 250);
        });

        if (!isInAdvancedTools) {
            filterToggle.addEventListener('click', function() {
                syncFilterExpanded(!filterContent.classList.contains('expanded'));
            });
        }

        // Show or hide the clear button based on input value
        function syncClearButton(input) {
            var wrapper = input.closest('.input-clearable');
            if (!wrapper) return;
            var btn = wrapper.querySelector('.input-clear-btn');
            if (!btn) return;
            btn.style.display = input.value.length > 0 ? 'block' : 'none';
        }

        // Hide all clear buttons on init (they start visible since no CSS display:none)
        controlRoot.querySelectorAll('.input-clear-btn').forEach(function(btn) {
            btn.style.display = 'none';
        });

        // Sync on input/keyup/change events (delegated, works for dynamic elements)
        ['input', 'keyup', 'change'].forEach(function(evt) {
            controlRoot.addEventListener(evt, function(e) {
                if (e.target.closest('.input-clearable')) {
                    syncClearButton(e.target);
                }
            });
        });

        // Sync on focus (catches pre-filled values)
        controlRoot.addEventListener('focusin', function(e) {
            if (e.target.closest('.input-clearable')) {
                syncClearButton(e.target);
            }
        });

        // Sync all clearable inputs after dynamic filters are created
        function syncAllClearButtons() {
            controlRoot.querySelectorAll('.input-clearable input').forEach(syncClearButton);
            // Also hide buttons for newly created wrappers that have no value
            controlRoot.querySelectorAll('.input-clear-btn').forEach(function(btn) {
                var wrapper = btn.closest('.input-clearable');
                if (!wrapper) return;
                var input = wrapper.querySelector('input');
                if (!input || input.value.length === 0) {
                    btn.style.display = 'none';
                }
            });
        }
        setTimeout(syncAllClearButtons, 500);

        // Clear button — mousedown + preventDefault to avoid input blur
        controlRoot.addEventListener('mousedown', function(e) {
            var clearBtn = e.target.closest('.input-clear-btn');
            if (!clearBtn) return;

            e.preventDefault();

            var wrapper = clearBtn.closest('.input-clearable');
            if (!wrapper) return;

            var input = wrapper.querySelector('input');
            if (input) {
                input.value = '';
                clearBtn.style.display = 'none';
                input.focus();
                input.dispatchEvent(new Event('input', { bubbles: true }));
            }
        });

        /**
         * Update sort button states to reflect Grid.js sort state
         * Shows priority numbers for multi-column sorting
         */
        function updateSortButtonStates(container, headers) {
            // Reset all button states first
            container.querySelectorAll('.sort-option').forEach(function(b) {
                b.classList.remove('active');
                b.setAttribute('aria-pressed', 'false');
                b.querySelector('.sort-direction').innerHTML = '<i class="fas fa-sort" aria-hidden="true"></i>';
            });

            // Collect all sorted columns with their order
            const sortedColumns = [];
            headers.forEach(function(header, idx) {
                const sortIndicator = header.querySelector('.gridjs-sort');
                if (sortIndicator) {
                    const isAsc = sortIndicator.classList.contains('gridjs-sort-asc');
                    const isDesc = sortIndicator.classList.contains('gridjs-sort-desc');

                    if (isAsc || isDesc) {
                        // Get sort order from data attribute if available, otherwise use index
                        const order = header.dataset.sortOrder || sortedColumns.length;
                        sortedColumns.push({
                            idx: idx,
                            isAsc: isAsc,
                            order: parseInt(order, 10)
                        });
                    }
                }
            });

            // Sort by order to get correct priority
            sortedColumns.sort(function(a, b) {
                return a.order - b.order;
            });

            // Update buttons with sort state and priority numbers
            sortedColumns.forEach(function(col, priority) {
                const matchingBtn = container.querySelector('.sort-option[data-column-index="' + col.idx + '"]');
                if (matchingBtn) {
                    matchingBtn.classList.add('active');
                    matchingBtn.setAttribute('aria-pressed', 'true');

                    // Show priority number only if multiple columns are sorted
                    const priorityIndicator = sortedColumns.length > 1
                        ? '<span class="sort-priority">' + (priority + 1) + '</span>'
                        : '';

                    matchingBtn.querySelector('.sort-direction').innerHTML = priorityIndicator +
                        (col.isAsc
                            ? '<i class="fas fa-sort-up" aria-hidden="true"></i>'
                            : '<i class="fas fa-sort-down" aria-hidden="true"></i>');
                }
            });
        }

        /**
         * Keep the sort buttons in step with the grid, however long it takes to render and
         * whether the sort comes from these buttons or from the column headers
         */
        function followGridSort(container) {
            const gridContainer = document.getElementById(gridId);
            if (!gridContainer) return;

            let shownSort = null;
            const syncSortButtons = function() {
                const headers = gridContainer.querySelectorAll('.gridjs-th');
                const currentSort = Array.from(headers, function(header) {
                    const sortIndicator = header.querySelector('.gridjs-sort');
                    return sortIndicator ? sortIndicator.className : '';
                }).join('|');
                if (currentSort === shownSort) return;

                shownSort = currentSort;
                updateSortButtonStates(container, headers);
            };

            new MutationObserver(syncSortButtons).observe(gridContainer, {
                attributeFilter: ['class'],
                childList: true,
                subtree: true
            });
            syncSortButtons();
        }

        // Multi-sort mode toggle
        const multiSortToggle = document.getElementById(gridId + '-multi-sort-toggle');
        let multiSortMode = false;

        if (multiSortToggle) {
            multiSortToggle.addEventListener('click', function() {
                multiSortMode = !multiSortMode;
                multiSortToggle.classList.toggle('active', multiSortMode);
                multiSortToggle.setAttribute('aria-pressed', multiSortMode ? 'true' : 'false');
            });
        }

        // Generate sort buttons from columns
        if (sortOptionsContainer && columns) {
            // Get translations
            const actionsText = (window.gridTranslations && window.gridTranslations.actions) || 'Actions';

            // Filter sortable columns (exclude Actions column and hidden columns)
            const sortableColumns = columns.filter(function(col, index) {
                // Skip hidden columns
                if (col.hidden) return false;

                // Skip non-sortable columns
                if (col.sort === false) return false;

                // Skip the bulk selection column: its id is not a label
                if (col.id === 'checkbox') return false;

                const name = typeof col === 'object' ? (col.name || col.id || '') : col;

                // Skip Actions column
                if (name.toLowerCase() === 'actions' || name.toLowerCase() === actionsText.toLowerCase()) {
                    return false;
                }

                return name && name.length > 0;
            });

            sortableColumns.forEach(function(col) {
                const colName = typeof col === 'object' ? (col.name || col.id) : col;

                // Find the visible column index (for clicking header)
                let visibleIndex = 0;
                for (let i = 0; i < columns.length; i++) {
                    if (columns[i] === col) break;
                    if (!columns[i].hidden) visibleIndex++;
                }

                const btn = document.createElement('button');
                btn.type = 'button';
                btn.className = 'sort-option';
                btn.dataset.columnIndex = visibleIndex;
                const sortHint = (window.gridTranslations && window.gridTranslations.sortHint)
                    || 'Shift+click or enable Multi mode to add as secondary sort';
                btn.title = colName + ' (' + sortHint + ')';
                btn.setAttribute('aria-pressed', 'false');
                btn.innerHTML = '<span>' + colName + '</span>' +
                    '<span class="sort-direction"><i class="fas fa-sort" aria-hidden="true"></i></span>';

                btn.addEventListener('click', function(event) {
                    // Get all Grid.js headers
                    const allHeaders = document.querySelectorAll('#' + gridId + ' .gridjs-th');

                    if (allHeaders[visibleIndex]) {
                        // Use multi-sort if Shift is held OR multi-sort mode is active
                        const useMultiSort = event.shiftKey || multiSortMode;

                        // Create a click event with the appropriate Shift key state
                        const clickEvent = new MouseEvent('click', {
                            bubbles: true,
                            cancelable: true,
                            shiftKey: useMultiSort
                        });
                        allHeaders[visibleIndex].dispatchEvent(clickEvent);
                    }
                });

                sortOptionsContainer.appendChild(btn);
            });

            followGridSort(sortOptionsContainer);
        }

        // View toggle functionality
        initViewToggle(gridId);
    }

    // View toggle configuration
    var mobileBreakpoint = 768;

    /**
     * Check if we're on mobile
     */
    function isMobile() {
        return window.innerWidth <= mobileBreakpoint;
    }

    /**
     * Get default view based on screen size and user preferences
     * Uses user's profile preferences if available, otherwise defaults to
     * card view on mobile and list view on desktop
     */
    function getDefaultView() {
        var prefs = window.userViewPreferences;
        if (prefs) {
            return isMobile() ? prefs.mobile : prefs.desktop;
        }
        // Fallback if preferences not set
        return isMobile() ? 'card' : 'list';
    }

    /**
     * View a grid starts with: the saved preference or the screen-size-based default
     * @param {string} gridId - The ID of the grid container
     * @returns {string} 'list' or 'card'
     */
    function getInitialView(gridId) {
        return localStorage.getItem('view-preference-' + gridId) || getDefaultView();
    }

    /**
     * Initialize view toggle (list/card) for a grid
     * @param {string} gridId - The ID of the grid container
     */
    function initViewToggle(gridId) {
        const viewOptionsContainer = document.getElementById(gridId + '-view-options');
        const gridContainer = document.getElementById(gridId);

        if (!viewOptionsContainer || !gridContainer) {
            return;
        }

        const initialView = getInitialView(gridId);

        // Apply initial view
        setGridView(gridId, initialView);

        // Update button states
        updateViewButtons(viewOptionsContainer, initialView);

        // Handle view toggle button clicks
        viewOptionsContainer.querySelectorAll('.view-option').forEach(function(btn) {
            btn.addEventListener('click', function() {
                const view = btn.dataset.view;

                // Apply view
                setGridView(gridId, view);

                // Update button states
                updateViewButtons(viewOptionsContainer, view);

                // Save preference
                localStorage.setItem('view-preference-' + gridId, view);
            });
        });

        // Update view on resize if no saved preference
        var resizeTimeout;
        window.addEventListener('resize', function() {
            clearTimeout(resizeTimeout);
            resizeTimeout = setTimeout(function() {
                // Only apply default if user hasn't set a preference
                if (!localStorage.getItem('view-preference-' + gridId)) {
                    const newView = getDefaultView();
                    setGridView(gridId, newView);
                    updateViewButtons(viewOptionsContainer, newView);
                }
            }, 250);
        });
    }

    /**
     * Set the grid view mode
     * @param {string} gridId - The ID of the grid container
     * @param {string} view - 'list' or 'card'
     */
    function setGridView(gridId, view) {
        const gridContainer = document.getElementById(gridId);
        if (!gridContainer) return;

        // Remove existing view classes
        gridContainer.classList.remove('grid-view-list', 'grid-view-card');

        // Add new view class
        gridContainer.classList.add('grid-view-' + view);

        // Set data attribute for CSS targeting
        const previousView = gridContainer.getAttribute('data-view');
        gridContainer.setAttribute('data-view', view);
        if (previousView !== view) {
            gridContainer.dispatchEvent(new CustomEvent('grid:viewchange', { detail: { view: view } }));
        }

        // For card view, add data-label attributes to cells
        if (view === 'card') {
            addCardLabels(gridContainer);
            // Also set up observer to add labels when Grid.js re-renders
            observeGridChanges(gridContainer);
            setupCardTitleDetails(gridContainer);
        }
    }

    // Long enough to tell a single click from the double click that starts inline editing
    const CARD_TITLE_CLICK_DELAY = 250;

    /**
     * Open the row details when a card title is clicked, like the dashboard card title.
     * A double click keeps starting inline editing on editable titles, so the single click
     * waits until no second click followed. Keyboard users reach the Details button directly.
     * @param {Element} container - The grid container
     */
    function setupCardTitleDetails(container) {
        if (container._cardTitleDetails) return;
        container._cardTitleDetails = true;

        let pendingClick = null;
        container.addEventListener('click', function(event) {
            if (container.getAttribute('data-view') !== 'card') return;
            const title = event.target.closest('.gridjs-td[data-card-role="title"]');
            // Links in the title (e.g. a gift plan's gift) and inline-edit inputs keep their behavior
            if (!title || event.target.closest('a, button, input, select, textarea')) return;

            clearTimeout(pendingClick);
            if (event.detail > 1) return;

            const detailAction = title.closest('.gridjs-tr')?.querySelector('[data-action="detail"]');
            if (!detailAction) return;
            pendingClick = setTimeout(function() {
                if (title.isConnected && !title.querySelector('input, textarea')) {
                    detailAction.click();
                }
            }, CARD_TITLE_CLICK_DELAY);
        });
    }

    /**
     * Observe grid changes and add card labels when content changes
     * @param {Element} container - The grid container
     */
    function observeGridChanges(container) {
        // Don't add multiple observers
        if (container._cardLabelObserver) {
            return;
        }

        const observer = new MutationObserver(function(mutations) {
            // Check if we're still in card view
            if (container.getAttribute('data-view') !== 'card') {
                return;
            }

            // Check if any relevant changes occurred
            let shouldUpdate = false;
            for (const mutation of mutations) {
                if (mutation.type === 'childList' && mutation.addedNodes.length > 0) {
                    shouldUpdate = true;
                    break;
                }
            }

            if (shouldUpdate) {
                addCardLabelsImmediate(container);
            }
        });

        observer.observe(container, {
            childList: true,
            subtree: true
        });

        container._cardLabelObserver = observer;
    }

    /**
     * Add data-label attributes to table cells for card view (immediate, no retry)
     * @param {Element} container - The grid container
     */
    function addCardLabelsImmediate(container) {
        const table = container.querySelector('.gridjs-table');
        if (!table) return;

        // Get headers
        const headers = Array.from(table.querySelectorAll('th')).map(function(th) {
            return th.textContent.trim();
        });

        // Add data-label attributes to cells
        const rows = table.querySelectorAll('tbody tr');
        rows.forEach(function(row) {
            const cells = row.querySelectorAll('td');
            cells.forEach(function(cell, index) {
                if (headers[index] && !cell.hasAttribute('data-label')) {
                    cell.setAttribute('data-label', headers[index]);
                }
            });
        });
    }

    /**
     * Add data-label attributes to table cells for card view
     * @param {Element} container - The grid container
     */
    function addCardLabels(container) {
        const table = container.querySelector('.gridjs-table');
        if (!table) {
            // Table might not be rendered yet, use MutationObserver for efficiency
            const tempObserver = new MutationObserver(function(mutations, obs) {
                const table = container.querySelector('.gridjs-table');
                if (table) {
                    obs.disconnect();
                    addCardLabelsImmediate(container);
                }
            });

            tempObserver.observe(container, {
                childList: true,
                subtree: true
            });

            // Fallback timeout in case observer doesn't fire
            setTimeout(function() {
                tempObserver.disconnect();
                addCardLabelsImmediate(container);
            }, 2000);

            return;
        }

        addCardLabelsImmediate(container);
    }

    /**
     * Update view toggle button states
     * @param {Element} container - The view options container
     * @param {string} activeView - The currently active view
     */
    function updateViewButtons(container, activeView) {
        container.querySelectorAll('.view-option').forEach(function(btn) {
            const isActive = btn.dataset.view === activeView;
            btn.classList.toggle('active', isActive);
            btn.setAttribute('aria-pressed', isActive ? 'true' : 'false');
        });
    }

    /**
     * Detect when filter panel becomes sticky and add visual indicator
     * @param {Element} panel - The filter panel element
     */
    function initStickyDetection(panel) {
        // Create a sentinel element to detect when sticky kicks in
        const sentinel = document.createElement('div');
        sentinel.className = 'sticky-sentinel';
        sentinel.style.cssText = 'position: absolute; top: 0; left: 0; right: 0; height: 1px; pointer-events: none;';
        panel.parentNode.insertBefore(sentinel, panel);

        // Use IntersectionObserver to detect when sentinel leaves viewport
        const observer = new IntersectionObserver(
            function(entries) {
                entries.forEach(function(entry) {
                    // When sentinel is not intersecting, panel is sticky
                    panel.classList.toggle('is-sticky', !entry.isIntersecting);
                });
            },
            {
                threshold: [0],
                rootMargin: '-' + (parseInt(getComputedStyle(document.documentElement).getPropertyValue('--navbar-height')) || 60) + 'px 0px 0px 0px'
            }
        );

        observer.observe(sentinel);
    }

    // Expose to global scope
    window.FilterPanel = {
        init: initFilterPanel,
        setView: setGridView,
        getInitialView: getInitialView
    };
})();
