"""M3 — Re-planification dynamique : une nouvelle urgence arrive pendant que les ambulances sont en mission.

Déroulement
  1. On calcule le plan normal (« avant »), où tous les patients existent à l'instant 0.
  2. À l'instant T de l'appel, on FIGE les missions déjà engagées : une ambulance déjà partie vers un patient ne
     peut plus faire demi-tour. Chaque ambulance reçoit un état : sa position (à sa base, à son dernier hôpital ou en
     chemin vers sa base) et l'heure à laquelle elle redevient disponible.
  3. On ré-optimise les patients restants plus la nouvelle urgence, depuis ces états. Les lits déjà engagés sont
     déduits, et le délai de la nouvelle urgence se compte depuis son heure d'appel.
  4. On compare « avant » et « après » : qui prend la nouvelle urgence, et quels autres patients sont retardés.
"""

import math

import pandas as pd

from modules.m3_commun import cible, indicateurs


def ajouter_patient(data, nb_patients, commune_id, gravite):
    """Copie des données avec un patient de plus (à la suite des `nb_patients` premiers). Retourne (données, id)."""
    patients = pd.DataFrame(data["patients"]).copy()
    nouvel_id = int(pd.to_numeric(patients["id"], errors="coerce").max()) + 1
    defauts = {"id": nouvel_id, "commune": commune_id, "service_requis": "urgences", "urgence": gravite,
               "duree_soin": 20, "fenetre_debut": 0, "fenetre_fin": 480, "sexe": "F", "isolement": 0}
    ligne = {col: defauts.get(col) for col in patients.columns}
    nouveau = pd.concat([patients.head(nb_patients), pd.DataFrame([ligne])], ignore_index=True)
    return {**data, "patients": nouveau}, nouvel_id


def figer(solution, appel):
    """État des ambulances à l'instant `appel` d'après le plan `solution`.

    Retourne (etats, patients_figes, lits_utilises) :
      etats[numéro d'ambulance] = {x, y, libre, arrets (missions figées), km}
    Une mission est figée dès que l'ambulance est partie vers le patient (départ < appel).
    """
    s_h = solution["temps_hopital"]
    bases = {str(b["id"]): b for b in solution["bases"]}
    etats, figes, lits = {}, [], {}
    for r in solution["routes"]:
        base = bases[str(r["base_id"])]
        pos, t_dep, km, gele = (base["x"], base["y"]), 0, 0.0, []
        for a in r["arrets"]:
            if t_dep >= appel:
                break                                   # le départ vers ce patient n'a pas encore eu lieu
            gele.append({**a, "fige": True})
            km += math.hypot(a["x"] - pos[0], a["y"] - pos[1])
            km += math.hypot(a["hopital_x"] - a["x"], a["hopital_y"] - a["y"])
            pos = (a["hopital_x"], a["hopital_y"])
            t_dep = a["arrivee_hopital_min"] + s_h      # l'ambulance quitte l'hôpital à cet instant
            figes.append(a["patient_id"])
            lits[a["hopital_id"]] = lits.get(a["hopital_id"], 0) + 1
        encore_des_missions = len(gele) < len(r["arrets"])
        if encore_des_missions or t_dep > appel:
            # en mission (ou à l'hôpital) : disponible quand elle a fini sa dernière mission engagée
            libre, position, km_etat = t_dep, pos, km
        else:
            # plus de mission prévue : elle rentre à sa base ; position estimée en ligne droite à l'instant de l'appel
            fin = r["duree_min"]
            frac = 1.0 if (appel >= fin or fin <= t_dep) else (appel - t_dep) / (fin - t_dep)
            position = (pos[0] + frac * (base["x"] - pos[0]), pos[1] + frac * (base["y"] - pos[1]))
            km_etat = km + frac * math.hypot(base["x"] - pos[0], base["y"] - pos[1])
            libre = appel
        etats[r["ambulance"]] = {"x": position[0], "y": position[1], "libre": libre, "arrets": gele, "km": km_etat}
    return etats, figes, lits


