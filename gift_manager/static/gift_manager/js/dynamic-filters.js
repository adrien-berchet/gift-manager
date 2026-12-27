/**
 * Dynamic filtering system for Grid.js tables
 * Provides real-time filtering with state persistence
 */

(function () {
    "use strict";

    // Configuration
    const FILTER_DEBOUNCE_DELAY = 200; // milliseconds
    const STORAGE_PREFIX = "filter-state-";

    // Where the state of a column keeps the value of each control, by data-filter-type
    const FILTER_STATE_KEYS = {
        text: "value",
        select: "value",
        boolean: "value",
        option: "option",
        "date-from": "dateFrom",
        "date-to": "dateTo",
        "number-min": "numberMin",
        "number-max": "numberMax",
    };

    /** Translated label from window.gridTranslations (grid-translations.html), or its fallback. */
    function translate(key, fallback) {
        return (window.gridTranslations && window.gridTranslations[key]) || fallback;
    }

    /**
     * Initialize dynamic filtering for a grid
     * @param {string} gridId - The ID of the grid container
     * @param {object} grid - The Grid.js instance
     * @param {Array} originalData - The original data array
     * @param {Array} columns - The columns configuration
     */
    function initDynamicFilters(gridId, grid, originalData, columns) {
        const filterPanel = document.getElementById(gridId + "-filter-panel");
        const filterContent = document.getElementById(gridId + "-filter-content");

        if (!filterPanel || !filterContent) {
            console.warn("Dynamic filters: Filter panel not found for grid:", gridId);
            return;
        }

        // State management
        const filterState = {
            search: "",
            columnFilters: new Map(),
            searchableIndices: getSearchableColumnIndices(columns),
            sortState: [],
        };

        // Load saved filter state
        loadFilterState(gridId, filterState);

        // Create dynamic filter controls
        createDynamicFilterControls(gridId, filterContent, columns, originalData);
        showSavedColumnFilters(filterContent, filterState);

        // Set up filter event handlers
        setupFilterEventHandlers(gridId, grid, originalData, filterState);

        // Apply saved filters. Without any, the grid already shows the unfiltered data, and
        // re-rendering it would replace rows the user may already be interacting with.
        if (filterState.search || filterState.columnFilters.size > 0) {
            applyFilters(grid, originalData, filterState);
        }
    }

    /**
     * Create dynamic filter controls for each column
     */
    function createDynamicFilterControls(gridId, filterContent, columns, originalData) {
        // Find or create filters section
        let filtersSection = filterContent.querySelector(".filters-section");
        if (!filtersSection) {
            filtersSection = document.createElement("div");
            filtersSection.className = "filter-section filters-section";
            filtersSection.innerHTML = `
                <div class="filter-section-header">
                    <label class="filter-section-label">
                        <i class="fas fa-filter me-1"></i>${escapeHtml(translate("filters", "Filters"))}
                    </label>
                </div>
                <div class="filters-container"></div>
            `;

            // Insert after search section
            const searchSection = filterContent.querySelector(".search-section");
            if (searchSection) {
                searchSection.parentNode.insertBefore(filtersSection, searchSection.nextSibling);
            } else {
                filterContent.appendChild(filtersSection);
            }
        }

        const filtersContainer = filtersSection.querySelector(".filters-container");

        // Create filters for each filterable column
        columns.forEach((column, index) => {
            if (column.hidden || column.sort === false || column.id === "checkbox") return;

            const columnName = typeof column === "object" ? column.name || column.id : column;
            if (!columnName || columnName.toLowerCase().includes("action")) return;

            // Determine filter type based on data
            const filterType = determineFilterType(originalData, index, column);

            if (filterType) {
                createColumnFilter(
                    filtersContainer,
                    gridId,
                    columnName,
                    index,
                    filterType,
                    originalData,
                    column.filterOptions
                );
            }
        });
    }

    /**
     * Determine the appropriate filter type for a column
     */
    function determineFilterType(data, columnIndex, column) {
        if (data.length === 0) return null;

        // The column names the values that its cells hold as ids
        if (column.filterOptions) return "option";

        // Sample some values to determine type
        const sampleSize = Math.min(10, data.length);
        const samples = [];

        for (let i = 0; i < sampleSize; i++) {
            const value = data[i][columnIndex];
            if (value !== null && value !== undefined && value !== "") {
                samples.push(value);
            }
        }

        if (samples.length === 0) return null;

        // Check for date patterns
        if (samples.some((val) => isDateValue(val))) {
            return "date";
        }

        // Check for boolean patterns
        if (samples.every((val) => typeof val === "boolean" || val === "true" || val === "false")) {
            return "boolean";
        }

        // Check for numeric patterns
        if (samples.every((val) => !isNaN(parseFloat(val)) && isFinite(val))) {
            return "number";
        }

        // Objects are gifts, recipients, tags...: too many to choose from a list
        if (samples.some((val) => typeof val === "object")) return "text";

        // Check for limited unique values (good for select filters)
        const uniqueValues = [...new Set(samples.map((val) => extractFilterValue(val)))];
        if (uniqueValues.length <= 10 && uniqueValues.length > 1) {
            return "select";
        }

        // Default to text filter
        return "text";
    }

    /**
     * Check if a value represents a date
     */
    function isDateValue(value) {
        if (typeof value === "object" && value !== null) {
            return value.iso || value.display; // Date object format
        }

        // Check for date strings
        const dateRegex = /^\d{4}-\d{2}-\d{2}$|^\d{1,2}\/\d{1,2}\/\d{4}$/;
        return typeof value === "string" && dateRegex.test(value);
    }

    /**
     * Text that a cell shows: cells hold strings, objects with a name (a recipient has a
     * text) or lists of them
     */
    function extractFilterValue(value) {
        if (value === null || value === undefined) return "";
        if (Array.isArray(value)) return value.map(extractFilterValue).join(", ");
        if (typeof value === "object") return value.name ?? value.text ?? value.display ?? "";
        return String(value);
    }

    /**
     * Create a filter control for a specific column
     */
    function createColumnFilter(
        container,
        gridId,
        columnName,
        columnIndex,
        filterType,
        originalData,
        filterOptions
    ) {
        const filterId = `${gridId}-filter-${columnIndex}`;
        const filterWrapper = document.createElement("div");
        filterWrapper.className = "column-filter-wrapper";

        let filterHTML = "";

        switch (filterType) {
            case "option":
            case "select":
                const choices =
                    filterOptions ||
                    getUniqueColumnValues(originalData, columnIndex).map((value) => ({
                        value,
                        label: value,
                    }));
                const options = choices
                    .map(
                        ({ value, label }) =>
                            `<option value="${escapeHtml(value)}">${escapeHtml(label)}</option>`
                    )
                    .join("");

                filterHTML = `
                    <label class="column-filter-label">${escapeHtml(columnName)}</label>
                    <select class="form-select form-select-sm column-filter"
                            id="${filterId}"
                            data-column-index="${columnIndex}"
                            data-filter-type="${filterType}">
                        <option value="">${escapeHtml(translate("filterAll", "All"))}</option>
                        ${options}
                    </select>
                `;
                break;

            case "date":
                filterHTML = `
                    <label class="column-filter-label">${escapeHtml(columnName)}</label>
                    <div class="date-filter-group">
                        <input type="date" class="form-control form-control-sm column-filter"
                               id="${filterId}-from"
                               data-column-index="${columnIndex}"
                               data-filter-type="date-from"
                               placeholder="${escapeHtml(translate("filterFrom", "From"))}">
                        <input type="date" class="form-control form-control-sm column-filter"
                               id="${filterId}-to"
                               data-column-index="${columnIndex}"
                               data-filter-type="date-to"
                               placeholder="${escapeHtml(translate("filterTo", "To"))}">
                    </div>
                `;
                break;

            case "number":
                filterHTML = `
                    <label class="column-filter-label">${escapeHtml(columnName)}</label>
                    <div class="number-filter-group">
                        <input type="number" class="form-control form-control-sm column-filter"
                               id="${filterId}-min"
                               data-column-index="${columnIndex}"
                               data-filter-type="number-min"
                               placeholder="${escapeHtml(translate("filterMin", "Min"))}">
                        <input type="number" class="form-control form-control-sm column-filter"
                               id="${filterId}-max"
                               data-column-index="${columnIndex}"
                               data-filter-type="number-max"
                               placeholder="${escapeHtml(translate("filterMax", "Max"))}">
                    </div>
                `;
                break;

            case "boolean":
                filterHTML = `
                    <label class="column-filter-label">${escapeHtml(columnName)}</label>
                    <select class="form-select form-select-sm column-filter"
                            id="${filterId}"
                            data-column-index="${columnIndex}"
                            data-filter-type="boolean">
                        <option value="">${escapeHtml(translate("filterAll", "All"))}</option>
                        <option value="true">${escapeHtml(translate("yes", "Yes"))}</option>
                        <option value="false">${escapeHtml(translate("no", "No"))}</option>
                    </select>
                `;
                break;

            default: // text
                filterHTML = `
                    <label class="column-filter-label">${escapeHtml(columnName)}</label>
                    <div class="input-clearable">
                        <input type="text" class="form-control form-control-sm column-filter"
                               id="${filterId}"
                               data-column-index="${columnIndex}"
                               data-filter-type="text"
                               placeholder="${escapeHtml(translate("filterPlaceholder", "Filter…"))}"
                               aria-label="${escapeHtml(columnName)}">
                        <button type="button" class="input-clear-btn" aria-label="${escapeHtml(translate("clear", "Clear"))}">
                            <i class="fas fa-times"></i>
                        </button>
                    </div>
                `;
                break;
        }

        filterWrapper.innerHTML = filterHTML;
        container.appendChild(filterWrapper);
    }

    /**
     * Get unique values for a column (for select filters)
     */
    function getUniqueColumnValues(data, columnIndex) {
        const values = new Set();

        data.forEach((row) => {
            const value = extractFilterValue(row[columnIndex]);
            if (value && value.trim()) {
                values.add(value.trim());
            }
        });

        return Array.from(values).sort((left, right) => left.localeCompare(right));
    }

    /**
     * Set up event handlers for filter controls
     */
    function setupFilterEventHandlers(gridId, grid, originalData, filterState) {
        const filterContent = document.getElementById(gridId + "-filter-content");
        let filterTimeout;

        // Handle filter input changes
        filterContent.addEventListener("input", (e) => {
            if (e.target.classList.contains("column-filter")) {
                clearTimeout(filterTimeout);
                filterTimeout = setTimeout(() => {
                    updateFilterState(e.target, filterState);
                    applyFilters(grid, originalData, filterState);
                    saveFilterState(gridId, filterState);
                }, FILTER_DEBOUNCE_DELAY);
            }
        });

        // Handle filter select changes
        filterContent.addEventListener("change", (e) => {
            if (e.target.classList.contains("column-filter")) {
                updateFilterState(e.target, filterState);
                applyFilters(grid, originalData, filterState);
                saveFilterState(gridId, filterState);
            }
        });

        // Handle search input separately (already handled by real-time search)
        const searchInput = document.getElementById(gridId + "-search");
        if (searchInput) {
            searchInput.addEventListener("input", (e) => {
                filterState.search = e.target.value;
                clearTimeout(filterTimeout);
                filterTimeout = setTimeout(() => {
                    applyFilters(grid, originalData, filterState);
                    saveFilterState(gridId, filterState);
                }, FILTER_DEBOUNCE_DELAY);
            });
        }

        // Add clear filters button
        addClearFiltersButton(gridId, filterContent, filterState, grid, originalData);
    }

    /**
     * Update filter state based on input changes
     */
    function updateFilterState(input, filterState) {
        const columnIndex = parseInt(input.dataset.columnIndex);

        if (!filterState.columnFilters.has(columnIndex)) {
            filterState.columnFilters.set(columnIndex, {});
        }

        const columnFilter = filterState.columnFilters.get(columnIndex);

        columnFilter[FILTER_STATE_KEYS[input.dataset.filterType]] = input.value;

        // Clean up empty filters
        if (Object.values(columnFilter).every((value) => !value)) {
            filterState.columnFilters.delete(columnIndex);
        }
    }

    /**
     * Show the saved filters in their controls. One that its control cannot show, such as a
     * choice that is no longer offered, is dropped: it would apply unseen.
     */
    function showSavedColumnFilters(filterContent, filterState) {
        const savedFilters = filterState.columnFilters;
        filterState.columnFilters = new Map();
        filterContent.querySelectorAll(".column-filter").forEach((input) => {
            const saved = savedFilters.get(parseInt(input.dataset.columnIndex)) || {};
            input.value = saved[FILTER_STATE_KEYS[input.dataset.filterType]] ?? "";
            updateFilterState(input, filterState);
        });
    }

    /**
     * Apply all filters to the grid
     */
    function applyFilters(grid, originalData, filterState) {
        let filteredData = [...originalData];
        const searchTerm = (filterState.search || "").trim().toLowerCase();

        if (searchTerm) {
            filteredData = filteredData.filter((row) => matchesSearchTerm(row, searchTerm, filterState));
        }

        // Apply column filters
        filterState.columnFilters.forEach((filter, columnIndex) => {
            filteredData = filteredData.filter((row) => {
                const cellValue = row[columnIndex];
                return matchesColumnFilter(cellValue, filter);
            });
        });

        // Update grid with filtered data
        try {
            window.GridUtils.renderGridData(grid, filteredData, "filters");

            // Update empty state
            updateEmptyState(grid, filteredData.length > 0, filterState);

            // Trigger custom event
            const event = new CustomEvent("filters:applied", {
                detail: {
                    gridId: grid.config.container.id,
                    resultCount: filteredData.length,
                    filterState: filterState,
                },
            });
            document.dispatchEvent(event);
        } catch (error) {
            console.error("Error applying filters:", error);
        }
    }

    /**
     * Return column indexes that should participate in global search.
     */
    function getSearchableColumnIndices(columns) {
        const searchableIndices = [];
        if (!columns) return searchableIndices;

        columns.forEach((column, index) => {
            const columnName = typeof column.name === "string" ? column.name.trim().toLowerCase() : "";
            const isCheckboxColumn = column.id === "checkbox" || columnName === "";
            const isActionsColumn = column.id === "actions" || columnName === "actions";

            if (column.hidden || isCheckboxColumn || isActionsColumn) return;
            searchableIndices.push(index);
        });

        return searchableIndices;
    }

    /**
     * Check whether a row matches the global search term.
     */
    function matchesSearchTerm(row, searchTerm, filterState) {
        return (filterState.searchableIndices || []).some((columnIndex) => {
            return extractFilterValue(row[columnIndex]).toLowerCase().includes(searchTerm);
        });
    }

    /**
     * Check if a cell value matches a column filter
     */
    function matchesColumnFilter(cellValue, filter) {
        const value = extractFilterValue(cellValue);

        if (filter.option) return value === filter.option;

        // Text filter
        if (filter.value !== undefined) {
            if (!filter.value) return true; // Empty filter matches all
            return value.toLowerCase().includes(filter.value.toLowerCase());
        }

        // Date range filter
        if (filter.dateFrom || filter.dateTo) {
            const dateValue = extractDateValue(cellValue);
            if (!dateValue) return false;

            if (filter.dateFrom && dateValue < filter.dateFrom) return false;
            if (filter.dateTo && dateValue > filter.dateTo) return false;
            return true;
        }

        // Number range filter
        if (filter.numberMin || filter.numberMax) {
            const numValue = parseFloat(value);
            if (isNaN(numValue)) return false;

            if (filter.numberMin && numValue < parseFloat(filter.numberMin)) return false;
            if (filter.numberMax && numValue > parseFloat(filter.numberMax)) return false;
            return true;
        }

        return true;
    }

    /**
     * Extract date value for comparison
     */
    function extractDateValue(value) {
        if (typeof value === "object" && value !== null) {
            return value.iso || value.display;
        }
        return value;
    }

    /**
     * Add clear filters button
     */
    function addClearFiltersButton(gridId, filterContent, filterState, grid, originalData) {
        const filtersSection = filterContent.querySelector(".filters-section");
        if (!filtersSection) return;

        const headerDiv = filtersSection.querySelector(".filter-section-header");
        if (!headerDiv) return;

        const clearButton = document.createElement("button");
        clearButton.type = "button";
        clearButton.className = "btn btn-sm btn-outline-secondary clear-filters-btn";
        clearButton.innerHTML = `<i class="fas fa-times me-1"></i>${escapeHtml(translate("clear", "Clear"))}`;

        clearButton.addEventListener("click", () => {
            // Clear all filter inputs
            filterContent.querySelectorAll(".column-filter").forEach((input) => {
                input.value = "";
            });

            // Clear filter state
            filterState.columnFilters.clear();

            // Apply filters (will show all data)
            applyFilters(grid, originalData, filterState);
            saveFilterState(gridId, filterState);
        });

        headerDiv.appendChild(clearButton);
    }

    /**
     * Update empty state display
     */
    function updateEmptyState(grid, hasData, filterState) {
        const gridContainer = grid.config.container;

        // Remove existing empty state
        let emptyState = gridContainer.querySelector(".grid-empty-state");
        if (emptyState) {
            emptyState.remove();
        }

        // Hide/show the entire grid wrapper (prevents Grid.js built-in message from flashing)
        const gridWrapper = gridContainer.querySelector(".gridjs-wrapper");
        if (gridWrapper) {
            gridWrapper.style.display = hasData ? "" : "none";
        }

        // Hide/show footer (pagination)
        const filterFooter = gridContainer.querySelector(".gridjs-footer");
        if (filterFooter) {
            filterFooter.style.display = hasData ? "" : "none";
        }

        // Show empty state if no data
        if (!hasData) {
            emptyState = document.createElement("div");
            emptyState.className = "grid-empty-state";

            const hasActiveFilters = filterState.search || filterState.columnFilters.size > 0;
            const message = hasActiveFilters
                ? translate("noFilterResults", "No results match your current filters")
                : translate("noData", "No data available");
            const icon = hasActiveFilters ? "fa-filter" : "fa-inbox";

            emptyState.innerHTML = `
                <div class="empty-state-content">
                    <i class="fas ${icon} empty-state-icon"></i>
                    <p class="empty-state-message">${message}</p>
                </div>
            `;

            // Insert empty state
            const gridFooter = gridContainer.querySelector(".gridjs-footer");
            if (gridFooter) {
                gridFooter.parentNode.insertBefore(emptyState, gridFooter);
            } else {
                gridContainer.appendChild(emptyState);
            }
        }
    }

    /**
     * Save filter state to localStorage
     */
    function saveFilterState(gridId, filterState) {
        try {
            const stateToSave = {
                search: filterState.search,
                columnFilters: Array.from(filterState.columnFilters.entries()),
                timestamp: Date.now(),
            };
            localStorage.setItem(STORAGE_PREFIX + gridId, JSON.stringify(stateToSave));
        } catch (error) {
            console.warn("Failed to save filter state:", error);
        }
    }

    /**
     * Load filter state from localStorage
     */
    function loadFilterState(gridId, filterState) {
        try {
            const saved = localStorage.getItem(STORAGE_PREFIX + gridId);
            if (saved) {
                const parsed = JSON.parse(saved);

                // Only load if not too old (24 hours)
                if (Date.now() - parsed.timestamp < 24 * 60 * 60 * 1000) {
                    filterState.search = parsed.search || "";
                    filterState.columnFilters = new Map(parsed.columnFilters || []);

                    // Apply saved search value
                    setTimeout(() => {
                        const searchInput = document.getElementById(gridId + "-search");
                        if (searchInput && filterState.search) {
                            searchInput.value = filterState.search;
                        }
                    }, 100);
                }
            }
        } catch (error) {
            console.warn("Failed to load filter state:", error);
        }
    }

    /**
     * Utility function to escape HTML
     */
    function escapeHtml(text) {
        return window.GMUtils.escapeHtml(text);
    }

    // Expose to global scope
    window.DynamicFilters = {
        init: initDynamicFilters,
    };
})();
