"""Tests de la charte visuelle unifiée (clair par défaut + sombre + couleur/logo/favicon par module)."""

import re

from app import create_app


MODULES_ATTENDUS = [
    ("/", "home", "#0d9488"),
    ("/m1/", "m1", "#4f46e5"),
    ("/m2/", "m2", "#ea580c"),
    ("/m3/", "m3", "#e11d48"),
    ("/m4/", "m4", "#7c3aed"),
    ("/m5/", "m5", "#0284c7"),
    ("/m6/", "m6", "#16a34a"),
    ("/m7/", "m7", "#0891b2"),
    ("/m8/", "m8", "#d97706"),
]


def test_theme_clair_par_defaut_et_couleur_par_module():
    client = create_app().test_client()

    css_resp = client.get("/static/css/theme_modules.css")
    assert css_resp.status_code == 200
    css_text = css_resp.get_data(as_text=True)

    couleurs = set()
    for url, mod, couleur_claire in MODULES_ATTENDUS:
        couleurs.add(couleur_claire)
        assert f'html[data-module="{mod}"]' in css_text
        assert couleur_claire in css_text

        page = client.get(url)
        assert page.status_code == 200
        html = page.get_data(as_text=True)

        # Mode clair par défaut + identifiant du module sur <html> et <body>
        assert f'data-module="{mod}"' in html
        assert 'data-theme="light"' in html
        assert f'class="mod-{mod}"' in html

        # Logo, favicon et bouton de bascule clair/sombre associés au module
        assert f"/static/img/logo-{mod}.svg" in html
        assert f"/static/img/favicon-{mod}.svg" in html
        assert 'class="theme-toggle"' in html
        assert 'class="active" aria-current="page"' in html

        logo_resp = client.get(f"/static/img/logo-{mod}.svg")
        fav_resp = client.get(f"/static/img/favicon-{mod}.svg")
        assert logo_resp.status_code == 200
        assert fav_resp.status_code == 200
        assert couleur_claire in logo_resp.get_data(as_text=True)
        assert couleur_claire in fav_resp.get_data(as_text=True)

    # Chaque page possède bien sa propre couleur principale distincte
    assert len(couleurs) == len(MODULES_ATTENDUS)


def test_navbar_toujours_sombre_et_entete_m7_aligne():
    client = create_app().test_client()
    theme_css = client.get("/static/css/theme.css").get_data(as_text=True)

    # Navbar toujours sombre même en mode clair
    assert "--nav-bg: rgba(5, 14, 26, .95);" in theme_css
    assert "html body header.navbar .brand {\n    color: #edf4fb !important;" in theme_css

    # En-tête M7 aligné sur la carte hero arrondie des autres modules
    assert "body.mod-m7 .m7-page-hero {" in theme_css
    assert "border-top: 3px solid var(--accent) !important;" in theme_css
    assert "border-radius: 20px !important;" in theme_css


def test_hero_accueil_toujours_sombre():
    client = create_app().test_client()
    theme_css = client.get("/static/css/theme.css").get_data(as_text=True)

    # Le hero de la page d'accueil doit rester sombre même en mode clair
    assert 'html[data-theme="light"] body.mod-home .home-hero' not in theme_css
    assert "body.mod-home .home-hero {\n    color: #ffffff;" in theme_css
    assert "#0f172a;" in theme_css


def test_m1_aligne_sur_charte_unifiee_indigo():
    client = create_app().test_client()
    theme_css = client.get("/static/css/theme.css").get_data(as_text=True)

    assert "body.mod-m1 .m1-hero {" in theme_css
    assert "background: var(--hero-surface);" in theme_css
    assert "border-top: 3px solid var(--accent);" in theme_css
    assert "body.mod-m1 .m1-panel {" in theme_css
    assert "body.mod-m1 .m1-btn {" in theme_css
    assert 'html[data-theme="dark"] body.mod-m1 .m1-btn' in theme_css


def test_aucun_identifiant_module_m1_m8_visible():
    client = create_app().test_client()
    for url, _, _ in MODULES_ATTENDUS:
        resp = client.get(url)
        assert resp.status_code == 200
        html = resp.get_data(as_text=True)
        # Retirer <script> et <style> puis balises HTML pour ne tester que le texte visible (dont <title>)
        sans_scripts = re.sub(r"<(script|style)\b[^>]*>.*?</\1>", " ", html, flags=re.IGNORECASE | re.DOTALL)
        texte_visible = re.sub(r"<[^>]+>", " ", sans_scripts)
        assert not re.search(r"\b(?:Module\s+)?M[1-8]\b", texte_visible), f"Identifiant M1-M8 trouvé sur {url}"
