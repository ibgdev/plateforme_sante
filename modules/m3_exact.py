"""M3 — Approche exacte (Gurobi) du VRP d'urgences multi-bases avec livraison à l'hôpital, et comparaison.

Modèle PLNE (programmation linéaire en nombres entiers mixtes)
---------------------------------------------------------------
Points 0..B-1 = bases ; B..n-1 = patients ; hôpitaux numérotés h = 0..H-1.
cap[b] = ambulances de la base b ; lits[h] = lits libres de l'hôpital h.
Une tournée : base -> patient -> hôpital -> patient -> ... -> base (un seul patient transporté à la fois).

Variables
    x[i,j] ∈ {0,1}  : après avoir déposé le patient i, l'ambulance va chez j (patient ou base) ; x[b,j] : départ de la base b
    y[i]   ∈ {0,1}  : le patient i est servi
    z[i,h] ∈ {0,1}  : le patient i est déposé à l'hôpital h
    w[i,b] ∈ {0,1}  : le patient i est servi par une ambulance de la base b (étiquette de tournée)
    t[i]   ∈ [0, T] : heure d'arrivée chez le patient i (sert aussi d'ordre de passage : variante « temps » de MTZ)
    r[i]   ≥ 0      : retard d'arrivée chez i au-delà de son délai cible
    u[i,j,h] ≥ 0    : linéarisation de x[i,j] · z[i,h]

Durées : a[i,h] = service + trajet(i -> h) + dépose ; la suite du trajet part de l'hôpital h vers j : trajet(h -> j).

Objectif : min  Σ_{b,j} trajet(b,j) x[b,j]  +  Σ_{i,h} a[i,h] z[i,h]  +  Σ_{i,j,h} trajet(h,j) u[i,j,h]
                +  Σ pénalité(i) r[i]  +  Σ P(i) (1 − y[i])   avec P(i) selon la gravité du patient i

Contraintes
    (1) Σ_j x[i,j] = y[i]   (2) Σ_j x[j,i] = y[i]      chaque patient servi une seule fois
    (3) Σ_j x[b,j] ≤ cap[b]                            ambulances disponibles à chaque base
    (4) Σ_h z[i,h] = y[i]   (5) Σ_i z[i,h] ≤ lits[h]    un hôpital par patient servi, lits libres limités
    (6) u[i,j,h] ≥ x[i,j] + z[i,h] − 1                 linéarisation
    (7) t[j] ≥ trajet(b,j) · x[b,j]                    premier patient d'une tournée
    (8) t[j] ≥ t[i] + a[i,h] + trajet(h,j) − M·(2 − x[i,j] − z[i,h])      propagation du temps + sous-tours
    (9) t[i] + (a[i,h] + trajet(h,b))·(x[i,b] + z[i,h] − 1) ≤ T           durée maximale d'une tournée
   (10) r[i] ≥ t[i] − cible(i)                         retard au-delà du délai cible
   (11) x[b,i] ≤ w[i,b], x[i,b] ≤ w[i,b], Σ_b w[i,b] = y[i], |w[i,b] − w[j,b]| ≤ 1 − x[i,j]   même base de départ et d'arrivée
"""

import time

import gurobipy as gp
from gurobipy import GRB

