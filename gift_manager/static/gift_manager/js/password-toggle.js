// Show or hide all the passwords of a form with its data-password-toggle button.
(function () {
    'use strict';

    document.querySelectorAll('[data-password-toggle]').forEach(function (button) {
        const passwords = button.form.querySelectorAll('input[type="password"]');
        const icon = button.querySelector('i');
        const label = button.querySelector('span');
        const showLabel = label.textContent;

        function setVisible(visible) {
            passwords.forEach(function (input) { input.type = visible ? 'text' : 'password'; });
            icon.classList.toggle('fa-eye', !visible);
            icon.classList.toggle('fa-eye-slash', visible);
            label.textContent = visible ? button.dataset.labelHide : showLabel;
        }

        button.addEventListener('click', function () {
            setVisible(passwords[0].type === 'password');
        });
        // Submitted as plain text, a password could be kept in the form history of the browser
        button.form.addEventListener('submit', function () { setVisible(false); });
        button.hidden = false;
    });
})();
