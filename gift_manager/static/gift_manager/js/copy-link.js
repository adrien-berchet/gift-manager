// Copy what a button's data-copy-target names to the clipboard, or hand it to the share sheet of the
// device with data-share-target. The target is an input or a text; data-copy-value gives the exact
// value of a text that is written to be read easily.
(function () {
    'use strict';

    document.addEventListener('click', function (event) {
        const button = event.target.closest('[data-copy-target]');
        if (!button) return;
        const target = document.getElementById(button.dataset.copyTarget);
        if (!target) return;
        // Also shows what is copied
        if (target.select) target.select();
        else window.getSelection().selectAllChildren(target);
        const done = function () {
            const label = button.querySelector('[data-copy-label]');
            if (label && button.dataset.copiedLabel) label.textContent = button.dataset.copiedLabel;
        };
        if (navigator.clipboard && navigator.clipboard.writeText) {
            const text = target.dataset.copyValue || target.value || target.textContent;
            navigator.clipboard.writeText(text).then(done, function () {});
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
