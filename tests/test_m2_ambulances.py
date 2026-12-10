"""Tests unitaires pour le module M2 (emplacement des ambulances)."""

import pandas as pd
import pytest

from app import app
from modules.m2_ambulances import (appliquer_hausse_demande, courbe_couverture, detail_communes,
                                   glouton, solve)
from routes.m2_routes import donnees_demo

CLES_ATTENDUES = {"statut", "objectif", "solution", "temps"}


@pytest.fixture
def data():
    """Petit jeu de données : 4 communes, 3 bases d'ambulances et 1 site de clinique."""
    df_communes = pd.DataFrame({
        "id": [1, 2, 3, 4],
        "nom": ["A", "B", "C", "D"],
        "x": [-8, 7, 22, 36],
        "y": [0, 3, 4, 5],
        "population": [5000, 3000, 8000, 2000],
    })
    df_sites = pd.DataFrame({
        "id": [1, 2, 3, 4],
        "x": [0, 15, 30, 10],
        "y": [0, 0, 0, 10],
        "cout_fixe": [100, 120, 90, 80],
        "type": ["base_ambulance", "base_ambulance", "base_ambulance", "clinique"],
    })
    return {"communes": df_communes, "sites_candidats": df_sites}


def test_m2_solve_contrat(data):
    """`solve` respecte le contrat de retour commun."""
    resultat = solve(data, {"nb_ambulances": 2, "rayon_minutes": 10})
    assert CLES_ATTENDUES.issubset(resultat.keys())


def test_m2_solve_optimum(data):
    """Avec R = 10 et K = 2, l'optimum couvre toute la population avec les bases 1 et 3."""
    resultat = solve(data, {"nb_ambulances": 2, "rayon_minutes": 10})
    assert resultat["statut"] == "optimal"
    assert resultat["objectif"] == 18000
    assert sorted(resultat["solution"]["bases_ouvertes"]) == [1, 3]


def test_m2_rayon_trop_petit(data):
    """Avec R = 5, aucune base n'atteint de commune : personne n'est couvert."""
    resultat = solve(data, {"nb_ambulances": 3, "rayon_minutes": 5})
    assert resultat["objectif"] == 0


def test_m2_glouton_moins_bon(data):
    """Le glouton trouve 16 000, moins bien que l'optimum de Gurobi (18 000)."""
    exact = solve(data, {"nb_ambulances": 2, "rayon_minutes": 10})
    approx = glouton(data, {"nb_ambulances": 2, "rayon_minutes": 10})
    assert approx["objectif"] == 16000
    assert approx["objectif"] <= exact["objectif"]

def test_m2_panne_base_1(data):
    """Si la base 1 est en panne, on ouvre les bases 2 et 3 : A n'est plus couverte (13 000 au lieu de 18 000)."""
    params = {"nb_ambulances": 2, "rayon_minutes": 10, "bases_en_panne": [1]}
    resultat = solve(data, params)
    assert 1 not in resultat["solution"]["bases_ouvertes"]
    assert resultat["objectif"] == 13000
    assert "A" not in resultat["solution"]["communes_couvertes"]
    # Le glouton ne doit pas non plus utiliser la base en panne
    approx = glouton(data, params)
    assert 1 not in approx["solution"]["bases_ouvertes"]


def test_m2_toutes_les_bases_en_panne(data):
    """Si toutes les bases sont en panne, personne n'est couvert (et le programme ne plante pas)."""
    resultat = solve(data, {"nb_ambulances": 2, "rayon_minutes": 10, "bases_en_panne": [1, 2, 3]})
    assert resultat["objectif"] == 0
    assert resultat["solution"]["bases_ouvertes"] == []



def test_m2_hausse_demande_deplace_une_base(data):
    """Avec 1 seule ambulance, on choisit la base 2 (B + C = 11 000).
    Si la demande de D triple (+200 %), la base 3 devient meilleure (C + D = 8 000 + 6 000 = 14 000)."""
    normal = solve(data, {"nb_ambulances": 1, "rayon_minutes": 10})
    hausse = solve(data, {"nb_ambulances": 1, "rayon_minutes": 10, "hausse_demande": {"D": 200}})
    assert normal["solution"]["bases_ouvertes"] == [2]
    assert hausse["solution"]["bases_ouvertes"] == [3]
    assert hausse["objectif"] == 14000


