"""M3 — Règle de répartition simple (glouton) : point de comparaison pour mesurer l'apport de l'optimisation.

Ce qu'un régulateur ferait « à la main » :
  1. traiter les patients par gravité décroissante (critiques d'abord, puis dans l'ordre d'arrivée) ;
  2. envoyer l'ambulance qui peut arriver le plus tôt chez le patient (depuis sa base ou depuis son dernier hôpital) ;
  3. déposer le patient à l'hôpital le plus proche qui a encore un lit libre, à condition que l'ambulance
     puisse ensuite rentrer à sa base dans la durée maximale ;
  4. si aucune ambulance ne convient, le patient n'est pas servi.

Aucun solveur : résolution instantanée, quelle que soit la taille. La solution est évaluée par la même
fonction que celles d'OR-Tools et de Gurobi (`construire_solution`), donc avec le même objectif.
"""

import time

from modules.m3_commun import construire_solution, preparer_instance, resultat


def solve_glouton(data: dict, params: dict) -> dict:
    """Mêmes paramètres que `solve` d'OR-Tools (la limite de temps est ignorée : calcul instantané)."""
    t0 = time.perf_counter()
    inst = preparer_instance(data, params or {})
    if "erreur" in inst:
        return resultat("infaisable", 0, {"erreur": inst["erreur"]}, t0)

    noeuds, hopitaux, T = inst["noeuds"], inst["hopitaux"], inst["temps"]
    B, Hd, s, s_h, Tmax = inst["nb_bases"], inst["debut_hop"], inst["service"], inst["temps_hopital"], inst["duree_max"]
    if not noeuds:
        return resultat("optimal", 0, {"routes": [], "non_servis": [], "ignores": inst["ignores"]}, t0)

    # État de chaque ambulance : sa base, sa position actuelle, l'heure à laquelle elle repart, ses missions
    etat = [{"depot": d, "pos": d, "libre": 0, "seq": []} for d in inst["vehicules"]]
    lits = [h["capacite"] for h in hopitaux]

    ordre = sorted(range(len(noeuds)), key=lambda i: (noeuds[i]["urgence"], i))   # gravité, puis ordre d'arrivée
    for i in ordre:
        nd = B + i
        affecte = False
        # ambulances classées par heure d'arrivée possible chez le patient
        for k in sorted(range(len(etat)), key=lambda k: (etat[k]["libre"] + T[etat[k]["pos"]][nd], k)):
            e = etat[k]
            arrivee = e["libre"] + T[e["pos"]][nd]
            # hôpitaux classés par proximité du patient, avec un lit libre
            for h in sorted(range(len(hopitaux)), key=lambda h: (T[nd][Hd + h], h)):
                if lits[h] <= 0:
                    continue
                hi = Hd + h
                fin = arrivee + s + T[nd][hi] + s_h
                if fin + T[hi][e["depot"]] <= Tmax:        # elle doit pouvoir rentrer à sa base à temps
                    e["seq"].append((nd, h))
                    e["pos"], e["libre"] = hi, fin
                    lits[h] -= 1
                    affecte = True
                    break
            if affecte:
                break

    solution = construire_solution(inst, [(e["depot"], e["seq"]) for e in etat], params)
    return resultat("faisable", solution["cout"]["total"], solution, t0)
