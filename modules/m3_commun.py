"""M3 — Éléments communs aux deux solveurs (OR-Tools et Gurobi).

Les deux approches partent exactement de la même instance (`preparer_instance`) et leurs
solutions sont évaluées par la même fonction (`construire_solution`) : la comparaison
heuristique / exact est donc équitable (même objectif, mêmes pénalités).

Objectif minimisé :
    temps total des tournées (trajets + prise en charge)
  + pénalité de retard par minute au-delà du délai cible de chaque patient (selon la gravité)
  + forte pénalité par patient non servi
"""

import time

import pandas as pd

PENALITE_NON_SERVI = 100_000   # coût d'un patient non servi (très supérieur à tout trajet)

# Hypothèse : urgence 1 = critique, 2 = urgent, 3 = normal (à valider avec l'équipe)
CIBLES = {1: 30, 2: 60, 3: 120}      # délai cible (min) avant l'arrivée de l'ambulance
PENALITES = {1: 50, 2: 10, 3: 2}     # pénalité par minute de retard au-delà du délai cible


def urgence(valeur):
    """Niveau de gravité 1, 2 ou 3 (3 par défaut si la valeur est absente ou invalide)."""
    try:
        return int(valeur)
    except (TypeError, ValueError):
        return 3


def cible(u):
    return CIBLES.get(u, CIBLES[3])


def penalite(u):
    return PENALITES.get(u, PENALITES[3])


def resultat(statut, objectif, solution, t0):
    """Dictionnaire de retour conforme au contrat commun solve(data, params)."""
    return {
        "statut": statut,
        "objectif": float(objectif),
        "solution": solution,
        "temps": round(time.perf_counter() - t0, 3),
    }


def _table(data, cle):
    """data[cle] sous forme de DataFrame (accepte DataFrame ou liste de dicts)."""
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


def preparer_instance(data, params):
    """Construit l'instance (base, patients, matrices de distances et de temps).

    Paramètres (tous optionnels) : nb_ambulances (3), duree_max (480 min), base_id (première base),
    nb_patients (15), vitesse_kmh (50), temps_service (10 min).
    Retourne un dictionnaire, ou {"erreur": ...} si l'instance est impossible à construire.
    """
    params = params or {}
    patients = _table(data, "patients")
    communes = _table(data, "communes")
    sites = _table(data, "sites_candidats")

    bases = sites[sites["type"] == "base_ambulance"]
    if params.get("base_id") is not None:
        bases = bases[bases["id"].astype(str) == str(params["base_id"])]
    if bases.empty:
        return {"erreur": "Aucune base d'ambulance trouvée"}
    base = bases.iloc[0]
    base_xy = (float(base["x"]), float(base["y"]))

    noeuds, ignores = [], []   # noeud 0 = base ; noeuds[k] <-> noeud k + 1
    for _, p in patients.head(int(params.get("nb_patients", 15))).iterrows():
        xy = _coords_commune(communes, p["commune"])
        if xy is None:
            ignores.append(p["id"])
            continue
        noeuds.append({"patient_id": p["id"], "x": xy[0], "y": xy[1],
                       "urgence": urgence(p.get("urgence"))})

    vitesse = float(params.get("vitesse_kmh", 50))
    points = [base_xy] + [(n["x"], n["y"]) for n in noeuds]
    dist = [[((a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2) ** 0.5 for b in points] for a in points]
    temps = [[round(d / vitesse * 60) for d in ligne] for ligne in dist]

    return {
        "base": {"id": base["id"], "x": base_xy[0], "y": base_xy[1]},
        "noeuds": noeuds,
        "ignores": ignores,
        "dist": dist,                      # km
        "temps": temps,                    # minutes entières
        "nb_amb": int(params.get("nb_ambulances", 3)),
        "duree_max": int(params.get("duree_max", 480)),
        "service": max(1, int(params.get("temps_service", 10))),  # >= 1 min (élimine les sous-tours)
    }


def construire_solution(inst, routes_noeuds):
    """Évalue des tournées et construit le dictionnaire `solution`.

    routes_noeuds : liste de tournées, chacune = liste de numéros de noeuds (1..n) dans l'ordre de passage.
    Les heures d'arrivée sont recalculées au plus tôt (départ de la base à l'instant 0).
    """
    temps, dist, noeuds, service = inst["temps"], inst["dist"], inst["noeuds"], inst["service"]
    routes, servis = [], set()
    duree_totale, penalites_retard = 0, 0

    for k, seq in enumerate(routes_noeuds):
        if not seq:
            continue
        t, prec, km, arrets = 0, 0, 0.0, []
        for nd in seq:
            t += (service if prec != 0 else 0) + temps[prec][nd]
            info = noeuds[nd - 1]
            servis.add(nd)
            km += dist[prec][nd]
            penalites_retard += max(0, t - cible(info["urgence"])) * penalite(info["urgence"])
            arrets.append({"patient_id": info["patient_id"], "x": info["x"], "y": info["y"],
                           "urgence": info["urgence"], "arrivee_min": t})
            prec = nd
        duree = t + service + temps[prec][0]
        km += dist[prec][0]
        duree_totale += duree
        routes.append({"ambulance": k + 1, "arrets": arrets, "duree_min": duree,
                       "distance_km": round(km, 2)})

    non_servis = [noeuds[i - 1]["patient_id"] for i in range(1, len(noeuds) + 1) if i not in servis]
    cout_non_servis = PENALITE_NON_SERVI * len(non_servis)
    return {
        "base": inst["base"],
        "routes": routes,
        "non_servis": non_servis,
        "ignores": inst["ignores"],
        "temps_total_min": duree_totale,
        "cout": {"deplacement": duree_totale, "retards": penalites_retard,
                 "non_servis": cout_non_servis,
                 "total": duree_totale + penalites_retard + cout_non_servis},
    }