"""Tests de la re-planification : une nouvelle urgence arrive pendant que les ambulances sont en mission."""

from modules.m3_glouton import solve_glouton
from modules.m3_replanification import figer, simuler_urgence
from tests.test_m3_tournees_amb import _donnees

PARAMS = {"bases_ids": [1, 2], "par_base": 1, "nb_patients": 5, "limite_temps": 1}


def test_figer_conserve_les_missions_deja_parties():
    plan = solve_glouton(_donnees(), PARAMS)
    etats, figes, lits = figer(plan["solution"], appel=1)
    # à l'instant 1, chaque ambulance utilisée est déjà partie vers son premier patient (départ à l'instant 0)
    for r in plan["solution"]["routes"]:
        assert etats[r["ambulance"]]["arrets"][0]["patient_id"] == r["arrets"][0]["patient_id"]
        assert etats[r["ambulance"]]["libre"] >= 1
    assert sum(lits.values()) == len(figes)


def test_figer_apres_la_fin_des_tournees_toutes_les_ambulances_sont_libres():
    plan = solve_glouton(_donnees(), PARAMS)
    etats, figes, _ = figer(plan["solution"], appel=10_000)
    assert len(figes) == 5                      # toutes les missions sont déjà faites
    assert all(e["libre"] == 10_000 for e in etats.values())


def test_nouvelle_urgence_replanifiee():
    res = simuler_urgence(_donnees(), PARAMS, commune_id=3, gravite=1, appel=30)
    assert res["erreur"] is None
    avant, apres = res["avant"]["solution"], res["apres"]["solution"]

    # les missions déjà engagées ne changent pas
    avant_par_patient = {a["patient_id"]: a for r in avant["routes"] for a in r["arrets"]}
    for r in apres["routes"]:
        for a in r["arrets"]:
            if a["fige"]:
                b = avant_par_patient[a["patient_id"]]
                assert (a["arrivee_min"], a["arrivee_hopital_min"], a["hopital_id"]) == \
                       (b["arrivee_min"], b["arrivee_hopital_min"], b["hopital_id"])
            else:
                assert a["arrivee_min"] >= 30           # aucune nouvelle mission avant l'appel

    # chaque patient apparaît au plus une fois ; lits et durée maximale respectés
    ids = [a["patient_id"] for r in apres["routes"] for a in r["arrets"]]
    assert len(ids) == len(set(ids))
    assert len(ids) + len(apres["non_servis"]) == 6
    assert all(h["recus"] <= h["capacite"] for h in apres["hopitaux"])
    assert all(r["duree_min"] <= 480 for r in apres["routes"])

    # le délai de la nouvelle urgence se compte depuis son appel
    u = res["analyse"]["urgence"]
    assert u is not None and u["attente_min"] == u["arrivee_min"] - 30


def test_urgence_appelee_trop_tard_n_est_pas_servie():
    res = simuler_urgence(_donnees(), {**PARAMS, "duree_max": 120}, commune_id=3, gravite=1, appel=110)
    assert res["erreur"] is None
    assert res["analyse"]["urgence"] is None            # plus aucune ambulance ne peut être rentrée à temps