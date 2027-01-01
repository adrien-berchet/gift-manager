// Copy the value of the input named by a button's data-copy-target to the clipboard, or hand it to
// the share sheet of the device with data-share-target.
(function () {
    'use strict';

    document.addEventListener('click', function (event) {
        const button = event.target.closest('[data-copy-target]');
        if (!button) return;
        const input = document.getElementById(button.dataset.copyTarget);
        if (!input) return;
        input.select();
        const done = function () {
            const label = button.querySelector('[data-copy-label]');
            if (label && button.dataset.copiedLabel) label.textContent = button.dataset.copiedLabel;
        };
        if (navigator.clipboard && navigator.clipboard.writeText) {
            navigator.clipboard.writeText(input.value).then(done, function () {});
        } else if (document.execCommand('copy')) {
            done();
        }
    });

    if (!navigator.share) return;

    // The buttons are hidden in the page: many desktop browsers cannot share
    function showShareButtons() {
        document.querySelectorAll('[data-share-target][hidden]').forEach(function (button) {
            button.hidden = false;
        });
    }

    showShareButtons();
    document.addEventListener('htmx:afterSwap', showShareButtons);

    document.addEventListener('click', function (event) {
        const button = event.target.closest('[data-share-target]');
        if (!button) return;
        const input = document.getElementById(button.dataset.shareTarget);
        // Rejected when the user closes the share sheet, which needs no message
        navigator.share({ url: input.value }).catch(function () {});
    });
})();
