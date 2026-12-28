(function () {
    "use strict";

    // Any other action refreshes the dashboard: the gifts the user had unticked stay unticked,
    // or the button would mark them as given
    const unticked = new Set();

    function updateButton(form) {
        const count = form.querySelectorAll('input[name="relation"]:checked').length;
        const button = form.querySelector('[type="submit"]');
        const label = count === 1 ? button.dataset.labelOne : button.dataset.labelMany;

        button.disabled = count === 0;
        button.querySelector("[data-gift-plan-occasion-count]").textContent = label.replace(
            "{count}",
            count
        );
    }

    function initCards() {
        document.querySelectorAll("[data-gift-plan-occasion-card]").forEach((form) => {
            form.querySelectorAll('input[name="relation"]').forEach((input) => {
                if (unticked.has(input.value)) input.checked = false;
            });
            updateButton(form);
        });
    }

    document.addEventListener("change", function (event) {
        const form = event.target.closest("[data-gift-plan-occasion-card]");
        if (!form) return;

        if (event.target.checked) {
            unticked.delete(event.target.value);
        } else {
            unticked.add(event.target.value);
        }
        updateButton(form);
    });
    document.body.addEventListener("htmx:afterSwap", initCards);
    // The browser can bring back the ticks of a page it shows again, without any event for them
    window.addEventListener("pageshow", initCards);
})();
