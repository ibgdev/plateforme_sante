"""M4 : tournées ouvertes d'infirmiers avec fenêtres de temps."""

from time import perf_counter

import gurobipy as gp
from gurobipy import GRB


def solve(data: dict, params: dict) -> dict:
    """Calcule les tournées d'une journée avec Gurobi.

    data["patients"] : liste de dictionnaires avec id, duree_soin,
            fenetre_debut et fenetre_fin (en minutes depuis minuit).
            Le soin entier doit tenir dans le créneau.
    data["temps_trajet"] : matrice carrée en minutes, dans l'ordre
        [cabinet, premier patient, deuxième patient, ...].
    params : nb_infirmiers, duree_travail_max et debut_journee (défaut 480).
    """
    debut_calcul = perf_counter()
    patients = data["patients"]
    trajets = data["temps_trajet"]
    effectif = params["nb_infirmiers"]
    duree_max = params["duree_travail_max"]
    debut_journee = params.get("debut_journee", 480)
    fin_journee = 24 * 60

    if type(effectif) is not int or effectif < 0:
        raise ValueError("Le nombre d'infirmiers doit être un entier positif ou nul.")
    if type(duree_max) is not int or not 1 <= duree_max <= fin_journee:
        raise ValueError("La durée maximale doit être en minutes, entre 1 et 1440.")
    if type(debut_journee) is not int or not 0 <= debut_journee < fin_journee:
        raise ValueError("Le début de journée doit être en minutes depuis minuit.")

    fin = len(patients) + 1
    if len(trajets) != fin or any(len(ligne) != fin for ligne in trajets):
        raise ValueError("La matrice doit contenir le cabinet et tous les patients.")
    if any(type(t) is not int or t < 0 for ligne in trajets for t in ligne):
        raise ValueError("Les temps de trajet doivent être des entiers positifs ou nuls.")

    soins = [0]
    for patient in patients:
        duree = patient["duree_soin"]
        debut = patient["fenetre_debut"]
        fin_fenetre = patient["fenetre_fin"]
        if type(duree) is not int or not 1 <= duree <= fin_journee:
            raise ValueError(f"Durée de soin invalide pour le patient {patient['id']}.")
        if (type(debut) is not int or type(fin_fenetre) is not int
                or not 0 <= debut <= fin_fenetre <= fin_journee):
            raise ValueError(f"Créneau invalide pour le patient {patient['id']}.")
        soins.append(duree)

    # Les infirmiers ont les mêmes horaires et la même limite de travail.
    # On construit jusqu'à « effectif » chemins depuis le cabinet.
    noeuds = range(1, fin)
    limite = min(debut_journee + duree_max, fin_journee)
    debut_possible = {i: patients[i - 1]["fenetre_debut"] for i in noeuds}
    fin_possible = {
        i: min(patients[i - 1]["fenetre_fin"] - soins[i], limite - soins[i]) for i in noeuds
    }
    resultat = {"statut": "infaisable", "objectif": None, "solution": {"tournees": []}}
    """resultat est  de type dict avec les clés statut, objectif et solution. La valeur de statut est une chaîne de caractères qui peut être "optimal", "faisable", "sans_solution" ou "infaisable". La valeur de objectif est un nombre entier représentant le coût total des tournées. La valeur de solution est un dictionnaire contenant une liste de tournées, chaque tournée étant représentée par un dictionnaire avec les clés infirmier, visites, depart, fin et duree_travail. Chaque visite est représentée par un dictionnaire avec les clés patient, arrivee, debut_soin, fin_soin et attente."""
    if not patients:
        resultat.update(statut="optimal", objectif=0)
    elif effectif > 0 and all(debut_possible[i] <= fin_possible[i] for i in noeuds):
        arcs = [(0, j) for j in noeuds if debut_journee + trajets[0][j] <= fin_possible[j]]
        arcs.extend(
            (i, j) for i in noeuds for j in noeuds
            if i != j and debut_possible[i] + soins[i] + trajets[i][j] <= fin_possible[j]
        )
        arcs.extend((i, fin) for i in noeuds)

        with gp.Env(empty=True) as environnement:
            environnement.setParam("OutputFlag", 0)
            environnement.start()
            with gp.Model("m4_infirmiers", env=environnement) as modele:
                modele.Params.TimeLimit = 5
                x = modele.addVars(arcs, vtype=GRB.BINARY, name="arc")
                s = modele.addVars(noeuds, lb=debut_possible, ub=fin_possible,
                                   vtype=GRB.INTEGER, name="debut_soin")

                # Objectif : seuls les déplacements réels sont comptés.
                modele.setObjective(
                    gp.quicksum(trajets[i][j] * x[i, j] for i, j in arcs if j != fin),
                    GRB.MINIMIZE,
                )

                for i in noeuds:
                    modele.addConstr(x.sum("*", i) == 1, name=f"une_visite_{i}")
                    modele.addConstr(x.sum(i, "*") == 1, name=f"continuite_{i}")

                modele.addConstr(x.sum(0, "*") <= effectif, name="nombre_infirmiers")

                # L'heure augmente sur chaque arc emprunté, ce qui exclut les cycles.
                for i, j in arcs:
                    if j == fin:
                        continue
                    if i == 0:
                        horaire = s[j] >= debut_journee + trajets[0][j]
                    else:
                        horaire = s[j] >= s[i] + soins[i] + trajets[i][j]
                    modele.addGenConstrIndicator(x[i, j], True, horaire)

                modele.optimize()
                if modele.SolCount:
                    suivants = {i: j for i, j in arcs if i != 0 and x[i, j].X > 0.5}
                    """x[i, j].X > 0.5 prq pas >0?? parce que x[i, j] est une variable binaire, donc sa valeur optimale sera soit 0 soit 1. En utilisant > 0.5, on s'assure que l'on ne prend que les arcs qui sont effectivement utilisés dans la solution optimale."""
                    premiers = [j for i, j in arcs if i == 0 and x[i, j].X > 0.5]
                    tournees = []
                    for k, premier in enumerate(premiers, start=1):
                        visites = []
                        ordre_visites = []
                        precedent, i = 0, premier
                        heure = debut_journee
                        while i != fin:
                            arrivee = heure + trajets[precedent][i]
                            debut_soin = max(arrivee, debut_possible[i])
                            # Pour conserver cet horaire, l'attente peut précéder le trajet.
                            if visites:
                                visites[-1]["depart_au_plus_tard"] = (
                                    debut_soin - trajets[precedent][i]
                                )
                            heure = debut_soin + soins[i]
                            visites.append({
                                "patient": patients[i - 1]["id"],
                                "arrivee": arrivee,
                                "debut_soin": debut_soin,
                                "fin_soin": heure,
                                "attente": debut_soin - arrivee,
                                "depart_au_plus_tard": None,
                            })
                            ordre_visites.append(i)
                            precedent, i = i, suivants[i]
                        for position in range(len(visites) - 1, -1, -1):
                            patient = ordre_visites[position]
                            debut_max = fin_possible[patient]

                            if position + 1 < len(visites):
                                patient_suivant = ordre_visites[position + 1]
                                debut_max = min(
                                    debut_max,
                                    visites[position + 1]["debut_soin_max"]
                                    - trajets[patient][patient_suivant]
                                    - soins[patient],
                                )

                            visites[position]["debut_soin_max"] = debut_max
                        tournees.append({
                            "infirmier": k,
                            "visites": visites,
                            "depart": debut_journee,
                            "fin": heure,
                            "duree_travail": heure - debut_journee,
                        })
                    resultat.update(
                        statut="optimal" if modele.Status == GRB.OPTIMAL else "faisable",
                        objectif=round(modele.ObjVal),
                        solution={"tournees": tournees},
                    )
                elif modele.Status != GRB.INFEASIBLE:
                    resultat["statut"] = "sans_solution"

    resultat["temps"] = perf_counter() - debut_calcul
    return resultat
