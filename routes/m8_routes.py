"""Routes Flask — Module M8 : Budget et achats de médicaments (attribution des lots d'un appel d'offres)."""

import csv
import io
import json
from datetime import datetime

from flask import Blueprint, Response, render_template, request

from modules.m8_budget import (
    LIBELLES_MODES,
    LIBELLES_REGLES,
    LIBELLES_VEN,
    LIBELLES_ZONES,
    cloture_fin_annee,
    conditions_fournisseurs_par_defaut,
    fournisseurs_par_defaut,
    medicaments_par_defaut,
    remises_groupees_par_defaut,
    solve,
)

bp = Blueprint("m8", __name__, url_prefix="/m8")

COLONNES_MEDICAMENTS = ("id", "nom", "demande", "doses_par_personne", "taux_perte", "priorite", "stock_initial",
                        "volume_unitaire", "conservation", "regle_substitution", "marque_reference", "part_reference",
                        "nb_max_titulaires", "prix_depannage", "duree_vie")
# Lignes de prix (une par offre : fournisseur × lot × marque).
COLONNES_FOURNISSEURS = ("id", "medicament_id", "marque", "type", "prix", "palier2_qte", "palier2_prix",
                         "palier3_qte", "palier3_prix", "capacite", "frequences", "minimum_commande", "conditionnement", "delai",
                         "qte_min_remise", "remisable")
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
    "semaines_securite_p1": 1,
    "semaines_securite_p2": 1,
    "semaines_securite_p3": 2,
    "semaines_securite_p4": 3,
    "semaines_securite_p5": 4,
    "nb_max_titulaires_lot": 1,  # valeur des lots sans choix propre : mono-attributaire, la norme
    "part_max_fournisseur": 80,
    # Clause du marché, commune à tous les lots : % de la durée de vie restant au minimum à la livraison.
    "validite_residuelle": 67,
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


def _ancienne_conservation(lot: dict, validite_residuelle) -> dict:
    """Ancien format : « duree_conservation » (jours restants à la livraison) → durée de vie en mois telle que
    durée de vie × validité résiduelle exigée (paramètre du marché) redonne les mêmes jours restants."""
    jours = str(lot.pop("duree_conservation", "") or "").strip()
    if jours and not str(lot.get("duree_vie", "") or "").strip():
        try:
            part = float(str(validite_residuelle).replace(",", ".") or 67) / 100
            lot["duree_vie"] = round(float(jours.replace(",", ".")) / (365 / 12) / part, 4)
        except (ValueError, ZeroDivisionError):
            lot["duree_conservation"] = jours  # valeur ou paramètre invalide : le module le signalera
    return lot


def _rupture(etat: dict, fournisseur: str, facteur: float) -> None:
    for offre in etat["fournisseurs"]:
        if offre["id"] == fournisseur:
            offre["capacite"] = round(offre["capacite"] * facteur)


def _prix_nets(etat: dict, fournisseur: str, lots: tuple) -> None:
    for offre in etat["fournisseurs"]:
        if offre["id"] == fournisseur and offre["medicament_id"] in lots:
            offre["remisable"] = "non"


# Scénarios de démonstration (analyse de scénarios) : libellé, explication, modification des données par défaut.
SCENARIOS = {
    "normal": ("Normal", "Données de démonstration : tout le besoin est couvert au coût minimal.",
               lambda etat: None),
    "epidemie": ("Épidémie (+30 %)", "La demande augmente de 30 % et l'hôpital obtient des crédits exceptionnels "
                 "dans la même proportion (budget 325 000). L'argent ne manque plus : ce sont les capacités des "
                 "fournisseurs qui ne suffisent pas. L'outil répartit la pénurie selon la priorité médicale.",
                 lambda etat: etat.update(facteur_demande=1.3, budget_max=round(etat["budget_max"] * 1.3))),
    "rupture": ("Rupture chez BioCentre (F3)", "Incident de production : BioCentre ne peut livrer que 30 % de ses "
                "capacités. Les autres titulaires prennent le relais autant que possible ; le reste est rationné.",
                lambda etat: _rupture(etat, "F3", 0.3)),
    "prix_nets": ("Génériques à prix net (GénériLab)", "GénériLab (F4) vend le paracétamol, l'amoxicilline et le soluté "
                  "à prix net : ces produits à très faible marge sortent de ses remises. Il ne garde que 3 lots "
                  "remisables (remise multi-lots de 3 % ramenée à 1,5 %) et sa base remisable passe sous le seuil de "
                  "30 000 de sa remise de fin d'année : aucun avoir n'est prévu (voir la clôture de fin d'année).",
                  lambda etat: _prix_nets(etat, "F4", ("L01", "L02", "L08"))),
    "budget": ("Budget serré (180 000)", "Le budget ne couvre pas tout le besoin : l'outil annonce le montant à "
               "demander et propose un plan de repli avec quotas mensuels.",
               lambda etat: etat.update(budget_max=180000)),
}


