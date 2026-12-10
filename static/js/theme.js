// Thème global clair / sombre — Mode clair par défaut, mémorisé dans localStorage (« sro-theme »).
(function () {
    var KEY = 'sro-theme';
    var root = document.documentElement;

    function courant() {
        return root.getAttribute('data-theme') === 'dark' ? 'dark' : 'light';
    }

    function appliquer(theme) {
        var isDark = theme === 'dark';
        root.setAttribute('data-theme', isDark ? 'dark' : 'light');
        try {
            localStorage.setItem(KEY, isDark ? 'dark' : 'light');
            localStorage.setItem('m5_theme_v1', isDark ? 'dark' : 'light');
        } catch (e) { /* stockage indisponible */ }

        if (document.body) {
            document.body.classList.toggle('m5-dark', isDark);
        }
        if (typeof window.appliquerTheme === 'function') {
            try { window.appliquerTheme(isDark, false); } catch (e) { /* ignore */ }
        }

        var bouton = document.querySelector('.theme-toggle');
        if (bouton) {
            bouton.setAttribute('aria-pressed', isDark ? 'true' : 'false');
            bouton.setAttribute('aria-label', isDark ? 'Passer en mode clair' : 'Passer en mode sombre');
            bouton.setAttribute('title', isDark ? 'Mode clair' : 'Mode sombre');
        }
        document.dispatchEvent(new CustomEvent('sro-theme-change', { detail: { theme: isDark ? 'dark' : 'light' } }));
    }

    document.addEventListener('DOMContentLoaded', function () {
        appliquer(courant());
        var bouton = document.querySelector('.theme-toggle');
        if (bouton) {
            bouton.addEventListener('click', function () {
                appliquer(courant() === 'dark' ? 'light' : 'dark');
            });
        }
    });

    window.SRO_THEME = { get: courant, set: appliquer };
})();
