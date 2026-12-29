// Show or hide the password next to a data-password-toggle button.
(function () {
    'use strict';

    document.querySelectorAll('[data-password-toggle]').forEach(function (button) {
        const password = button.closest('.input-group').querySelector('input');
        const icon = button.querySelector('i');
        const label = button.querySelector('span');
        const showLabel = label.textContent;

        function setVisible(visible) {
            password.type = visible ? 'text' : 'password';
            icon.classList.toggle('fa-eye', !visible);
            icon.classList.toggle('fa-eye-slash', visible);
            label.textContent = visible ? button.dataset.labelHide : showLabel;
        }

        button.addEventListener('click', function () {
            setVisible(password.type === 'password');
        });
        // Submitted as plain text, a password could be kept in the form history of the browser
        button.form.addEventListener('submit', function () { setVisible(false); });
        button.hidden = false;
    });
})();