# =====================================================================
# Partie 1 : hausse de demande impossible et vérification des saisies
# =====================================================================

def test_m2_hausse_moins_200_refusee(data):
    """Une hausse de -200 % donnerait une demande négative : le module refuse."""
    with pytest.raises(ValueError):
        solve(data, {"nb_ambulances": 2, "rayon_minutes": 10, "hausse_demande": {"A": -200}})


def test_m2_hausse_moins_100_demande_nulle():
    """Une hausse de -100 % donne une demande de 0 pour cette commune."""
    communes = {"A": (0, 0, 5000), "B": (1, 1, 3000)}
    resultat = appliquer_hausse_demande(communes, {"hausse_demande": {"A": -100}})
    assert resultat["A"][2] == 0
    assert resultat["B"][2] == 3000


def formulaire_demo(**changements):
    """Formulaire de la page M2 rempli avec les données de démonstration (K = 3, R = 10)."""
    communes, bases = donnees_demo()
    formulaire = {
        "formulaire": "m2", "nb_ambulances": "3", "rayon_minutes": "10", "scenario": "normal",
        "commune_nom": [c["nom"] for c in communes], "commune_x": [str(c["x"]) for c in communes],
        "commune_y": [str(c["y"]) for c in communes],
        "commune_population": [str(c["population"]) for c in communes],
        "commune_hausse": ["0"] * len(communes),
        "base_id": [str(b["id"]) for b in bases], "base_x": [str(b["x"]) for b in bases],
        "base_y": [str(b["y"]) for b in bases], "base_panne": ["0"] * len(bases),
    }
    formulaire.update(changements)
    return formulaire


def envoyer(formulaire):
    """Envoie le formulaire à la page /m2/ et renvoie le texte de la page."""
    reponse = app.test_client().post("/m2/", data=formulaire)
    assert reponse.status_code == 200
    return reponse.get_data(as_text=True)


def test_m2_route_hausse_moins_200():
    """La route refuse une hausse de -200 % avec un message clair."""
    hausses = ["-200"] + ["0"] * 13
    page = envoyer(formulaire_demo(commune_hausse=hausses))
    assert "La hausse de Sfax Médina doit être au moins -100 %" in page


def test_m2_route_k_zero():
    """K = 0 est refusé."""
    page = envoyer(formulaire_demo(nb_ambulances="0"))
    assert "K doit être au moins 1" in page


def test_m2_route_r_negatif():
    """R = -5 est refusé."""
    page = envoyer(formulaire_demo(rayon_minutes="-5"))
    assert "Le rayon R doit être strictement positif" in page


def test_m2_route_k_trop_grand():
    """K = 20 avec 8 bases : refusé, car une ambulance par base (K ≤ bases disponibles)."""
    page = envoyer(formulaire_demo(nb_ambulances="20"))
    assert "K = 20 est trop grand : il n&#39;y a que 8 bases disponibles" in page
    assert "Population couverte" not in page


def test_m2_route_k_trop_grand_avec_panne():
    """8 bases dont 1 en panne : la limite devient 7 (K = 8 refusé, K = 7 accepté)."""
    panne = ["1"] + ["0"] * 7
    page = envoyer(formulaire_demo(nb_ambulances="8", base_panne=panne))
    assert "il n&#39;y a que 7 bases disponibles" in page
    page = envoyer(formulaire_demo(nb_ambulances="7", base_panne=panne))
    assert "Population couverte" in page


def test_m2_route_champ_vide_garde_la_saisie():
    """K vide : message en français, et la commune renommée est toujours affichée."""
    noms = ["Ma Commune"] + [c["nom"] for c in donnees_demo()[0]][1:]
    page = envoyer(formulaire_demo(nb_ambulances="", commune_nom=noms))
    assert "Le champ « Nombre d&#39;ambulances K » est vide ou n&#39;est pas un nombre entier." in page
    assert "invalid literal" not in page
    assert 'value="Ma Commune"' in page