from modules.m3_commun import (cible, construire_solution, penalite, penalite_non_servi,
                               preparer_instance, resultat)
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
    noeuds, hopitaux, T = inst["noeuds"], inst["hopitaux"], inst["temps"]
    if not noeuds:
        return resultat("optimal", 0, {"routes": [], "non_servis": [], "ignores": inst["ignores"]}, t0)

    s, s_h, Hd = inst["service"], inst["temps_hopital"], inst["debut_hop"]
    B = inst["nb_bases"]
    n = B + len(noeuds)
    Tmax = inst["duree_max"]
    D, P, HH = range(B), range(B, n), range(len(hopitaux))
    cap = [inst["vehicules"].count(b) for b in D]
    a = {(i, h): s + T[i][Hd + h] + s_h for i in P for h in HH}   # prise en charge + transport + dépose

    try:
        m = gp.Model("m3_vrp_exact")
        m.Params.OutputFlag = 0
        m.Params.MIPGap = 0.0   # « optimal » = vraiment optimal (instances de taille modeste)
        m.Params.TimeLimit = int(params.get("limite_temps", 60))

        arcs = [(i, j) for i in range(n) for j in range(n) if i != j and not (i < B and j < B)]
        arcs_pat = [(i, j) for (i, j) in arcs if i >= B]           # arcs partant d'un patient (après dépose)
        x = m.addVars(arcs, vtype=GRB.BINARY, name="x")
        y = m.addVars(P, vtype=GRB.BINARY, name="y")
        z = m.addVars([(i, h) for i in P for h in HH], vtype=GRB.BINARY, name="z")
        u = m.addVars([(i, j, h) for (i, j) in arcs_pat for h in HH], lb=0, name="u")
        t = m.addVars(P, lb=0, ub=Tmax, name="t")
        r = m.addVars(P, lb=0, name="r")
        if B > 1:
            w = m.addVars([(i, b) for i in P for b in D], vtype=GRB.BINARY, name="w")

        m.setObjective(
            gp.quicksum(T[b][j] * x[b, j] for b in D for j in P)
            + gp.quicksum(a[i, h] * z[i, h] for i in P for h in HH)
            + gp.quicksum(T[Hd + h][j] * u[i, j, h] for (i, j) in arcs_pat for h in HH)
            + gp.quicksum(penalite(noeuds[i - B]["urgence"], params) * r[i] for i in P)
            + gp.quicksum(penalite_non_servi(noeuds[i - B]["urgence"], params) * (1 - y[i]) for i in P),
            GRB.MINIMIZE)

        for i in P:
            m.addConstr(gp.quicksum(x[i, j] for j in range(n) if j != i) == y[i])            # (1)
            m.addConstr(gp.quicksum(x[j, i] for j in range(n) if j != i) == y[i])            # (2)
            m.addConstr(gp.quicksum(z[i, h] for h in HH) == y[i])                            # (4)
            m.addConstr(t[i] >= noeuds[i - B]["appel"])                                      # arrivée après l'appel
            m.addConstr(r[i] >= t[i] - cible(noeuds[i - B]["urgence"], params))              # (10)
            for b in D:
                m.addConstr(t[i] >= T[b][i] * x[b, i])                                       # (7)
            for j in [jj for (ii, jj) in arcs_pat if ii == i]:
                for h in HH:
                    m.addConstr(u[i, j, h] >= x[i, j] + z[i, h] - 1)                         # (6)
                    if j >= B:                                                               # patient suivant
                        M = Tmax + a[i, h] + T[Hd + h][j]
                        m.addConstr(t[j] >= t[i] + a[i, h] + T[Hd + h][j] - M * (2 - x[i, j] - z[i, h]))   # (8)
                    else:                                                                    # retour à la base j
                        fin = a[i, h] + T[Hd + h][j]
                        m.addConstr(t[i] + fin * (x[i, j] + z[i, h] - 1) <= Tmax)            # (9)
        for h in HH:
            m.addConstr(gp.quicksum(z[i, h] for i in P) <= hopitaux[h]["capacite"])          # (5)
        for b in D:
            m.addConstr(gp.quicksum(x[b, j] for j in P) <= cap[b])                           # (3)
        if B > 1:
            for i in P:
                m.addConstr(gp.quicksum(w[i, b] for b in D) == y[i])                         # (11)
                for b in D:
                    m.addConstr(x[b, i] <= w[i, b])
                    m.addConstr(x[i, b] <= w[i, b])
                    for j in P:
                        if i != j:
                            m.addConstr(w[i, b] - w[j, b] <= 1 - x[i, j])
                            m.addConstr(w[j, b] - w[i, b] <= 1 - x[i, j])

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
    choix = {i: max(HH, key=lambda h: z[i, h].X) for i in P if y[i].X > 0.5}
    routes_noeuds = []
    for base, premier in departs:
        seq, courant = [], premier
        while courant >= B:
            seq.append((courant, choix[courant]))
            courant = suivant[courant]
        routes_noeuds.append((base, seq))

    solution = construire_solution(inst, routes_noeuds, params)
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
