"""Tests de M3 sur un petit jeu de données synthétique (indépendant des CSV communs)."""

from modules.m3_tournees_amb import solve


def _donnees():
    communes = [
        {"id": 1, "nom": "A", "x": 10, "y": 10, "population": 5000},
        {"id": 2, "nom": "B", "x": 20, "y": 5, "population": 8000},
        {"id": 3, "nom": "C", "x": 5, "y": 25, "population": 3000},
        {"id": 4, "nom": "D", "x": 30, "y": 30, "population": 12000},
        {"id": 5, "nom": "E", "x": 15, "y": 18, "population": 4000},
    ]
    sites = [{"id": 1, "x": 12, "y": 12, "cout_fixe": 100, "type": "base_ambulance"}]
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