"""Routes Flask — Module M2 : Emplacement des ambulances.

Étape 1 : version de base (K, R, Gurobi contre glouton).
Étape 2 : panne de bases + comparaison situation normale / scénario.
Étape 3 : carte Folium des zones couvertes.
Étape 4 : scénarios de demande, tableaux modifiables et import CSV.
Étape 5 : vérification des saisies avec des messages en français.
Étape 6 : vitesse moyenne, moins de bases inutiles et courbe couverture selon K.
Étape 7 : base la plus proche de chaque commune, export et animations.
"""

import json
import math
from datetime import datetime
from pathlib import Path

import folium
import pandas as pd
from flask import Blueprint, render_template, request

from modules.m2_ambulances import courbe_couverture, detail_communes, glouton, solve

from routes.storage import writable_path

bp = Blueprint("m2", __name__, url_prefix="/m2")
RELAIS_M2_M3 = writable_path(Path(__file__).resolve().parent.parent / "data" / "m2_to_m3_bases.json")

# ----- Données de démonstration (x, y en km, région de Sfax) -----
COMMUNES_DEMO = [
    ("Sfax Médina", 30, 30, 120000), ("Sakiet Ezzit", 28, 36, 60000), ("Sakiet Eddaïer", 34, 36, 55000),
    ("Chihia", 24, 34, 40000), ("El Aïn", 26, 26, 50000), ("Thyna", 30, 22, 45000),
    ("Gremda", 22, 30, 35000), ("Agareb", 10, 30, 38000), ("El Hencha", 40, 56, 30000),
    ("Jebeniana", 48, 58, 45000), ("Mahrès", 18, 8, 32000), ("Bir Ali Ben Khalifa", 2, 12, 25000),
    ("Menzel Chaker", 5, 45, 22000), ("Kerkennah", 58, 42, 15000),
]
BASES_DEMO = [(1, 34, 34), (2, 34, 26), (3, 18, 36), (4, 12, 28), (5, 44, 56), (6, 16, 10), (7, 6, 42), (8, 52, 44)]

# ----- Scénarios de demande : % de hausse par commune -----
SCENARIOS = {
    "normal": {"titre": "Normal", "hausses": {}},
    "ete": {"titre": "Été (touristes)", "hausses": {"Kerkennah": 500, "Mahrès": 100}},
    "foyer": {"titre": "Foyer épidémique (sud)", "hausses": {"Mahrès": 150, "Bir Ali Ben Khalifa": 100}},
}

# ----- Carte : le point (x=30, y=30) est placé sur Sfax -----
LAT_SFAX, LNG_SFAX = 34.74, 10.76


def donnees_demo():
    """Tableaux affichés à la première ouverture de la page."""
    communes = [{"nom": n, "x": x, "y": y, "population": p, "hausse": 0} for n, x, y, p in COMMUNES_DEMO]
    bases = [{"id": i, "x": x, "y": y, "en_panne": False} for i, x, y in BASES_DEMO]
    return communes, bases


def lire_nombre(texte, debut_message, entier=False):
    """Convertit un texte en nombre ; sinon lève une erreur avec un message en français."""
    message = f"{debut_message} est vide ou n'est pas un nombre{' entier' if entier else ''}."
    try:
        valeur = int(texte) if entier else float(texte)
    except (TypeError, ValueError):
        raise ValueError(message) from None
    if not math.isfinite(valeur):   # refuse aussi « nan » et « inf »
        raise ValueError(message)
    return valeur


def lire_tableaux(formulaire):
    """Lit les tableaux communes et bases TELS QUE l'utilisateur les a tapés (textes).

    On garde les textes pour pouvoir les réafficher en cas d'erreur.
    """
    communes = []
    for nom, x, y, pop, hausse in zip(formulaire.getlist("commune_nom"), formulaire.getlist("commune_x"),
                                      formulaire.getlist("commune_y"), formulaire.getlist("commune_population"),
                                      formulaire.getlist("commune_hausse")):
        if nom.strip():   # on ignore les lignes sans nom
            communes.append({"nom": nom.strip(), "x": x, "y": y, "population": pop, "hausse": hausse})

    bases = []
    for id_base, x, y, panne in zip(formulaire.getlist("base_id"), formulaire.getlist("base_x"),
                                    formulaire.getlist("base_y"), formulaire.getlist("base_panne")):
        if id_base.strip():
            bases.append({"id": id_base.strip(), "x": x, "y": y, "en_panne": panne == "1"})
    return communes, bases


