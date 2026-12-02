"""M3 — Éléments communs aux deux solveurs (OR-Tools et Gurobi).

Les deux approches partent exactement de la même instance (`preparer_instance`) et leurs
solutions sont évaluées par la même fonction (`construire_solution`) : la comparaison
heuristique / exact est donc équitable (même objectif, mêmes pénalités).

Instance multi-bases : plusieurs bases d'ambulances (issues de M2), chaque ambulance part de sa base
et y revient. Numérotation des noeuds : 0..B-1 = bases, B..B+n-1 = patients.

Objectif minimisé :
    temps total des tournées (trajets + prise en charge)
  + pénalité de retard par minute au-delà du délai cible de chaque patient (selon la gravité)
  + forte pénalité par patient non servi
"""

import math
import random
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


def _position_patient(p, xy_commune, dispersion_km):
    """Position du patient : ses propres coordonnées si le jeu de données en fournit, sinon un décalage
    reproductible autour du centre de sa commune (pour que deux patients d'une même commune n'aient pas
    exactement la même adresse)."""
    if "x" in p.index and "y" in p.index and pd.notna(p["x"]) and pd.notna(p["y"]):
        return float(p["x"]), float(p["y"])
    if dispersion_km <= 0:
        return xy_commune
    rng = random.Random(f"m3-patient-{p['id']}")   # graine propre au patient : résultat toujours identique
    angle = rng.uniform(0, 2 * math.pi)
    rayon = dispersion_km * math.sqrt(rng.random())
    return xy_commune[0] + rayon * math.cos(angle), xy_commune[1] + rayon * math.sin(angle)


def preparer_instance(data, params):
    """Construit l'instance (bases, ambulances, patients, matrices de distances et de temps).

    Paramètres (tous optionnels) :
      bases_ids (toutes les bases d'ambulances) ou base_id (une seule base),
      par_base (ambulances par base) ou, à défaut, nb_ambulances (3, réparties à tour de rôle sur les bases),
      duree_max (480 min), nb_patients (15), vitesse_kmh (50), temps_service (10 min),
      dispersion_km (3 km : rayon autour de la commune où se trouve le patient).
    Retourne un dictionnaire, ou {"erreur": ...} si l'instance est impossible à construire.
    """
    params = params or {}
    patients = _table(data, "patients")
    communes = _table(data, "communes")
    sites = _table(data, "sites_candidats")

    # --- Bases ---------------------------------------------------------
    bases = sites[sites["type"] == "base_ambulance"]
    if params.get("bases_ids"):
        voulues = [str(i) for i in params["bases_ids"]]
        bases = bases[bases["id"].astype(str).isin(voulues)]
    elif params.get("base_id") is not None:
        bases = bases[bases["id"].astype(str) == str(params["base_id"])]
    if bases.empty:
        return {"erreur": "Aucune base d'ambulance trouvée"}
    liste_bases = [{"id": b["id"], "x": float(b["x"]), "y": float(b["y"])} for _, b in bases.iterrows()]
    nb_bases = len(liste_bases)

    # --- Ambulances : vehicules[k] = numéro de la base de l'ambulance k --------
    if params.get("par_base") is not None:
        par = max(1, int(params["par_base"]))
        vehicules = [b for b in range(nb_bases) for _ in range(par)]
    else:
        vehicules = [k % nb_bases for k in range(max(1, int(params.get("nb_ambulances", 3))))]

    # Une base sans ambulance ne sert à rien : on ne garde que celles qui ont au moins une ambulance
    if len(vehicules) < nb_bases:
        liste_bases = liste_bases[:len(vehicules)]
        nb_bases = len(liste_bases)

    # --- Patients ------------------------------------------------------
    noeuds, ignores = [], []   # noeuds[p] <-> noeud numéro nb_bases + p
    for _, p in patients.head(int(params.get("nb_patients", 15))).iterrows():
        xy = _coords_commune(communes, p["commune"])
        if xy is None:
            ignores.append(p["id"])
            continue
        xy = _position_patient(p, xy, float(params.get("dispersion_km", 3.0)))
        noeuds.append({"patient_id": p["id"], "x": xy[0], "y": xy[1],
                       "urgence": urgence(p.get("urgence"))})

    vitesse = float(params.get("vitesse_kmh", 50))
    points = [(b["x"], b["y"]) for b in liste_bases] + [(n["x"], n["y"]) for n in noeuds]
    dist = [[((a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2) ** 0.5 for b in points] for a in points]
    temps = [[round(d / vitesse * 60) for d in ligne] for ligne in dist]

    return {
        "bases": liste_bases,
        "nb_bases": nb_bases,
        "vehicules": vehicules,
        "nb_amb": len(vehicules),
        "noeuds": noeuds,
        "ignores": ignores,
        "dist": dist,                      # km
        "temps": temps,                    # minutes entières
        "duree_max": int(params.get("duree_max", 480)),
        "service": max(1, int(params.get("temps_service", 10))),  # >= 1 min (élimine les sous-tours)
    }


def construire_solution(inst, routes_noeuds):
    """Évalue des tournées et construit le dictionnaire `solution`.

    routes_noeuds : liste de (base, sequence) ; `base` = numéro de base (0..B-1) et `sequence` = liste de
    numéros de noeuds patients dans l'ordre de passage. Les heures d'arrivée sont recalculées au plus tôt
    (départ de la base à l'instant 0). Les tournées vides sont ignorées mais consomment une ambulance de
    leur base, ce qui conserve la numérotation d'OR-Tools.
    """
    temps, dist, noeuds, service = inst["temps"], inst["dist"], inst["noeuds"], inst["service"]
    B, vehicules = inst["nb_bases"], inst["vehicules"]
    routes, servis, utilisees = [], set(), {}
    duree_totale, penalites_retard = 0, 0

    for depot, seq in routes_noeuds:
        pool = [k for k, d in enumerate(vehicules) if d == depot]
        rang = utilisees.get(depot, 0)
        utilisees[depot] = rang + 1
        if not seq:
            continue
        k = pool[min(rang, len(pool) - 1)]
        t, prec, km, arrets = 0, depot, 0.0, []
        for nd in seq:
            t += (service if prec >= B else 0) + temps[prec][nd]
            info = noeuds[nd - B]
            servis.add(nd)
            km += dist[prec][nd]
            penalites_retard += max(0, t - cible(info["urgence"])) * penalite(info["urgence"])
            arrets.append({"patient_id": info["patient_id"], "x": info["x"], "y": info["y"],
                           "urgence": info["urgence"], "arrivee_min": t})
            prec = nd
        duree = t + service + temps[prec][depot]
        km += dist[prec][depot]
        duree_totale += duree
        routes.append({"ambulance": k + 1, "base_id": inst["bases"][depot]["id"], "arrets": arrets,
                       "duree_min": duree, "distance_km": round(km, 2)})

    non_servis = [noeuds[i - B]["patient_id"] for i in range(B, B + len(noeuds)) if i not in servis]
    cout_non_servis = PENALITE_NON_SERVI * len(non_servis)
    return {
        "bases": inst["bases"],
        "nb_ambulances": inst["nb_amb"],
        "routes": routes,
        "non_servis": non_servis,
        "ignores": inst["ignores"],
        "temps_total_min": duree_totale,
        "cout": {"deplacement": duree_totale, "retards": penalites_retard,
                 "non_servis": cout_non_servis,
                 "total": duree_totale + penalites_retard + cout_non_servis},
    }