def replanifier(data_avec_urgence, params, avant, appel, id_urgence, solveur):
    """Ré-optimise à l'instant `appel` (patients restants + nouvelle urgence) depuis l'état des ambulances."""
    etats, figes, lits = figer(avant["solution"], appel)
    params2 = {**params, "nb_patients": int(params.get("nb_patients", 15)) + 1, "etats": etats,
               "exclure_patients": figes, "appels": {id_urgence: appel}, "lits_utilises": lits, "instant": appel}
    apres = solveur(data_avec_urgence, params2)
    return apres, etats, figes


def _index_patients(solution):
    index = {}
    for r in solution.get("routes", []):
        for a in r["arrets"]:
            index[str(a["patient_id"])] = {**a, "ambulance": r["ambulance"], "base_id": r["base_id"]}
    return index


def analyser(avant, apres, id_urgence, appel):
    """Compare les deux plans : sort de la nouvelle urgence et impact sur les autres patients."""
    sa, sp = avant["solution"], apres["solution"]
    ia, ip = _index_patients(sa), _index_patients(sp)

    u = ip.get(str(id_urgence))
    urgence = None
    if u:
        urgence = {"patient_id": id_urgence, "gravite": u["urgence"], "appel": appel, "ambulance": u["ambulance"],
                   "base_id": u["base_id"], "arrivee_min": u["arrivee_min"], "attente_min": u["attente_min"],
                   "cible": cible(u["urgence"]), "dans_cible": u["attente_min"] <= cible(u["urgence"]),
                   "hopital_id": u["hopital_id"], "arrivee_hopital_min": u["arrivee_hopital_min"]}

    changements = []
    for pid, a in ip.items():
        if pid == str(id_urgence):
            continue
        av = ia.get(pid)
        delta = (a["arrivee_min"] - av["arrivee_min"]) if av else None
        ambulance_change = bool(av) and av["ambulance"] != a["ambulance"]
        if a["fige"] or (delta == 0 and not ambulance_change):
            continue
        changements.append({"patient_id": a["patient_id"], "urgence": a["urgence"],
                            "ambulance_avant": av["ambulance"] if av else None, "ambulance_apres": a["ambulance"],
                            "arrivee_avant": av["arrivee_min"] if av else None, "arrivee_apres": a["arrivee_min"],
                            "delta": delta})
    changements.sort(key=lambda c: -abs(c["delta"] or 0))

    ind_a = indicateurs(sa)
    ind_p = indicateurs(sp) if "cout" in sp else None
    return {"urgence": urgence, "changements": changements,
            "nb_figes": sum(1 for r in sp.get("routes", []) for a in r["arrets"] if a["fige"]),
            "non_servis_apres": sp.get("non_servis", []),
            "cout_avant": sa["cout"]["total"], "cout_apres": sp["cout"]["total"],
            "indicateurs_avant": ind_a, "indicateurs_apres": ind_p}


def simuler_urgence(data, params, commune_id, gravite, appel, solveur=None):
    """Simulation complète : plan avant, arrivée d'une urgence à l'instant `appel`, re-planification, analyse."""
    if solveur is None:
        from modules.m3_tournees_amb import solve as solveur   # import paresseux (OR-Tools)
    nb = int(params.get("nb_patients", 15))
    data2, id_urgence = ajouter_patient(data, nb, commune_id, gravite)
    avant = solveur(data, {**params, "nb_patients": nb})
    if "routes" not in avant["solution"]:
        return {"erreur": avant["solution"].get("erreur", "Le plan initial est impossible.")}
    apres, etats, _ = replanifier(data2, {**params, "nb_patients": nb}, avant, appel, id_urgence, solveur)
    if "routes" not in apres["solution"]:
        return {"erreur": apres["solution"].get("erreur", "La re-planification est impossible.")}
    return {"erreur": None, "avant": avant, "apres": apres, "id_urgence": id_urgence, "appel": appel,
            "etats": etats, "analyse": analyser(avant, apres, id_urgence, appel), "data": data2}