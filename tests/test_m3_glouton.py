"""Tests de la règle de répartition simple (glouton) de M3."""

from modules.m3_glouton import solve_glouton
from tests.test_m3_tournees_amb import _donnees


def test_glouton_sert_tous_les_patients_quand_les_moyens_suffisent():
    res = solve_glouton(_donnees(), {"bases_ids": [1, 2], "par_base": 1})
    servis = sorted(a["patient_id"] for r in res["solution"]["routes"] for a in r["arrets"])
    assert servis == [1, 2, 3, 4, 5]
    assert res["statut"] == "faisable"


def test_glouton_respecte_duree_max_et_lits():
    res = solve_glouton(_donnees(), {"bases_ids": [1, 2], "par_base": 1, "duree_max": 120, "taux_lits_libres": 0.001})
    sol = res["solution"]
    assert all(r["duree_min"] <= 120 for r in sol["routes"])
    assert all(h["recus"] <= h["capacite"] for h in sol["hopitaux"])


def test_glouton_sert_le_plus_grave_quand_il_manque_de_lits():
    res = solve_glouton(_donnees(), {"bases_ids": [1, 2], "par_base": 1, "hopitaux_ids": [1],
                                     "taux_lits_libres": 0.001})
    servis = [a["patient_id"] for r in res["solution"]["routes"] for a in r["arrets"]]
    assert servis == [3]