def convertir_tableaux(communes_texte, bases_texte):
    """Transforme les textes des tableaux en nombres et vérifie les valeurs."""
    communes = []
    noms_vus = set()
    for c in communes_texte:
        nom = c["nom"]
        cle_nom = nom.casefold()
        if cle_nom in noms_vus:
            raise ValueError(f"La commune « {nom} » est présente plusieurs fois : chaque commune doit avoir un nom unique.")
        noms_vus.add(cle_nom)
        population = lire_nombre(c["population"], f"La population de {nom}")
        hausse = lire_nombre(c["hausse"] or 0, f"La hausse de {nom}")   # case vide = 0 %
        if population < 0:
            raise ValueError(f"La population de {nom} ne peut pas être négative.")
        if hausse < -100:
            raise ValueError(f"La hausse de {nom} doit être au moins -100 % "
                             "(une demande ne peut pas être négative).")
        communes.append({"nom": nom, "x": lire_nombre(c["x"], f"La coordonnée x de {nom}"),
                         "y": lire_nombre(c["y"], f"La coordonnée y de {nom}"),
                         "population": population, "hausse": hausse})

    bases = []
    ids_vus = set()
    for b in bases_texte:
        id_base = str(b["id"]).strip()
        cle_id = id_base.casefold()
        if cle_id in ids_vus:
            raise ValueError(f"L'identifiant de base « {id_base} » est présent plusieurs fois : chaque base doit avoir un identifiant unique.")
        ids_vus.add(cle_id)
        bases.append({"id": int(id_base) if id_base.isdigit() else id_base,
                      "x": lire_nombre(b["x"], f"La coordonnée x de la base {id_base}"),
                      "y": lire_nombre(b["y"], f"La coordonnée y de la base {id_base}"),
                      "en_panne": b["en_panne"]})
    # Si un identifiant n'est pas un nombre, on les garde tous en texte (pour pouvoir les trier)
    if not all(isinstance(b["id"], int) for b in bases):
        for b in bases:
            b["id"] = str(b["id"])
    return communes, bases


def lire_csv(fichier, colonnes):
    """Lit un fichier CSV (séparateur , ou ;) et vérifie les colonnes obligatoires."""
    tableau = pd.read_csv(fichier, sep=None, engine="python")
    tableau.columns = [c.strip().lower() for c in tableau.columns]
    manquantes = [c for c in colonnes if c not in tableau.columns]
    if manquantes:
        raise ValueError(f"Colonnes manquantes dans le CSV : {', '.join(manquantes)} "
                         f"(colonnes attendues : {', '.join(colonnes)}).")
    return tableau.to_dict("records")


def pluriel(n):
    """Renvoie « s » si n vaut 2 ou plus (règle du français)."""
    return "s" if n >= 2 else ""


def vers_gps(x, y):
    """Convertit (x, y) en km en (latitude, longitude). 1 degré de latitude ≈ 111 km."""
    lat = LAT_SFAX + (y - 30) / 111
    lng = LNG_SFAX + (x - 30) / (111 * math.cos(math.radians(LAT_SFAX)))
    return [lat, lng]