def _donnees_etat(etat: dict) -> dict:
    return {"medicaments": etat["medicaments"], "fournisseurs": etat["fournisseurs"],
            "conditions_fournisseurs": etat["conditions_fournisseurs"], "remises_groupees": etat["remises_groupees"]}


def _resoudre_etat(etat: dict) -> dict:
    """Résout le problème décrit par l'état du formulaire (paramètres et tableaux)."""
    params = {cle: etat[cle] for cle in PARAMETRES_NUMERIQUES}
    params.update(mode=etat["mode"], achats_entiers=True, **{case: etat[case] for case in CASES_A_COCHER})
    return solve(_donnees_etat(etat), params)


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


# Palette catégorielle accordée à la charte de la plateforme (sarcelle, ambre, bleu, vert, violet, cyan),
# vérifiée pour les daltoniens (écart de couleur entre voisines ≥ 12) et lisible sur fond blanc (contraste ≥ 3:1).
# Au-delà de 6 fournisseurs retenus, les suivants partagent un gris neutre (identifiés par la légende et le survol).
COULEURS_FOURNISSEURS = ("#0d9488", "#d97706", "#2563eb", "#65a30d", "#7c3aed", "#0891b2")
COULEUR_AUTRES = "#94a3b8"


def _nom_court(identifiant: str, nom: str) -> str:
    """« F4 — GénériLab (laboratoire) » devient « F4 GénériLab » pour les axes des graphiques."""
    nom = (nom or "").split(" (")[0].strip()
    return identifiant if not nom or nom == identifiant else f"{identifiant} {nom}"


def _montant(valeur: float) -> str:
    return f"{valeur:,.0f}".replace(",", " ")


def _decimal(valeur: float, decimales: int = 2) -> str:
    """Nombre à la française avec décimales : 1 234,50."""
    return f"{valeur:,.{decimales}f}".replace(",", " ").replace(".", ",")


def _couleurs_fournisseurs(identifiants: list[str], etat: dict | None) -> dict:
    """Une couleur fixe par fournisseur, selon son rang dans l'appel d'offres (et non parmi les seuls retenus) :
    un fournisseur garde sa couleur d'un scénario à l'autre."""
    ordre = []
    for ligne in (etat or {}).get("conditions_fournisseurs", []) + (etat or {}).get("fournisseurs", []):
        fid = str(ligne.get("id") or "").strip()
        if fid and fid not in ordre:
            ordre.append(fid)
    ordre += sorted(f for f in identifiants if f not in ordre)
    return {f: COULEURS_FOURNISSEURS[i] if i < len(COULEURS_FOURNISSEURS) else COULEUR_AUTRES for i, f in enumerate(ordre)}


