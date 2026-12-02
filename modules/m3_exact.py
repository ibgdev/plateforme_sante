"""M3 — Approche exacte (Gurobi) du VRP d'urgences multi-bases, et comparaison avec OR-Tools.

Modèle PLNE (programmation linéaire en nombres entiers mixtes)
---------------------------------------------------------------
Noeuds 0..B-1 = bases ; noeuds B..n-1 = patients. cap[b] = nombre d'ambulances de la base b.

Variables
    x[i,j] ∈ {0,1}  : une ambulance va directement de i à j (pas d'arc base -> base)
    y[i]   ∈ {0,1}  : le patient i est servi
    w[i,b] ∈ {0,1}  : le patient i est servi par une ambulance de la base b (étiquette de tournée)
    t[i]   ∈ [0, T] : heure d'arrivée chez le patient i (sert aussi d'ordre de passage : variante « temps » de MTZ)
    r[i]   ≥ 0      : retard du patient i au-delà de son délai cible

Objectif : min  Σ c[i,j] x[i,j]  +  Σ pénalité(i) · r[i]  +  P · Σ (1 − y[i])
           avec c[i,j] = trajet[i,j] + (temps de prise en charge si i est un patient)

Contraintes
    (1) Σ_j x[i,j] = y[i]   et   (2) Σ_j x[j,i] = y[i]               chaque patient servi une seule fois
    (3) Σ_j x[b,j] ≤ cap[b]                                          ambulances disponibles à chaque base
    (4) t[j] ≥ trajet[b,j] · x[b,j]                                  premier patient d'une tournée
    (5) t[j] ≥ t[i] + service + trajet[i,j] − M·(1 − x[i,j])         propagation du temps + élimination des sous-tours
    (6) t[i] + (service + trajet[i,b]) · x[i,b] ≤ T                  durée maximale d'une tournée
    (7) r[i] ≥ t[i] − cible(i)                                       retard au-delà du délai cible
    (8) Σ_b w[i,b] = y[i] ;  x[b,i] ≤ w[i,b] ;  x[i,b] ≤ w[i,b]      une tournée part de sa base et y revient
    (9) |w[i,b] − w[j,b]| ≤ 1 − x[i,j]                               tous les patients d'une tournée ont la même base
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

    B = inst["nb_bases"]
    n = B + len(noeuds)
    Tmax = inst["duree_max"]
    D, P = range(B), range(B, n)
    cap = [inst["vehicules"].count(b) for b in D]

    try:
        m = gp.Model("m3_vrp_exact")
        m.Params.OutputFlag = 0
        m.Params.MIPGap = 0.0   # « optimal » = vraiment optimal (instances de taille modeste)
        m.Params.TimeLimit = int(params.get("limite_temps", 60))

        arcs = [(i, j) for i in range(n) for j in range(n) if i != j and not (i < B and j < B)]
        x = m.addVars(arcs, vtype=GRB.BINARY, name="x")
        y = m.addVars(P, vtype=GRB.BINARY, name="y")
        w = m.addVars([(i, b) for i in P for b in D], vtype=GRB.BINARY, name="w")
        t = m.addVars(P, lb=0, ub=Tmax, name="t")
        r = m.addVars(P, lb=0, name="r")

        cout = lambda i, j: T[i][j] + (s if i >= B else 0)
        m.setObjective(
            gp.quicksum(cout(i, j) * x[i, j] for (i, j) in arcs)
            + gp.quicksum(penalite(noeuds[i - B]["urgence"]) * r[i] for i in P)
            + PENALITE_NON_SERVI * gp.quicksum(1 - y[i] for i in P),
            GRB.MINIMIZE)

        for i in P:
            m.addConstr(gp.quicksum(x[i, j] for j in range(n) if j != i) == y[i])            # (1)
            m.addConstr(gp.quicksum(x[j, i] for j in range(n) if j != i) == y[i])            # (2)
            m.addConstr(r[i] >= t[i] - cible(noeuds[i - B]["urgence"]))                      # (7)
            m.addConstr(gp.quicksum(w[i, b] for b in D) == y[i])                             # (8)
            for b in D:
                m.addConstr(t[i] >= T[b][i] * x[b, i])                                       # (4)
                m.addConstr(t[i] + (s + T[i][b]) * x[i, b] <= Tmax)                          # (6)
                m.addConstr(x[b, i] <= w[i, b])                                              # (8)
                m.addConstr(x[i, b] <= w[i, b])                                              # (8)
            for j in P:
                if i != j:
                    M = Tmax + s + T[i][j]
                    m.addConstr(t[j] >= t[i] + s + T[i][j] - M * (1 - x[i, j]))              # (5)
                    for b in D:
                        m.addConstr(w[i, b] - w[j, b] <= 1 - x[i, j])                        # (9)
                        m.addConstr(w[j, b] - w[i, b] <= 1 - x[i, j])                        # (9)
        for b in D:
            m.addConstr(gp.quicksum(x[b, j] for j in P) <= cap[b])                           # (3)

        m.optimize()
    except gp.GurobiError as exc:
        return resultat("infaisable", 0, {"erreur": f"Erreur Gurobi : {exc}"}, t0)

    if m.SolCount == 0:
        return resultat("infaisable", 0, {"erreur": "Aucune solution trouvée par Gurobi"}, t0)

    # --- Extraction : on suit les arcs choisis depuis chaque base ----------
    suivant, departs = {}, []
    for (i, j), var in x.items():
        if var.X > 0.5:
            if i < B:
                departs.append((i, j))
            else:
                suivant[i] = j
    routes_noeuds = []
    for base, premier in departs:
        seq, courant = [], premier
        while courant >= B:
            seq.append(courant)
            courant = suivant[courant]
        routes_noeuds.append((base, seq))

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