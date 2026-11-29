"""M3 — Approche exacte (Gurobi) du VRP d'urgences, et comparaison avec OR-Tools.

Modèle PLNE (programmation linéaire en nombres entiers mixtes)
---------------------------------------------------------------
Noeud 0 = base ; noeuds 1..n = patients. Les ambulances sont identiques et partent de la même base.

Variables
    x[i,j] ∈ {0,1}  : une ambulance va directement de i à j
    y[i]   ∈ {0,1}  : le patient i est servi
    t[i]   ∈ [0, T] : heure d'arrivée chez le patient i (sert aussi d'ordre de passage : variante « temps » de MTZ)
    r[i]   ≥ 0      : retard du patient i au-delà de son délai cible

Objectif : min  Σ c[i,j] x[i,j]  +  Σ pénalité(i) · r[i]  +  P · Σ (1 − y[i])
           avec c[i,j] = trajet[i,j] + (temps de prise en charge si i est un patient)

Contraintes
    (1) Σ_j x[i,j] = y[i]        et   (2) Σ_j x[j,i] = y[i]          chaque patient servi une seule fois
    (3) Σ_j x[0,j] ≤ K                                              au plus K ambulances
    (4) t[j] ≥ trajet[0,j] · x[0,j]                                 premier patient d'une tournée
    (5) t[j] ≥ t[i] + service + trajet[i,j] − M·(1 − x[i,j])        propagation du temps + élimination des sous-tours
    (6) t[i] + (service + trajet[i,0]) · x[i,0] ≤ T                 durée maximale d'une tournée
    (7) r[i] ≥ t[i] − cible(i)                                      retard au-delà du délai cible
"""

import time

import gurobipy as gp
from gurobipy import GRB

from modules.m3_commun import (PENALITE_NON_SERVI, cible, construire_solution,
                               penalite, preparer_instance, resultat)
from modules.m3_tournees_amb import solve as solve_ortools


def solve_exact(data: dict, params: dict) -> dict:
    """Résout M3 à l'optimum avec Gurobi (petites instances : une dizaine de patients).

    Mêmes paramètres que `solve` d'OR-Tools ; `limite_temps` (60 s par défaut) borne la résolution.
    """
    t0 = time.perf_counter()
    params = params or {}
    inst = preparer_instance(data, params)
    if "erreur" in inst:
        return resultat("infaisable", 0, {"erreur": inst["erreur"]}, t0)
    noeuds, T, s = inst["noeuds"], inst["temps"], inst["service"]
    if not noeuds:
        return resultat("optimal", 0, {"routes": [], "non_servis": [], "ignores": inst["ignores"]}, t0)

    n = len(noeuds) + 1
    K, Tmax = inst["nb_amb"], inst["duree_max"]
    P = range(1, n)  # patients

    try:
        m = gp.Model("m3_vrp_exact")
        m.Params.OutputFlag = 0
        m.Params.MIPGap = 0.0   # « optimal » = vraiment optimal (instances de taille modeste)
        m.Params.TimeLimit = int(params.get("limite_temps", 60))

        x = m.addVars([(i, j) for i in range(n) for j in range(n) if i != j], vtype=GRB.BINARY, name="x")
        y = m.addVars(P, vtype=GRB.BINARY, name="y")
        t = m.addVars(P, lb=0, ub=Tmax, name="t")
        r = m.addVars(P, lb=0, name="r")

        cout = lambda i, j: T[i][j] + (s if i != 0 else 0)
        m.setObjective(
            gp.quicksum(cout(i, j) * x[i, j] for (i, j) in x.keys())
            + gp.quicksum(penalite(noeuds[i - 1]["urgence"]) * r[i] for i in P)
            + PENALITE_NON_SERVI * gp.quicksum(1 - y[i] for i in P),
            GRB.MINIMIZE)

        for i in P:
            m.addConstr(gp.quicksum(x[i, j] for j in range(n) if j != i) == y[i])          # (1)
            m.addConstr(gp.quicksum(x[j, i] for j in range(n) if j != i) == y[i])          # (2)
            m.addConstr(t[i] >= T[0][i] * x[0, i])                                         # (4)
            m.addConstr(t[i] + (s + T[i][0]) * x[i, 0] <= Tmax)                            # (6)
            m.addConstr(r[i] >= t[i] - cible(noeuds[i - 1]["urgence"]))                    # (7)
            for j in P:
                if i != j:
                    M = Tmax + s + T[i][j]
                    m.addConstr(t[j] >= t[i] + s + T[i][j] - M * (1 - x[i, j]))            # (5)
        m.addConstr(gp.quicksum(x[0, j] for j in P) <= K)                                  # (3)

        m.optimize()
    except gp.GurobiError as exc:
        return resultat("infaisable", 0, {"erreur": f"Erreur Gurobi : {exc}"}, t0)

    if m.SolCount == 0:
        return resultat("infaisable", 0, {"erreur": "Aucune solution trouvée par Gurobi"}, t0)

    # --- Extraction : on suit les arcs choisis depuis la base --------------
    suivant, departs = {}, []
    for (i, j), var in x.items():
        if var.X > 0.5:
            if i == 0:
                departs.append(j)
            else:
                suivant[i] = j
    routes_noeuds = []
    for premier in departs:
        seq, courant = [], premier
        while courant != 0:
            seq.append(courant)
            courant = suivant.get(courant, 0)
        routes_noeuds.append(seq)

    solution = construire_solution(inst, routes_noeuds)
    solution["exact"] = {"ecart_pct": round(100 * m.MIPGap, 4), "borne": round(m.ObjBound, 2),
                         "noeuds_explores": int(m.NodeCount)}
    statut = "optimal" if m.Status == GRB.OPTIMAL else "faisable"
    return resultat(statut, solution["cout"]["total"], solution, t0)


def comparer(data: dict, params: dict) -> dict:
    """Lance OR-Tools puis Gurobi sur la même instance et compare coût et temps de calcul."""
    heuristique = solve_ortools(data, params)
    exact = solve_exact(data, params)
    comparaison = {"heuristique": heuristique, "exact": exact, "ecart_cout_pct": None}
    if exact["statut"] in ("optimal", "faisable") and heuristique["statut"] != "infaisable" and exact["objectif"] > 0:
        comparaison["ecart_cout_pct"] = round(
            100 * (heuristique["objectif"] - exact["objectif"]) / exact["objectif"], 2)
    return comparaison