def _donnees_graphiques(resultat, etat: dict | None = None) -> dict | None:
    """Séries Plotly : budget, coût par fournisseur, achats par lot et par titulaire, couverture par lot."""
    if not resultat or not resultat["solution"]["achats"]:
        return None
    solution = resultat["solution"]
    lots, achats = solution["par_medicament"], solution["achats"]
    ids = [lot["id"] for lot in lots]
    total_lot = {m: sum(a["quantite"] for a in achats if a["medicament_id"] == m) for m in ids}
    noms = {a["fournisseur_id"]: a["fournisseur"] for a in achats}
    # Une couleur fixe par fournisseur, partagée par tous les graphiques.
    couleurs = _couleurs_fournisseurs(list(noms), etat)

    repartition = []
    for f in sorted(noms):
        parts, montants, motifs, details = [], [], [], []
        for m in ids:
            liste = [a for a in achats if a["fournisseur_id"] == f and a["medicament_id"] == m]
            quantite = sum(a["quantite"] for a in liste)
            parts.append(round(100 * quantite / total_lot[m], 1) if total_lot[m] else 0)
            montants.append(round(sum(a["quantite"] * a["prix"] for a in liste), 2))
            motifs.append("/" if any(a["type"] in {"generique", "biosimilaire"} for a in liste) else "")
            details.append(" + ".join(f"{a['marque'] or 'sans marque'} : {_montant(a['quantite'])} u. à {_decimal(a['prix'])}"
                                      for a in liste) or "—")
        repartition.append({"nom": _nom_court(f, noms[f]), "couleur": couleurs[f],
                            "parts": parts, "montants": montants, "motifs": motifs, "details": details})

    # Du fournisseur le plus coûteux au moins coûteux (même ordre dans l'anneau et dans les barres).
    pf = sorted(solution["par_fournisseur"], key=lambda f: -f["cout"])
    # En coût minimal, tous les lots sont couverts à 100 % : on montre alors le coût par lot.
    couverture_variable = any(lot["satisfaction"] < 99.9 for lot in lots)
    par_priorite = []
    for niveau in range(1, 6):
        lots_niveau = [lot for lot in lots if lot["priorite"] == niveau]
        besoin = sum(lot["besoin"] for lot in lots_niveau)
        fourni = sum(min(lot["quantite"], lot["besoin"]) for lot in lots_niveau)
        par_priorite.append({
            "priorite": niveau,
            "pourcentage": round(100 * fourni / besoin, 1) if besoin > 0 else None,
            "nb_lots": len(lots_niveau),
        })
    return {
        "lots": ids,
        "noms": [lot["nom"] for lot in lots],
        "par_priorite": par_priorite,
        "repartition": repartition,
        "fournisseurs": [_nom_court(f["id"], f["nom"]) for f in pf],
        "couleurs_fournisseurs": [couleurs.get(f["id"], COULEUR_AUTRES) for f in pf],
        "couts_nets": [f["cout"] for f in pf],
        "risques": [f["risque"] for f in pf],
        "details_fournisseurs": [f"achats {_montant(f['montant_brut'])} − remises {_montant(f['remise'])}" for f in pf],
        "budget": {"max": solution["budget"]["max"], "consomme": solution["budget"]["consomme"]},
        "par_lot": {
            "titre": "Couverture du besoin net" if couverture_variable else "Coût d'achat par lot",
            "unite": "%" if couverture_variable else "Montant",
            "valeurs": [lot["satisfaction"] if couverture_variable else lot["cout"] for lot in lots],
            "couverture": couverture_variable,
        },
    }


def _horodatage() -> str:
    return datetime.now().strftime("%Y%m%d-%H%M")


def _export_csv(resultat: dict) -> Response:
    """Bons de commande : une section par fournisseur (lignes d'achat puis sous-total), et le total du plan.
    Séparateur « ; », virgule décimale et BOM UTF-8 : le fichier s'ouvre directement dans Excel en français."""
    solution = resultat["solution"]
    tampon = io.StringIO()
    ecrire = csv.writer(tampon, delimiter=";", lineterminator="\r\n").writerow
    ecrire(["Fournisseur (id)", "Fournisseur", "Lot (id)", "Médicament", "Marque", "Type", "Quantité annuelle",
            "Prix unitaire", "Montant", "Livraisons par an", "Quantité par livraison", "Point de commande"])
    par_fournisseur: dict[str, list] = {}
    for achat in solution["achats"]:
        par_fournisseur.setdefault(achat["fournisseur_id"], []).append(achat)
    total = 0.0
    for fid in sorted(par_fournisseur):
        achats = sorted(par_fournisseur[fid], key=lambda a: a["medicament_id"])
        for a in achats:
            ecrire([fid, a["fournisseur"], a["medicament_id"], a["medicament"], a["marque"] or "", a["type"] or "",
                    _decimal(a["quantite"]), _decimal(a["prix"]), _decimal(a["cout"]), a["frequence"],
                    _decimal(a["quantite_livraison"], 1), _decimal(a["point_commande"], 1)])
        sous_total = sum(a["cout"] for a in achats)
        total += sous_total
        ecrire(["", f"Sous-total {fid}", "", "", "", "", "", "", _decimal(sous_total), "", "", ""])
    ecrire([])
    ecrire(["", "Total des bons de commande (prix appliqués)", "", "", "", "", "", "", _decimal(total), "", "", ""])
    couts = solution.get("couts") or {}
    if couts.get("total") is not None:
        ecrire(["", "Coût total du plan (remises comprises)", "", "", "", "", "", "", _decimal(couts["total"]), "", "", ""])
    contenu = "\ufeff" + tampon.getvalue()
    return Response(contenu, mimetype="text/csv; charset=utf-8", headers={
        "Content-Disposition": f'attachment; filename="m8_bons_de_commande_{_horodatage()}.csv"'})


