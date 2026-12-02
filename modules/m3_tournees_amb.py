"""M3 — Tournées d'ambulances (VRP avec urgences) : approche heuristique OR-Tools.

Plusieurs bases d'ambulances ; chaque ambulance part de sa base et y revient. Chaque patient est visité
(ou, à défaut, déclaré non servi) ; les urgences sont traitées en priorité grâce à des délais cibles
pénalisés selon la gravité. L'approche exacte (Gurobi) se trouve dans `modules/m3_exact.py`.

Contrat commun : solve(data, params) -> {statut, objectif, solution, temps}.
Aucune dépendance au web : ce fichier ne connaît que les données et les paramètres.
"""

import time

from ortools.constraint_solver import pywrapcp, routing_enums_pb2

from modules.m3_commun import (PENALITE_NON_SERVI, cible, construire_solution,
                               penalite, preparer_instance, resultat)


def solve(data: dict, params: dict) -> dict:
    """Paramètres (tous optionnels) : bases_ids, par_base (ou nb_ambulances), duree_max (480 min),
    nb_patients (15), vitesse_kmh (50), temps_service (10 min), limite_temps (5 s de recherche).
    """
    t0 = time.perf_counter()
    params = params or {}
    inst = preparer_instance(data, params)
    if "erreur" in inst:
        return resultat("infaisable", 0, {"erreur": inst["erreur"]}, t0)

    noeuds, temps, service = inst["noeuds"], inst["temps"], inst["service"]
    B, vehicules = inst["nb_bases"], inst["vehicules"]
    if not noeuds:
        return resultat("optimal", 0, {"routes": [], "non_servis": [], "ignores": inst["ignores"]}, t0)
    n = B + len(noeuds)

    # --- Modèle OR-Tools : chaque ambulance démarre et finit à sa base -------
    manager = pywrapcp.RoutingIndexManager(n, len(vehicules), vehicules, vehicules)
    routing = pywrapcp.RoutingModel(manager)

    def transit(i, j):
        a, b = manager.IndexToNode(i), manager.IndexToNode(j)
        return temps[a][b] + (service if a >= B else 0)

    cb = routing.RegisterTransitCallback(transit)
    routing.SetArcCostEvaluatorOfAllVehicles(cb)
    routing.AddDimension(cb, 0, inst["duree_max"], True, "Temps")
    dim_temps = routing.GetDimensionOrDie("Temps")

    # Délai cible selon la gravité : chaque minute de retard est pénalisée (50 / 10 / 2 par minute)
    for noeud in range(B, n):
        u = noeuds[noeud - B]["urgence"]
        dim_temps.SetCumulVarSoftUpperBound(manager.NodeToIndex(noeud), cible(u), penalite(u))

    # Un patient peut rester non servi (très forte pénalité) -> évite l'infaisabilité totale
    for noeud in range(B, n):
        routing.AddDisjunction([manager.NodeToIndex(noeud)], PENALITE_NON_SERVI)

    recherche = pywrapcp.DefaultRoutingSearchParameters()
    recherche.first_solution_strategy = routing_enums_pb2.FirstSolutionStrategy.PATH_CHEAPEST_ARC
    recherche.local_search_metaheuristic = routing_enums_pb2.LocalSearchMetaheuristic.GUIDED_LOCAL_SEARCH
    recherche.time_limit.FromSeconds(int(params.get("limite_temps", 5)))

    sol = routing.SolveWithParameters(recherche)
    if sol is None:
        return resultat("infaisable", 0, {"erreur": "Aucune solution trouvée"}, t0)

    # --- Extraction : (base, séquence de patients) de chaque ambulance ------
    routes_noeuds = []
    for k, depot in enumerate(vehicules):
        idx, seq = routing.Start(k), []
        while not routing.IsEnd(idx):
            noeud = manager.IndexToNode(idx)
            if noeud >= B:
                seq.append(noeud)
            idx = sol.Value(routing.NextVar(idx))
        routes_noeuds.append((depot, seq))

    solution = construire_solution(inst, routes_noeuds)
    # OR-Tools est une heuristique : "faisable" (l'optimalité est vérifiée avec Gurobi)
    return resultat("faisable", solution["cout"]["total"], solution, t0)