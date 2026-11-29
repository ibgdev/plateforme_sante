"""Routes Flask — Module M8 : Budget et achats de médicaments (attribution des lots d'un appel d'offres)."""

import csv
import io

from flask import Blueprint, render_template, request

from modules.m8_budget import (
    LIBELLES_MODES,
    LIBELLES_REGLES,
    LIBELLES_ZONES,
    NB_PATIENTS_REFERENCE,
    conditions_fournisseurs_par_defaut,
    fournisseurs_par_defaut,
    medicaments_par_defaut,
    remises_groupees_par_defaut,
    solve,
)

bp = Blueprint("m8", __name__, url_prefix="/m8")

COLONNES_MEDICAMENTS = ("id", "nom", "demande", "doses_par_personne", "taux_perte", "priorite", "stock_initial",
                        "volume_unitaire", "conservation", "regle_substitution", "marque_reference", "part_reference",
                        "nb_max_titulaires", "prix_depannage", "duree_conservation")
# Lignes de prix (une par offre : fournisseur × lot × marque).
COLONNES_FOURNISSEURS = ("id", "medicament_id", "marque", "type", "prix", "palier2_qte", "palier2_prix",
                         "palier3_qte", "palier3_prix", "capacite", "frequences", "minimum_commande", "lot", "delai",
                         "qte_min_remise")
# Conditions générales du devis (une ligne par fournisseur).
COLONNES_CONDITIONS = ("id", "nom", "fiabilite", "seuil_remise", "remise_pct", "remise_lots_min", "remise_lots_pct")
COLONNES_GROUPES = ("id", "lots", "remise_pct")

# Les conditionnements sont toujours entiers : un plan avec des boîtes fractionnées n'est pas commandable
# (la relaxation continue n'apparaît que comme comparaison).
CASES_A_COCHER = ("courbe_budget",)

TYPES_PRODUITS = {"princeps": "Princeps", "generique": "Générique", "biosimilaire": "Biosimilaire"}

# Paramètres numériques du formulaire et valeurs du scénario de démonstration.
PARAMETRES_NUMERIQUES = {
    "budget_max": 250000,
    # Taux de service minimal (%) selon la priorité 1 → 5, utilisé seulement si tout ne peut pas être couvert.
    "taux_service_p1": 40,
    "taux_service_p2": 50,
    "taux_service_p3": 60,
    "taux_service_p4": 80,
    "taux_service_p5": 90,
    "facteur_demande": 1,
    "nb_patients_hospitalises": "",
    "semaines_securite_p1": 1,
    "semaines_securite_p2": 1,
    "semaines_securite_p3": 2,
    "semaines_securite_p4": 3,
    "semaines_securite_p5": 4,
    "nb_max_titulaires_lot": 1,  # valeur des lots sans choix propre : mono-attributaire, la norme
    "part_max_fournisseur": 80,
    "marge_capacite": 20,
    "priorite_min_marge": 4,
    "capacite_stockage": 2500,
    "capacite_froid": 40,
    "capacite_congelation": 1.8,
}


def _etat_initial() -> dict:
    """Scénario de démonstration affiché à la première ouverture de la page."""
    return {
        "mode": "automatique",
        "courbe_budget": True,
        **PARAMETRES_NUMERIQUES,
        "medicaments": medicaments_par_defaut(),
        "fournisseurs": fournisseurs_par_defaut(),
        "conditions_fournisseurs": conditions_fournisseurs_par_defaut(),
        "remises_groupees": remises_groupees_par_defaut(),
    }


def _conditions_depuis_offres(offres: list[dict]) -> list[dict]:
    """Ancien format CSV (conditions répétées sur chaque offre) : une ligne de conditions par fournisseur,
    reprise de la première offre qui les renseigne."""
    conditions = {}
    for offre in offres:
        ligne = conditions.setdefault(offre.get("id", ""), {colonne: "" for colonne in COLONNES_CONDITIONS})
        ligne["id"] = offre.get("id", "")
        for colonne in COLONNES_CONDITIONS[1:]:
            if not ligne[colonne] and offre.get(colonne):
                ligne[colonne] = offre[colonne]
    return [ligne for fid, ligne in conditions.items() if fid]


