/**
 * Theme toggle. The initial theme is applied by a tiny inline script in <head>
 * to prevent flicker.
 */
// Theme toggle (initialization happens in <head> to prevent flicker)
(function() {
    // The page can hold two: the button of the phone menu and the entry of the account menu
    const themeToggles = document.querySelectorAll('[data-theme-toggle]');
    if (!themeToggles.length) return;

    const html = document.documentElement;

    // Name each toggle after the theme it switches to
    function updateLabels() {
        const isDark = html.getAttribute('data-theme') === 'dark';
        themeToggles.forEach((themeToggle) => {
            const label = isDark ? themeToggle.dataset.labelLight : themeToggle.dataset.labelDark;
            const text = themeToggle.querySelector('[data-theme-toggle-text]');
            if (text) {
                text.textContent = label;
            } else {
                themeToggle.setAttribute('aria-label', label);
                themeToggle.setAttribute('title', label);
            }
        });
    }

    // Apply theme
    function setTheme(theme) {
        html.setAttribute('data-theme', theme);
        updateLabels();
    }

    updateLabels();

    // Toggle theme on button click
    themeToggles.forEach((themeToggle) => {
        themeToggle.addEventListener('click', () => {
            const current = html.getAttribute('data-theme') || 'light';
            const theme = current === 'dark' ? 'light' : 'dark';
            setTheme(theme);
            // Only a choice of the user is remembered, not the theme of the system
            localStorage.setItem('theme', theme);
        });
    });

    // Listen for system theme changes (only if no manual preference set)
    window.matchMedia('(prefers-color-scheme: dark)').addEventListener('change', (e) => {
        if (!localStorage.getItem('theme')) {
            setTheme(e.matches ? 'dark' : 'light');
        }
    });
})();