def test_m2_route_population_vide():
    """Population vide : le message cite la commune."""
    populations = [str(c["population"]) for c in donnees_demo()[0]]
    populations[3] = ""
    page = envoyer(formulaire_demo(commune_population=populations))
    assert "La population de Chihia est vide ou n&#39;est pas un nombre." in page


# =====================================================================
# Partie 2 : pas de bases inutiles, vitesse et courbe selon K
# =====================================================================

def data_demo():
    """Données de démonstration de la page M2 sous forme de DataFrames."""
    communes, bases = donnees_demo()
    return {"communes": pd.DataFrame(communes),
            "sites_candidats": pd.DataFrame([{**b, "type": "base_ambulance"} for b in bases])}


def test_m2_pas_de_base_inutile(data):
    """K = 3 mais 2 bases suffisent pour couvrir 18 000 : Gurobi n'en ouvre que 2."""
    resultat = solve(data, {"nb_ambulances": 3, "rayon_minutes": 10})
    assert resultat["objectif"] == 18000
    assert len(resultat["solution"]["bases_ouvertes"]) == 2


def test_m2_demo_k8_six_bases():
    """Données de démo, K = 8 : 587 000 habitants couverts avec seulement 6 bases."""
    resultat = solve(data_demo(), {"nb_ambulances": 8, "rayon_minutes": 10, "vitesse": 1.0})
    assert resultat["objectif"] == 587000
    assert len(resultat["solution"]["bases_ouvertes"]) == 6


def test_m2_glouton_s_arrete(data):
    """Le glouton n'ouvre pas de base qui n'apporte personne."""
    resultat = glouton(data, {"nb_ambulances": 3, "rayon_minutes": 10})
    assert len(resultat["solution"]["bases_ouvertes"]) <= 3
    assert glouton(data, {"nb_ambulances": 3, "rayon_minutes": 5})["solution"]["bases_ouvertes"] == []


def test_m2_courbe_croissante():
    """La courbe a une valeur par K et le taux de Gurobi ne diminue jamais quand K augmente."""
    courbe = courbe_couverture(data_demo(), {"rayon_minutes": 10, "vitesse": 1.0}, 8)
    assert [p["K"] for p in courbe] == list(range(1, 9))
    taux = [p["taux_gurobi"] for p in courbe]
    assert taux == sorted(taux)
    assert all(p["taux_glouton"] <= p["taux_gurobi"] for p in courbe)


def test_m2_route_vitesse_negative():
    """Une vitesse nulle ou négative est refusée."""
    page = envoyer(formulaire_demo(vitesse="0"))
    assert "La vitesse moyenne doit être strictement positive" in page


# =====================================================================
# Partie 3 : base la plus proche et page de résultats
# =====================================================================

def test_m2_detail_communes(data):
    """Bases 1 et 3 ouvertes : chaque commune va vers la base ouverte la plus proche."""
    details = detail_communes(data, {}, [1, 3])
    assert details["A"] == {"base": 1, "temps": 8.0}
    assert details["B"] == {"base": 1, "temps": 7.6}    # racine(7² + 3²) = 7,6
    assert details["C"] == {"base": 3, "temps": 8.9}    # racine(8² + 4²) = 8,9
    assert details["D"] == {"base": 3, "temps": 7.8}    # racine(6² + 5²) = 7,8


def test_m2_detail_sans_base_ouverte(data):
    """Aucune base ouverte : pas de base affectée ni de temps."""
    assert detail_communes(data, {}, [])["A"] == {"base": None, "temps": None}


def test_m2_route_page_resultats():
    """La page de résultats contient l'ancre, les nouvelles colonnes, les exports et la courbe."""
    page = envoyer(formulaire_demo())
    assert 'id="resultats"' in page
    assert "Base affectée" in page and "Temps (min)" in page
    assert "Exporter les communes (CSV)" in page and "Exporter les bases ouvertes (JSON)" in page
    assert "rendements décroissants" in page
    assert 'name="formulaire" value="m2"' in page


