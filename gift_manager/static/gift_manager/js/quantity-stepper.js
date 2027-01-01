// The buttons around a quantity field (widgets/quantity_input.html).
(function () {
    'use strict';

    document.querySelectorAll('[data-quantity-step]').forEach(function (button) {
        const input = button.closest('.quantity-stepper').querySelector('input');

        button.addEventListener('click', function () {
            // Both keep the value between the min and the max of the field
            if (button.dataset.quantityStep === 'up') {
                input.stepUp();
            } else {
                input.stepDown();
            }
            // A value set by a script fires no event, and the unsaved changes warning needs one
            input.dispatchEvent(new Event('input', { bubbles: true }));
        });
        button.hidden = false;
    });
})();
