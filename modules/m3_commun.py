"""M3 — Éléments communs aux deux solveurs (OR-Tools et Gurobi).

Les deux approches partent exactement de la même instance (`preparer_instance`) et leurs
solutions sont évaluées par la même fonction (`construire_solution`) : la comparaison
heuristique / exact est donc équitable (même objectif, mêmes pénalités).

Déroulement d'une tournée : base -> patient (prise en charge) -> HÔPITAL choisi par le solveur (dépose)
-> patient suivant -> ... -> retour à la base. Une ambulance transporte un seul patient à la fois.
Chaque hôpital a un nombre limité de lits libres (part de son nombre de lits).

Numérotation des points (matrices dist / temps) : 0..B-1 = bases, B..B+n-1 = patients,
B+n..B+n+H-1 = hôpitaux.

Objectif minimisé :
    temps total des tournées (trajets + prise en charge + dépose)
  + pénalité de retard par minute au-delà du délai cible d'arrivée chez chaque patient (selon la gravité)
  + très forte pénalité par patient non servi, d'autant plus forte que le patient est grave
"""

import math
import random
import time

import pandas as pd

# Coût d'un patient non servi, selon sa gravité. L'écart entre niveaux (100 000) est supérieur à tout écart de
# pénalités de retard possible : quand il manque de lits, d'ambulances ou de temps, le solveur sacrifie
# toujours d'abord le patient le MOINS grave.
PENALITES_NON_SERVI = {1: 300_000, 2: 200_000, 3: 100_000}

# Hypothèse : urgence 1 = critique, 2 = urgent, 3 = normal (à valider avec l'équipe)
CIBLES = {1: 30, 2: 60, 3: 120}      # délai cible (min) avant l'arrivée de l'ambulance chez le patient
PENALITES = {1: 50, 2: 10, 3: 2}     # pénalité par minute de retard au-delà du délai cible


def urgence(valeur):
    """Niveau de gravité 1, 2 ou 3 (3 par défaut si la valeur est absente ou invalide)."""
    try:
        return int(valeur)
    except (TypeError, ValueError):
        return 3


def cible(u, params=None):
    valeurs = (params or {}).get("cibles") or CIBLES
    return int(valeurs.get(u, valeurs.get(str(u), CIBLES.get(u, CIBLES[3]))))


def penalite(u, params=None):
    valeurs = (params or {}).get("penalites_retard") or PENALITES
    return int(valeurs.get(u, valeurs.get(str(u), PENALITES.get(u, PENALITES[3]))))


