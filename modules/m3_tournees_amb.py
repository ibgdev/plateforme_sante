"""M3 — Tournées d'ambulances (VRP avec urgences).

v1 : plusieurs ambulances partant d'une même base, visite de chaque patient,
minimisation du temps total, durée maximale T par ambulance (OR-Tools).

Contrat commun : solve(data, params) -> {statut, objectif, solution, temps}.
Aucune dépendance au web : ce fichier ne connaît que les données et les paramètres.
"""

import time

import pandas as pd
from ortools.constraint_solver import pywrapcp, routing_enums_pb2

PENALITE_NON_SERVI = 100_000  # coût d'un patient non servi (très supérieur à tout trajet)


def _table(data, cle):
    """Retourne data[cle] sous forme de DataFrame (accepte DataFrame ou liste de dicts)."""
    return pd.DataFrame(data[cle]).copy()


def _coords_commune(communes, ref):
    """Coordonnées (x, y) d'une commune retrouvée par son id, sinon par son nom."""
    m = communes[communes["id"].astype(str) == str(ref)]
    if m.empty:
        m = communes[communes["nom"].astype(str) == str(ref)]
    if m.empty:
        return None
    ligne = m.iloc[0]
    return float(ligne["x"]), float(ligne["y"])


def _resultat(statut, objectif, solution, t0):
    return {
        "statut": statut,
        "objectif": float(objectif),
        "solution": solution,
        "temps": round(time.perf_counter() - t0, 3),
    }


def solve(data: dict, params: dict) -> dict:
    """Paramètres (tous optionnels) :
    nb_ambulances (3), duree_max (480 min), base_id (première base),
    nb_patients (15), vitesse_kmh (50), temps_service (10 min),
    limite_temps (5 s de recherche).
    """
    t0 = time.perf_counter()
    params = params or {}
    nb_amb = int(params.get("nb_ambulances", 3))
    duree_max = int(params.get("duree_max", 480))
    nb_patients = int(params.get("nb_patients", 15))
    vitesse = float(params.get("vitesse_kmh", 50))
    service = int(params.get("temps_service", 10))
    limite = int(params.get("limite_temps", 5))

    patients = _table(data, "patients")
    communes = _table(data, "communes")
    sites = _table(data, "sites_candidats")

    # --- Base de départ -------------------------------------------------
    bases = sites[sites["type"] == "base_ambulance"]
    if params.get("base_id") is not None:
        bases = bases[bases["id"].astype(str) == str(params["base_id"])]
    if bases.empty:
        return _resultat("infaisable", 0, {"erreur": "Aucune base d'ambulance trouvée"}, t0)
    base = bases.iloc[0]
    base_xy = (float(base["x"]), float(base["y"]))

    # --- Patients à transporter ----------------------------------------
    noeuds = []  # noeud 0 = base, puis les patients
    ignores = []
    for _, p in patients.head(nb_patients).iterrows():
        xy = _coords_commune(communes, p["commune"])
        if xy is None:
            ignores.append(p["id"])
            continue
        noeuds.append({"patient_id": p["id"], "x": xy[0], "y": xy[1],
                       "urgence": p.get("urgence")})

    if not noeuds:
        return _resultat("optimal", 0, {"routes": [], "non_servis": [], "ignores": ignores}, t0)

    points = [base_xy] + [(n["x"], n["y"]) for n in noeuds]
    n = len(points)

    # Distances (km) et temps de trajet (minutes entières) depuis les coordonnées
    dist = [[((a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2) ** 0.5 for b in points] for a in points]
    temps = [[round(d / vitesse * 60) for d in ligne] for ligne in dist]

    # --- Modèle OR-Tools -------------------------------------------------
    manager = pywrapcp.RoutingIndexManager(n, nb_amb, 0)
    routing = pywrapcp.RoutingModel(manager)

    def transit(i, j):
        a, b = manager.IndexToNode(i), manager.IndexToNode(j)
        return temps[a][b] + (service if a != 0 else 0)

    cb = routing.RegisterTransitCallback(transit)
    routing.SetArcCostEvaluatorOfAllVehicles(cb)
    routing.AddDimension(cb, 0, duree_max, True, "Temps")
    dim_temps = routing.GetDimensionOrDie("Temps")

    # Délai cible (min) et pénalité par minute de retard, selon la gravité
    # Hypothèse : urgence 1 = critique, 2 = urgent, 3 = normal
    CIBLES = {1: 30, 2: 60, 3: 120}
    PENALITES = {1: 50, 2: 10, 3: 2}
    for noeud in range(1, n):
        u = int(noeuds[noeud - 1]["urgence"] or 3)
        dim_temps.SetCumulVarSoftUpperBound(
            manager.NodeToIndex(noeud), CIBLES.get(u, 120), PENALITES.get(u, 2))

    # Un patient peut rester non servi (avec une très forte pénalité) -> évite l'infaisabilité totale
    for noeud in range(1, n):
        routing.AddDisjunction([manager.NodeToIndex(noeud)], PENALITE_NON_SERVI)

    recherche = pywrapcp.DefaultRoutingSearchParameters()
    recherche.first_solution_strategy = routing_enums_pb2.FirstSolutionStrategy.PATH_CHEAPEST_ARC
    recherche.local_search_metaheuristic = routing_enums_pb2.LocalSearchMetaheuristic.GUIDED_LOCAL_SEARCH
    recherche.time_limit.FromSeconds(limite)

    sol = routing.SolveWithParameters(recherche)
    if sol is None:
        return _resultat("infaisable", 0, {"erreur": "Aucune solution trouvée"}, t0)

    # --- Extraction ---------------------------------------------------
    routes, servis = [], set()
    for k in range(nb_amb):
        idx = routing.Start(k)
        arrets, km = [], 0.0
        prec = 0
        while not routing.IsEnd(idx):
            noeud = manager.IndexToNode(idx)
            if noeud != 0:
                info = noeuds[noeud - 1]
                servis.add(noeud)
                arrets.append({
                    "patient_id": info["patient_id"], "x": info["x"], "y": info["y"],
                    "urgence": info["urgence"], "arrivee_min": sol.Value(dim_temps.CumulVar(idx)),
                })
            km += dist[prec][noeud]
            prec = noeud
            idx = sol.Value(routing.NextVar(idx))
        km += dist[prec][0]
        duree = sol.Value(dim_temps.CumulVar(idx))
        if arrets:
            routes.append({"ambulance": k + 1, "arrets": arrets,
                           "duree_min": duree, "distance_km": round(km, 2)})

    non_servis = [noeuds[i - 1]["patient_id"] for i in range(1, n) if i not in servis]
    temps_total = sum(r["duree_min"] for r in routes)
    solution = {
        "base": {"id": base["id"], "x": base_xy[0], "y": base_xy[1]},
        "routes": routes,
        "non_servis": non_servis,
        "ignores": ignores,
        "temps_total_min": temps_total,
    }
    # OR-Tools est une heuristique : "faisable" (l'optimalité sera vérifiée avec Gurobi, v5)
    return _resultat("faisable", temps_total, solution, t0)
