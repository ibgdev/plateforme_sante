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
    hopitaux = [{"id": 1, "nom": "Hôpital 1", "x": 25, "y": 15, "nb_lits": 400, "nb_salles_operation": 5},
                {"id": 2, "nom": "Hôpital 2", "x": 8, "y": 22, "nb_lits": 600, "nb_salles_operation": 8}]
    return {"communes": communes, "sites_candidats": sites, "patients": patients, "hopitaux": hopitaux}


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


def test_chaque_patient_est_depose_a_un_hopital():
    res = solve(_donnees(), {"bases_ids": [1, 2], "par_base": 1, "limite_temps": 1})
    for r in res["solution"]["routes"]:
        for a in r["arrets"]:
            assert a["hopital_id"] in (1, 2)
            assert a["arrivee_hopital_min"] > a["arrivee_min"]       # le transport prend du temps
    recus = sum(h["recus"] for h in res["solution"]["hopitaux"])
    assert recus == 5


def test_le_plus_grave_est_servi_en_priorite_quand_il_manque_de_lits():
    # Un seul hôpital avec 1 lit libre pour 5 patients : le seul patient servi doit être le plus grave
    # (patient 3 : urgence 1 ; les autres sont urgence 2 ou 3).
    res = solve(_donnees(), {"bases_ids": [1, 2], "par_base": 1, "hopitaux_ids": [1],
                             "taux_lits_libres": 0.001, "limite_temps": 2})
    servis = [a["patient_id"] for r in res["solution"]["routes"] for a in r["arrets"]]
    assert servis == [3]
    assert res["solution"]["non_servis_par_gravite"] == {2: 2, 3: 2}


def test_capacite_des_hopitaux_respectee():
    # 0,1 % de 400 et 600 lits -> arrondi à 1 lit libre par hôpital (minimum) -> 2 patients au plus
    res = solve(_donnees(), {"bases_ids": [1, 2], "par_base": 1, "taux_lits_libres": 0.001, "limite_temps": 1})
    sol = res["solution"]
    for h in sol["hopitaux"]:
        assert h["recus"] <= h["capacite"]
    assert len(sol["non_servis"]) == 5 - sum(h["recus"] for h in sol["hopitaux"])
    assert len(sol["non_servis"]) >= 3


def test_charger_donnees_bascule_si_jeu_commun_incomplet(monkeypatch):
    """Si `data.loader.load_data()` renvoie un dictionnaire partiel, M3 bascule sur la démo."""
    import sys
    import types
    from modules.m3_donnees import CLES_REQUISES, charger_donnees

    faux_loader = types.ModuleType("data.loader")
    faux_loader.load_data = lambda: {"hopitaux": [{"id": "H1"}]}
    monkeypatch.setitem(sys.modules, "data.loader", faux_loader)

    donnees = charger_donnees()
    assert all(cle in donnees and len(donnees[cle]) > 0 for cle in CLES_REQUISES)