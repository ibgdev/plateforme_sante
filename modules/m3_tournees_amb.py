"""M3 — Tournées d'ambulances (VRP avec urgences et livraison à l'hôpital) : approche heuristique OR-Tools.

Plusieurs bases d'ambulances ; chaque ambulance part de sa base, prend en charge un patient, le dépose à un
hôpital choisi par le solveur (lits libres limités), puis passe au patient suivant ou rentre à la base. Les
urgences sont traitées en priorité grâce à des délais cibles pénalisés selon la gravité. L'approche exacte
(Gurobi) se trouve dans `modules/m3_exact.py`.

Modélisation : un noeud « mission » par couple (patient, hôpital). Une mission représente tout le trajet
patient -> hôpital ; au plus une mission par patient est choisie (disjonction), ce qui choisit l'hôpital.

Re-planification : si l'instance contient des positions de départ (`inst["departs"]`), chaque ambulance repart de
sa position actuelle à l'heure où elle redevient disponible (voir m3_replanification.py).

Contrat commun : solve(data, params) -> {statut, objectif, solution, temps}.
Aucune dépendance au web : ce fichier ne connaît que les données et les paramètres.
"""

import time

from ortools.constraint_solver import pywrapcp, routing_enums_pb2

from modules.m3_commun import (cible, construire_solution, penalite, penalite_non_servi,
                               preparer_instance, resultat)


def solve(data: dict, params: dict) -> dict:
    """Paramètres (tous optionnels) : bases_ids, par_base (ou nb_ambulances), hopitaux_ids,
    taux_lits_libres (0.05), duree_max (480 min), nb_patients (15), vitesse_kmh (50),
    temps_service (10 min), temps_hopital (10 min), limite_temps (5 s de recherche).
    """
    t0 = time.perf_counter()
    params = params or {}
    inst = preparer_instance(data, params)
    if "erreur" in inst:
        return resultat("infaisable", 0, {"erreur": inst["erreur"]}, t0)

    noeuds, hopitaux, temps = inst["noeuds"], inst["hopitaux"], inst["temps"]
    s, s_h, Hd = inst["service"], inst["temps_hopital"], inst["debut_hop"]
    B, vehicules = inst["nb_bases"], inst["vehicules"]
    n, H = len(noeuds), len(hopitaux)
    if not noeuds:
        return resultat("optimal", 0, {"routes": [], "non_servis": [], "ignores": inst["ignores"]}, t0)

    dyn, departs = inst["dynamique"], inst["departs"]
    Sx = B + n * H                  # premier noeud « position de départ » (re-planification uniquement)
    N = Sx + (len(vehicules) if dyn else 0)
    # noeuds OR-Tools : les bases (arrivées), un noeud « mission » par couple (patient, hôpital),
    # puis, en re-planification, un noeud de départ par ambulance (sa position actuelle)

    def point_patient(m):          # numéro du patient (dans les matrices) d'un noeud mission
        return B + (m - B) // H

    def duree_transit(a, b):
        """Temps écoulé entre l'arrivée au noeud a et l'arrivée au noeud b."""
        if b >= Sx:                                         # un noeud de départ n'est jamais une destination
            return 0
        if a < B or a >= Sx:                                # départ de la base ou de la position actuelle
            origine = a if a < B else departs[a - Sx]["pos"]
            return temps[origine][point_patient(b)] if b >= B else 0
        pa, ha = point_patient(a), Hd + (a - B) % H
        mission = s + temps[pa][ha] + s_h                   # prise en charge + transport + dépose
        suite = temps[ha][point_patient(b)] if b >= B else temps[ha][b]
        return mission + suite

    matrice = [[duree_transit(a, b) for b in range(N)] for a in range(N)]

    # --- Modèle OR-Tools : chaque ambulance démarre et finit à sa base -------
    departs_noeuds = [Sx + k for k in range(len(vehicules))] if dyn else vehicules
    manager = pywrapcp.RoutingIndexManager(N, len(vehicules), departs_noeuds, vehicules)
    routing = pywrapcp.RoutingModel(manager)

    cb = routing.RegisterTransitCallback(
        lambda i, j: matrice[manager.IndexToNode(i)][manager.IndexToNode(j)])
    routing.SetArcCostEvaluatorOfAllVehicles(cb)
    routing.AddDimension(cb, inst["duree_max"], inst["duree_max"], not dyn, "Temps")    # le slack permet d'attendre un appel futur
    dim_temps = routing.GetDimensionOrDie("Temps")
    if dyn:
        for k, dep in enumerate(departs):
            dim_temps.CumulVar(routing.Start(k)).SetRange(dep["libre"], dep["libre"])

    # Délai cible d'arrivée chez le patient selon la gravité (50 / 10 / 2 par minute de retard), compté depuis l'appel
    for m in range(B, Sx):
        patient = noeuds[(m - B) // H]
        dim_temps.CumulVar(manager.NodeToIndex(m)).SetMin(patient["appel"])
        dim_temps.SetCumulVarSoftUpperBound(manager.NodeToIndex(m), patient["appel"] + cible(patient["urgence"], params),
                                            penalite(patient["urgence"], params))

    # Au plus une mission (= un hôpital) par patient ; aucune -> patient non servi (pénalité d'autant plus forte
    # que le patient est grave : en cas de manque de lits ou de temps, on sacrifie d'abord les moins graves)
    for i in range(n):
        alternatives = [manager.NodeToIndex(B + i * H + h) for h in range(H)]
        routing.AddDisjunction(alternatives, penalite_non_servi(noeuds[i]["urgence"], params), 1)

    # Lits libres : nombre limité de patients par hôpital
    for h, hop in enumerate(hopitaux):
        if hop["capacite"] < n:
            actifs = [routing.ActiveVar(manager.NodeToIndex(B + i * H + h)) for i in range(n)]
            routing.solver().Add(sum(actifs) <= hop["capacite"])

    recherche = pywrapcp.DefaultRoutingSearchParameters()
    recherche.first_solution_strategy = routing_enums_pb2.FirstSolutionStrategy.PATH_CHEAPEST_ARC
    recherche.local_search_metaheuristic = routing_enums_pb2.LocalSearchMetaheuristic.GUIDED_LOCAL_SEARCH
    recherche.time_limit.FromSeconds(int(params.get("limite_temps", 5)))

    sol = routing.SolveWithParameters(recherche)
    if sol is None:
        return resultat("infaisable", 0, {"erreur": "Aucune solution trouvée"}, t0)

    # --- Extraction : (base, [(point du patient, hôpital), ...]) de chaque ambulance --------
    routes_noeuds = []
    for k, depot in enumerate(vehicules):
        idx, seq = routing.Start(k), []
        while not routing.IsEnd(idx):
            m = manager.IndexToNode(idx)
            if B <= m < Sx:                    # noeud « mission » (ni base, ni position de départ)
                seq.append((point_patient(m), (m - B) % H))
            idx = sol.Value(routing.NextVar(idx))
        routes_noeuds.append((depot, seq))

    solution = construire_solution(inst, routes_noeuds, params)
    # OR-Tools est une heuristique : "faisable" (l'optimalité est vérifiée avec Gurobi)
    return resultat("faisable", solution["cout"]["total"], solution, t0)