def _lire_csv(fichier, colonnes_obligatoires) -> list[dict]:
    """Lit un CSV importé (séparateur `,` ou `;`) et vérifie la présence des colonnes obligatoires."""
    contenu = fichier.read().decode("utf-8-sig")
    try:
        dialecte = csv.Sniffer().sniff(contenu.splitlines()[0] if contenu else "", delimiters=",;")
    except csv.Error:
        dialecte = csv.excel
    lecteur = csv.DictReader(io.StringIO(contenu), dialect=dialecte)
    colonnes = {c.strip() for c in (lecteur.fieldnames or [])}
    manquantes = [c for c in colonnes_obligatoires if c not in colonnes]
    if manquantes:
        raise ValueError(f"Le fichier « {fichier.filename} » doit contenir les colonnes : {', '.join(manquantes)}.")
    return [{(cle or "").strip(): (valeur or "").strip() for cle, valeur in ligne.items()} for ligne in lecteur]


def _tableau_formulaire(formulaire, prefixe, colonnes) -> list[dict]:
    """Reconstruit un tableau à partir des champs `prefixe_colonne[]` du formulaire."""
    valeurs = {colonne: formulaire.getlist(f"{prefixe}_{colonne}[]") for colonne in colonnes}
    nombre = len(valeurs[colonnes[0]])
    lignes = []
    for index in range(nombre):
        ligne = {colonne: (valeurs[colonne][index].strip() if index < len(valeurs[colonne]) else "")
                 for colonne in colonnes}
        if any(ligne[c] for c in ("id", "nom", "demande", "medicament_id", "prix") if c in ligne):
            lignes.append(ligne)  # les lignes vides sont ignorées
    return lignes


COULEURS_FOURNISSEURS = ("#155e75", "#f59e0b", "#7c3aed", "#16a34a", "#dc2626", "#0ea5e9", "#db2777", "#65a30d")


def _nom_court(identifiant: str, nom: str) -> str:
    """« F4 — GénériLab (laboratoire) » devient « F4 GénériLab » pour les axes des graphiques."""
    nom = (nom or "").split(" (")[0].strip()
    return identifiant if not nom or nom == identifiant else f"{identifiant} {nom}"


def _montant(valeur: float) -> str:
    return f"{valeur:,.0f}".replace(",", " ")


def _donnees_graphiques(resultat) -> dict | None:
    """Séries Plotly : répartition de chaque lot entre titulaires, coût par fournisseur, coût ou couverture par lot."""
    if not resultat or not resultat["solution"]["achats"]:
        return None
    solution = resultat["solution"]
    lots, achats = solution["par_medicament"], solution["achats"]
    ids = [lot["id"] for lot in lots]
    total_lot = {m: sum(a["quantite"] for a in achats if a["medicament_id"] == m) for m in ids}
    noms = {a["fournisseur_id"]: a["fournisseur"] for a in achats}
    # Une couleur fixe par fournisseur, partagée par tous les graphiques.
    couleurs = {f: COULEURS_FOURNISSEURS[i % len(COULEURS_FOURNISSEURS)] for i, f in enumerate(sorted(noms))}

    repartition = []
    for f in sorted(noms):
        parts, motifs, details = [], [], []
        for m in ids:
            liste = [a for a in achats if a["fournisseur_id"] == f and a["medicament_id"] == m]
            quantite = sum(a["quantite"] for a in liste)
            parts.append(round(100 * quantite / total_lot[m], 1) if total_lot[m] else 0)
            motifs.append("/" if any(a["type"] in {"generique", "biosimilaire"} for a in liste) else "")
            details.append(" + ".join(f"{a['marque'] or 'sans marque'} : {_montant(a['quantite'])} u. à {a['prix']:.2f}"
                                      for a in liste) or "—")
        repartition.append({"nom": _nom_court(f, noms[f]), "couleur": couleurs[f],
                            "parts": parts, "motifs": motifs, "details": details})

    pf = solution["par_fournisseur"]
    # En coût minimal, tous les lots sont couverts à 100 % : on montre alors le coût par lot.
    couverture_variable = any(lot["satisfaction"] < 99.9 for lot in lots)
    return {
        "lots": ids,
        "noms": [lot["nom"] for lot in lots],
        "repartition": repartition,
        "fournisseurs": [_nom_court(f["id"], f["nom"]) for f in pf],
        "couleurs_fournisseurs": [couleurs.get(f["id"], COULEURS_FOURNISSEURS[0]) for f in pf],
        "couts_nets": [f["cout"] for f in pf],
        "risques": [f["risque"] for f in pf],
        "details_fournisseurs": [f"achats {_montant(f['montant_brut'])} − remises {_montant(f['remise'])}" for f in pf],
        "par_lot": {
            "titre": "Couverture du besoin net" if couverture_variable else "Coût d'achat par lot",
            "unite": "%" if couverture_variable else "Montant",
            "valeurs": [lot["satisfaction"] if couverture_variable else lot["cout"] for lot in lots],
            "couverture": couverture_variable,
        },
    }