def dessiner_carte(resultat, communes, bases, rayon_km):
    """Carte : bases (vert = ouverte, gris = fermée, rouge = en panne) et communes couvertes ou non."""
    carte = folium.Map(location=[LAT_SFAX, LNG_SFAX], zoom_start=9)
    bases_ouvertes = resultat["solution"]["bases_ouvertes"]
    communes_couvertes = resultat["solution"]["communes_couvertes"]

    # 1. Les bases
    for b in bases:
        position = vers_gps(b["x"], b["y"])
        if b["en_panne"]:
            couleur, texte = "red", "en panne"
        elif b["id"] in bases_ouvertes:
            couleur, texte = "green", "ouverte"
            # Cercle = zone atteinte en R minutes : rayon (km) = R × vitesse (km/min)
            folium.Circle(position, radius=rayon_km * 1000, color="#155e75", fill=True, fill_opacity=0.1).add_to(carte)
        else:
            couleur, texte = "gray", "fermée"
        folium.Marker(position, tooltip=f"Base {b['id']} ({texte})",
                      icon=folium.Icon(color=couleur, icon="plus-sign")).add_to(carte)

    # 2. Les communes : taille selon la demande du scénario
    for c in communes:
        couverte = c["nom"] in communes_couvertes
        demande = c["population"] * (1 + c["hausse"] / 100)
        folium.CircleMarker(
            vers_gps(c["x"], c["y"]),
            radius=4 + demande / 15000,
            color="#16a34a" if couverte else "#dc2626",
            fill=True, fill_opacity=0.7,
            tooltip=f"{c['nom']} : {demande:.0f} hab. ({'couverte' if couverte else 'NON couverte'})",
        ).add_to(carte)

    return carte.get_root().render()