def _export_json(resultat: dict, etat: dict) -> Response:
    """Plan d'achat complet, réutilisable par un autre module ou archivé avec la décision."""
    solution = resultat["solution"]
    plan = {
        "module": "M8 — Budget et achats de médicaments",
        "genere_le": datetime.now().isoformat(timespec="seconds"),
        "statut": resultat.get("statut"),
        "objectif": resultat.get("objectif"),
        "mode": solution.get("mode"),
        "parametres": {cle: etat.get(cle) for cle in (*PARAMETRES_NUMERIQUES, *CASES_A_COCHER, "mode")},
        "couts": solution.get("couts"),
        "budget": solution.get("budget"),
        "achats": solution["achats"],
        "par_fournisseur": solution.get("par_fournisseur"),
        "par_medicament": solution.get("par_medicament"),
    }
    contenu = json.dumps(plan, ensure_ascii=False, indent=2, default=str)
    return Response(contenu, mimetype="application/json; charset=utf-8", headers={
        "Content-Disposition": f'attachment; filename="m8_plan_achat_{_horodatage()}.json"'})


@bp.route("/", methods=["GET", "POST"])
def page_m8():
    """Affiche la page du module M8 et traite la résolution via `modules.m8_budget.solve`."""
    etat = _etat_initial()
    resultat = None
    erreur = None
    cloture, achats_reels = None, {}

    action = request.form.get("action", "") if request.method == "POST" else ""
    if action.startswith("scenario:"):
        # Scénario de démonstration : données par défaut modifiées, puis résolution immédiate.
        cle = action.split(":", 1)[1]
        if cle in SCENARIOS:
            SCENARIOS[cle][2](etat)
            etat["scenario"] = cle
            try:
                resultat = _resoudre_etat(etat)
            except ValueError as exc:
                erreur = str(exc)
    elif request.method == "POST" and action != "reinitialiser":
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
                etat["medicaments"] = [_ancienne_conservation(lot, etat["validite_residuelle"]) for lot in
                                       _lire_csv(fichier_lots, ("id", "nom", "demande"))]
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

            resultat = _resoudre_etat(etat)
            if action in ("export_csv", "export_json"):
                if not resultat["solution"]["achats"]:
                    raise ValueError("Aucun achat à exporter : le plan est vide ou infaisable.")
                return _export_csv(resultat) if action == "export_csv" else _export_json(resultat, etat)
            if action == "cloture":
                # Clôture de l'exercice : avoir de fin d'année selon les achats réellement facturés.
                achats_reels = {cle[len("cloture_"):]: valeur.strip().replace(",", ".")
                                for cle, valeur in formulaire.items() if cle.startswith("cloture_")}
                cloture = cloture_fin_annee(_donnees_etat(etat), achats_reels)
        except ValueError as exc:
            erreur = str(exc)

    return render_template(
        "m8_budget.html",
        etat=etat,
        resultat=resultat,
        graphiques=_donnees_graphiques(resultat, etat),
        courbe=(resultat or {}).get("solution", {}).get("courbe_budget"),
        erreur=erreur,
        cloture=cloture,
        achats_reels=achats_reels,
        libelles_modes=LIBELLES_MODES,
        libelles_regles=LIBELLES_REGLES,
        libelles_ven=LIBELLES_VEN,
        libelles_zones=LIBELLES_ZONES,
        scenarios={cle: (libelle, explication) for cle, (libelle, explication, _) in SCENARIOS.items()},
        types_produits=TYPES_PRODUITS,
    )
