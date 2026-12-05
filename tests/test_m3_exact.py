"""Tests de l'approche exacte (Gurobi) de M3 — ignorés si gurobipy n'est pas installé."""

import pytest

pytest.importorskip("gurobipy")

from modules.m3_exact import comparer, solve_exact  # noqa: E402
from tests.test_m3_tournees_amb import _donnees  # noqa: E402


def test_exact_sert_tous_les_patients():
    res = solve_exact(_donnees(), {"nb_ambulances": 2, "limite_temps": 10})
    assert res["statut"] == "optimal"
    servis = [a["patient_id"] for r in res["solution"]["routes"] for a in r["arrets"]]
    assert sorted(servis) == [1, 2, 3, 4, 5]


def test_exact_au_moins_aussi_bon_qu_ortools():
    c = comparer(_donnees(), {"nb_ambulances": 2, "limite_temps": 2})
    assert c["exact"]["objectif"] <= c["heuristique"]["objectif"] + 1e-6
    assert c["ecart_cout_pct"] >= -1e-6


def test_exact_au_moins_aussi_bon_que_la_regle_simple():
    from modules.m3_glouton import solve_glouton
    params = {"bases_ids": [1, 2], "par_base": 1, "limite_temps": 10}
    assert solve_exact(_donnees(), params)["objectif"] <= solve_glouton(_donnees(), params)["objectif"] + 1e-6


def test_exact_sert_le_plus_grave_en_priorite():
    res = solve_exact(_donnees(), {"bases_ids": [1, 2], "par_base": 1, "hopitaux_ids": [1],
                                   "taux_lits_libres": 0.001, "limite_temps": 10})
    servis = [a["patient_id"] for r in res["solution"]["routes"] for a in r["arrets"]]
    assert servis == [3]


def test_exact_duree_max_trop_courte():
    res = solve_exact(_donnees(), {"nb_ambulances": 1, "duree_max": 10, "limite_temps": 5})
    assert len(res["solution"]["non_servis"]) > 0


def test_exact_multi_bases_au_moins_aussi_bon_qu_ortools():
    c = comparer(_donnees(), {"bases_ids": [1, 2], "par_base": 1, "limite_temps": 2})
    assert c["exact"]["statut"] == "optimal"
    assert c["exact"]["objectif"] <= c["heuristique"]["objectif"] + 1e-6
    assert {r["base_id"] for r in c["exact"]["solution"]["routes"]} <= {1, 2}