@bp.route("/", methods=["GET", "POST"])
def page_m2():
    """Lit les paramètres et les tableaux, appelle solve() et glouton(), puis affiche les résultats."""
    K = 3            # valeurs affichées à la première ouverture
    R = 10
    vitesse = 60     # km/h
    scenario = "normal"
    communes, bases = donnees_demo()
    erreur = None
    resultat = resultat_glouton = reference = carte_html = None
    courbe, details = [], {}
    population_normale = demande_scenario = 0

    # On calcule seulement si le formulaire vient bien de cette page (bouton Résoudre)
    if request.method == "POST" and request.form.get("formulaire") == "m2":
        # 1. On garde les textes tapés : en cas d'erreur, ils sont réaffichés tels quels
        K = request.form.get("nb_ambulances", "")
        R = request.form.get("rayon_minutes", "")
        vitesse = request.form.get("vitesse", "60")
        scenario = request.form.get("scenario", "normal")
        communes, bases = lire_tableaux(request.form)
        try:
            # 2. Import CSV : un fichier envoyé remplace le tableau correspondant
            fichier = request.files.get("csv_communes")
            if fichier and fichier.filename:
                communes = [{"nom": str(l["nom"]).strip(), "x": l["x"], "y": l["y"],
                             "population": l["population"], "hausse": 0}
                            for l in lire_csv(fichier, ["nom", "x", "y", "population"])]
            fichier = request.files.get("csv_bases")
            if fichier and fichier.filename:
                bases = [{"id": l["id"], "x": l["x"], "y": l["y"], "en_panne": False}
                         for l in lire_csv(fichier, ["id", "x", "y"])]

            # 3. Convertir les textes en nombres et vérifier les valeurs
            K = lire_nombre(K, "Le champ « Nombre d'ambulances K »", entier=True)
            R = lire_nombre(R, "Le champ « Rayon R (minutes) »")
            vitesse = lire_nombre(vitesse, "Le champ « Vitesse moyenne (km/h) »")
            if K < 1:
                raise ValueError("Le nombre d'ambulances K doit être au moins 1.")
            if R <= 0:
                raise ValueError("Le rayon R doit être strictement positif (en minutes).")
            if vitesse <= 0:
                raise ValueError("La vitesse moyenne doit être strictement positive (en km/h).")
            communes_num, bases_num = convertir_tableaux(communes, bases)
            if not communes_num or not bases_num:
                raise ValueError("Il faut au moins une commune et une base.")
            noms = [c["nom"] for c in communes_num]
            if len(set(noms)) != len(noms):
                raise ValueError("Deux communes ont le même nom.")

            # 4. Préparer data et params comme dans les tests
            data = {
                "communes": pd.DataFrame(communes_num),
                "sites_candidats": pd.DataFrame([{**b, "type": "base_ambulance"} for b in bases_num]),
            }
            bases_en_panne = [b["id"] for b in bases_num if b["en_panne"]]
            hausse_demande = {c["nom"]: c["hausse"] for c in communes_num if c["hausse"] != 0}
            vitesse_km_min = vitesse / 60   # le module travaille en km par minute
            params = {"nb_ambulances": K, "rayon_minutes": R, "vitesse": vitesse_km_min,
                      "bases_en_panne": bases_en_panne, "hausse_demande": hausse_demande}

            # 5. Contrainte : une ambulance par base, donc K ne peut pas dépasser les bases disponibles
            nb_dispo = len(bases_num) - len(bases_en_panne)
            if nb_dispo == 0:
                raise ValueError("Aucune base n'est disponible : toutes les bases sont en panne.")
            if K > nb_dispo:
                s = pluriel(nb_dispo)
                raise ValueError(f"K = {K} est trop grand : il n'y a que {nb_dispo} base{s} disponible{s} "
                                 f"(une ambulance par base). Choisissez K entre 1 et {nb_dispo}.")

            # 6. Résoudre avec les deux méthodes
            resultat = solve(data, params)
            resultat_glouton = glouton(data, params)

            # 7. S'il y a un scénario (panne ou hausse), on calcule aussi la situation normale
            if bases_en_panne or hausse_demande:
                reference = solve(data, {"nb_ambulances": K, "rayon_minutes": R, "vitesse": vitesse_km_min})

            # 8. La carte et la courbe « couverture selon K » (jusqu'au nombre de bases disponibles)
            carte_html = dessiner_carte(resultat, communes_num, bases_num, R * vitesse_km_min)
            courbe = courbe_couverture(data, params, nb_dispo)
            details = detail_communes(data, params, resultat["solution"]["bases_ouvertes"])

            # 9. Tout s'est bien passé : on affiche les valeurs converties
            communes, bases = communes_num, bases_num
            population_normale = sum(c["population"] for c in communes)
            demande_scenario = sum(c["population"] * (1 + c["hausse"] / 100) for c in communes)

            # 10. Relais M2 -> M3 : enregistrer les bases ouvertes pour les transférer en 1 clic vers M3
            ouvertes_ids = {str(bid) for bid in resultat["solution"].get("bases_ouvertes", [])}
            bases_ouvertes_m3 = [
                {"id": b["id"], "x": float(b["x"]), "y": float(b["y"]), "type": "base_ambulance"}
                for b in bases_num
                if str(b["id"]) in ouvertes_ids
            ]
            if bases_ouvertes_m3:
                taux_cov = round(100 * resultat["objectif"] / demande_scenario, 1) if demande_scenario else 0.0
                relais_payload = {
                    "bases": bases_ouvertes_m3,
                    "vitesse_kmh": float(vitesse),
                    "rayon_minutes": float(R),
                    "nb_ambulances": int(K),
                    "scenario": scenario,
                    "population_couverte": float(resultat["objectif"]),
                    "demande_totale": float(demande_scenario),
                    "taux_couverture": taux_cov,
                    "horodatage": datetime.now().strftime("%d/%m/%Y %H:%M"),
                }
                try:
                    RELAIS_M2_M3.parent.mkdir(parents=True, exist_ok=True)
                    RELAIS_M2_M3.write_text(
                        json.dumps(relais_payload, ensure_ascii=False, indent=2),
                        encoding="utf-8",
                    )
                except OSError:
                    pass

        except ValueError as exc:   # nos messages sont déjà en français
            erreur = str(exc)
            resultat, courbe = None, []

    return render_template(
        "m2_ambulances.html",
        K=K, R=R, vitesse=vitesse, scenario=scenario, scenarios=SCENARIOS,
        communes=communes, bases=bases, erreur=erreur,
        resultat=resultat, resultat_glouton=resultat_glouton,
        reference=reference, carte_html=carte_html, courbe=courbe, details=details,
        population_normale=population_normale, demande_scenario=demande_scenario,
    )