def penalite_non_servi(u, params=None):
    valeurs = (params or {}).get("penalites_non_servi") or PENALITES_NON_SERVI
    return int(valeurs.get(u, valeurs.get(str(u), PENALITES_NON_SERVI.get(u, PENALITES_NON_SERVI[3]))))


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
    """Construit l'instance (bases, ambulances, patients, hôpitaux, matrices de distances et de temps).

    Paramètres (tous optionnels) :
      bases_ids (toutes les bases d'ambulances) ou base_id (une seule base),
      par_base (ambulances par base) ou, à défaut, nb_ambulances (3, réparties à tour de rôle sur les bases),
      hopitaux_ids (tous les hôpitaux), taux_lits_libres (0.05 : part des lits disponibles pour les patients),
      duree_max (480 min), nb_patients (15), vitesse_kmh (50),
      temps_service (10 min de prise en charge), temps_hopital (10 min de dépose),
      dispersion_km (3 km : rayon autour de la commune où se trouve le patient).
    Paramètres de re-planification (une urgence arrive pendant les missions ; voir m3_replanification.py) :
      exclure_patients (patients déjà pris en charge, figés), appels ({patient: heure d'appel}),
      lits_utilises ({hôpital: lits déjà engagés}), etats ({ambulance: position, heure de disponibilité, missions
      figées}), instant (heure de la re-planification).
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

    # --- Hôpitaux ------------------------------------------------------
    if "hopitaux" not in data:
        return {"erreur": "Aucun hôpital dans les données"}
    hopitaux = _table(data, "hopitaux")
    if params.get("hopitaux_ids"):
        hopitaux = hopitaux[hopitaux["id"].astype(str).isin([str(i) for i in params["hopitaux_ids"]])]
    if hopitaux.empty:
        return {"erreur": "Aucun hôpital trouvé"}
    taux = float(params.get("taux_lits_libres", 0.05))
    utilises = {str(k): int(v) for k, v in (params.get("lits_utilises") or {}).items()}
    liste_hop = []
    for _, h in hopitaux.iterrows():
        lits = h.get("nb_lits")
        capacite = max(1, int(float(lits) * taux)) if pd.notna(lits) else 10 ** 6
        nom = h.get("nom")
        liste_hop.append({"id": h["id"], "nom": nom if isinstance(nom, str) else f"Hôpital {h['id']}",
                          "x": float(h["x"]), "y": float(h["y"]),
                          "capacite_totale": capacite,                                        # affichée
                          "capacite": max(0, capacite - utilises.get(str(h["id"]), 0))})      # encore disponible

    # --- Patients ------------------------------------------------------
    noeuds, ignores = [], []   # noeuds[p] <-> point numéro nb_bases + p
    dispersion = float(params.get("dispersion_km", 3.0))
    exclus = {str(i) for i in (params.get("exclure_patients") or [])}
    appels = {str(k): int(v) for k, v in (params.get("appels") or {}).items()}
    for _, p in patients.head(int(params.get("nb_patients", 15))).iterrows():
        if str(p["id"]) in exclus:
            continue
        xy = _coords_commune(communes, p["commune"])
        if xy is None:
            ignores.append(p["id"])
            continue
        xy = _position_patient(p, xy, dispersion)
        noeuds.append({"patient_id": p["id"], "x": xy[0], "y": xy[1],
                       "urgence": urgence(p.get("urgence")), "appel": appels.get(str(p["id"]), 0)})

    vitesse = float(params.get("vitesse_kmh", 50))
    points = ([(b["x"], b["y"]) for b in liste_bases] + [(n["x"], n["y"]) for n in noeuds]
              + [(h["x"], h["y"]) for h in liste_hop])

    # Re-planification : chaque ambulance repart de sa position actuelle, à l'heure où elle redevient disponible
    departs = None
    if params.get("etats") is not None:
        departs = []
        for k, base_k in enumerate(vehicules):
            e = params["etats"].get(k + 1)
            if e is None:   # ambulance sans mission : elle attend à sa base
                departs.append({"pos": base_k, "libre": int(params.get("instant", 0)), "arrets": [], "km": 0.0})
            else:
                points.append((float(e["x"]), float(e["y"])))
                departs.append({"pos": len(points) - 1, "libre": int(math.ceil(e["libre"])),
                                "arrets": list(e.get("arrets", [])), "km": float(e.get("km", 0.0))})
    dist = [[((a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2) ** 0.5 for b in points] for a in points]
    temps = [[round(d / vitesse * 60) for d in ligne] for ligne in dist]

    return {
        "bases": liste_bases,
        "nb_bases": nb_bases,
        "vehicules": vehicules,
        "nb_amb": len(vehicules),
        "noeuds": noeuds,
        "hopitaux": liste_hop,
        "debut_hop": nb_bases + len(noeuds),   # numéro du premier hôpital dans les matrices
        "ignores": ignores,
        "departs": departs,                # None = planification initiale (toutes les ambulances à leur base, à 0)
        "dynamique": departs is not None,
        "dist": dist,                      # km
        "temps": temps,                    # minutes entières
        "duree_max": int(params.get("duree_max", 480)),
        "service": max(1, int(params.get("temps_service", 10))),   # >= 1 min (élimine les sous-tours)
        "temps_hopital": max(0, int(params.get("temps_hopital", 10))),
    }


def construire_solution(inst, routes_noeuds, params=None):
    """Évalue des tournées et construit le dictionnaire `solution`.

    routes_noeuds : liste de (base, sequence) ; `base` = numéro de base (0..B-1) et `sequence` = liste de
    (numéro de point du patient, numéro de l'hôpital 0..H-1) dans l'ordre de passage. Les heures sont
    recalculées au plus tôt. Les tournées vides sont ignorées mais consomment une ambulance de leur base,
    ce qui conserve la numérotation d'OR-Tools.

    Planification initiale : chaque ambulance part de sa base à l'instant 0.
    Re-planification (`inst["departs"]`) : elle repart de sa position actuelle à l'heure où elle redevient
    disponible, et ses missions déjà engagées (« figées ») restent en tête de sa tournée.
    Le délai d'un patient se compte depuis son heure d'appel.
    """
    params = params or {}
    temps, dist, noeuds, hopitaux = inst["temps"], inst["dist"], inst["noeuds"], inst["hopitaux"]
    s, s_h, B, Hd = inst["service"], inst["temps_hopital"], inst["nb_bases"], inst["debut_hop"]
    vehicules, departs = inst["vehicules"], inst.get("departs")
    index_hop = {str(h["id"]): i for i, h in enumerate(hopitaux)}
    routes, servis, utilisees = [], set(), {}
    duree_totale = 0

    for depot, seq in routes_noeuds:
        pool = [k for k, d in enumerate(vehicules) if d == depot]
        rang = utilisees.get(depot, 0)
        utilisees[depot] = rang + 1
        k = pool[min(rang, len(pool) - 1)]
        dep = departs[k] if departs else None
        arrets = [dict(a) for a in dep["arrets"]] if dep else []        # missions déjà engagées
        if not seq and not arrets:
            continue
        t_depart = dep["libre"] if dep else 0
        pos = dep["pos"] if dep else depot
        km = dep["km"] if dep else 0.0
        for nd, h in seq:
            info, hop = noeuds[nd - B], hopitaux[h]
            hi = Hd + h
            arrivee = max(t_depart + temps[pos][nd], info["appel"])  # attendre si l'appel n'est pas encore reçu
            arrivee_hop = arrivee + s + temps[nd][hi]           # arrivée à l'hôpital
            t_depart = arrivee_hop + s_h                        # départ de l'hôpital
            km += dist[pos][nd] + dist[nd][hi]
            servis.add(nd)
            arrets.append({"patient_id": info["patient_id"], "x": info["x"], "y": info["y"],
                           "urgence": info["urgence"], "appel": info["appel"], "arrivee_min": arrivee,
                           "attente_min": arrivee - info["appel"], "fige": False,
                           "hopital_id": hop["id"], "hopital_x": hop["x"], "hopital_y": hop["y"],
                           "arrivee_hopital_min": arrivee_hop})
            pos = hi
        duree = t_depart + temps[pos][depot]
        km += dist[pos][depot]
        duree_totale += duree
        routes.append({"ambulance": k + 1, "base_id": inst["bases"][depot]["id"], "arrets": arrets,
                       "duree_min": duree, "distance_km": round(km, 2)})

    # Pénalités de retard et occupation des hôpitaux, sur toutes les missions (figées comprises)
    penalites_retard, recus = 0, [0] * len(hopitaux)
    for r in routes:
        for a in r["arrets"]:
            penalites_retard += max(0, a["attente_min"] - cible(a["urgence"], params)) * penalite(a["urgence"], params)
            recus[index_hop[str(a["hopital_id"])]] += 1

    non_servis, par_gravite = [], {}
    for i in range(B, B + len(noeuds)):
        if i not in servis:
            non_servis.append(noeuds[i - B]["patient_id"])
            u = noeuds[i - B]["urgence"]
            par_gravite[u] = par_gravite.get(u, 0) + 1
    cout_non_servis = sum(penalite_non_servi(u, params) * k for u, k in par_gravite.items())
    return {
        "bases": inst["bases"],
        "hopitaux": [{"id": h["id"], "nom": h["nom"], "x": h["x"], "y": h["y"],
                      "recus": recus[i], "capacite": h["capacite_totale"]} for i, h in enumerate(hopitaux)],
        "service": s,
        "temps_hopital": s_h,
        "nb_ambulances": inst["nb_amb"],
        "routes": routes,
        "non_servis": non_servis,
        "non_servis_par_gravite": par_gravite,
        "ignores": inst["ignores"],
        "temps_total_min": duree_totale,
        "cout": {"deplacement": duree_totale, "retards": penalites_retard,
                 "non_servis": cout_non_servis,
                 "total": duree_totale + penalites_retard + cout_non_servis},
    }


def indicateurs(solution, params=None):
    """Indicateurs de comparaison entre méthodes (mêmes définitions pour OR-Tools, Gurobi et le glouton)."""
    arrets = [a for r in solution.get("routes", []) for a in r["arrets"]]
    total = len(arrets) + len(solution.get("non_servis", []))
    critiques = [a["attente_min"] for a in arrets if a["urgence"] == 1]
    dans = sum(1 for a in arrets if a["attente_min"] <= cible(a["urgence"], params))
    return {"cout": solution["cout"]["total"], "temps_total": solution["temps_total_min"],
            "servis": len(arrets), "total": total,
            "attente_critique": round(sum(critiques) / len(critiques), 1) if critiques else None,
            "pct_cibles": round(100 * dans / total) if total else None}
