"""Tests des données de la simulation animée de la carte (sans navigateur)."""

from modules.m3_glouton import solve_glouton
from modules.m3_simulation import PANNEAU_HTML, construire_trajets, script_simulation
from tests.test_m3_tournees_amb import _donnees

PARAMS = {"bases_ids": [1, 2], "par_base": 1, "nb_patients": 5}


def test_trajectoires_coherentes():
    sol = solve_glouton(_donnees(), PARAMS)["solution"]
    couleurs = {r["ambulance"]: "#123456" for r in sol["routes"]}
    trajets = construire_trajets(sol, couleurs)
    assert len(trajets) == len(sol["routes"])
    for t in trajets:
        temps = [p[0] for p in t["points"]]
        assert temps == sorted(temps)                                   # le temps ne recule jamais
        assert t["points"][0][3] == "attente" and t["points"][0][0] == 0   # départ de la base à l'instant 0
        assert t["points"][-1][3] == "retour" and t["points"][-1][0] == t["duree"]
        # base, puis 4 points clés par mission (approche, soins, transport, dépose), puis retour
        modes = [p[3] for p in t["points"]]
        assert modes.count("soins") == modes.count("transport") == modes.count("depose")


def test_ambulance_detournee_depuis_sa_position_estimee():
    """Une ambulance qui rentrait à sa base à l'instant de l'appel repart de sa position estimée."""
    sol = {"service": 10, "temps_hopital": 10, "bases": [{"id": 1, "x": 0.0, "y": 0.0}],
           "routes": [{"ambulance": 1, "base_id": 1, "duree_min": 120, "arrets": [
               {"patient_id": 1, "x": 10.0, "y": 0.0, "arrivee_min": 12, "hopital_id": 1, "hopital_x": 20.0, "hopital_y": 0.0,
                "arrivee_hopital_min": 40, "fige": True},
               {"patient_id": 2, "x": 5.0, "y": 5.0, "arrivee_min": 80, "hopital_id": 1, "hopital_x": 20.0, "hopital_y": 0.0,
                "arrivee_hopital_min": 100, "fige": False}]}]}
    extras = {"appel": 60, "positions": {1: {"x": 8.0, "y": 0.0, "libre": 60}}}
    pts = construire_trajets(sol, {1: "#000"}, extras)[0]["points"]
    detour = [p for p in pts if p[3] == "retour" and p[0] == 60]
    assert detour and detour[0][1:3] == [0.0, 8.0]                      # position estimée à l'appel
    assert [p[0] for p in pts] == sorted(p[0] for p in pts)


def test_le_javascript_survit_au_rendu_jinja_de_folium():
    # Folium rend ses éléments avec Jinja : le script et le panneau ne doivent contenir aucun marqueur Jinja
    js = script_simulation({"carte": "map_x", "ambulances": [], "patients": {}, "apparitions": []})
    for motif in ("{{", "{%", "{#"):
        assert motif not in js and motif not in PANNEAU_HTML