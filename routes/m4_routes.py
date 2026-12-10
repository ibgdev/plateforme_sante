"""Page Flask et préparation des instances de tournées M4."""

from math import ceil, hypot, isfinite

from flask import Blueprint, render_template, request

bp = Blueprint("m4", __name__, url_prefix="/m4")

COLONNES = ("id", "x", "y", "duree_soin", "fenetre_debut", "fenetre_fin")
CHAMPS_FORMULAIRE = (
    "nb_infirmiers", "fin_travail", "debut_journee", "cabinet_x", "cabinet_y", "vitesse",
)


def lire_heure(valeur: str) -> int:
    if ":" not in valeur:
        return int(valeur)
    heure, minute = map(int, valeur.split(":"))

    if not 0 <= minute < 60 or not 0 <= heure <= 24 or (heure == 24 and minute > 0):
        raise ValueError("Heure invalide. Utilise le format HH:MM.")
    return 60 * heure + minute


def preparer_donnees(formulaire: dict) -> tuple[dict, dict]:
    """Lit les données modifiables de la page et calcule la matrice de trajet."""
    effectif = int(formulaire["nb_infirmiers"])
    depart = lire_heure(formulaire["debut_journee"])
    fin_travail = lire_heure(formulaire["fin_travail"])
    if fin_travail > 1440:
        raise ValueError("L’heure limite de fin de travail doit être dans la même journée.")
    if fin_travail <= depart:
        raise ValueError("L’heure limite de fin de travail doit être postérieure à l’heure de départ.")
    duree = fin_travail - depart
    vitesse = float(formulaire["vitesse"])
    if not isfinite(vitesse) or vitesse <= 0:
        raise ValueError("La vitesse doit être un nombre fini supérieur à zéro.")

    lignes = formulaire["patients"]

    points = [(float(formulaire["cabinet_x"]), float(formulaire["cabinet_y"]))]
    patients = []
    ids = set()
    """Crée les points de passage et les patients."""
    for ligne in lignes:
        identifiant = ligne["id"].strip()
        if not identifiant or identifiant in ids:
            raise ValueError("Chaque patient doit avoir un identifiant unique et non vide.")
        ids.add(identifiant)
        points.append((float(ligne["x"]), float(ligne["y"])))
        patients.append({
            "id": identifiant,
            "duree_soin": int(ligne["duree_soin"]),
            "fenetre_debut": lire_heure(ligne["fenetre_debut"]),
            "fenetre_fin": lire_heure(ligne["fenetre_fin"]),
        })

    if any(not isfinite(c) or abs(c) > 10000 for point in points for c in point):
        raise ValueError("Les coordonnées en km doivent être comprises entre −10 000 et 10 000.")

    trajets = [
        [ceil(60 * hypot(x - u, y - v) / vitesse) for u, v in points]
        for x, y in points
    ]
    return (
        {"patients": patients, "temps_trajet": trajets},
        {"nb_infirmiers": effectif, "duree_travail_max": duree,
         "debut_journee": depart},
    )


@bp.route("/", methods=["GET", "POST"])
def page_m4():
    """Reçoit le formulaire et affiche les tournées calculées."""
    formulaire = {nom: request.form.get(nom, "") for nom in CHAMPS_FORMULAIRE}
    formulaire["patients"] = []
    resultat = erreur = duree_travail_max = None

    if request.method == "POST":
        try:
            formulaire["patients"] = [
                dict(zip(COLONNES, valeurs))
                for valeurs in zip(
                    *(request.form.getlist(f"patient_{colonne}") for colonne in COLONNES),
                    strict=True,
                )
            ]
        except ValueError:
            formulaire["patients"] = []
            erreur = "Le tableau des patients contient une ligne incomplète."
    if request.method == "POST" and erreur is None:
        try:
            from gurobipy import GurobiError
            from modules.m4_infirmiers import solve

            donnees, params = preparer_donnees(formulaire)
            duree_travail_max = params["duree_travail_max"]
            resultat = solve(donnees, params)
        except ValueError as exc:
            erreur = str(exc)
        except ImportError:
            erreur = "Installe gurobipy pour calculer les tournées."
        except GurobiError as exc:
            if exc.errno == 10010:
                erreur = "Instance trop grande pour la licence Gurobi. Réduis le nombre de patients."
            else:
                erreur = f"Gurobi ne peut pas lancer le calcul (erreur {exc.errno})."

    return render_template(
        "m4_infirmiers.html", formulaire=formulaire, resultat=resultat,
        erreur=erreur, duree_travail_max=duree_travail_max,
    ), 400 if erreur else 200
