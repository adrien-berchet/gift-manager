/**
 * Point out the item that a form has just created: highlight it when it is on screen, or else
 * name it in a message that opens its details. Long lists, filters and pages often hide it.
 */
(function () {
    const CHECK_INTERVAL_MS = 100;
    // A refreshed list can still render or sort its rows shortly after its request ended. Counted in
    // checks, not in time: time also passes while the page is too busy rendering to check
    const QUIET_CHECKS = 4;
    const MAX_WAIT_MS = 5000;
    const HIGHLIGHT_MS = 2000;
    // The lists being refreshed after the creation, the bar that covers a grid while it renders, and
    // the form panel still closing over them
    const UNSETTLED = '.htmx-request, .htmx-settling, [aria-busy="true"], .gridjs-loading-bar, ' +
        '.offcanvas-backdrop';
    const ITEM = 'tr, li, article, .explorer-nav-link, .recipient-row, .relation-item, ' +
        '.member-item, .gift-item';

    function whenPageSettled(callback) {
        const startedAt = Date.now();
        let quietChecks = 0;
        const timer = setInterval(function () {
            quietChecks = document.querySelector(UNSETTLED) ? 0 : quietChecks + 1;
            if (quietChecks < QUIET_CHECKS && Date.now() - startedAt < MAX_WAIT_MS) return;
            clearInterval(timer);
            callback();
        }, CHECK_INTERVAL_MS);
    }

    function isOnScreen(item) {
        const box = item.getBoundingClientRect();
        // Also false when a dialog or a fixed bar covers the item
        return item.contains(
            document.elementFromPoint(box.left + box.width / 2, box.top + box.height / 2)
        );
    }

    function findOnScreen(url) {
        const prefix = CSS.escape(url);
        // A badge or a further table cell links to a related item, e.g. the groups of a person
        const links = document.querySelectorAll(
            `[data-detail-url^="${prefix}"], [data-edit-url^="${prefix}"], ` +
            `[href^="${prefix}"]:not(.badge, td:not(:first-child) *)`
        );
        return Array.from(links, (link) => link.closest(ITEM) || link).find(isOnScreen);
    }

    document.addEventListener('item:created', function (event) {
        const { url, message } = event.detail;
        whenPageSettled(function () {
            // The details must not cover another form that the user opened since the creation
            const formPanel = document.getElementById('editPanel');
            if (formPanel.classList.contains('show')) return;
            const item = findOnScreen(url);
            if (item) {
                item.classList.add('just-created');
                setTimeout(() => item.classList.remove('just-created'), HIGHLIGHT_MS);
                return;
            }
            const toast = window.showNotification(message, 'success', {
                action: {
                    label: window.GiftManager.i18n.view,
                    onClick: () => window.GiftManager.openDetailView(url)
                }
            });
            formPanel.addEventListener('show.bs.offcanvas', () => toast.hide(), { once: true });
        });
    });
})();