@bp.route("/", methods=["GET", "POST"])
def page_m8():
    """Affiche la page du module M8 et traite la résolution via `modules.m8_budget.solve`."""
    etat = _etat_initial()
    resultat = None
    erreur = None

    if request.method == "POST" and request.form.get("action") != "reinitialiser":
        try:
            formulaire = request.form
            etat["mode"] = formulaire.get("mode", "automatique")
            for case in CASES_A_COCHER:
                etat[case] = formulaire.get(case) == "on"
            for cle in PARAMETRES_NUMERIQUES:
                etat[cle] = formulaire.get(cle, "").strip().replace(",", ".")
            etat["medicaments"] = _tableau_formulaire(formulaire, "med", COLONNES_MEDICAMENTS)
            etat["fournisseurs"] = _tableau_formulaire(formulaire, "off", COLONNES_FOURNISSEURS)
            etat["conditions_fournisseurs"] = _tableau_formulaire(formulaire, "frn", COLONNES_CONDITIONS)
            etat["remises_groupees"] = _tableau_formulaire(formulaire, "grp", COLONNES_GROUPES)

            # L'import CSV remplace le tableau correspondant.
            fichier_lots = request.files.get("csv_medicaments")
            if fichier_lots and fichier_lots.filename:
                etat["medicaments"] = _lire_csv(fichier_lots, ("id", "nom", "demande"))
            fichier_offres = request.files.get("csv_fournisseurs")
            if fichier_offres and fichier_offres.filename:
                etat["fournisseurs"] = _lire_csv(fichier_offres, ("id", "medicament_id", "prix", "capacite"))
                # Ancien format : conditions répétées sur les offres → reprises dans le tableau des conditions.
                if any(c in etat["fournisseurs"][0] for c in COLONNES_CONDITIONS[2:]) if etat["fournisseurs"] else False:
                    etat["conditions_fournisseurs"] = _conditions_depuis_offres(etat["fournisseurs"])
            fichier_conditions = request.files.get("csv_conditions")
            if fichier_conditions and fichier_conditions.filename:
                etat["conditions_fournisseurs"] = _lire_csv(fichier_conditions, ("id",))
            fichier_groupes = request.files.get("csv_remises")
            if fichier_groupes and fichier_groupes.filename:
                etat["remises_groupees"] = _lire_csv(fichier_groupes, COLONNES_GROUPES)

            params = {cle: etat[cle] for cle in PARAMETRES_NUMERIQUES}
            params.update(mode=etat["mode"], achats_entiers=True, **{case: etat[case] for case in CASES_A_COCHER})
            data = {"medicaments": etat["medicaments"], "fournisseurs": etat["fournisseurs"],
                    "conditions_fournisseurs": etat["conditions_fournisseurs"],
                    "remises_groupees": etat["remises_groupees"]}
            resultat = solve(data, params)
        except ValueError as exc:
            erreur = str(exc)

    return render_template(
        "m8_budget.html",
        etat=etat,
        resultat=resultat,
        graphiques=_donnees_graphiques(resultat),
        courbe=(resultat or {}).get("solution", {}).get("courbe_budget"),
        erreur=erreur,
        libelles_modes=LIBELLES_MODES,
        libelles_regles=LIBELLES_REGLES,
        libelles_zones=LIBELLES_ZONES,
        types_produits=TYPES_PRODUITS,
        nb_patients_reference=NB_PATIENTS_REFERENCE,
    )
