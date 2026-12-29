/**
 * UI Enhancements
 * Date pickers, form validation, mobile tables and the new item shortcut
 */

(function(window) {
    'use strict';

    // =========================================================================
    // Configuration
    // =========================================================================

    const config = {
        flatpickr: {
            dateFormat: 'Y-m-d',
            altInput: true,
            allowInput: true,
            animate: true
        },
        validation: {
            debounceMs: 300,
            showSuccessState: true
        }
    };

    // =========================================================================
    // Date Picker (Flatpickr)
    // =========================================================================

    function initDatePickers(container = document) {
        if (typeof flatpickr === 'undefined') {
            console.warn('Flatpickr not loaded, skipping date picker initialization');
            return;
        }

        // On phones, flatpickr shows a date input of its own
        container.querySelectorAll('input[type="date"]:not(.flatpickr-mobile)').forEach(input => {
            // Skip if already initialized
            if (!input._flatpickr) createDatePicker(input);
        });
    }

    function datePickerLocale() {
        return document.documentElement.lang === 'fr' ? 'fr' : 'default';
    }

    // Show the dates of an input in the language of the page. It still sends ISO dates.
    function createDatePicker(input, options = {}) {
        const locale = datePickerLocale();

        return flatpickr(input, {
            ...config.flatpickr,
            locale,
            altFormat: locale === 'fr' ? 'j F Y' : 'F j, Y',
            onReady: function(selectedDates, dateStr, instance) {
                // Add custom styling class
                instance.calendarContainer?.classList.add('modern-datepicker');
                describeShownInput(input, instance.mobileInput || instance.altInput);
            },
            ...options
        });
    }

    // Flatpickr hides the input and shows another one: give it the label and the errors
    function describeShownInput(input, shown) {
        if (!input.id) return;
        shown.id = `${input.id}_shown`;
        const label = document.querySelector(`label[for="${input.id}"]`);
        if (label) label.htmlFor = shown.id;
        // The links of the error summary
        document.querySelectorAll(`a[href="#${input.id}"]`).forEach(link => {
            link.hash = shown.id;
        });
        ['aria-describedby', 'aria-invalid'].forEach(name => {
            if (input.hasAttribute(name)) shown.setAttribute(name, input.getAttribute(name));
        });
    }

    // =========================================================================
    // Form Validation
    // =========================================================================

    function initFormValidation() {
        const forms = document.querySelectorAll('form:not(.no-validate)');

        forms.forEach(form => {
            // Skip if already initialized
            if (form.dataset.validationInit) return;
            form.dataset.validationInit = 'true';

            // The search text of a type-to-filter selector is not a value to validate
            const inputs = form.querySelectorAll('input:not(.type-filter-input), select, textarea');

            inputs.forEach(input => {
                // Add validation on blur, but only once the user edited the field: an
                // untouched (e.g. autofocused) field must not show an error and shift the
                // layout on mousedown, which makes the click on another control miss.
                input.addEventListener('blur', () => {
                    if (input.dataset.touched) validateField(input);
                });

                // Add validation on input with debounce
                let debounceTimer;
                input.addEventListener('input', () => {
                    input.dataset.touched = 'true';
                    clearTimeout(debounceTimer);
                    debounceTimer = setTimeout(() => {
                        validateField(input);
                    }, config.validation.debounceMs);
                });
            });

            // Validate all fields on submit
            form.addEventListener('submit', (e) => {
                let isValid = true;

                inputs.forEach(input => {
                    if (!validateField(input)) {
                        isValid = false;
                    }
                });

                if (!isValid) {
                    e.preventDefault();
                    // Focus first invalid field
                    const firstInvalid = form.querySelector('.is-invalid');
                    if (firstInvalid) {
                        firstInvalid.focus();
                    }
                }
            });
        });
    }

    function validateField(input) {
        // Skip hidden inputs
        if (input.type === 'hidden') return true;

        const value = input.value.trim();
        const isRequired = input.hasAttribute('required');
        let isValid = true;
        let errorMessage = '';

        // Remove existing validation states
        input.classList.remove('is-valid', 'is-invalid');
        removeValidationMessage(input);

        // Required validation
        if (isRequired && !value) {
            isValid = false;
            errorMessage = getTranslation('fieldRequired', 'This field is required');
        }

        // Email validation
        if (isValid && input.type === 'email' && value) {
            const emailRegex = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;
            if (!emailRegex.test(value)) {
                isValid = false;
                errorMessage = getTranslation('invalidEmail', 'Please enter a valid email address');
            }
        }

        // Min length validation
        if (isValid && input.minLength > 0 && value.length < input.minLength) {
            isValid = false;
            errorMessage = getTranslation('minLength', 'Minimum {0} characters required').replace('{0}', input.minLength);
        }

        // Max length validation
        if (isValid && input.maxLength > 0 && value.length > input.maxLength) {
            isValid = false;
            errorMessage = getTranslation('maxLength', 'Maximum {0} characters allowed').replace('{0}', input.maxLength);
        }

        // Date validation
        if (isValid && input.type === 'date' && value) {
            const date = new Date(value);
            if (isNaN(date.getTime())) {
                isValid = false;
                errorMessage = getTranslation('invalidDate', 'Please enter a valid date');
            }
        }

        // Apply validation state
        if (!isValid) {
            input.classList.add('is-invalid');
            showValidationMessage(input, errorMessage, 'invalid');
        } else if (value && config.validation.showSuccessState && input.autocomplete !== 'new-password') {
            // Only the server knows all the rules of a new password
            input.classList.add('is-valid');
        }

        return isValid;
    }

    function showValidationMessage(input, message, type) {
        const wrapper = input.closest('.form-group') || input.parentElement;
        if (!wrapper) return;

        // Remove existing message
        removeValidationMessage(input);

        // Create message element
        const messageEl = document.createElement('div');
        messageEl.className = type === 'invalid' ? 'invalid-feedback' : 'valid-feedback';
        messageEl.textContent = message;
        messageEl.style.display = 'block';

        // Insert after the input, and after the button or suffix next to it
        (input.closest('.input-group') || input).after(messageEl);
    }

    function removeValidationMessage(input) {
        const wrapper = input.closest('.form-group') || input.parentElement;
        if (!wrapper) return;

        const existingMessage = wrapper.querySelector('.invalid-feedback, .valid-feedback');
        if (existingMessage) {
            existingMessage.remove();
        }
    }

    // =========================================================================
    // Mobile Table Enhancements
    // =========================================================================

    function enhanceMobileTables() {
        // Only on mobile
        if (window.innerWidth > 576) return;

        const tables = document.querySelectorAll('.gridjs-table');

        tables.forEach(table => {
            if (table.dataset.mobileEnhanced) return;
            table.dataset.mobileEnhanced = 'true';

            // Get headers
            const headers = Array.from(table.querySelectorAll('th')).map(th => th.textContent.trim());

            // Add data attributes to cells
            const rows = table.querySelectorAll('tbody tr');
            rows.forEach(row => {
                const cells = row.querySelectorAll('td');
                cells.forEach((cell, index) => {
                    if (headers[index] && !cell.classList.contains('gridjs-td-hidden')) {
                        cell.setAttribute('data-label', headers[index]);
                    }
                });
            });
        });
    }

    // =========================================================================
    // Keyboard Shortcuts
    // =========================================================================

    function initKeyboardShortcuts() {
        document.addEventListener('keydown', (e) => {
            // Ignore if typing in an input
            if (['INPUT', 'TEXTAREA', 'SELECT'].includes(e.target.tagName)) {
                return;
            }

            // "n" alone goes to the create button of the page
            if (e.key.toLowerCase() === 'n' && !(e.ctrlKey || e.metaKey || e.altKey || e.shiftKey)) {
                e.preventDefault();
                focusNewButton();
            }
        });
    }

    function focusNewButton() {
        // Skip hidden matches, such as those of the search window and the account menu
        const findVisible = (selector) => Array.from(document.querySelectorAll(selector)).find(
            (element) => element.getClientRects().length > 0
                && getComputedStyle(element).visibility === 'visible'
        );
        const newBtn = findVisible('a[href*="create"]') || findVisible('button[type="submit"]');
        if (newBtn) {
            newBtn.focus();
        }
    }

    // =========================================================================
    // Utilities
    // =========================================================================

    function getTranslation(key, defaultValue) {
        // Check for translations object
        if (window.uiTranslations && window.uiTranslations[key]) {
            return window.uiTranslations[key];
        }
        return defaultValue;
    }

    function debounce(func, wait) {
        let timeout;
        return function executedFunction(...args) {
            const later = () => {
                clearTimeout(timeout);
                func(...args);
            };
            clearTimeout(timeout);
            timeout = setTimeout(later, wait);
        };
    }

    // =========================================================================
    // Initialization
    // =========================================================================

    function init() {
        // Initialize all components
        initDatePickers();
        initFormValidation();
        initKeyboardShortcuts();
        enhanceMobileTables();

        // Re-enhance tables on window resize
        window.addEventListener('resize', debounce(enhanceMobileTables, 250));

        // Re-initialize after HTMX swaps
        document.body.addEventListener('htmx:afterSwap', () => {
            initDatePickers();
            initFormValidation();
            enhanceMobileTables();
        });

        // The calendar of a date picker is outside the content that is replaced
        document.body.addEventListener('htmx:beforeCleanupElement', event => {
            event.target._flatpickr?.destroy();
        });

        // Re-initialize after Grid.js renders
        document.body.addEventListener('gridjs:ready', () => {
            enhanceMobileTables();
        });
    }

    // Auto-initialize on DOM ready
    if (document.readyState === 'loading') {
        document.addEventListener('DOMContentLoaded', init);
    } else {
        init();
    }

    // =========================================================================
    // Public API
    // =========================================================================

    window.UIEnhancements = {
        createDatePicker,
        datePickerLocale,
        initDatePickers,
        enhanceMobileTables
    };

})(window);
