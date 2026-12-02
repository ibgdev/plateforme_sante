"""Tests de M3 sur un petit jeu de données synthétique (indépendant des CSV communs)."""

from modules.m3_commun import preparer_instance
from modules.m3_tournees_amb import solve


def _donnees():
    communes = [
        {"id": 1, "nom": "A", "x": 10, "y": 10, "population": 5000},
        {"id": 2, "nom": "B", "x": 20, "y": 5, "population": 8000},
        {"id": 3, "nom": "C", "x": 5, "y": 25, "population": 3000},
        {"id": 4, "nom": "D", "x": 30, "y": 30, "population": 12000},
        {"id": 5, "nom": "E", "x": 15, "y": 18, "population": 4000},
    ]
    sites = [{"id": 1, "x": 12, "y": 12, "cout_fixe": 100, "type": "base_ambulance"},
             {"id": 2, "x": 28, "y": 22, "cout_fixe": 100, "type": "base_ambulance"}]
    patients = [
        {"id": i, "commune": i, "service_requis": "urgences", "urgence": 1 + i % 3,
         "duree_soin": 20, "fenetre_debut": 0, "fenetre_fin": 480, "sexe": "F", "isolement": 0}
        for i in range(1, 6)
    ]
    return {"communes": communes, "sites_candidats": sites, "patients": patients}


def test_structure_du_resultat():
    res = solve(_donnees(), {"nb_ambulances": 2, "limite_temps": 1})
    assert set(res) == {"statut", "objectif", "solution", "temps"}
    assert res["statut"] in ("optimal", "faisable", "infaisable")
    assert isinstance(res["objectif"], float)
    assert isinstance(res["temps"], float)


def test_tous_les_patients_sont_servis():
    res = solve(_donnees(), {"nb_ambulances": 2, "limite_temps": 1})
    servis = [a["patient_id"] for r in res["solution"]["routes"] for a in r["arrets"]]
    assert sorted(servis) == [1, 2, 3, 4, 5]
    assert res["solution"]["non_servis"] == []


def test_duree_max_trop_courte():
    res = solve(_donnees(), {"nb_ambulances": 1, "duree_max": 10, "limite_temps": 1})
    assert len(res["solution"]["non_servis"]) > 0


def test_multi_bases():
    res = solve(_donnees(), {"bases_ids": [1, 2], "par_base": 1, "limite_temps": 1})
    sol = res["solution"]
    assert len(sol["bases"]) == 2 and sol["nb_ambulances"] == 2
    assert {r["base_id"] for r in sol["routes"]} <= {1, 2}
    assert sol["non_servis"] == []


def test_une_seule_base():
    res = solve(_donnees(), {"bases_ids": [2], "nb_ambulances": 2, "limite_temps": 1})
    assert {r["base_id"] for r in res["solution"]["routes"]} == {2}


def test_patients_de_la_meme_commune_ne_se_superposent_pas():
    data = _donnees()
    data["patients"][1]["commune"] = data["patients"][0]["commune"]   # deux patients, même commune
    inst = preparer_instance(data, {"nb_patients": 5})
    a, b = inst["noeuds"][0], inst["noeuds"][1]
    assert (a["x"], a["y"]) != (b["x"], b["y"])
    assert preparer_instance(data, {"nb_patients": 5})["noeuds"][0]["x"] == a["x"]   # reproductible