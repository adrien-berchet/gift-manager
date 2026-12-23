/**
 * Form Initializer - Centralized system for initializing forms after HTMX swaps
 *
 * This module provides a robust system for initializing form elements after they are
 * dynamically loaded via HTMX. It prevents duplicate initialization and provides
 * a clean API for registering custom initializers.
 *
 * @module FormInitializer
 */
(function (window) {
    "use strict";

    const FormInitializer = {
        // Track initialized forms to prevent duplicates
        initializedForms: new WeakSet(),

        // Registry of initialization functions
        initializers: {},

        /**
         * Register an initialization function
         * @param {string} name - Unique name for the initializer
         * @param {Function} fn - Initialization function that receives the form element
         */
        register: function (name, fn) {
            if (typeof fn !== "function") {
                console.error(`[FormInitializer] Cannot register ${name}: not a function`);
                return;
            }

            this.initializers[name] = fn;
        },

        /**
         * Initialize a form element
         * @param {HTMLElement} form - The form element to initialize
         */
        initForm: function (form) {
            if (!form) {
                console.warn("[FormInitializer] No form element provided");
                return;
            }

            // Check if already initialized
            if (this.initializedForms.has(form)) {
                return;
            }

            // Mark as initialized
            this.initializedForms.add(form);

            // Run all registered initializers
            Object.keys(this.initializers).forEach((name) => {
                try {
                    this.initializers[name](form);
                } catch (error) {
                    console.error(`[FormInitializer] Error in ${name}:`, error);
                }
            });
        },

        /**
         * Clean up form before removal
         * @param {HTMLElement} form - The form element to clean up
         */
        cleanup: function (form) {
            if (!form) return;

            // Remove from initialized set
            this.initializedForms.delete(form);

            // Dispatch cleanup event for custom handlers
            form.dispatchEvent(new CustomEvent("form:cleanup", { bubbles: true }));
        },
    };

    // Register default initializers

    /**
     * Group selection buttons initializer
     * Handles "Select All" and "Clear All" buttons for group checkboxes
     */
    FormInitializer.register("groupButtons", function (form) {
        const selectAllBtn = form.querySelector('[data-action="select-all-groups"]');
        const clearAllBtn = form.querySelector('[data-action="clear-all-groups"]');
        const groupsField = form.querySelector('[name="groups"]');

        if (!selectAllBtn || !clearAllBtn || !groupsField) {
            return;
        }

        // Get all checkboxes in the groups field
        const getCheckboxes = () => {
            if (groupsField.tagName === "SELECT") {
                // Multiple select
                return Array.from(groupsField.options);
            } else {
                // Checkbox list - find all checkboxes with name="groups"
                return Array.from(form.querySelectorAll('input[type="checkbox"][name="groups"]'));
            }
        };

        const dispatchChange = (item) => {
            if (item.tagName === "OPTION") {
                groupsField.dispatchEvent(new Event("change", { bubbles: true }));
            } else {
                item.dispatchEvent(new Event("change", { bubbles: true }));
            }
        };

        // Select All handler
        selectAllBtn.addEventListener("click", function (e) {
            e.preventDefault();
            const items = getCheckboxes();
            items.forEach((item) => {
                if (item.tagName === "OPTION") {
                    const wasSelected = item.selected;
                    item.selected = true;
                    if (!wasSelected) {
                        dispatchChange(item);
                    }
                } else {
                    const wasChecked = item.checked;
                    item.checked = true;
                    if (!wasChecked) {
                        dispatchChange(item);
                    }
                }
            });
        });

        // Clear All handler
        clearAllBtn.addEventListener("click", function (e) {
            e.preventDefault();
            const items = getCheckboxes();
            items.forEach((item) => {
                if (item.tagName === "OPTION") {
                    const wasSelected = item.selected;
                    item.selected = false;
                    if (wasSelected) {
                        dispatchChange(item);
                    }
                } else {
                    const wasChecked = item.checked;
                    item.checked = false;
                    if (wasChecked) {
                        dispatchChange(item);
                    }
                }
            });
        });
    });

    /**
     * Date pickers initializer
     * Initializes Flatpickr on date input fields
     */
    FormInitializer.register("datePickers", function (form) {
        const dateInputs = form.querySelectorAll('input[type="date"], .datepicker');

        if (dateInputs.length === 0) {
            return;
        }

        // Initialize Flatpickr if available
        if (window.flatpickr) {
            dateInputs.forEach((input) => {
                // Skip if already initialized
                if (input._flatpickr) {
                    return;
                }

                flatpickr(input, {
                    dateFormat: "Y-m-d",
                    allowInput: true,
                });
            });
        } else {
            console.warn("[FormInitializer.datePickers] Flatpickr not available");
        }
    });

    /**
     * Future date warning
     * Date inputs with data-future-date-warning accept any day but warn below the field when the
     * chosen day is after today (e.g. a received gift dated in the future).
     */
    FormInitializer.register("futureDateWarning", function (form) {
        form.querySelectorAll("input[data-future-date-warning]").forEach((input) => {
            if (input.dataset.futureDateWarningInit) {
                return;
            }
            input.dataset.futureDateWarningInit = "true";

            const warning = document.createElement("div");
            warning.className = "form-text future-date-warning";
            warning.id = `${input.id || input.name}-future-warning`;
            warning.setAttribute("role", "status");
            warning.hidden = true;
            const icon = document.createElement("i");
            icon.className = "fas fa-exclamation-triangle me-1";
            icon.setAttribute("aria-hidden", "true");
            warning.append(icon, document.createTextNode(input.dataset.futureDateWarning));
            (input.closest(".form-field") || input.parentElement).appendChild(warning);

            const today = () => {
                const now = new Date();
                const month = String(now.getMonth() + 1).padStart(2, "0");
                const day = String(now.getDate()).padStart(2, "0");
                return `${now.getFullYear()}-${month}-${day}`;
            };
            const update = () => {
                // Values are ISO dates (Y-m-d), so string order is date order
                const isFuture = /^\d{4}-\d{2}-\d{2}$/.test(input.value) && input.value > today();
                warning.hidden = !isFuture;
                const describedBy = (input.getAttribute("aria-describedby") || "")
                    .split(/\s+/)
                    .filter((token) => token && token !== warning.id);
                if (isFuture) {
                    describedBy.push(warning.id);
                }
                if (describedBy.length) {
                    input.setAttribute("aria-describedby", describedBy.join(" "));
                } else {
                    input.removeAttribute("aria-describedby");
                }
            };
            input.addEventListener("change", update);
            input.addEventListener("input", update);
            update();
        });
    });

    /**
     * Event schedule initializer
     * Shows date and recurrence controls based on the selected schedule type.
     */
    FormInitializer.register("scheduleTypeToggle", function (form) {
        const scheduleTypeRadios = form.querySelectorAll('input[name="schedule_type"]');
        const eventDateField = form.querySelector("#event-date-field");
        const recurrenceField = form.querySelector("#recurrence-field");

        if (!scheduleTypeRadios.length || !eventDateField || !recurrenceField) {
            return;
        }

        const toggleScheduleFields = function () {
            const selectedType = form.querySelector('input[name="schedule_type"]:checked');
            if (!selectedType) {
                return;
            }

            const isUnscheduled = selectedType.value === "unscheduled";
            const isRecurring = selectedType.value === "recurring";

            eventDateField.style.display = isUnscheduled ? "none" : "block";
            recurrenceField.style.display = isRecurring ? "block" : "none";
        };

        toggleScheduleFields();
        scheduleTypeRadios.forEach((radio) => {
            radio.addEventListener("change", toggleScheduleFields);
        });
    });

    /**
     * Form validation initializer
     * Adds Bootstrap validation classes and behavior
     */
    FormInitializer.register("validation", function (form) {
        // Add Bootstrap validation classes
        form.classList.add("needs-validation");

        // Handle form submission validation
        const handleSubmit = function (e) {
            if (form.noValidate || e.submitter?.formNoValidate) {
                return;
            }
            // Only prevent submission if form is invalid
            if (!form.checkValidity()) {
                e.preventDefault();
                e.stopPropagation();
            }
            form.classList.add("was-validated");
        };

        // Use capture phase to run before HTMX
        form.addEventListener("submit", handleSubmit, true);
    });

    /**
     * Unsaved changes warning initializer
     * Registers dynamically loaded forms with the central tracker.
     */
    FormInitializer.register("unsavedChanges", function (form) {
        if (window.UnsavedChanges?.addForm) {
            window.UnsavedChanges.addForm(form);
        }
    });

    /**
     * Searchable select initializer
     * Adds search functionality to multi-select fields
     */
    FormInitializer.register("searchableSelect", function (form) {
        const searchInputs = form.querySelectorAll(".searchable-select-search");

        if (searchInputs.length === 0) {
            return;
        }

        searchInputs.forEach((searchInput) => {
            const wrapper = searchInput.closest(".searchable-select-wrapper");
            if (!wrapper) return;

            const select = wrapper.querySelector("select");
            if (!select) return;

            // Filter options on search
            searchInput.addEventListener("input", function () {
                const filter = this.value.toLowerCase();
                Array.from(select.options).forEach(function (option) {
                    const text = option.textContent.toLowerCase();
                    option.style.display = text.includes(filter) ? "" : "none";
                });
            });

            const selectAllBtn = wrapper.querySelector(".select-all-btn");
            const clearAllBtn = wrapper.querySelector(".clear-all-btn");

            if (selectAllBtn) {
                selectAllBtn.addEventListener("click", function (event) {
                    event.preventDefault();
                    Array.from(select.options).forEach((option) => {
                        if (option.style.display !== "none") {
                            option.selected = true;
                        }
                    });
                    select.dispatchEvent(new Event("change", { bubbles: true }));
                });
            }

            if (clearAllBtn) {
                clearAllBtn.addEventListener("click", function (event) {
                    event.preventDefault();
                    Array.from(select.options).forEach((option) => {
                        option.selected = false;
                    });
                    select.dispatchEvent(new Event("change", { bubbles: true }));
                });
            }
        });
    });

    /**
     * Type-to-filter initializer
     * Turns single-choice selects marked data-type-filter into a filterable text field
     * (type-filter-select.js)
     */
    FormInitializer.register("typeFilter", function (form) {
        form.querySelectorAll("select[data-type-filter]").forEach((select) => {
            window.TypeFilterSelect?.enhance(select);
        });
    });

    /**
     * Auto-focus initializer
     * Auto-focuses the first form field
     */
    FormInitializer.register("autoFocus", function (form) {
        // AccessibilityManager owns initial focus for the edit panel.
        if (form.closest("#editPanel")) return;

        const firstField = form.querySelector('input:not([type="hidden"]), select, textarea');
        if (firstField) {
            // Use setTimeout to ensure the offcanvas animation is complete
            setTimeout(() => {
                // Keep the field the user reached meanwhile, or their next keys land in this one
                const active = document.activeElement;
                if (
                    active &&
                    (form.contains(active) ||
                        active.matches("input, select, textarea, [contenteditable]"))
                ) {
                    return;
                }
                firstField.focus();
            }, 300);
        }
    });

    /**
     * Permission selectors initializer
     * Handles permission selector changes with AJAX
     */
    FormInitializer.register("permissionSelectors", function (form) {
        const permissionSelects = form.querySelectorAll(".permission-select");

        if (permissionSelects.length === 0) {
            return;
        }

        permissionSelects.forEach((select) => {
            select.addEventListener("change", function () {
                const userId = this.dataset.userId;
                const personId = this.dataset.personId;
                const permissionValue = this.value;

                if (!personId) {
                    return;
                }

                // Show loading indicator
                const row = document.getElementById(`permission-row-${userId}`);
                const statusSpan = row ? row.querySelector(".permission-status") : null;
                if (statusSpan) {
                    statusSpan.style.display = "inline-block";
                }

                // Disable select during update
                this.disabled = true;

                // Send update request
                const formData = new FormData();
                formData.append("user_id", userId);
                formData.append("permission_level", permissionValue);
                formData.append("csrfmiddlewaretoken", window.GMUtils.getCsrfToken(form));

                fetch(form.action, {
                    method: "POST",
                    body: formData,
                    headers: {
                        "X-Requested-With": "XMLHttpRequest",
                        "X-Permission-Update": "true",
                    },
                })
                    .then((response) => {
                        if (!response.ok) {
                            throw new Error(`HTTP ${response.status}`);
                        }
                        return response.json();
                    })
                    .then((data) => {
                        // A surprise plan is hidden from the person it was just shared with
                        if (data.warning) {
                            window.GMUtils.showNotification(data.warning, "warning");
                        }
                        // Show success feedback (optional)
                        if (statusSpan) {
                            statusSpan.innerHTML = '<i class="fas fa-check text-success"></i>';
                            setTimeout(() => {
                                statusSpan.style.display = "none";
                                statusSpan.innerHTML =
                                    '<i class="fas fa-spinner fa-spin text-muted"></i>';
                            }, 2000);
                        }
                    })
                    .catch((error) => {
                        console.error(
                            "[FormInitializer.permissionSelectors] Error updating permission:",
                            error
                        );
                        // Show error feedback
                        if (statusSpan) {
                            statusSpan.innerHTML =
                                '<i class="fas fa-exclamation-triangle text-danger"></i>';
                            statusSpan.style.display = "inline-block";
                        }
                        // Show notification
                        const errorMsg =
                            (window.GiftManager?.i18n?.permissionUpdateFailed) ||
                            "Error updating permission. Please try again.";
                        window.GMUtils.showNotification(errorMsg, "error");
                    })
                    .finally(() => {
                        // Re-enable select
                        this.disabled = false;
                    });
            });
        });
    });

    // Export to global scope
    window.FormInitializer = FormInitializer;

    function focusRevealForm(form) {
        if (form.id !== "relation-reveal-form") return;
        const panel = form.closest("#editPanel");
        if (!panel || form.contains(document.activeElement)) return;
        // Run after the frame settles so focus traps on the offcanvas do not override it.
        window.requestAnimationFrame(() => {
            if (form.isConnected && panel.contains(form) && !form.contains(document.activeElement)) {
                const focusTarget = form.querySelector("#id_giver_note") || form.querySelector(".form-fields");
                focusTarget?.focus();
            }
        });
    }

    function initFormsInContainer(container) {
        if (!container || typeof container.querySelectorAll !== "function") return;
        const forms = container.querySelectorAll("form[data-form-type]");
        forms.forEach((form) => {
            FormInitializer.initForm(form);
            focusRevealForm(form);
        });
        if (container.tagName === "FORM" && container.dataset.formType) {
            FormInitializer.initForm(container);
            focusRevealForm(container);
        }
    }

    // Auto-initialize forms after HTMX swaps
    document.body.addEventListener("htmx:afterSwap", function (e) {
        // An outerHTML swap reports the replaced (detached) element as the target: the new
        // content is e.detail.elt or e.target.
        const target = e.detail?.elt?.isConnected
            ? e.detail.elt
            : e.detail.target?.isConnected
              ? e.detail.target
              : e.target;
        initFormsInContainer(target);
    });

    // outerHTML swaps can dispatch htmx:afterSwap on the detached node before bubbling, whereas
    // htmx:load fires on every newly connected node.
    document.body.addEventListener("htmx:load", function (e) {
        initFormsInContainer(e.detail?.elt || e.target);
    });

    // Initialize forms on page load
    document.addEventListener("DOMContentLoaded", function () {
        const forms = document.querySelectorAll("form[data-form-type]");
        forms.forEach((form) => {
            FormInitializer.initForm(form);
        });
    });
})(window);