def test_m2_route_scenario_ete_vers_kerkennah():
    """Scénario Été (Kerkennah +500 %) : Gurobi déplace une ambulance vers la base 8, près de Kerkennah."""
    from routes.m2_routes import SCENARIOS
    hausses = [str(SCENARIOS["ete"]["hausses"].get(c["nom"], 0)) for c in donnees_demo()[0]]
    page = envoyer(formulaire_demo(commune_hausse=hausses))
    assert "<strong>2, 3, 8</strong>" in page


def test_m2_route_populations_nulles_sans_plantage():
    """Toutes les populations à 0 avec une base en panne : la page s'affiche sans erreur 500."""
    page = envoyer(formulaire_demo(commune_population=["0"] * 14, base_panne=["1"] + ["0"] * 7))
    assert "Impact du scénario" in page


def test_m2_route_k_decimal():
    """K = 2,5 est refusé : le nombre d'ambulances doit être entier."""
    page = envoyer(formulaire_demo(nb_ambulances="2.5"))
    assert "n&#39;est pas un nombre entier" in page


def test_m2_route_barre_navigation():
    """Les boutons du haut mènent à des sections qui existent dans la page."""
    page = envoyer(formulaire_demo(base_panne=["0", "1"] + ["0"] * 6))
    for cible in ["chiffres", "impact", "carte", "courbe", "communes", "comparaison"]:
        assert f'href="#{cible}"' in page
        assert f'id="{cible}"' in page


def test_m2_relais_vers_m3(tmp_path, monkeypatch):
    """M2 enregistre ses bases ouvertes et les transmet en 1 clic vers M3 (/m3/?source=m2)."""
    from routes import m2_routes, m3_routes

    relais_tmp = tmp_path / "m2_to_m3_bases.json"
    monkeypatch.setattr(m2_routes, "RELAIS_M2_M3", relais_tmp)
    monkeypatch.setattr(m3_routes, "RELAIS_M2_M3", relais_tmp)

    client = app.test_client()

    # 1. Résoudre M2 (K=3, R=10, vitesse=60) -> bases ouvertes 2, 3, 5 enregistrées dans le relais
    resp_m2 = client.post("/m2/", data=formulaire_demo(vitesse="60"))
    assert resp_m2.status_code == 200
    html_m2 = resp_m2.get_data(as_text=True)
    assert 'id="btn-envoyer-m3"' in html_m2
    assert "/m3/?source=m2" in html_m2
    assert relais_tmp.exists()

    # 2. Ouvrir M3 via le relais M2 -> les bases 2, 3, 5 et la vitesse 60 km/h sont pré-chargées
    resp_m3_get = client.get("/m3/?source=m2")
    assert resp_m3_get.status_code == 200
    html_m3_get = resp_m3_get.get_data(as_text=True)
    assert "Relais Ambulances → Tournées actif" in html_m3_get
    assert "Base 2" in html_m3_get and "Base 3" in html_m3_get and "Base 5" in html_m3_get
    assert 'name="bases_source" value="m2"' in html_m3_get
    assert 'id="vitesse_kmh" name="vitesse_kmh" min="20" max="120" value="60"' in html_m3_get

    # 3. Résoudre M3 avec les bases issues de M2
    resp_m3_post = client.post(
        "/m3/",
        data={
            "bases_source": "m2",
            "bases_ids": ["2", "3", "5"],
            "par_base": "1",
            "duree_max": "480",
            "nb_patients": "6",
            "taux_lits_libres": "10",
            "temps_hopital": "10",
            "vitesse_kmh": "60",
            "limite_temps": "2",
            "action": "resoudre",
        },
    )
    assert resp_m3_post.status_code == 200
    html_m3_post = resp_m3_post.get_data(as_text=True)
    assert "Relais Ambulances → Tournées actif" in html_m3_post
    assert "Erreur pendant la résolution" not in html_m3_post

    # 4. Revenir aux bases par défaut tout en gardant le bouton d'import M2 disponible
    resp_m3_def = client.get("/m3/?source=defaut")
    assert resp_m3_def.status_code == 200
    html_m3_def = resp_m3_def.get_data(as_text=True)
    assert 'id="btn-importer-m2"' in html_m3_def
    assert 'name="bases_source" value="defaut"' in html_m3_def
