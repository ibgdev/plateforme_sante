"""Module M8 — Budget et achats de médicaments (attribution des lots d'un appel d'offres).

Type    : Optimisation (programmation linéaire, étendue en PLNE)
Outils  : gurobipy (variables duales, analyse de sensibilité, IIS)
Données : medicaments.csv (lots), fournisseurs.csv (offres), remises groupées (optionnel), lien M7
Branche : m8_budget

Positionnement
--------------
L'hôpital (ou son groupement d'achat) lance un appel d'offres pour la durée d'un marché.
Chaque lot = une molécule, un dosage et une forme. Chaque fournisseur répond par un devis :
une marque (princeps, générique, biosimilaire), un prix éventuellement dégressif par tranches,
et des conditions commerciales (remises sur montant, sur nombre de lots, sur groupe de lots).
Le modèle choisit, pour l'ensemble des lots, le ou les titulaires et les volumes attribués.

Modèle mathématique
-------------------
Ensembles
    M : lots ; F : fournisseurs ; J : offres (fournisseur f, lot m, marque) ; K_j : tranches de prix
    de l'offre j ; G : remises groupées (fournisseur f, ensemble de lots M_g) ;
    J_e ⊆ J : offres éligibles (délai acceptable, marque conforme à la règle du lot).
Données
    D_m demande (vaccin : personnes × doses × (1 + perte)), SS_m stock de sécurité (semaines de
    consommation selon la priorité : SS_m = D_m / 52 × s_{w_m}), S0_m stock initial,
    N_m = max(0, D_m + SS_m − S0_m) besoin net, w_m priorité, v_m volume, zone de conservation,
    règle de substitution (libre, part minimale ρ_m de la référence, marque imposée), T_m titulaires max ;
    F_j fréquences de livraison acceptées (livraisons par an), p_jk prix du palier k atteint par la
    quantité PAR LIVRAISON (s_jk seuil, s_j1 = 0, prix dégressif « toutes unités »), C_j capacité annuelle,
    MOQ_j minimum par livraison, L_j conditionnement, délai de livraison ;
    paliers (σ_fk, r_fk) de remise sur montant, paliers (n_fk, r'_fk) de remise si au moins
    n_fk lots obtenus, r_g remise d'un groupe de lots, Qmin_fm quantité minimale du devis pour que le lot m
    compte dans les remises multi-lots de f (à défaut : un conditionnement, c.-à-d. être titulaire),
    φ_f fiabilité, PD_m prix de dépannage du marché (achat d'urgence ailleurs ; à défaut, l'offre la plus
    chère reçue sur le lot),
    δ marge de capacité exigée des lots critiques (priorité ≥ w*) ;
    B budget, V_z capacités, π part max.
Variables
    q_j ≥ 0 quantité annuelle ; w_jfk ∈ {0,1} mode de livraison (fréquence f, palier k) et q_jfk ≥ 0 la quantité
    annuelle livrée selon ce mode ; P_m ≥ 0 stock maximal du lot ; n_j ∈ ℕ conditionnements ;
    x_j ∈ {0,1} offre retenue ; a_fm ∈ {0,1} lot m attribué à f ;
    g_fk, h_g ∈ {0,1} paliers de remise obtenus ; R ≥ 0 montants des remises.
Coûts
    Montant_j = Σ_{f,k} p_jk q_jfk ;  CT = Σ_j Montant_j − Σ R                     (coût réellement payé)
    La remise sur montant (σ_fk, r_fk) est une remise de fin d'année : elle n'entre pas dans le modèle (elle
    dépend des achats réels) ; elle est estimée sur le plan et calculée à la clôture (cloture_fin_annee).
    CR = Σ_j (1 − φ_f) (PD_j q_j − Montant_j)                                  (coût espéré des ruptures, en euros)
         une unité non livrée n'est pas payée au titulaire mais rachetée au prix de dépannage :
         perte = PD − prix payé ; PD_j = max(PD_m, prix de base de j) pour que la perte reste ≥ 0
Contraintes
    (1)  Σ_{j∈m} q_j ≥ N_m                     (coût minimal)
         U_m ≤ Σ_{j∈m} q_j, U_m ≤ N_m, U_m ≥ τ N_m (demande maximale : U_m quantité utile ; on peut
         acheter plus que le besoin pour compléter un conditionnement ou un minimum de commande)
    (2)  q_j ≤ C_j x_j, q_j ≥ MOQ_j x_j                    capacité, titulaire, minimum
    (3)  q_j = Σ_{f,k} q_jfk, Σ_{f,k} w_jfk ≤ 1, f max(s_jk, MOQ_j) w_jfk ≤ q_jfk ≤ C_j w_jfk
         mode de livraison : quantité par livraison Q_j = Σ q_jfk / f, palier atteint et minimum par livraison
    (4)  q_j = L_j n_j                                         conditionnement
    (5)  Σ_{j∈m, réf.} q_j ≥ ρ_m Σ_{j∈m} q_j ; q_j = 0 hors marque imposée
         fréquence f admise seulement si délai_j ≤ 365 / f : la livraison suivante arrive avant que la
         précédente soit consommée (pas de commandes qui se chevauchent)
    (6)  Σ_{j∈m} x_j ≤ T_m ;
         Σ_{j∈m∩f} q_j ≤ π Σ_{j∈m} q_j pour les lots diversifiables (≥ 2 fournisseurs éligibles et
         au moins 2 titulaires autorisés : source unique et marché mono-attributaire en sont exemptés)
    (7)  Σ_{j∈m∩f} q_j ≥ Qmin_fm a_fm                         lot obtenu au sens du devis du fournisseur
    (8)  remises connues dès l'attribution (Montant_f : montant remisable, offres à prix net exclues) :
         remise sur nombre de lots : R_k ≤ r'_fk Montant_f, R_k ≤ r'_fk M_f g_fk, Σ_m a_fm ≥ n_fk g_fk, Σ_k g_fk ≤ 1
         remise groupée : R ≤ r_g Montant_{f,M_g}, R ≤ r_g M_g h_g, a_fm ≥ h_g ∀ m ∈ M_g
    (9)  CT ≤ B ;  P_m ≥ S0_m, P_m ≥ SS_m + Σ_{j∈m} Q_j, Σ_{m∈z} v_m P_m ≤ V_z
         (règle du point de commande : le stock culmine à l'arrivée d'une livraison)
         produits périssables : SS_m + Σ_{j∈m} Q_j ≤ (D_m / 365) × DC_m (DC_m durée de conservation en jours) ;
         en premier entré, premier sorti, la dernière unité livrée est consommée avant d'être périmée
    (10) Σ_f Cap_fm a_fm ≥ (1 + δ) N_m  pour les lots critiques : les titulaires du lot
         doivent pouvoir absorber une hausse de δ de la demande (Cap_fm : capacité de f sur le lot m)
Objectifs (optimisation lexicographique : d'abord soigner, ensuite dépenser le moins possible)
    automatique      : coût minimal si tout le besoin peut être couvert ; sinon (budget ou capacités
                       insuffisants) couverture maximale. C'est le mode proposé dans l'interface.
    coût minimal     : min CT + CR
    demande maximale : max Σ_m (100 w_m / (W N_m)) U_m, puis min CT + CR (lexicographique).
Analyse duale
    PL de la fiche (variables continues, prix de base) : prix duals exacts π (besoin), μ (capacité),
    λ (budget), plages de sensibilité et vérification de la dualité forte (primal = dual).
    PLNE complet : binaires fixés à leur valeur optimale et conditionnements relâchés, duals
    « à titulaires donnés » (approximation, présentée comme telle).
Analyse paramétrique
    Courbe budget → couverture : le modèle « demande maximale » est résolu pour plusieurs budgets,
    de 50 % à 100 % du coût de la couverture totale.
"""

import math
import time
from collections import defaultdict
from typing import Any

import gurobipy as gp
from gurobipy import GRB

MODES = ("cout_minimal", "demande_maximale")
LIBELLES_MODES = {"cout_minimal": "Coût minimal", "demande_maximale": "Demande maximale",
                  "automatique": "Automatique"}
LIBELLES_REGLES = {"libre": "Libre", "part_minimale": "Part minimale de la référence", "imposee": "Marque imposée"}

ZONES = ("ambiante", "froid", "congele")
LIBELLES_ZONES = {"ambiante": "Stockage ambiant", "froid": "Stockage réfrigéré (2–8 °C)",
                  "congele": "Stockage congelé"}
PARAMETRE_ZONE = {"ambiante": "capacite_stockage", "froid": "capacite_froid", "congele": "capacite_congelation"}

# Synonymes acceptés dans les fichiers CSV (après normalisation : minuscules, sans accents).
SYNONYMES_CONSERVATION = {"ambiante": {"ambiante", "ambiant", "temperature_ambiante"},
                          "froid": {"froid", "refrigere", "frigo", "2_8"},
                          "congele": {"congele", "congelateur", "congelation", "surgele"}}
SYNONYMES_REGLES = {"libre": {"libre"}, "part_minimale": {"part_minimale", "part_min", "part_reference", "mixte"},
                    "imposee": {"imposee", "marque_imposee", "impose"}}
TYPES_GENERIQUES = {"generique", "biosimilaire"}

NB_PALIERS = 3                # prix de base + 2 paliers de prix dégressifs
NB_PATIENTS_REFERENCE = 120   # population ayant servi à calibrer la demande (enchaînement M7 → M8)
RATIOS_COURBE = (0.5, 0.6, 0.7, 0.8, 0.85, 0.9, 0.95, 1.0)
TOLERANCE = 1e-6
# Marge sous le seuil du palier suivant (unités par livraison) : plus grande que TOLERANCE, pour qu'une
# quantité acceptée par Gurobi au palier k ne soit jamais lue au palier k + 1 par l'évaluateur.
ECART_PALIER = 1e-5


# ---------------------------------------------------------------------------
# Données de démonstration : marché annuel d'un hôpital régional (~120 patients hospitalisés)
# ---------------------------------------------------------------------------

def medicaments_par_defaut() -> list[dict[str, Any]]:
    """Lots de l'appel d'offres (molécule, dosage, forme) avec leur règle de substitution."""
    lignes = [
        # id, nom, demande annuelle, priorité, stock, volume (L), zone, règle, part réf. (%), doses/pers., perte (%)
        ("L01", "Paracétamol 1 g, comprimé (boîte)", 10800, 2, 1200, 0.15, "ambiante", "libre", 0, 1, 0),
        ("L02", "Amoxicilline 500 mg, gélule (boîte)", 4800, 3, 500, 0.12, "ambiante", "libre", 0, 1, 0),
        ("L03", "Insuline rapide 100 UI/ml, stylo", 3000, 5, 400, 0.05, "froid", "part_minimale", 40, 1, 0),
        ("L04", "Énoxaparine 4000 UI, seringue", 7200, 4, 800, 0.03, "ambiante", "part_minimale", 30, 1, 0),
        ("L05", "Morphine 10 mg, ampoule", 1800, 4, 200, 0.02, "ambiante", "libre", 0, 1, 0),
        ("L06", "Oméprazole 20 mg, gélule (boîte)", 4200, 1, 600, 0.10, "ambiante", "libre", 0, 1, 0),
        ("L07", "Ceftriaxone 1 g, flacon", 3600, 4, 300, 0.08, "ambiante", "libre", 0, 1, 0),
        ("L08", "Chlorure de sodium 0,9 %, poche 500 ml", 14400, 3, 2000, 0.55, "ambiante", "libre", 0, 1, 0),
        ("L09", "Lévothyroxine 100 µg, comprimé (boîte)", 1200, 3, 150, 0.05, "ambiante", "imposee", 0, 1, 0),
        ("L10", "Vaccin COVID-19 ARNm, rappel (dose)", 1500, 3, 0, 0.005, "congele", "imposee", 0, 1, 10),
    ]
    return [
        {"id": i, "nom": nom, "demande": demande, "priorite": prio, "stock_initial": stock,
         "volume_unitaire": volume, "conservation": zone, "regle_substitution": regle,
         # Le soluté salé n'a pas de princeps : pas de marque de référence pour ce lot.
         "marque_reference": {"L10": "Vaccin ARNm X", "L08": ""}.get(i, "Princeps"),
         "part_reference": part, "doses_par_personne": doses, "taux_perte": perte,
         # Choix fait par l'acheteur dans le règlement de consultation : 2 titulaires pour les lots critiques
         # ayant plusieurs fabricants et pour les gros volumes, 1 (mono-attributaire, la norme) sinon.
         "nb_max_titulaires": TITULAIRES_PAR_DEFAUT.get(i, 1),
         # Prix payé lors des achats d'urgence passés (historique de la pharmacie) ; vide = offre la plus chère.
         "prix_depannage": PRIX_DEPANNAGE_PAR_DEFAUT.get(i, ""),
         # Durée de vie totale fixée à la fabrication (mois) ; vide = non périssable sur la durée du marché.
         "duree_vie": DUREE_VIE_PAR_DEFAUT.get(i, "")}
        for i, nom, demande, prio, stock, volume, zone, regle, part, doses, perte in lignes
    ]


# Lots multi-attributaires de la démo : critiques (L03, L04, L05, L07) ou gros volumes (L01, L08).
TITULAIRES_PAR_DEFAUT = {"L01": 2, "L03": 2, "L04": 2, "L05": 2, "L07": 2, "L08": 2}
# Prix de dépannage connus de la pharmacie (achats hors marché des années passées).
# Morphine (stupéfiant, circuit d'urgence difficile) ≈ 2,5 × le princeps ; insuline et ceftriaxone ≈ 1,6 à 2 ×.
PRIX_DEPANNAGE_PAR_DEFAUT = {"L03": 30, "L05": 25, "L07": 12}
# Produits périssables : durée de vie totale fixée à la fabrication (mois). Vaccin ARNm : 6 mois ; avec la
# clause usuelle des marchés (validité résiduelle d'au moins 2/3 à la livraison), il reste ≥ 4 mois à l'arrivée.
DUREE_VIE_PAR_DEFAUT = {"L10": 6}
# Clause du marché (une seule pour tout l'appel d'offres) : part minimale de la durée de vie restant à la livraison.
VALIDITE_RESIDUELLE_DEFAUT = 67   # % ≈ 2/3, la clause usuelle des marchés hospitaliers
JOURS_PAR_MOIS = 365 / 12


# Conditions du devis de chaque fournisseur :
# nom, seuil et remise sur montant (%), délai (j), fiabilité (%), remise si ≥ n lots (n, %).
CONDITIONS_FOURNISSEURS = {
    # Remise de fin d'année par paliers : 2 % dès 30 000 achetés, 5 % dès 60 000.
    "F1": ("PharmaNord (distributeur)", "30000/60000", "2/5", 3, 97, (3, 4)),
    "F2": ("MédiSud (distributeur)", 50000, 3, 2, 99, (0, 0)),
    "F3": ("BioCentre (laboratoire)", 0, 0, 10, 98, (0, 0)),
    # Remise sur le nombre de lots par paliers : 1,5 % dès 2 lots obtenus, 3 % dès 4 lots.
    "F4": ("GénériLab (laboratoire)", 30000, 4, 5, 90, ("2/4", "1.5/3")),
    "F5": ("VaxiPharma (laboratoire)", 40000, 3, 4, 96, (0, 0)),
}
# Quantité minimale écrite dans le devis pour qu'un lot compte dans les remises multi-lots (sinon : être titulaire).
QTE_MIN_REMISE_PAR_DEFAUT = {("F3", "L03"): 500, ("F3", "L04"): 1500, ("F3", "L09"): 300}
# Offres à prix net (produits à très faible marge) : exclues des remises sur montant et sur nombre de lots.
PRIX_NETS_PAR_DEFAUT: set[tuple[str, str, str]] = set()
# Fréquences usuelles d'une pharmacie (hebdomadaire, bimensuelle, mensuelle, trimestrielle, annuelle), proposées
# au modèle quand un devis ne précise pas les siennes.
FREQUENCES_USUELLES = (52, 26, 12, 4, 1)
# Fréquences de livraison acceptées (livraisons par an) : les distributeurs livrent souvent, les laboratoires moins.
FREQUENCES_PAR_DEFAUT = {"F1": "52/26/12", "F2": "52/26/12", "F3": "12/4", "F4": "12/4", "F5": "26/12/4"}
# Conditionnement (taille de lot) par lot.
LOTS_PAR_DEFAUT = {"L01": 10, "L02": 10, "L03": 5, "L04": 10, "L05": 10,
                   "L06": 10, "L07": 10, "L08": 20, "L09": 10, "L10": 6}
# Prix dégressifs selon la quantité PAR LIVRAISON : [(quantité par livraison, prix), ...].
# Livrer moins souvent permet d'atteindre ces paliers, mais demande plus de place.
TRANCHES_PAR_DEFAUT = {
    ("F4", "L01", "Générique A"): [(1500, 1.60), (2500, 1.50)],
    ("F2", "L06", "Générique B"): [(600, 2.30)],
    ("F5", "L04", "Biosimilaire"): [(1000, 5.10)],
    ("F1", "L08", "Marque A"): [(2000, 1.30)],
    ("F5", "L03", "Biosimilaire"): [(500, 13.50)],
    ("F5", "L10", "Vaccin ARNm X"): [(300, 18.50)],
}


def fournisseurs_par_defaut() -> list[dict[str, Any]]:
    """Offres reçues : fournisseur × lot × marque, avec prix, tranches et conditions du devis."""
    offres = [
        # fournisseur, lot, marque, type, prix, capacité annuelle, minimum par livraison
        ("F3", "L01", "Princeps", "princeps", 2.40, 8000, 0),
        ("F1", "L01", "Princeps", "princeps", 2.55, 6000, 0),
        ("F4", "L01", "Générique A", "generique", 1.70, 8000, 200),
        ("F2", "L01", "Générique B", "generique", 1.90, 7000, 0),
        ("F3", "L02", "Princeps", "princeps", 4.90, 5000, 0),
        ("F4", "L02", "Générique A", "generique", 3.70, 5000, 0),
        ("F1", "L02", "Générique B", "generique", 3.95, 3000, 0),
        ("F1", "L02", "Princeps", "princeps", 5.10, 2500, 0),
        ("F3", "L03", "Princeps", "princeps", 18.50, 2500, 0),
        ("F2", "L03", "Princeps", "princeps", 18.90, 1500, 0),
        ("F5", "L03", "Biosimilaire", "biosimilaire", 14.20, 2500, 0),
        ("F3", "L04", "Princeps", "princeps", 6.90, 5000, 125),
        ("F1", "L04", "Princeps", "princeps", 7.20, 3000, 0),
        ("F5", "L04", "Biosimilaire", "biosimilaire", 5.40, 5000, 0),
        ("F2", "L05", "Princeps", "princeps", 9.80, 1500, 0),
        ("F3", "L05", "Princeps", "princeps", 10.40, 1500, 0),
        ("F4", "L05", "Générique A", "generique", 8.60, 2000, 0),
        ("F1", "L06", "Princeps", "princeps", 3.60, 2500, 0),
        ("F4", "L06", "Générique A", "generique", 2.30, 4500, 0),
        ("F2", "L06", "Générique B", "generique", 2.50, 3000, 0),
        ("F3", "L06", "Princeps", "princeps", 3.75, 4500, 0),
        ("F3", "L07", "Princeps", "princeps", 7.90, 2500, 0),
        ("F4", "L07", "Générique A", "generique", 6.20, 3000, 0),
        ("F1", "L07", "Générique B", "generique", 6.60, 1000, 0),  # petit laboratoire : capacité limitée
        ("F2", "L07", "Princeps", "princeps", 8.10, 2000, 0),
        ("F1", "L08", "Marque A", "generique", 1.40, 9000, 250),
        ("F2", "L08", "Marque B", "generique", 1.25, 7000, 170),
        ("F4", "L08", "Marque C", "generique", 1.35, 8000, 0),
        ("F3", "L09", "Princeps", "princeps", 2.90, 1500, 0),
        ("F1", "L09", "Princeps", "princeps", 3.10, 1000, 0),
        ("F4", "L09", "Générique A", "generique", 1.60, 2000, 0),
        ("F5", "L10", "Vaccin ARNm X", "princeps", 19.50, 2000, 0),
        ("F2", "L10", "Vaccin ARNm X", "princeps", 21.00, 1000, 0),
        ("F5", "L10", "Vaccin ARNm Y", "princeps", 17.00, 2000, 0),
    ]
    resultat = []
    for fid, lot, marque, type_, prix, capacite, moq in offres:
        delai = CONDITIONS_FOURNISSEURS[fid][3]
        ligne = {"id": fid, "medicament_id": lot, "marque": marque, "type": type_,
                 "prix": prix, "capacite": capacite, "minimum_commande": moq, "conditionnement": LOTS_PAR_DEFAUT[lot],
                 "delai": delai, "frequences": FREQUENCES_PAR_DEFAUT[fid],
                 "qte_min_remise": QTE_MIN_REMISE_PAR_DEFAUT.get((fid, lot), ""),
                 "remisable": "non" if (fid, lot, marque) in PRIX_NETS_PAR_DEFAUT else "oui"}
        paliers = TRANCHES_PAR_DEFAUT.get((fid, lot, marque), [])
        for numero in range(2, NB_PALIERS + 1):
            seuil_qte, prix_palier = paliers[numero - 2] if numero - 2 < len(paliers) else ("", "")
            ligne[f"palier{numero}_qte"], ligne[f"palier{numero}_prix"] = seuil_qte, prix_palier
        resultat.append(ligne)
    return resultat


def conditions_fournisseurs_par_defaut() -> list[dict[str, Any]]:
    """Conditions générales de chaque devis (une ligne par fournisseur) : fiabilité et remises par paliers."""
    return [{"id": fid, "nom": nom, "fiabilite": fiabilite, "seuil_remise": seuil, "remise_pct": remise,
             "remise_lots_min": nb_lots or "", "remise_lots_pct": remise_lots or ""}
            for fid, (nom, seuil, remise, _, fiabilite, (nb_lots, remise_lots)) in CONDITIONS_FOURNISSEURS.items()]


def remises_groupees_par_defaut() -> list[dict[str, Any]]:
    """Offres groupées : remise si le fournisseur obtient tous les lots du groupe."""
    return [
        {"id": "F3", "lots": "L03+L04+L09", "remise_pct": 6},   # gamme princeps du laboratoire
        {"id": "F2", "lots": "L05+L07", "remise_pct": 5},
    ]


# ---------------------------------------------------------------------------
# Lecture et validation des données
# ---------------------------------------------------------------------------

def _enregistrements(brut: Any) -> list[dict[str, Any]]:
    """Convertit une liste de dictionnaires ou un DataFrame pandas en liste de dictionnaires."""
    return brut.to_dict(orient="records") if hasattr(brut, "to_dict") else [dict(ligne) for ligne in brut]


def _vide(valeur: Any) -> bool:
    return valeur is None or (isinstance(valeur, str) and not valeur.strip()) or (
        isinstance(valeur, float) and valeur != valeur)


def _texte(valeur: Any) -> str:
    return "" if _vide(valeur) else str(valeur).strip()


def _nombre(valeur: Any, champ: str, ligne: str, defaut: float | None = None, minimum: float = 0.0) -> float:
    """Lit un nombre ≥ minimum ; une valeur vide prend la valeur par défaut si elle existe."""
    if _vide(valeur):
        if defaut is None:
            raise ValueError(f"{ligne} : la valeur « {champ} » est obligatoire.")
        return float(defaut)
    try:
        nombre = float(valeur.replace(",", ".")) if isinstance(valeur, str) else float(valeur)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{ligne} : la valeur « {champ} » doit être numérique.") from exc
    if not math.isfinite(nombre):  # « inf », « nan » : acceptés par float() mais sans sens ici
        raise ValueError(f"{ligne} : la valeur « {champ} » doit être un nombre fini.")
    if nombre < minimum:
        raise ValueError(f"{ligne} : la valeur « {champ} » doit être ≥ {minimum:g}.")
    return nombre


def _booleen(valeur: Any) -> bool:
    return _texte(valeur).lower() in {"1", "1.0", "oui", "o", "vrai", "true", "x", "on"}


def _choix(valeur: Any, synonymes: dict[str, set], defaut: str, libelle: str, champ: str) -> str:
    """Reconnaît une valeur parmi une liste de synonymes (sans tenir compte des accents ni de la casse)."""
    texte = _texte(valeur).lower().translate(str.maketrans("éèêàâîôûç", "eeeaaiouc"))
    texte = texte.replace("-", "_").replace(" ", "_")
    if not texte:
        return defaut
    for cle, valeurs in synonymes.items():
        if texte in valeurs:
            return cle
    raise ValueError(f"{libelle} : {champ} inconnue « {valeur} » ({', '.join(synonymes)}).")


def validite_restante(lot: dict, validite_residuelle: float) -> float | None:
    """Validité restante garantie à la livraison (jours) = durée de vie fixée à la fabrication (mois)
    × part minimale exigée par la clause du marché (fraction, commune à tous les lots).
    L'ancienne donnée « duree_conservation » (jours restants à la livraison) reste acceptée."""
    if lot["duree_vie"] is not None:
        return lot["duree_vie"] * JOURS_PAR_MOIS * validite_residuelle
    return lot["jours_restants_saisis"]


def _verifier_marques_reference(lots: list[dict], offres: list[dict]) -> None:
    """Une règle « part minimale » ou « marque imposée » doit viser une marque effectivement proposée."""
    for lot in lots:
        marques = sorted({o["marque"] for o in offres if o["medicament_id"] == lot["id"]})
        if lot["regle"] != "libre" and marques and lot["marque_reference"] not in marques:
            raise ValueError(f"{lot['id']} : la marque de référence « {lot['marque_reference']} » ne correspond à "
                             f"aucune offre reçue pour ce lot (marques proposées : {', '.join(m or '(sans nom)' for m in marques)}).")


def _lire_lots(lots_bruts: list[dict]) -> list[dict]:
    lots = []
    for index, ligne in enumerate(lots_bruts, start=1):
        identifiant = _texte(ligne.get("id"))
        if not identifiant:
            raise ValueError(f"Lot n°{index} : l'identifiant est obligatoire.")
        priorite = _nombre(ligne.get("priorite"), "priorite", identifiant, 1)
        if priorite != int(priorite) or not 1 <= priorite <= 5:
            raise ValueError(f"{identifiant} : la priorité doit être un entier de 1 (non essentiel) à 5 (vital).")
        priorite = int(priorite)
        regle = _choix(ligne.get("regle_substitution"), SYNONYMES_REGLES, "libre", identifiant, "règle de substitution")
        reference = _texte(ligne.get("marque_reference"))
        part = _nombre(ligne.get("part_reference"), "part_reference", identifiant, 0)
        if part > 100:
            raise ValueError(f"{identifiant} : la part de la marque de référence doit être ≤ 100 %.")
        if regle != "libre" and not reference:
            raise ValueError(f"{identifiant} : la règle « {LIBELLES_REGLES[regle]} » exige une marque de référence.")
        if regle == "part_minimale" and part <= 0:
            raise ValueError(f"{identifiant} : la règle « {LIBELLES_REGLES[regle]} » exige une part de la marque de "
                             "référence comprise entre 1 et 100 %.")
        doses = _nombre(ligne.get("doses_par_personne"), "doses_par_personne", identifiant, 1)
        if doses <= 0:
            raise ValueError(f"{identifiant} : le nombre de doses par personne doit être strictement positif.")
        defaut_zone = "froid" if _booleen(ligne.get("refrigere")) else "ambiante"
        titulaires = ligne.get("nb_max_titulaires")
        depannage = ligne.get("prix_depannage")
        duree_vie = ligne.get("duree_vie")
        ancienne = ligne.get("duree_conservation")
        lots.append({
            "id": identifiant,
            "nom": _texte(ligne.get("nom")) or identifiant,
            "demande_saisie": _nombre(ligne.get("demande"), "demande", identifiant),
            "doses_par_personne": doses,
            "taux_perte": _nombre(ligne.get("taux_perte"), "taux_perte", identifiant, 0) / 100,
            "priorite": priorite,
            "stock_initial": _nombre(ligne.get("stock_initial"), "stock_initial", identifiant, 0),
            "volume_unitaire": _nombre(ligne.get("volume_unitaire"), "volume_unitaire", identifiant, 0),
            "conservation": _choix(ligne.get("conservation"), SYNONYMES_CONSERVATION, defaut_zone,
                                   identifiant, "conservation"),
            "regle": regle,
            "marque_reference": reference,
            "part_reference": part / 100 if regle == "part_minimale" else 0.0,
            "nb_max_titulaires": None if _vide(titulaires) else int(_nombre(titulaires, "nb_max_titulaires",
                                                                              identifiant, minimum=1)),
            # Prix d'un achat d'urgence hors marché (historique de la pharmacie, tarif grossiste) ; None = inconnu.
            "prix_depannage_saisi": None if _vide(depannage) else _nombre(depannage, "prix_depannage", identifiant),
            # Validité restante garantie à la livraison (jours) ; None = non périssable à l'échelle du marché.
            "duree_vie": None if _vide(duree_vie) else _nombre(duree_vie, "duree_vie", identifiant, minimum=0.1),
            "jours_restants_saisis": (None if _vide(ancienne)
                                      else _nombre(ancienne, "duree_conservation", identifiant, minimum=1)),
        })
    if not lots:
        raise ValueError("La liste des lots est vide.")
    if len({lot["id"] for lot in lots}) != len(lots):
        raise ValueError("Les identifiants des lots doivent être uniques.")
    return lots


def _lire_frequences(valeur: Any, libelle: str) -> list[int] | None:
    """Fréquences de livraison acceptées (« 52/26/12 ») ; None si le devis n'en précise pas."""
    texte = _texte(valeur)
    for separateur in (",", ";", "+", " "):
        texte = texte.replace(separateur, "/")
    morceaux = [m for m in texte.split("/") if m.strip()]
    if not morceaux:
        return None
    return sorted({int(_nombre(m, "frequences", libelle, minimum=1)) for m in morceaux}, reverse=True)


def _lire_tranches(ligne: dict, prix: float, capacite: float, libelle: str) -> list[tuple[float, float]]:
    """Paliers de prix « toutes unités » selon la quantité par livraison : dès que la quantité livrée
    atteint le seuil, toute la quantité est payée au prix du palier."""
    tranches = [(0.0, prix)]
    for numero in range(2, NB_PALIERS + 1):
        seuil, prix_palier = ligne.get(f"palier{numero}_qte"), ligne.get(f"palier{numero}_prix")
        if _vide(seuil) and _vide(prix_palier):
            continue
        seuil = _nombre(seuil, f"palier{numero}_qte", libelle)
        prix_palier = _nombre(prix_palier, f"palier{numero}_prix", libelle)
        if seuil <= tranches[-1][0] or prix_palier > tranches[-1][1]:
            raise ValueError(f"{libelle} : les paliers doivent avoir des quantités croissantes et des prix dégressifs.")
        if seuil <= capacite:
            tranches.append((seuil, prix_palier))
    return tranches


# Conditions propres au fournisseur, répétées sur chacune de ses offres :
# (clé interne, colonne, valeur initiale, agrégation retenue = la plus contraignante, diviseur).
CONDITIONS_DEVIS = (("fiabilite", "fiabilite", 1.0, min, 100),)
# Remises par paliers du devis : (clé interne, colonne des seuils, colonne des taux, seuil entier ?).
REMISES_DEVIS = (("paliers_volume", "seuil_remise", "remise_pct", False),
                 ("paliers_lots", "remise_lots_min", "remise_lots_pct", True))


def _liste(valeur: Any) -> list[str]:
    """« 30000/60000 » → ["30000", "60000"] (séparateurs / ; ou +)."""
    texte = _texte(valeur)
    for separateur in (";", "+"):
        texte = texte.replace(separateur, "/")
    return [m.strip() for m in texte.split("/") if m.strip()]


def _lire_paliers_remise(seuils: Any, taux: Any, libelle: str, colonne: str, entier: bool) -> list[tuple[float, float]]:
    """Paliers de remise [(seuil, taux)] : le taux du palier le plus élevé atteint s'applique à tout le montant.
    Un taux sans seuil vaut une remise sans condition (seuil 0) ; un taux nul supprime le palier."""
    liste_seuils, liste_taux = _liste(seuils), _liste(taux)
    if not liste_taux or (entier and not liste_seuils):
        return []  # remise sur nombre de lots sans nombre de lots : sans effet
    if not liste_seuils:
        liste_seuils = ["0"] * len(liste_taux)
    if len(liste_seuils) != len(liste_taux):
        raise ValueError(f"{libelle} : « {colonne} » doit avoir autant de seuils que de taux (ex. 30000/60000 et 2/5).")
    paliers = []
    for s, t in zip(liste_seuils, liste_taux):
        seuil, valeur = _nombre(s, colonne, libelle, 0), _nombre(t, colonne, libelle, 0)
        if valeur >= 100:
            raise ValueError(f"{libelle} : une remise doit être inférieure à 100 %.")
        if valeur > 0:
            paliers.append((int(seuil) if entier else seuil, valeur / 100))
    for (s1, t1), (s2, t2) in zip(paliers, paliers[1:]):
        if s2 <= s1 or t2 <= t1:
            raise ValueError(f"{libelle} : les paliers de remise doivent avoir des seuils et des taux croissants.")
    if entier and any(s < 1 for s, _ in paliers):
        raise ValueError(f"{libelle} : le nombre de lots d'une remise doit être au moins 1.")
    return paliers


def _lire_offre(ligne: dict, index: int, ids_lots: set, deja_vues: set) -> tuple[dict, dict]:
    """Valide une ligne de devis ; renvoie l'offre et les conditions du fournisseur lues sur cette ligne."""
    fid, mid, marque = _texte(ligne.get("id")), _texte(ligne.get("medicament_id")), _texte(ligne.get("marque"))
    libelle = f"Offre n°{index} ({fid or '?'} / {mid or '?'}{' / ' + marque if marque else ''})"
    if not fid or not mid:
        raise ValueError(f"{libelle} : le fournisseur et le lot sont obligatoires.")
    if mid not in ids_lots:
        raise ValueError(f"{libelle} : le lot « {mid} » n'existe pas.")
    if (mid, fid, marque) in deja_vues:
        raise ValueError(f"{libelle} : offre en double (même lot, fournisseur et marque).")
    deja_vues.add((mid, fid, marque))
    # Un princeps a toujours un nom commercial : sans marque, aucune règle de substitution ne pourrait le viser.
    if _texte(ligne.get("type")).lower() == "princeps" and not marque:
        raise ValueError(f"{libelle} : une offre de type princeps doit indiquer sa marque commerciale.")
    prix = _nombre(ligne.get("prix"), "prix", libelle)
    capacite = _nombre(ligne.get("capacite"), "capacite", libelle)
    moq = _nombre(ligne.get("minimum_commande"), "minimum_commande", libelle, 0)
    # « conditionnement » ; l'ancien nom « lot » (ambigu avec le lot de l'appel d'offres) reste accepté.
    brut = ligne.get("conditionnement")
    conditionnement = _nombre(brut if not _vide(brut) else ligne.get("lot"), "conditionnement", libelle, 1)
    if conditionnement <= 0:
        raise ValueError(f"{libelle} : le conditionnement doit être strictement positif.")
    if moq > capacite:
        raise ValueError(f"{libelle} : le minimum de commande dépasse la capacité.")
    conditions = {cle: _nombre(ligne.get(colonne), colonne, libelle, 100 if cle == "fiabilite" else 0) / diviseur
                  for cle, colonne, _, _, diviseur in CONDITIONS_DEVIS}
    if conditions["fiabilite"] > 1:
        raise ValueError(f"{libelle} : la fiabilité doit être comprise entre 0 et 100 %.")
    for cle, seuils, taux, entier in REMISES_DEVIS:
        conditions[cle] = _lire_paliers_remise(ligne.get(seuils), ligne.get(taux), libelle, seuils, entier)
    offre = {"fournisseur_id": fid, "medicament_id": mid, "marque": marque,
             "type": _texte(ligne.get("type")).lower(), "prix": prix,
             "tranches": _lire_tranches(ligne, prix, capacite, libelle),
             "capacite": capacite, "minimum_commande": moq, "lot": conditionnement,
             "delai": _nombre(ligne.get("delai"), "delai", libelle, 0),
             "frequences": _lire_frequences(ligne.get("frequences"), libelle),
             # Quantité minimale annoncée par le fournisseur pour que ce lot compte dans ses remises multi-lots.
             "qte_min_remise": _nombre(ligne.get("qte_min_remise"), "qte_min_remise", libelle, 0),
             # Produit vendu à prix net (faible marge, prix réglementé) : hors remises sur montant et sur nombre de lots.
             "remisable": _remisable(ligne.get("remisable"), libelle)}
    return offre, conditions


def _remisable(valeur: Any, libelle: str) -> bool:
    """« oui » (ou vide) : l'offre entre dans les remises du devis ; « non » : prix net, non remisable."""
    texte = _texte(valeur).lower()
    if not texte or _booleen(texte):
        return True
    if texte in {"0", "0.0", "non", "n", "faux", "false", "off", "net", "prix net"}:
        return False
    raise ValueError(f"{libelle} : « remisable » doit valoir oui ou non (prix net).")


def _lire_groupes(lignes: list[dict], offres: list[dict], fournisseurs: dict) -> list[dict]:
    proposes = {(o["fournisseur_id"], o["medicament_id"]) for o in offres}
    groupes = []
    for index, ligne in enumerate(lignes, start=1):
        fid = _texte(ligne.get("id"))
        libelle = f"Remise groupée n°{index} ({fid or '?'})"
        lots = [l.strip() for l in _texte(ligne.get("lots")).replace(",", "+").replace(";", "+").split("+") if l.strip()]
        if fid not in fournisseurs:
            raise ValueError(f"{libelle} : le fournisseur « {fid} » n'a déposé aucune offre.")
        if len(lots) < 2 or len(set(lots)) != len(lots):
            raise ValueError(f"{libelle} : indiquez au moins deux lots distincts (ex. L03+L04).")
        for lot in lots:
            if (fid, lot) not in proposes:
                raise ValueError(f"{libelle} : le fournisseur n'a pas fait d'offre sur le lot « {lot} ».")
        taux = _nombre(ligne.get("remise_pct"), "remise_pct", libelle)
        if not 0 < taux < 100:
            raise ValueError(f"{libelle} : la remise doit être comprise entre 0 et 100 %.")
        groupes.append({"fournisseur_id": fid, "lots": lots, "taux": taux / 100,
                        "libelle": f"{fid} : {' + '.join(lots)} (−{taux:g} %)"})
    return groupes


def _appliquer_conditions(lignes: list[dict], fournisseurs: dict) -> None:
    """Conditions générales du devis (une ligne par fournisseur). Elles font foi pour les fournisseurs listés ;
    une case vide signifie « condition absente » (pas de remise, fiabilité 100 %). Un fournisseur sans offre
    est ignoré."""
    vus = set()
    for ligne in lignes:
        fid = _texte(ligne.get("id"))
        if not fid:
            continue
        if fid in vus:
            raise ValueError(f"Conditions du fournisseur {fid} : une seule ligne par fournisseur.")
        vus.add(fid)
        if fid not in fournisseurs:
            continue
        libelle, c = f"Conditions du fournisseur {fid}", fournisseurs[fid]
        c["nom"] = _texte(ligne.get("nom")) or c["nom"]
        c["fiabilite"] = _nombre(ligne.get("fiabilite"), "fiabilite", libelle, 100) / 100
        if c["fiabilite"] > 1:
            raise ValueError(f"{libelle} : la fiabilité doit être comprise entre 0 et 100 %.")
        for cle, seuils, taux, entier in REMISES_DEVIS:
            c[cle] = _lire_paliers_remise(ligne.get(seuils), ligne.get(taux), libelle, seuils, entier)


def preparer_donnees(data: dict) -> tuple[list[dict], list[dict], dict[str, dict], list[dict]]:
    """Retourne (lots, offres, fournisseurs, remises groupées) validés ; démo si `data` est vide."""
    data = data or {}
    brut_lots, brut_offres, brut_groupes = data.get("medicaments"), data.get("fournisseurs"), data.get("remises_groupees")
    brut_conditions = data.get("conditions_fournisseurs")
    lots = _lire_lots(medicaments_par_defaut() if brut_lots is None else _enregistrements(brut_lots))
    ids_lots = {lot["id"] for lot in lots}

    offres, fournisseurs, deja_vues = [], {}, set()
    for index, ligne in enumerate(fournisseurs_par_defaut() if brut_offres is None else _enregistrements(brut_offres),
                                  start=1):
        offre, conditions = _lire_offre(ligne, index, ids_lots, deja_vues)
        offres.append(offre)
        fid = offre["fournisseur_id"]
        c = fournisseurs.setdefault(fid, {"id": fid, "nom": "", **{cle: init for cle, _, init, _, _ in CONDITIONS_DEVIS},
                                          **{cle: None for cle, *_ in REMISES_DEVIS}})
        c["nom"] = c["nom"] or _texte(ligne.get("nom")) or fid
        for cle, _, _, agregation, _ in CONDITIONS_DEVIS:
            c[cle] = agregation(c[cle], conditions[cle])
        # Les paliers de remise sont propres au fournisseur : la première ligne qui les renseigne fait foi,
        # une ligne contradictoire est une erreur de saisie.
        for cle, *_ in REMISES_DEVIS:
            if conditions[cle]:
                if c[cle] and c[cle] != conditions[cle]:
                    raise ValueError(f"Fournisseur {fid} : paliers de remise différents d'une offre à l'autre.")
                c[cle] = conditions[cle]
    # Conditions générales (tableau « Fournisseurs ») ; à défaut, celles lues sur les lignes d'offres
    # (anciens fichiers où chaque offre répétait les conditions de son fournisseur).
    if brut_conditions is None:
        lignes_conditions = conditions_fournisseurs_par_defaut() if brut_offres is None else []
    else:
        lignes_conditions = _enregistrements(brut_conditions)
    _appliquer_conditions(lignes_conditions, fournisseurs)
    for c in fournisseurs.values():
        for cle, *_ in REMISES_DEVIS:
            c[cle] = c[cle] or []
    for offre in offres:
        offre["fournisseur"] = fournisseurs[offre["fournisseur_id"]]["nom"]
    _verifier_marques_reference(lots, offres)

    # Les remises groupées de démonstration ne s'appliquent qu'aux offres de démonstration.
    if brut_groupes is None:
        lignes_groupes = remises_groupees_par_defaut() if brut_offres is None else []
    else:
        lignes_groupes = _enregistrements(brut_groupes)
    return lots, offres, fournisseurs, _lire_groupes(lignes_groupes, offres, fournisseurs)


# ---------------------------------------------------------------------------
# Paramètres et contexte de résolution
# ---------------------------------------------------------------------------

def _optionnel(params: dict, cle: str, minimum: float = 0.0) -> float | None:
    valeur = params.get(cle)
    return None if _vide(valeur) else _nombre(valeur, cle, "Paramètre", minimum=minimum)


def _pourcentage(params: dict, cle: str, defaut: float, maximum: float = 100) -> float:
    valeur = _nombre(params.get(cle), cle, "Paramètre", defaut)
    if valeur > maximum:
        raise ValueError(f"Le paramètre « {cle} » doit être ≤ {maximum:g} %.")
    return valeur / 100


def _entier_optionnel(params: dict, cle: str) -> int | None:
    valeur = _optionnel(params, cle, minimum=1)
    return None if valeur is None else int(valeur)


def _semaines_securite(params: dict) -> list[float] | None:
    """Stock de sécurité de l'hôpital en semaines de consommation, pour les priorités 1 à 5."""
    valeurs = [params.get(f"semaines_securite_p{k}") for k in range(1, 6)]
    if all(_vide(v) for v in valeurs):
        return None
    return [_nombre(v, f"semaines_securite_p{k}", "Paramètre", 0) for k, v in enumerate(valeurs, start=1)]


def _taux_service_par_priorite(params: dict) -> list[float] | None:
    """Taux de service minimal (fraction du besoin net) pour les priorités 1 à 5 ; None si non renseigné.
    Un champ vide vaut 0 % : le lot peut alors être réduit sans plancher."""
    valeurs = [params.get(f"taux_service_p{k}") for k in range(1, 6)]
    if all(_vide(v) for v in valeurs):
        return None
    return [_pourcentage(params, f"taux_service_p{k}", 0) for k in range(1, 6)]


# Classification VEN de l'OMS (vital, essentiel, non essentiel), utilisée pour prioriser les achats quand le
# budget ou les produits manquent. Correspondance retenue avec la priorité 1 à 5.
LIBELLES_VEN = {"V": "Vital", "E": "Essentiel", "N": "Non essentiel"}
MOIS = ("janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août", "septembre", "octobre",
        "novembre", "décembre")


def classe_ven(priorite: float) -> str:
    """Priorité 4-5 : vital ; 2-3 : essentiel ; 1 : non essentiel."""
    return "V" if priorite >= 4 else "E" if priorite >= 2 else "N"


def quota_de_repli(lot: dict, quantite: float) -> dict[str, Any]:
    """Lot couvert partiellement : quota mensuel à appliquer dès janvier pour que la quantité prévue dure toute
    l'année sans entamer le stock de sécurité, et mois où le stock serait épuisé sans restriction."""
    conso = lot["demande"] / 12
    if lot["besoin"] <= 0 or conso <= 0 or quantite >= lot["besoin"] - TOLERANCE:
        return {}
    disponible = lot["stock_initial"] + quantite
    utilisable = max(0.0, disponible - lot["securite"])
    mois = disponible / conso
    return {"conso_mensuelle": round(conso, 1), "quota_mensuel": round(utilisable / 12, 1),
            "taux_quota": round(100 * utilisable / lot["demande"], 1),
            "epuisement": MOIS[int(mois)] if mois < 12 else None}


def classe_priorite(priorite: float) -> int:
    """Classe de priorité entière entre 1 et 5 (arrondi au plus proche)."""
    return min(5, max(1, int(priorite + 0.5)))


def lire_parametres(params: dict) -> dict[str, Any]:
    """Normalise les paramètres ; les valeurs par défaut désactivent les extensions.

    Toutes les saisies sont contrôlées avant de signaler un problème : l'utilisateur reçoit en une fois
    la liste complète des erreurs (une par ligne) au lieu de les découvrir une à une."""
    params = params or {}
    erreurs: list[str] = []

    def lire(fonction, *args, repli=None, **options):
        try:
            return fonction(*args, **options)
        except ValueError as exc:
            erreurs.append(str(exc))
            return repli

    mode = params.get("mode") or "cout_minimal"
    if mode not in MODES:
        erreurs.append(f"Mode inconnu « {mode} » (attendu : {', '.join(MODES)}).")
        mode = "cout_minimal"
    facteur = lire(_nombre, params.get("facteur_demande"), "facteur_demande", "Paramètre", 1, repli=1.0)
    nb_patients = lire(_optionnel, params, "nb_patients_hospitalises")
    if nb_patients is not None:
        reference = lire(_nombre, params.get("nb_patients_reference"), "nb_patients_reference", "Paramètre",
                         NB_PATIENTS_REFERENCE, repli=float(NB_PATIENTS_REFERENCE))
        if reference <= 0:
            erreurs.append("Le nombre de patients de référence doit être strictement positif.")
        else:
            facteur *= nb_patients / reference
    p = {
        "mode": mode,
        "budget": lire(_optionnel, params, "budget_max"),
        "facteur_demande": facteur,
        "taux_securite": lire(_pourcentage, params, "taux_securite", 0, maximum=1000, repli=0.0),
        "semaines_securite": lire(_semaines_securite, params),
        "marge_capacite": lire(_pourcentage, params, "marge_capacite", 0, maximum=1000, repli=0.0),
        "priorite_min_marge": lire(_nombre, params.get("priorite_min_marge"), "priorite_min_marge", "Paramètre", 4,
                                   repli=4.0),
        "courbe_budget": _booleen(params.get("courbe_budget")),
        "taux_service_min": lire(_pourcentage, params, "taux_service_min", 0, repli=0.0),
        "taux_service": lire(_taux_service_par_priorite, params),
        "part_max": lire(_pourcentage, params, "part_max_fournisseur", 100, repli=1.0),
        "validite_residuelle": lire(_pourcentage, params, "validite_residuelle", VALIDITE_RESIDUELLE_DEFAUT,
                                    repli=VALIDITE_RESIDUELLE_DEFAUT / 100),
        "nb_max_titulaires_lot": lire(_entier_optionnel, params, "nb_max_titulaires_lot"),
        "nb_livraisons": lire(_optionnel, params, "nb_livraisons", minimum=1),
        "ignorer_fiabilite": _booleen(params.get("ignorer_fiabilite")),
        # Crise sévère (mode automatique) : planchers de service garantis en fraction commune maximale (max-min).
        "planchers_adaptatifs": _booleen(params.get("planchers_adaptatifs")),
        "achats_entiers": _booleen(params.get("achats_entiers")),
        "limite_temps": lire(_nombre, params.get("limite_temps"), "limite_temps", "Paramètre", 30, minimum=0.1,
                             repli=30.0),
        **{cle: lire(_optionnel, params, cle) for cle in PARAMETRE_ZONE.values()},
    }
    if p["part_max"] <= 0:
        erreurs.append("La part maximale par fournisseur doit être strictement positive.")
    if p["validite_residuelle"] <= 0:
        erreurs.append("La validité résiduelle exigée à la livraison doit être comprise entre 0 et 100 %.")
    if erreurs:
        raise ValueError("\n".join(erreurs))
    return p


def _contexte(data: dict, params: dict, sans_substitution: bool = False,
              sans_conditions_croisees: bool = False, sans_peremption: bool = False) -> dict[str, Any]:
    """Prépare les données dérivées (besoin net, éligibilité, poids) et les index des offres.

    `sans_conditions_croisees` neutralise tout ce qui relie les lots entre eux (remises sur montant,
    sur nombre de lots, remises groupées, budget) : on obtient
    alors le « meilleur devis lot par lot ».
    """
    p = lire_parametres(params)
    lots, offres, fournisseurs, groupes = preparer_donnees(data)
    if sans_conditions_croisees:
        for c in fournisseurs.values():
            c.update(paliers_volume=[], paliers_lots=[])
        groupes = []
        p.update(budget=None)
    for lot in lots:
        lot["duree_conservation"] = None if sans_peremption else validite_restante(lot, p["validite_residuelle"])

    # Prix de dépannage : celui du marché saisi par la pharmacie, sinon l'offre la plus chère reçue sur le lot
    # (un fournisseur non retenu reste une source de dépannage ; estimation prudente, l'urgence coûte souvent plus).
    prix_max = defaultdict(float)
    for offre in offres:
        prix_max[offre["medicament_id"]] = max(prix_max[offre["medicament_id"]], offre["prix"])
    for lot in lots:
        lot["prix_depannage"] = (lot["prix_depannage_saisi"] if lot["prix_depannage_saisi"] is not None
                                 else prix_max[lot["id"]])
    for lot in lots:
        lot["demande"] = (lot["demande_saisie"] * lot["doses_par_personne"] * (1 + lot["taux_perte"])
                          * p["facteur_demande"])
        if p["semaines_securite"] is not None:
            lot["semaines_securite"] = p["semaines_securite"][classe_priorite(lot["priorite"]) - 1]
            lot["securite"] = lot["demande"] / 52 * lot["semaines_securite"]
        else:
            lot["semaines_securite"] = round(52 * p["taux_securite"], 1)
            lot["securite"] = lot["demande"] * p["taux_securite"]
        # Plancher de service (si tout ne peut pas être couvert) : selon la priorité, sinon taux unique.
        lot["service_min"] = (p["taux_service"][classe_priorite(lot["priorite"]) - 1]
                              if p["taux_service"] is not None else p["taux_service_min"])
        lot["marge"] = p["marge_capacite"] if lot["priorite"] >= p["priorite_min_marge"] else 0.0
        lot["besoin"] = max(0.0, lot["demande"] + lot["securite"] - lot["stock_initial"])
        lot["titulaires_max"] = lot["nb_max_titulaires"] or p["nb_max_titulaires_lot"]
    # Poids de service : les niveaux de priorité sont ordonnés de manière strictement décroissante.
    # La priorité 5 domine largement les niveaux inférieurs ; 100 % de tous les besoins vaut 100 points.
    poids_total = sum(10 ** (classe_priorite(lot["priorite"]) - 1) for lot in lots if lot["besoin"] > 0)
    for lot in lots:
        poids_priorite = 10 ** (classe_priorite(lot["priorite"]) - 1)
        lot["poids_service"] = 100 * poids_priorite / (poids_total * lot["besoin"]) if lot["besoin"] > 0 else 0.0

    par_id = {lot["id"]: lot for lot in lots}
    for offre in offres:
        lot = par_id[offre["medicament_id"]]
        offre["reference"] = bool(lot["marque_reference"]) and offre["marque"] == lot["marque_reference"]
        raisons = []
        if (lot["regle"] == "imposee" or sans_substitution) and lot["marque_reference"] and not offre["reference"]:
            raisons.append("marque non autorisée")
        # Modes de livraison (fréquence f, palier k) compatibles avec la capacité annuelle :
        # la quantité par livraison doit atteindre le seuil du palier et le minimum par livraison.
        # Devis sans fréquence imposée : le modèle choisit parmi les fréquences usuelles d'une pharmacie
        # (ou, pour un appel programmatique, la fréquence unique `nb_livraisons`).
        menu = offre["frequences"] or ([max(1, int(round(p["nb_livraisons"])))] if p["nb_livraisons"] is not None
                                       else list(FREQUENCES_USUELLES))
        # Délai et fréquence : la commande suivante doit être livrée avant que la livraison reçue soit
        # consommée, donc délai ≤ intervalle entre deux livraisons (365 / f). Un fournisseur lent n'est pas
        # exclu : il doit livrer moins souvent, en plus grosses quantités.
        offre["menu"] = [f for f in menu if offre["delai"] <= 365 / f + TOLERANCE]
        if not offre["menu"]:
            raisons.append(f"délai {offre['delai']:g} j plus long que l'intervalle entre livraisons "
                           f"({365 / min(menu):.0f} j au plus)")
            offre["menu"] = menu  # offre écartée ; menu conservé pour l'évaluation d'un plan qui l'utiliserait
        offre["minimum_annuel"] = offre["minimum_commande"] * min(offre["menu"])
        offre["modes"] = [(f, k) for f in offre["menu"] for k, (seuil, _) in enumerate(offre["tranches"])
                          if f * max(seuil, offre["minimum_commande"]) <= offre["capacite"] + TOLERANCE]
        if offre["minimum_commande"] == 0:
            # Dominance : au palier de base sans minimum par livraison, livrer plus souvent coûte le même prix,
            # occupe moins de place et laisse plus de marge sous le palier suivant. Seule la fréquence la plus
            # élevée est utile ; les autres modes sont supprimés (moins de binaires, PL pur si rien d'autre).
            plus_frequente = max(f for f, k in offre["modes"] if k == 0) if offre["modes"] else None
            offre["modes"] = [(f, k) for f, k in offre["modes"] if k > 0 or f == plus_frequente]
        if not offre["modes"]:
            raisons.append("minimum par livraison incompatible avec la capacité")
        offre["eligible"], offre["raison"] = not raisons, ", ".join(raisons)
        # Risque de rupture : probabilité (1 − fiabilité) ; une unité non livrée est rachetée au prix de
        # dépannage, la perte par unité est PD − prix payé. Le risque reste ainsi un montant en euros ; la
        # gravité clinique est traitée par le stock de sécurité, le taux de service et la marge.
        offre["coef_risque"] = 0.0 if p["ignorer_fiabilite"] else 1 - fournisseurs[offre["fournisseur_id"]]["fiabilite"]
        offre["prix_depannage"] = max(lot["prix_depannage"], offre["prix"])

    # Index des offres éligibles (numéros j) : par lot, par fournisseur et par couple (fournisseur, lot).
    eligibles = [o for o in offres if o["eligible"]]
    par_lot, par_fournisseur, par_couple = defaultdict(list), defaultdict(list), defaultdict(list)
    for j, o in enumerate(eligibles):
        par_lot[o["medicament_id"]].append(j)
        par_fournisseur[o["fournisseur_id"]].append(j)
        par_couple[(o["fournisseur_id"], o["medicament_id"])].append(j)
    capacite_couple = {cle: sum(eligibles[j]["capacite"] for j in js) for cle, js in par_couple.items()}
    # Quantité à atteindre pour qu'un lot compte comme obtenu par f (remises multi-lots, marge) : celle du devis,
    # sinon un conditionnement (être titulaire du lot).
    minimum_couple = {cle: max(max(eligibles[j]["qte_min_remise"] for j in js), min(eligibles[j]["lot"] for j in js))
                      for cle, js in par_couple.items()}

    for lot in lots:
        # La diversification n'a de sens que s'il existe au moins deux sources et deux titulaires possibles.
        lot["nb_sources"] = len({eligibles[j]["fournisseur_id"] for j in par_lot[lot["id"]]})
        lot["diversifie"] = (p["part_max"] < 1 and lot["besoin"] > 0 and lot["nb_sources"] >= 2
                             and (lot["titulaires_max"] is None or lot["titulaires_max"] >= 2))
    return {"p": p, "meds": lots, "par_id": par_id, "offres": offres, "fournisseurs": fournisseurs,
            "groupes": groupes, "eligibles": eligibles, "offres_lot": par_lot, "offres_fournisseur": par_fournisseur,
            "offres_couple": par_couple, "capacite_couple": capacite_couple, "minimum_couple": minimum_couple}


def _cle(offre: dict) -> tuple[str, str, str]:
    return offre["medicament_id"], offre["fournisseur_id"], offre["marque"]


def _fini(valeur: float, decimales: int = 4) -> float | None:
    """Remplace les infinis Gurobi (±1e100) par None pour l'affichage et le JSON."""
    return None if abs(valeur) >= GRB.INFINITY else round(valeur, decimales)


def risque_offre(offre: dict, quantite, montant):
    """Coût espéré des ruptures d'une offre : (1 − fiabilité) × ω × (prix de dépannage × quantité − montant payé).
    Linéaire en la quantité et le montant : utilisable tel quel dans le modèle Gurobi."""
    return offre["coef_risque"] * (offre["prix_depannage"] * quantite - montant)


def prix_applique(offre: dict, par_livraison: float) -> float:
    """Prix unitaire du palier atteint par la quantité par livraison (prix dégressif « toutes unités »)."""
    return [prix for seuil, prix in offre["tranches"] if par_livraison >= seuil - TOLERANCE][-1]


def _frequence_par_defaut(offre: dict, quantite: float) -> int:
    """Fréquence retenue quand un plan ne la précise pas (heuristiques) : celle qui respecte le minimum par
    livraison et donne le meilleur prix ; à prix égal, la plus fréquente (moins de stock)."""
    return min(offre["menu"], key=lambda f: (quantite / f < offre["minimum_commande"] - TOLERANCE,
                                             prix_applique(offre, quantite / f), -f))


def consommable_avant_peremption(lot: dict) -> float:
    """Quantité consommée pendant la durée de conservation : le stock à l'arrivée d'une livraison ne doit
    pas la dépasser, sinon les dernières unités livrées périment avant d'être utilisées."""
    return lot["demande"] / 365 * lot["duree_conservation"]


def stock_maximal(lot: dict, livraison: float) -> float:
    """Règle du point de commande : on recommande quand le stock atteint consommation pendant le délai +
    stock de sécurité ; à l'arrivée de la livraison, le stock culmine à stock de sécurité + quantité livrée
    (ou au stock initial s'il est plus élevé)."""
    return max(lot["stock_initial"], lot["securite"] + livraison) if livraison > 0 else lot["stock_initial"]


def _volumes(ctx: dict, livre: dict) -> dict[str, float]:
    """Volume maximal à loger par zone de conservation (livre : quantités par livraison par lot)."""
    termes = defaultdict(list)
    for lot in ctx["meds"]:
        termes[lot["conservation"]].append(lot["volume_unitaire"] * stock_maximal(lot, livre.get(lot["id"], 0.0)))
    return {zone: sum(valeurs) for zone, valeurs in termes.items()}  # sum() compense les erreurs d'arrondi


# ---------------------------------------------------------------------------
# Évaluation d'un plan d'achat : même calcul de coût réel pour toutes les méthodes
# ---------------------------------------------------------------------------

def remise_fin_annee(paliers: list[tuple[float, float]], montant: float) -> dict[str, Any]:
    """Remise de fin d'année (remise sur montant) due sur un montant remisable : taux du palier le plus élevé
    atteint, appliqué à tout le montant, et ce qu'il manque pour atteindre le palier suivant."""
    taux = max((t for s, t in paliers if montant >= s - 1e-6), default=0.0)
    suivant = next(((s, t) for s, t in paliers if montant < s - 1e-6), None)
    return {"montant": round(montant, 2), "taux": round(100 * taux, 2), "remise": round(taux * montant, 2),
            "seuil_suivant": suivant[0] if suivant else None,
            "taux_suivant": round(100 * suivant[1], 2) if suivant else None,
            "manque": round(suivant[0] - montant, 2) if suivant else None}


def cloture_fin_annee(data: dict, achats_reels: dict[str, Any]) -> list[dict[str, Any]]:
    """Clôture de l'exercice : avoir de fin d'année dû par chaque fournisseur selon les achats remisables
    réellement facturés dans l'année et les paliers de remise de son devis (appel d'offres)."""
    _, _, fournisseurs, _ = preparer_donnees(data)
    lignes = []
    for f, c in fournisseurs.items():
        if not c["paliers_volume"] or _vide(achats_reels.get(f)):
            continue
        montant = _nombre(achats_reels[f], "achats réels", f"Clôture {f}")
        lignes.append({"id": f, "nom": c["nom"], **remise_fin_annee(c["paliers_volume"], montant)})
    return lignes


def evaluer_plan(quantites: dict, ctx: dict, frequences: dict | None = None) -> dict[str, Any]:
    """Coût réel d'un plan (paliers, trois types de remises, risque) et contraintes violées.
    `frequences` : livraisons par an de chaque offre ; à défaut, celle qui donne le meilleur prix."""
    p, lots = ctx["p"], ctx["par_id"]
    violations, livre, frequences_retenues = [], defaultdict(float), {}
    montant_offre, montant_f, montant_fm = {}, defaultdict(float), defaultdict(float)
    servie, reference, qte_fm, titulaires = defaultdict(float), defaultdict(float), defaultdict(float), defaultdict(int)
    remisable_f, qte_fm_remisable = defaultdict(float), defaultdict(float)
    for offre in ctx["offres"]:
        k = _cle(offre)
        qte = quantites.get(k, 0.0)
        if qte <= TOLERANCE:
            continue
        f, m = offre["fournisseur_id"], offre["medicament_id"]
        nom = f"{f}/{m}"
        if not offre["eligible"]:
            violations.append(f"{nom} : offre non éligible ({offre['raison']})")
        if qte > offre["capacite"] + TOLERANCE:
            violations.append(f"{nom} : capacité dépassée")
        frequence = (frequences or {}).get(k) or _frequence_par_defaut(offre, qte)
        par_livraison = qte / frequence
        frequences_retenues[k] = frequence
        livre[m] += par_livraison
        if frequence not in offre["menu"]:
            violations.append(f"{nom} : fréquence de livraison non proposée par le fournisseur")
        if offre["minimum_commande"] and par_livraison < offre["minimum_commande"] - TOLERANCE:
            violations.append(f"{nom} : minimum par livraison non atteint")
        if p["achats_entiers"] and abs(qte / offre["lot"] - round(qte / offre["lot"])) > 1e-6:
            violations.append(f"{nom} : quantité non multiple du conditionnement")
        montant = montant_offre[k] = qte * prix_applique(offre, par_livraison)
        montant_f[f] += montant
        montant_fm[(f, m)] += montant
        if offre["remisable"]:
            remisable_f[f] += montant
            qte_fm_remisable[(f, m)] += qte
        servie[m] += qte
        qte_fm[(f, m)] += qte
        titulaires[m] += 1
        reference[m] += qte if offre["reference"] else 0.0

    # Un lot compte comme obtenu par f si f en est titulaire avec au moins la quantité minimale de son devis.
    attribues = defaultdict(set)
    for (f, m), qte in qte_fm.items():
        if lots[m]["besoin"] > 0 and (f, m) in ctx["minimum_couple"] and qte >= ctx["minimum_couple"][(f, m)] - 1e-6:
            attribues[f].add(m)
    # Lots comptés dans la remise sur nombre de lots : quantité remisable ≥ minimum du devis (prix nets exclus).
    lots_remise = defaultdict(set)
    for (f, m), qte in qte_fm_remisable.items():
        if lots[m]["besoin"] > 0 and qte >= ctx["minimum_couple"][(f, m)] - 1e-6:
            lots_remise[f].add(m)
    capacite_titulaires = {m: sum(ctx["capacite_couple"].get((f, m), 0.0) for f, lots_f in attribues.items()
                                  if m in lots_f) for m in lots}

    detail = {}
    for f, montant in montant_f.items():
        c = ctx["fournisseurs"][f]
        # Palier le plus élevé atteint : son taux s'applique à tout le montant remisable (prix nets exclus).
        base = remisable_f[f]
        taux_lots = max((t for s, t in c["paliers_lots"] if len(lots_remise[f]) >= s), default=0.0)
        detail[f] = {"montant_brut": montant, "montant_remisable": base,
                     # Avoir de fin d'année que le plan permettrait de récupérer (indicatif, non déduit).
                     "fin_annee": max((r for s, r in c["paliers_volume"] if base >= s - 1e-6), default=0.0) * base,
                     "remise_lots": taux_lots * base, "taux_lots": taux_lots,
                     "remise_groupee": 0.0, "lots_attribues": sorted(attribues[f]),
                     "lots_prix_net": sorted(m for (f2, m), q in qte_fm.items() if f2 == f and q > TOLERANCE
                                             and m not in lots_remise[f] and qte_fm_remisable[(f, m)] <= TOLERANCE)}
    groupes_obtenus = []
    for g in ctx["groupes"]:
        f = g["fournisseur_id"]
        if f in detail and all(m in attribues[f] for m in g["lots"]):
            detail[f]["remise_groupee"] += g["taux"] * sum(montant_fm[(f, m)] for m in g["lots"])
            groupes_obtenus.append(g["libelle"])
    remises = sum(d["remise_lots"] + d["remise_groupee"] for d in detail.values())
    fin_annee = sum(d["fin_annee"] for d in detail.values())
    brut = sum(montant_f.values())
    cout = brut - remises
    risque = sum(risque_offre(o, quantites[_cle(o)], montant_offre[_cle(o)])
                 for o in ctx["offres"] if _cle(o) in montant_offre)

    for m, lot in lots.items():
        if p["mode"] == "cout_minimal" and servie[m] < lot["besoin"] - 1e-4:
            violations.append(f"{lot['nom']} : besoin non couvert")
        if p["mode"] == "demande_maximale" and servie[m] < lot["service_min"] * lot["besoin"] - 1e-4:
            violations.append(f"{lot['nom']} : taux de service minimal non atteint")
        if lot["part_reference"] > 0 and reference[m] < lot["part_reference"] * servie[m] - 1e-4:
            violations.append(f"{lot['nom']} : part de la marque de référence insuffisante")
        if lot["titulaires_max"] and titulaires[m] > lot["titulaires_max"]:
            violations.append(f"{lot['nom']} : trop de titulaires")
        couverte = lot["besoin"] if p["mode"] == "cout_minimal" else servie[m]
        if lot["marge"] > 0 and lot["besoin"] > 0 and capacite_titulaires[m] < (1 + lot["marge"]) * couverte - 1e-4:
            violations.append(f"{lot['nom']} : marge de capacité insuffisante")
    for m, lot in lots.items():
        if lot["duree_conservation"] is not None and lot["besoin"] > 0 and m in livre:
            if lot["securite"] + livre[m] > consommable_avant_peremption(lot) + 1e-4:
                violations.append(f"{lot['nom']} : une livraison serait périmée avant d'être consommée")
    for (f, m), qte in qte_fm.items():
        if lots[m]["diversifie"] and qte > p["part_max"] * servie[m] + 1e-4:
            violations.append(f"{f}/{m} : part maximale d'un fournisseur dépassée")
    volumes = _volumes(ctx, livre)
    for zone in ZONES:
        capacite = p[PARAMETRE_ZONE[zone]]
        if capacite is not None and volumes.get(zone, 0.0) > capacite + 1e-4:
            violations.append(f"{LIBELLES_ZONES[zone]} : capacité dépassée")
    if p["budget"] is not None and cout > p["budget"] + 1e-4:
        violations.append("Budget dépassé")

    couverture = sum(lots[m]["poids_service"] * min(q, lots[m]["besoin"]) for m, q in servie.items())
    return {"cout": round(cout, 2), "achats_bruts": round(brut, 2),
            "remises": round(remises, 2), "remise_fin_annee": round(fin_annee, 2),
            "risque": round(risque, 2), "cout_avec_risque": round(cout + risque, 2),
            "couverture": round(couverture, 4), "nb_fournisseurs": len(montant_f), "violations": violations,
            "detail_fournisseurs": detail, "groupes_obtenus": groupes_obtenus, "montant_offre": montant_offre,
            "capacite_titulaires": capacite_titulaires, "frequences": frequences_retenues, "livre": dict(livre)}


# ---------------------------------------------------------------------------
# Méthodes de comparaison
# ---------------------------------------------------------------------------

def _prix_effectif(offre: dict, ctx: dict) -> float:
    """Prix unitaire le plus bas du devis, risque ajouté (la remise de fin d'année n'est pas anticipée)."""
    prix = offre["tranches"][-1][1]
    return prix + risque_offre(offre, 1.0, prix)


class _Glouton:
    """Achats successifs en respectant capacité, minimum, conditionnement, part et nombre de titulaires."""

    def __init__(self, ctx):
        self.ctx, self.p = ctx, ctx["p"]
        self.quantites = defaultdict(float)
        self.par_fournisseur_lot = defaultdict(float)
        self.titulaires = defaultdict(set)

    def acheter(self, offre, voulu, besoin, borne_budget=float("inf")):
        m, f, k = offre["medicament_id"], offre["fournisseur_id"], _cle(offre)
        lot = self.ctx["par_id"][m]
        if k not in self.titulaires[m] and lot["titulaires_max"] and len(self.titulaires[m]) >= lot["titulaires_max"]:
            return 0.0
        plafond = min(offre["capacite"] - self.quantites[k],
                      self.p["part_max"] * besoin - self.par_fournisseur_lot[(m, f)] if lot["diversifie"]
                      else float("inf"),
                      borne_budget / max(offre["prix"], 1e-9))
        qte = min(voulu, plafond)
        if self.p["achats_entiers"]:
            qte = math.ceil(qte / offre["lot"] - 1e-9) * offre["lot"]
            if qte > plafond + TOLERANCE:
                qte = math.floor(plafond / offre["lot"] + 1e-9) * offre["lot"]
        if self.quantites[k] + qte < offre["minimum_annuel"] - TOLERANCE:
            minimum = offre["minimum_annuel"] - self.quantites[k]
            if minimum > plafond + TOLERANCE:
                return 0.0
            qte = minimum
        if qte <= TOLERANCE:
            return 0.0
        self.quantites[k] += qte
        self.par_fournisseur_lot[(m, f)] += qte
        self.titulaires[m].add(k)
        return qte


def heuristique_gloutonne(ctx: dict) -> dict[str, Any]:
    """Heuristique gloutonne : par lot (priorité décroissante), part de référence d'abord, puis offres
    par prix effectif croissant. Elle n'anticipe ni les seuils de remise ou de tranche, ni les remises
    groupées, ni le stockage."""
    debut = time.perf_counter()
    p, g = ctx["p"], _Glouton(ctx)
    triees = {m: sorted((ctx["eligibles"][j] for j in js), key=lambda o: _prix_effectif(o, ctx))
              for m, js in ctx["offres_lot"].items()}

    def acheter_lot(lot, cible, filtre=lambda o: True, budget=None):
        servi = sum(q for k, q in g.quantites.items() if k[0] == lot["id"])
        for offre in triees.get(lot["id"], []):
            if servi >= cible - TOLERANCE:
                break
            if not filtre(offre):
                continue
            borne = float("inf")
            if budget is not None:
                borne = budget["reste"]
                if borne <= TOLERANCE:
                    continue
            qte = g.acheter(offre, cible - servi, lot["besoin"], borne)
            if qte and budget is not None:
                budget["reste"] -= qte * offre["prix"]
            servi += qte

    lots = sorted(ctx["meds"], key=lambda l: -l["priorite"])
    if p["mode"] == "cout_minimal":
        for lot in lots:
            if lot["part_reference"] > 0:
                acheter_lot(lot, lot["part_reference"] * lot["besoin"], lambda o: o["reference"])
            acheter_lot(lot, lot["besoin"])
    else:
        budget = {"reste": float("inf") if p["budget"] is None else p["budget"]}
        for lot in lots:
            acheter_lot(lot, lot["service_min"] * lot["besoin"], budget=budget)
        meilleur_prix = {m: max(_prix_effectif(offres[0], ctx), 1e-9) for m, offres in triees.items() if offres}
        for lot in sorted(lots, key=lambda l: -l["poids_service"] / meilleur_prix.get(l["id"], 1e9)):
            acheter_lot(lot, lot["besoin"], budget=budget)
    return {"methode": "Heuristique gloutonne", "quantites": dict(g.quantites),
            "temps": round(time.perf_counter() - debut, 6)}


def heuristique_proportionnelle(ctx: dict) -> dict[str, Any]:
    """Politique naïve : besoin réparti entre toutes les offres éligibles au prorata de leur capacité."""
    debut = time.perf_counter()
    quantites = {}
    for lot in ctx["meds"]:
        offres = [ctx["eligibles"][j] for j in ctx["offres_lot"][lot["id"]]]
        capacite_totale = sum(o["capacite"] for o in offres)
        if capacite_totale <= 0 or lot["besoin"] <= 0:
            continue
        part = min(1.0, lot["besoin"] / capacite_totale)
        for offre in offres:
            qte = max(part * offre["capacite"], offre["minimum_annuel"])
            if ctx["p"]["achats_entiers"]:
                qte = min(math.ceil(qte / offre["lot"] - 1e-9) * offre["lot"], offre["capacite"])
            quantites[_cle(offre)] = qte
    return {"methode": "Répartition proportionnelle aux capacités", "quantites": quantites,
            "temps": round(time.perf_counter() - debut, 6)}


def modele_de_base(ctx: dict, env) -> dict[str, Any] | None:
    """PL de la fiche (prix de base et capacités seulement) : on mesure ensuite son coût réel complet."""
    debut = time.perf_counter()
    offres = ctx["eligibles"]
    modele = gp.Model("m8_base", env=env)
    q = modele.addVars(len(offres), lb=0.0, ub=[o["capacite"] for o in offres])
    for lot in ctx["meds"]:
        modele.addConstr(gp.quicksum(q[j] for j in ctx["offres_lot"][lot["id"]]) >= lot["besoin"])
    modele.setObjective(gp.quicksum(o["prix"] * q[j] for j, o in enumerate(offres)), GRB.MINIMIZE)
    modele.optimize()
    if modele.Status != GRB.OPTIMAL:
        return None
    quantites = {_cle(o): q[j].X for j, o in enumerate(offres)}
    modele.dispose()
    return {"methode": "PL de base de la fiche (prix et capacités seulement)", "quantites": quantites,
            "temps": round(time.perf_counter() - debut, 6)}


# ---------------------------------------------------------------------------
# Programme linéaire de la fiche : analyse duale exacte
# ---------------------------------------------------------------------------

def _format(valeur: float, decimales: int = 2) -> str:
    """Nombre à la française : espace pour les milliers, virgule décimale (1 234,50)."""
    return f"{valeur:,.{decimales}f}".replace(",", " ").replace(".", ",")


def analyse_pl_fiche(ctx: dict, env) -> dict[str, Any]:
    """Résout le PL de la fiche en variables continues et en exploite la dualité.

    Coût minimal :     min Σ p_j q_j   s.c.  Σ_{j∈m} q_j ≥ N_m (π_m),  q_j ≤ C_j (μ_j),  Σ p_j q_j ≤ B (λ)
    Demande maximale : max Σ_m c_m s_m s.c.  s_m ≤ Σ_{j∈m} q_j,  s_m ≤ N_m (π_m),  q_j ≤ C_j (μ_j),  Σ p_j q_j ≤ B (λ)
    avec c_m = 100 w_m / (W N_m) (couverture pondérée). Sans variable entière, les prix duals sont exacts :
    π_m = valeur d'une unité de besoin en plus, μ_j = valeur d'une unité de capacité en plus,
    λ = valeur d'une unité de budget en plus. La dualité forte (primal = dual) certifie l'optimum.
    """
    p, offres, lots = ctx["p"], ctx["eligibles"], ctx["meds"]
    cout_mode = p["mode"] == "cout_minimal"
    modele = gp.Model("m8_pl_fiche", env=env)
    q = modele.addVars(len(offres), lb=0.0, name="q")
    capacites = [modele.addConstr(q[j] <= o["capacite"], name=f"capacite[{j}]") for j, o in enumerate(offres)]
    cout = gp.quicksum(o["prix"] * q[j] for j, o in enumerate(offres))
    budget = modele.addConstr(cout <= p["budget"], name="budget") if p["budget"] is not None else None
    servi = {lot["id"]: gp.quicksum(q[j] for j in ctx["offres_lot"][lot["id"]]) for lot in lots}
    if cout_mode:
        demandes = [modele.addConstr(servi[lot["id"]] >= lot["besoin"], name=f"demande[{i}]")
                    for i, lot in enumerate(lots)]
        modele.setObjective(cout, GRB.MINIMIZE)
    else:
        s = modele.addVars(len(lots), lb=0.0, name="s")
        for i, lot in enumerate(lots):
            modele.addConstr(s[i] <= servi[lot["id"]], name=f"servi[{i}]")
        demandes = [modele.addConstr(s[i] <= lot["besoin"], name=f"demande[{i}]") for i, lot in enumerate(lots)]
        modele.setObjective(gp.quicksum(lot["poids_service"] * s[i] for i, lot in enumerate(lots)), GRB.MAXIMIZE)
    modele.optimize()

    if modele.Status != GRB.OPTIMAL:
        message = "Le PL de la fiche n'a pas de solution : la capacité des offres ne couvre pas le besoin."
        if budget is not None:
            modele.remove(budget)
            modele.optimize()
            if modele.Status == GRB.OPTIMAL:
                message = (f"Le PL de la fiche n'a pas de solution avec ce budget : couvrir le besoin coûte au "
                           f"minimum {_format(modele.ObjVal)} (prix de base, sans remises).")
        modele.dispose()
        return {"statut": "infaisable", "message": message}

    # Dualité forte : la valeur du dual Σ (second membre × prix dual) égale la valeur du primal.
    valeur_duale = sum(c.RHS * c.Pi for c in modele.getConstrs())
    lignes_lots = []
    for i, lot in enumerate(lots):
        c = demandes[i]
        lignes_lots.append({"id": lot["id"], "nom": lot["nom"], "besoin": round(lot["besoin"], 2),
                            "quantite": round(servi[lot["id"]].getValue(), 2), "prix_dual": _fini(c.Pi, 8),
                            "besoin_min": _fini(c.SARHSLow), "besoin_max": _fini(c.SARHSUp)})
    lignes_offres = []
    for j, o in enumerate(offres):
        ligne = {"medicament_id": o["medicament_id"], "fournisseur_id": o["fournisseur_id"],
                 "fournisseur": o["fournisseur"], "marque": o["marque"], "prix": o["prix"],
                 "quantite": round(q[j].X, 2), "sature": q[j].X >= o["capacite"] - TOLERANCE,
                 "cout_reduit": _fini(q[j].RC, 8), "dual_capacite": _fini(capacites[j].Pi, 8)}
        if cout_mode:
            ligne["prix_min"], ligne["prix_max"] = _fini(q[j].SAObjLow), _fini(q[j].SAObjUp)
        lignes_offres.append(ligne)
    info_budget = None
    if budget is not None:
        info_budget = {"valeur": p["budget"], "utilise": round(cout.getValue(), 2), "prix_dual": _fini(budget.Pi, 8),
                       "marge": _fini(budget.Slack), "budget_min": _fini(budget.SARHSLow),
                       "budget_max": _fini(budget.SARHSUp)}
    resultat = {"statut": "optimal", "mode": p["mode"], "objectif": round(modele.ObjVal, 4),
                "valeur_duale": round(valeur_duale, 4), "ecart_dualite": round(abs(modele.ObjVal - valeur_duale), 6),
                "lots": lignes_lots, "offres": lignes_offres, "budget": info_budget}
    modele.dispose()
    resultat["interpretations"] = _interpreter_duals(resultat, cout_mode)
    return resultat


def _interpreter_duals(analyse: dict, cout_mode: bool) -> list[str]:
    """Traduit les prix duals du PL en phrases d'interprétation économique."""
    phrases = []
    noms = {l["id"]: l["nom"] for l in analyse["lots"]}
    budget = analyse["budget"]
    if budget is not None:
        if cout_mode and abs(budget["prix_dual"] or 0) < 1e-9:
            phrases.append(f"Budget non limitant : le PL utilise {_format(budget['utilise'])} sur "
                           f"{_format(budget['valeur'])} ; une unité de budget en plus ne rapporte rien (λ = 0).")
        elif not cout_mode:
            plafond = f" (valable jusqu'à un budget de {_format(budget['budget_max'])})" if budget["budget_max"] else ""
            phrases.append(f"Budget limitant : 1 000 de budget en plus augmenteraient la couverture pondérée de "
                           f"{_format(1000 * (budget['prix_dual'] or 0), 3)} point(s){plafond}.")
    if cout_mode:
        marginal = max(analyse["lots"], key=lambda l: l["prix_dual"] or 0)
        if (marginal["prix_dual"] or 0) > 0:
            plage = ""
            if marginal["besoin_max"] is not None:
                plage = f" (valable tant que le besoin reste entre {_format(marginal['besoin_min'] or 0, 0)} " \
                        f"et {_format(marginal['besoin_max'], 0)})"
            phrases.append(f"Coût marginal le plus élevé : une unité de besoin en plus de « {marginal['nom']} » "
                           f"coûte {_format(marginal['prix_dual'])}{plage}.")
    # Prix dual d'une contrainte « ≤ » : négatif en minimisation, positif en maximisation (Gurobi).
    capacite = max(analyse["offres"], key=lambda o: abs(o["dual_capacite"] or 0), default=None)
    if capacite is not None and abs(capacite["dual_capacite"] or 0) > 1e-9:
        gain = abs(capacite["dual_capacite"])
        effet = "ferait économiser" if cout_mode else "ajouterait"
        unite = "" if cout_mode else " point(s) de couverture"
        phrases.append(f"Capacité la plus précieuse : si {capacite['fournisseur']} pouvait livrer une unité de plus "
                       f"de « {noms[capacite['medicament_id']]} », cela {effet} {_format(gain, 4 if not cout_mode else 2)}"
                       f"{unite}. C'est le fournisseur avec qui négocier plus de volume.")
    if cout_mode:
        ecartees = [o for o in analyse["offres"] if o["quantite"] <= TOLERANCE and (o["cout_reduit"] or 0) > 1e-9]
        if ecartees:
            proche = min(ecartees, key=lambda o: o["cout_reduit"])
            phrases.append(f"Offre écartée la plus proche : {proche['fournisseur']} pour « {noms[proche['medicament_id']]} » "
                           f"({_format(proche['prix'])}) deviendrait intéressante si son prix baissait de "
                           f"{_format(proche['cout_reduit'])}, soit sous {_format(proche['prix'] - proche['cout_reduit'])}.")
        retenues = [o for o in analyse["offres"] if o["quantite"] > TOLERANCE and o["prix_max"] is not None]
        if retenues:
            fragile = min(retenues, key=lambda o: o["prix_max"] - o["prix"])
            phrases.append(f"Décision la plus sensible au prix : l'offre de {fragile['fournisseur']} pour "
                           f"« {noms[fragile['medicament_id']]} » reste optimale tant que son prix ne dépasse pas "
                           f"{_format(fragile['prix_max'])} (actuellement {_format(fragile['prix'])}).")
    phrases.append(f"Dualité forte vérifiée : valeur du primal {_format(analyse['objectif'], 4)} = valeur du dual "
                   f"{_format(analyse['valeur_duale'], 4)} (écart {analyse['ecart_dualite']:.1e}), ce qui certifie l'optimum.")
    return phrases


# ---------------------------------------------------------------------------
# Modèle d'optimisation complet (PLNE)
# ---------------------------------------------------------------------------

def _remise_conditionnelle(modele, cle, nom_binaire, nom_montant, suffixe, taux, montant, maximum):
    """Remise R ≤ taux × montant, obtenue seulement si la binaire de condition vaut 1 (R ≤ taux × max × b).
    L'appelant ajoute ensuite la contrainte qui définit la condition (seuil, nombre de lots, groupe)."""
    b = modele.addVar(vtype=GRB.BINARY, name=f"{nom_binaire}[{cle}]")
    R = modele.addVar(lb=0.0, name=f"{nom_montant}[{cle}]")
    modele.addConstr(R <= taux * montant, name=f"remise{suffixe}_taux[{cle}]")
    modele.addConstr(R <= taux * maximum * b, name=f"remise{suffixe}_active[{cle}]")
    return b, R


def _construire_modele(env, ctx: dict, avec_budget: bool = True) -> tuple[gp.Model, dict]:
    p, lots, offres, fournisseurs = ctx["p"], ctx["meds"], ctx["eligibles"], ctx["fournisseurs"]
    par_lot, par_fournisseur, par_couple = ctx["offres_lot"], ctx["offres_fournisseur"], ctx["offres_couple"]
    modele = gp.Model("m8_budget", env=env)
    modele.Params.TimeLimit = p["limite_temps"]
    modele.Params.MIPGap = 0.0  # instance de taille modeste : on exige l'optimum prouvé
    modele.Params.IntFeasTol = 1e-9  # évite qu'une binaire « presque nulle » laisse fuir capacité ou remise

    q = modele.addVars(len(offres), lb=0.0, name="q")
    actifs = sorted(par_fournisseur)
    lots_limites = {lot["id"] for lot in lots if lot["titulaires_max"] and len(par_lot[lot["id"]]) > lot["titulaires_max"]}

    x, montant, livraison, modes = {}, {}, {}, {}
    for j, o in enumerate(offres):
        f, m = o["fournisseur_id"], o["medicament_id"]
        # (2) Capacité annuelle ; l'offre doit être retenue (x) si le nombre de titulaires est limité.
        if m in lots_limites:
            x[j] = modele.addVar(vtype=GRB.BINARY, name=f"x[{j}]")
            modele.addConstr(q[j] <= o["capacite"] * x[j], name=f"capacite[{j}]")
        else:
            modele.addConstr(q[j] <= o["capacite"], name=f"capacite[{j}]")
        # (3) Mode de livraison (fréquence, palier) : la quantité par livraison q/f fixe le palier de prix
        # « toutes unités » et doit respecter le minimum par livraison.
        if len(o["modes"]) == 1 and o["minimum_commande"] == 0:
            frequence, k = o["modes"][0]
            montant[j] = o["tranches"][k][1] * q[j]
            livraison[j] = (1.0 / frequence) * q[j]
            modes[j] = [(frequence, None)]
        else:
            qm = modele.addVars(len(o["modes"]), lb=0.0, name=f"qm[{j}]")
            wm = modele.addVars(len(o["modes"]), vtype=GRB.BINARY, name=f"w[{j}]")
            modele.addConstr(q[j] == qm.sum(), name=f"mode_somme[{j}]")
            modele.addConstr(wm.sum() <= 1, name=f"mode_unique[{j}]")
            for i, (frequence, k) in enumerate(o["modes"]):
                seuil = max(o["tranches"][k][0], o["minimum_commande"])
                # Prix « toutes unités » : le palier k ne vaut que sous le seuil du palier suivant. Sans cette
                # borne, le modèle pourrait payer volontairement un prix plus élevé que celui du palier atteint
                # (par exemple pour franchir le seuil d'une remise sur montant), ce qu'aucun devis n'autorise.
                plafond = o["capacite"]
                if k + 1 < len(o["tranches"]):
                    plafond = min(plafond, frequence * (o["tranches"][k + 1][0] - ECART_PALIER))
                modele.addConstr(qm[i] <= max(plafond, 0.0) * wm[i], name=f"mode_max[{j}]")
                if seuil > 0:
                    modele.addConstr(qm[i] >= frequence * seuil * wm[i], name=f"mode_seuil[{j}]")
            montant[j] = gp.quicksum(o["tranches"][k][1] * qm[i] for i, (_, k) in enumerate(o["modes"]))
            livraison[j] = gp.quicksum((1.0 / frequence) * qm[i] for i, (frequence, _) in enumerate(o["modes"]))
            modes[j] = [(frequence, wm[i]) for i, (frequence, _) in enumerate(o["modes"])]
        # (4) Conditionnement.
        if p["achats_entiers"]:
            n = modele.addVar(vtype=GRB.INTEGER, lb=0, name=f"n[{j}]")
            modele.addConstr(q[j] == o["lot"] * n, name=f"conditionnement[{j}]")

    servie = {lot["id"]: gp.quicksum(q[j] for j in par_lot[lot["id"]]) for lot in lots}
    montant_f = {f: gp.quicksum(montant[j] for j in par_fournisseur[f]) for f in actifs}
    # Base des remises sur montant et sur nombre de lots : les offres à prix net en sont exclues.
    remisables_f = {f: [j for j in par_fournisseur[f] if offres[j]["remisable"]] for f in actifs}
    montant_remisable_f = {f: gp.quicksum(montant[j] for j in remisables_f[f]) for f in actifs}
    maximum_f = {f: sum(offres[j]["prix"] * offres[j]["capacite"] for j in remisables_f[f]) for f in actifs}

    # (7) Lot obtenu par f : f en est titulaire avec au moins la quantité minimale de son devis
    # (un conditionnement si le devis n'en fixe pas). Sert aux remises multi-lots et à la marge.
    attribution = {}

    def attribue(f, m):
        if (f, m) not in attribution:
            besoin = ctx["par_id"][m]["besoin"]
            a = attribution[(f, m)] = modele.addVar(vtype=GRB.BINARY, name=f"a[{f}|{m}]")
            if besoin > 0:
                modele.addConstr(gp.quicksum(q[j] for j in par_couple[(f, m)]) >= ctx["minimum_couple"][(f, m)] * a,
                                 name=f"attribution[{f}|{m}]")
            else:
                a.UB = 0
        return attribution[(f, m)]

    # Lot compté dans la remise sur nombre de lots : seule la quantité des offres remisables compte
    # (une offre à prix net ne fait pas obtenir de remise multi-lots).
    def attribue_remise(f, m):
        js = par_couple[(f, m)]
        remisables = [j for j in js if offres[j]["remisable"]]
        if len(remisables) == len(js):
            return attribue(f, m)
        if ("remise", f, m) not in attribution:
            b = attribution[("remise", f, m)] = modele.addVar(vtype=GRB.BINARY, name=f"a_remise[{f}|{m}]")
            if ctx["par_id"][m]["besoin"] > 0:
                modele.addConstr(gp.quicksum(q[j] for j in remisables) >= ctx["minimum_couple"][(f, m)] * b,
                                 name=f"attribution_remise[{f}|{m}]")
            else:
                b.UB = 0
        return attribution[("remise", f, m)]

    # (8) Remises connues dès l'attribution du marché : sur nombre de lots obtenus et sur groupe de lots.
    # Un palier k est actif (binaire) si son seuil est atteint ; un seul palier par remise (Σ b_k ≤ 1) :
    # le modèle choisit le plus élevé atteignable, dont le taux s'applique à tout le montant remisable.
    # La remise sur montant (remise de fin d'année) n'est PAS anticipée : elle dépend des achats réels et
    # sera versée en avoir à la clôture ; le plan et le budget portent sur ce qui est payé pendant l'année.
    remises = []
    for f in actifs:
        c = fournisseurs[f]
        lots_f = sorted({offres[j]["medicament_id"] for j in remisables_f[f]})
        paliers = [(n, t) for n, t in c["paliers_lots"] if n <= len(lots_f)]
        actives = []
        for k, (nombre, taux) in enumerate(paliers):
            g, R = _remise_conditionnelle(modele, f"{f}|{k}", "g", "R_lots", "_lots", taux, montant_remisable_f[f],
                                          maximum_f[f])
            modele.addConstr(gp.quicksum(attribue_remise(f, m) for m in lots_f) >= nombre * g,
                             name=f"remise_lots_nombre[{f}|{k}]")
            actives.append(g)
            remises.append(R)
        if len(actives) > 1:
            modele.addConstr(gp.quicksum(actives) <= 1, name=f"remise_lots_palier_unique[{f}]")
    for indice, groupe in enumerate(ctx["groupes"]):
        f = groupe["fournisseur_id"]
        if not all((f, m) in par_couple for m in groupe["lots"]):
            continue  # une offre du groupe est inéligible : la remise ne peut pas être obtenue
        js = [j for m in groupe["lots"] for j in par_couple[(f, m)]]
        h, R = _remise_conditionnelle(modele, indice, "h", "R_groupe", "_groupe", groupe["taux"],
                                      gp.quicksum(montant[j] for j in js),
                                      sum(offres[j]["prix"] * offres[j]["capacite"] for j in js))
        for m in groupe["lots"]:
            modele.addConstr(attribue(f, m) >= h, name=f"remise_groupe_lot[{indice}]")
        remises.append(R)

    cout_total = gp.quicksum(montant_f.values()) - gp.quicksum(remises)
    risque = gp.quicksum(risque_offre(o, q[j], montant[j]) for j, o in enumerate(offres) if o["coef_risque"] > 0)
    # (9) Budget (sur le coût réellement payé, pas sur le risque espéré).
    if avec_budget and p["budget"] is not None:
        modele.addConstr(cout_total <= p["budget"], name="budget")

    utiles = {}
    # Planchers adaptatifs (crise sévère) : U_m ≥ t · τ_m · N_m avec t ∈ [0, 1] commun à tous les lots, maximisé en
    # premier (équité max-min). Si tous les planchers sont tenables, t = 1 et le modèle est inchangé.
    plancher = (modele.addVar(lb=0.0, ub=1.0, name="plancher")
                if p["mode"] == "demande_maximale" and p["planchers_adaptatifs"] else None)
    for i, lot in enumerate(lots):
        m = lot["id"]
        # (1) Couverture du besoin ; en demande maximale, quantité utile U_m plafonnée au besoin
        # (l'achat peut dépasser le besoin pour compléter un conditionnement ou un minimum).
        if p["mode"] == "cout_minimal":
            modele.addConstr(servie[m] >= lot["besoin"], name=f"demande[{i}]")
        else:
            utiles[m] = modele.addVar(lb=0.0, name=f"utile[{i}]")
            modele.addConstr(utiles[m] <= servie[m], name=f"utile_achete[{i}]")
            modele.addConstr(utiles[m] <= lot["besoin"], name=f"demande[{i}]")
            if lot["service_min"] > 0 and lot["besoin"] > 0:
                modele.addConstr(utiles[m] >= lot["service_min"] * lot["besoin"] * (plancher if plancher is not None else 1),
                                 name=f"service_min[{i}]")
        # (5) Part minimale de la marque de référence.
        if lot["part_reference"] > 0:
            modele.addConstr(gp.quicksum(q[j] for j in par_lot[m] if offres[j]["reference"])
                             >= lot["part_reference"] * servie[m], name=f"part_reference[{i}]")
        # (6) Titulaires et diversification.
        if m in lots_limites:
            modele.addConstr(gp.quicksum(x[j] for j in par_lot[m]) <= lot["titulaires_max"], name=f"titulaires[{i}]")
        if lot["diversifie"]:
            for f in sorted({offres[j]["fournisseur_id"] for j in par_lot[m]}):
                modele.addConstr(gp.quicksum(q[j] for j in par_couple[(f, m)]) <= p["part_max"] * servie[m],
                                 name=f"diversification[{i}]")

    # (10) Marge de capacité des lots critiques : les titulaires du lot
    # doivent pouvoir livrer ensemble (1 + δ) fois ce qu'on leur achète, au cas où la demande augmente.
    # En coût minimal, on achète au moins le besoin : la marge porte sur le besoin ; en demande maximale
    # (pénurie), elle porte sur la quantité achetée.
    for i, lot in enumerate(lots):
        if lot["marge"] > 0 and lot["besoin"] > 0:
            sources = sorted({offres[j]["fournisseur_id"] for j in par_lot[lot["id"]]})
            couverte = lot["besoin"] if p["mode"] == "cout_minimal" else servie[lot["id"]]
            modele.addConstr(gp.quicksum(ctx["capacite_couple"][(f, lot["id"])] * attribue(f, lot["id"])
                                         for f in sources) >= (1 + lot["marge"]) * couverte,
                             name=f"marge_capacite[{i}]")

    # (9) Stockage par zone : avec la règle du point de commande, le stock culmine à l'arrivée d'une
    # livraison : P_m ≥ stock initial, P_m ≥ stock de sécurité + quantités par livraison des titulaires.
    for zone in ZONES:
        capacite = p[PARAMETRE_ZONE[zone]]
        if capacite is not None:
            pics = []
            for i, lot in enumerate(lots):
                if lot["conservation"] != zone or lot["volume_unitaire"] <= 0:
                    continue
                pic = modele.addVar(lb=lot["stock_initial"], name=f"pic[{i}]")
                if lot["besoin"] > 0 and par_lot[lot["id"]]:
                    modele.addConstr(pic >= lot["securite"] + gp.quicksum(livraison[j] for j in par_lot[lot["id"]]),
                                     name=f"pic_livraison[{i}]")
                pics.append(lot["volume_unitaire"] * pic)
            modele.addConstr(gp.quicksum(pics) <= capacite, name=f"stockage[{zone}]")

    # (11) Produits périssables : stock à l'arrivée d'une livraison ≤ consommation pendant la durée de
    # conservation. Arbitrage : un gros palier de prix (grosses livraisons) contre le gaspillage par péremption.
    for i, lot in enumerate(lots):
        if lot["duree_conservation"] is not None and lot["besoin"] > 0 and par_lot[lot["id"]]:
            modele.addConstr(lot["securite"] + gp.quicksum(livraison[j] for j in par_lot[lot["id"]])
                             <= consommable_avant_peremption(lot), name=f"peremption[{i}]")

    couverture = gp.quicksum(lot["poids_service"] * utiles.get(lot["id"], servie[lot["id"]]) for lot in lots)
    if p["mode"] == "cout_minimal":
        modele.setObjective(cout_total + risque, GRB.MINIMIZE)
    else:
        modele.setObjective(couverture, GRB.MAXIMIZE)
    return modele, {"q": q, "cout": cout_total + risque, "cout_paye": cout_total, "couverture": couverture,
                    "modes": modes, "plancher": plancher}


# Libellés lisibles des contraintes (pour l'IIS), selon qu'elles portent sur un lot ou sur une offre.
LIBELLES_PAR_LOT = {"demande": "Couverture du besoin", "service_min": "Taux de service minimal",
                    "peremption": "Durée de conservation",
                    "part_reference": "Part de la marque de référence", "titulaires": "Nombre de titulaires",
                    "diversification": "Part maximale d'un fournisseur", "marge_capacite": "Marge de capacité",
                    "pic_livraison": "Stock maximal à l'arrivée d'une livraison"}
LIBELLES_PAR_OFFRE = {"capacite": "Capacité", "lien": "Fournisseur retenu", "conditionnement": "Conditionnement",
                      **{nom: "Livraisons (fréquence, palier, minimum par livraison)"
                         for nom in ("mode_somme", "mode_unique", "mode_max", "mode_seuil")}}
LIBELLES_AUTRES = {"budget": "Budget", "attribution": "Attribution d'un lot"}


def _libelle_contrainte(nom: str, ctx: dict) -> str:
    """Traduit un nom de contrainte Gurobi en phrase lisible (pour l'IIS)."""
    prefixe, _, reste = nom.partition("[")
    indice = reste.rstrip("]")
    if prefixe in LIBELLES_PAR_LOT:
        return f"{LIBELLES_PAR_LOT[prefixe]} : {ctx['meds'][int(indice)]['nom']}"
    if prefixe in LIBELLES_PAR_OFFRE:
        o = ctx["eligibles"][int(indice)]
        return f"{LIBELLES_PAR_OFFRE[prefixe]} : {o['fournisseur_id']} / {o['medicament_id']} ({o['marque'] or 'sans marque'})"
    if prefixe == "stockage":
        return LIBELLES_ZONES.get(indice, nom)
    return LIBELLES_AUTRES.get(prefixe, "Remise" if prefixe.startswith("remise") else nom)


def _budget_minimal(env, ctx: dict) -> tuple[float | None, gp.Model]:
    """Budget minimal pour respecter toutes les règles sans plafond de budget (en coût minimal : couvrir 100 %
    du besoin). Le budget porte sur le coût réellement payé : on minimise ce coût seul, et non coût + risque,
    sinon le budget « nécessaire » serait surestimé. Renvoie (budget minimal ou None si impossible, modèle)."""
    modele, h = _construire_modele(env, ctx, avec_budget=False)
    modele.setObjective(h["cout_paye"], GRB.MINIMIZE)
    modele.optimize()
    if modele.SolCount == 0:
        return None, modele
    return evaluer_plan(_lire_quantites(h["q"], ctx), ctx, _frequences_solution(h, ctx))["cout"], modele


def _expliquer_infaisabilite(env, ctx: dict) -> tuple[str, list[str], str, float | None]:
    """Budget insuffisant ? sinon, sous-système irréductible infaisable (IIS) calculé par Gurobi.
    Renvoie (message, contraintes en conflit, cause, budget minimal nécessaire)."""
    p = ctx["p"]
    minimum, modele = _budget_minimal(env, ctx)
    if minimum is not None and p["budget"] is not None:
        if p["mode"] == "cout_minimal":
            objet, conseil = "couvrir le besoin", "ou utilisez le mode « demande maximale »"
        else:
            if p["taux_service"] is not None:
                objet = "garantir le taux de service minimal de chaque priorité"
            else:
                objet = f"garantir {100 * p['taux_service_min']:.0f} % de service minimal"
            conseil = "ou baissez les taux de service minimaux"
        return (f"Budget insuffisant : {objet} coûte au minimum {_format(minimum)} alors que le budget "
                f"est de {_format(p['budget'])}. Augmentez le budget {conseil}.", [], "budget", minimum)
    if modele.Status in (GRB.INFEASIBLE, GRB.INF_OR_UNBD):
        modele.computeIIS()
        conflit = sorted({_libelle_contrainte(c.ConstrName, ctx) for c in modele.getConstrs() if c.IISConstr})
        return ("Contraintes incompatibles. Gurobi a isolé le groupe minimal de contraintes en conflit (IIS) :",
                conflit, "regles", None)
    return "Aucune solution trouvée dans la limite de temps.", [], "temps", None


def _diagnostic_prealable(ctx: dict) -> list[str]:
    """Contrôles simples avant résolution pour expliquer une infaisabilité évidente."""
    p, messages = ctx["p"], []
    for lot in ctx["meds"]:
        capacites = [c for (f, m), c in ctx["capacite_couple"].items() if m == lot["id"]]
        plafond = p["part_max"] * lot["besoin"] if lot["diversifie"] else float("inf")
        disponible = sum(min(c, plafond) for c in capacites)
        if p["mode"] == "cout_minimal" and disponible + TOLERANCE < lot["besoin"]:
            exclues = [o for o in ctx["offres"] if o["medicament_id"] == lot["id"] and not o["eligible"]]
            detail = " (avec la part maximale par fournisseur)" if lot["diversifie"] else ""
            if exclues:
                raisons = sorted({r for o in exclues for r in o["raison"].split(", ")})
                detail += f" — {len(exclues)} offre(s) exclue(s) : {', '.join(raisons)}"
            messages.append(f"{lot['nom']} : besoin {lot['besoin']:.0f} > quantité achetable {disponible:.0f}{detail}.")
        if lot["marge"] > 0 and lot["besoin"] > 0 and sum(capacites) + TOLERANCE < (1 + lot["marge"]) * lot["besoin"]:
            messages.append(f"Marge de capacité impossible — {lot['nom']} : les offres éligibles totalisent "
                            f"{sum(capacites):.0f}, il faut {(1 + lot['marge']) * lot['besoin']:.0f} "
                            f"(besoin + {100 * lot['marge']:.0f} %).")
    for lot in ctx["meds"]:
        if lot["duree_conservation"] is not None and lot["besoin"] > 0:
            limite = consommable_avant_peremption(lot)
            if lot["securite"] > limite + TOLERANCE:
                messages.append(f"Durée de conservation — {lot['nom']} : le stock de sécurité ({lot['securite']:.0f}) "
                                f"dépasse ce qui est consommé en {lot['duree_conservation']:g} jours ({limite:.0f}) ; "
                                "réduisez les semaines de sécurité de cette priorité.")
    # Borne basse du stock maximal : chaque lot livré à la fréquence la plus élevée proposée.
    livre_min = {lot["id"]: lot["besoin"] / max((ctx["eligibles"][j]["menu"][0] for j in ctx["offres_lot"][lot["id"]]),
                                                default=1) for lot in ctx["meds"]}
    requis, initial = _volumes(ctx, livre_min), defaultdict(float)
    for lot in ctx["meds"]:
        initial[lot["conservation"]] += lot["volume_unitaire"] * lot["stock_initial"]
    for zone in ZONES:
        capacite = p[PARAMETRE_ZONE[zone]]
        if capacite is None or zone not in requis:
            continue
        if initial[zone] > capacite + TOLERANCE or (p["mode"] == "cout_minimal" and requis[zone] > capacite + TOLERANCE):
            messages.append(f"{LIBELLES_ZONES[zone]} : capacité {_format(capacite, 1)} L < volume nécessaire {_format(requis[zone], 1)} L.")
    return messages


def _bloquant(diagnostic: list[str], p: dict) -> bool:
    """En coût minimal, tout diagnostic est bloquant ; en demande maximale, seul un stock initial trop
    volumineux l'est (la marge de capacité porte alors sur la quantité réellement couverte)."""
    return bool(diagnostic) and (p["mode"] == "cout_minimal" or any(d.startswith("Stockage") for d in diagnostic))


def _analyse_duale(modele: gp.Model, ctx: dict) -> dict[str, Any] | None:
    """Prix duals et sensibilité (binaires fixés et conditionnements relâchés pour un PLNE)."""
    lp = modele
    if modele.IsMIP:
        lp = modele.copy()
        for var in lp.getVars():
            if var.VType == GRB.BINARY:
                var.LB = var.UB = round(modele.getVarByName(var.VarName).X)
            if var.VType != GRB.CONTINUOUS:
                var.VType = GRB.CONTINUOUS
        lp.optimize()
    if lp.Status != GRB.OPTIMAL:
        return None
    cout_mode = ctx["p"]["mode"] == "cout_minimal"
    demande = []
    for i, lot in enumerate(ctx["meds"]):
        c = lp.getConstrByName(f"demande[{i}]")
        ligne = {"id": lot["id"], "nom": lot["nom"], "prix_dual": _fini(c.Pi), "marge": _fini(c.Slack)}
        if cout_mode:
            ligne["besoin_min"], ligne["besoin_max"] = _fini(c.SARHSLow), _fini(c.SARHSUp)
        demande.append(ligne)
    offres = []
    for j, o in enumerate(ctx["eligibles"]):
        var, cap = lp.getVarByName(f"q[{j}]"), lp.getConstrByName(f"capacite[{j}]")
        # Offre non retenue d'un PLNE : sa binaire fixée à 0 réduit la capacité à « q ≤ 0 » ; le solveur répartit
        # alors arbitrairement la valeur entre coût réduit et dual de capacité (dégénérescence). Leur somme est le
        # coût réduit hors contrainte de capacité : > 0, baisse de prix nécessaire pour entrer dans le plan ;
        # < 0, l'offre est assez bon marché mais écartée par une règle (titulaires, marge, part max…).
        ligne = {"medicament_id": o["medicament_id"], "fournisseur_id": o["fournisseur_id"], "marque": o["marque"],
                 "fournisseur": o["fournisseur"], "prix": o["prix"], "cout_reduit": _fini(var.RC),
                 "dual_capacite": _fini(cap.Pi), "retenue": var.X > TOLERANCE,
                 "ecart_prix": _fini(var.RC + cap.Pi)}
        if cout_mode and not ctx["p"]["achats_entiers"] and len(o["modes"]) == 1 and not o["minimum_commande"]:
            ligne["prix_min"], ligne["prix_max"] = _fini(var.SAObjLow), _fini(var.SAObjUp)
        offres.append(ligne)
    ressources = {}
    for nom, libelle in [("budget", "Budget")] + [(f"stockage[{z}]", LIBELLES_ZONES[z]) for z in ZONES]:
        c = lp.getConstrByName(nom)
        if c is not None:
            ressources[libelle] = _fini(c.Pi)
    if lp is not modele:
        lp.dispose()
    return {"demande": demande, "offres": offres, "ressources": ressources, "fixe": modele.IsMIP}


def _lire_quantites(q, ctx: dict) -> dict:
    """Lit les quantités de la solution en effaçant la tolérance numérique de Gurobi sur les entiers
    (un conditionnement entier peut revenir sous la forme 2,9999955 au lieu de 3)."""
    quantites = {}
    for j, offre in enumerate(ctx["eligibles"]):
        valeur = q[j].X
        if ctx["p"]["achats_entiers"]:
            valeur = round(valeur / offre["lot"]) * offre["lot"]
        elif abs(valeur - round(valeur)) < 1e-6:
            valeur = float(round(valeur))
        if valeur > TOLERANCE:
            quantites[_cle(offre)] = valeur
    return quantites


def _frequences_solution(h: dict, ctx: dict) -> dict:
    """Fréquence de livraison retenue pour chaque offre (mode dont la binaire vaut 1).

    À prix égal, plusieurs fréquences sont équivalentes pour le solveur : on retient alors la plus élevée
    qui garde le même prix et respecte le minimum par livraison. Le coût ne change pas et le stock
    maximal ne peut que diminuer, donc toutes les contraintes restent satisfaites.
    """
    frequences = {}
    for j, offre in enumerate(ctx["eligibles"]):
        quantite = h["q"][j].X
        for frequence, binaire in h["modes"][j]:
            if binaire is None or binaire.X > 0.5:
                prix = prix_applique(offre, quantite / frequence) if quantite > TOLERANCE else None
                equivalentes = [f for f in offre["menu"] if quantite <= TOLERANCE or (
                    prix_applique(offre, quantite / f) == prix and quantite / f >= offre["minimum_commande"] - TOLERANCE)]
                frequences[_cle(offre)] = max(equivalentes, default=frequence)
                break
    return frequences


def _optimiser(env, ctx: dict, avec_budget: bool = True):
    """Résout le modèle complet (deux phases en mode demande maximale).
    Renvoie (statut, modèle, variables, objectif de la phase 1, analyse duale)."""
    modele, h = _construire_modele(env, ctx, avec_budget)
    if h["plancher"] is not None:
        # Phase 0 (équité max-min) : la plus grande fraction commune des planchers de service garantie à tous.
        modele.setObjective(h["plancher"], GRB.MAXIMIZE)
        modele.optimize()
        if modele.SolCount == 0:
            return None, modele, h, None, None
        fraction = min(1.0, h["plancher"].X)
        h["plancher"].LB = max(0.0, fraction - 1e-7)
        ctx["plancher_garanti"] = fraction
        for lot in ctx["meds"]:  # planchers réellement garantis (affichage et évaluateur indépendant)
            lot["service_min"] *= fraction
        modele.setObjective(h["couverture"], GRB.MAXIMIZE)

    modele.optimize()
    if modele.SolCount == 0:
        return None, modele, h, None, None
    statut = "optimal" if modele.Status == GRB.OPTIMAL else "faisable"
    objectif = modele.ObjVal
    sensibilite = _analyse_duale(modele, ctx) if statut == "optimal" else None
    if ctx["p"]["mode"] == "demande_maximale":
        modele.addConstr(h["couverture"] >= objectif - 1e-6 * max(1.0, abs(objectif)), name="phase2")
        modele.setObjective(h["cout"], GRB.MINIMIZE)
        modele.optimize()
        if modele.SolCount == 0:
            return None, modele, h, None, None
        if modele.Status != GRB.OPTIMAL:
            statut = "faisable"
    return statut, modele, h, objectif, sensibilite


def _resoudre_plan(env, ctx: dict, avec_budget: bool = True):
    """Résout et libère le modèle ; renvoie (statut, quantités, fréquences, objectif, analyse duale, indicateurs)."""
    statut, modele, h, objectif, sensibilite = _optimiser(env, ctx, avec_budget)
    if statut is None:
        modele.dispose()
        return None, None, None, None, None, None
    indicateurs = {"variables": modele.NumVars, "binaires": modele.NumBinVars,
                   "entieres": modele.NumIntVars - modele.NumBinVars, "contraintes": modele.NumConstrs,
                   "type": "PLNE" if modele.IsMIP else "PL",
                   "ecart_mip": round(100 * modele.MIPGap, 4) if modele.IsMIP else 0.0}
    quantites, frequences = _lire_quantites(h["q"], ctx), _frequences_solution(h, ctx)
    modele.dispose()
    return statut, quantites, frequences, objectif, sensibilite, indicateurs


def _variante(env, data: dict, params: dict, nom: str, **options) -> dict[str, Any] | None:
    """Résout le modèle complet sur une variante des données (sans substitution, lot par lot...)."""
    debut = time.perf_counter()
    ctx = _contexte(data, params, **options)
    if options.get("sans_substitution") and not any(lot["marque_reference"] for lot in ctx["meds"]):
        return None
    diagnostic = _diagnostic_prealable(ctx)
    quantites, frequences, raison = None, None, None
    if _bloquant(diagnostic, ctx["p"]):
        raison = "infaisable : " + diagnostic[0]
    else:
        # En coût minimal, on ignore le budget pour chiffrer la variante (le dépassement est signalé).
        statut, quantites, frequences, _, _, _ = _resoudre_plan(env, ctx, avec_budget=ctx["p"]["mode"] != "cout_minimal")
        raison = None if statut else "infaisable"
    return {"methode": nom, "quantites": quantites, "frequences": frequences, "raison": raison,
            "temps": round(time.perf_counter() - debut, 6)}


def _courbe_budget(env, data: dict, params: dict) -> dict[str, Any] | None:
    """Analyse paramétrique : couverture pondérée obtenue pour plusieurs budgets.

    On calcule d'abord le coût de la couverture totale (mode coût minimal, sans budget), puis on résout
    le mode « demande maximale » pour 50 % à 100 % de ce coût, avec les mêmes règles.
    """
    ctx_total = _contexte(data, {**params, "mode": "cout_minimal", "budget_max": ""})
    if _diagnostic_prealable(ctx_total):
        return None
    statut, plan, frequences, _, _, _ = _resoudre_plan(env, ctx_total, avec_budget=False)
    if statut is None:
        return None
    cout_total = evaluer_plan(plan, ctx_total, frequences)["cout"]

    points = []
    for ratio in RATIOS_COURBE:
        budget = round(ratio * cout_total, 2)
        ctx = _contexte(data, {**params, "mode": "demande_maximale", "budget_max": budget})
        statut, quantites, frequences, objectif, sensibilite, _ = _resoudre_plan(env, ctx)
        point = {"ratio": ratio, "budget": budget, "couverture": None, "cout": None,
                 "lots_incomplets": None, "valeur_1000": None}
        if statut is not None:
            servie = defaultdict(float)
            for (m, _, _), qte in quantites.items():
                servie[m] += qte
            dual = (sensibilite or {}).get("ressources", {}).get("Budget")
            point.update(couverture=round(objectif, 2), cout=evaluer_plan(quantites, ctx, frequences)["cout"],
                         lots_incomplets=[lot["id"] for lot in ctx["meds"] if servie[lot["id"]] < lot["besoin"] - 1e-4],
                         valeur_1000=round(1000 * dual, 3) + 0.0 if dual is not None else None)
        points.append(point)
    return {"cout_couverture_totale": cout_total, "points": points}


# ---------------------------------------------------------------------------
# Point d'entrée commun
# ---------------------------------------------------------------------------

def solve(data: dict, params: dict) -> dict:
    """Attribue les lots d'un appel d'offres de médicaments (marque, fournisseur, volume).

    `data` : {"medicaments": lots, "fournisseurs": offres, "remises_groupees": groupes (optionnel)}.

    Paramètres (`params`), tous optionnels :
        mode                      "cout_minimal" (défaut), "demande_maximale" ou "automatique"
                                  (coût minimal, puis couverture maximale si budget ou capacités manquent)
        budget_max                budget B sur la durée du marché (None = illimité)
        facteur_demande           multiplicateur de scénario (défaut 1)
        nb_patients_hospitalises  sortie du M7 ; demande × nb / nb_patients_reference (défaut 120)
        taux_securite             stock de sécurité en % de la demande (défaut 0, si pas de semaines)
        semaines_securite_p1..p5  stock de sécurité en semaines de consommation selon la priorité 1 à 5
        marge_capacite            marge de capacité exigée des titulaires des lots critiques, en %
        priorite_min_marge        priorité à partir de laquelle un lot est critique (défaut 4)
        courbe_budget             calcule la courbe budget → couverture (défaut False)
        taux_service_min          mode demande maximale : couverture minimale de chaque lot, en %
        taux_service_p1..p5       idem selon la priorité 1 à 5 (prioritaire sur taux_service_min)
        part_max_fournisseur      part maximale d'un fournisseur dans un lot, en % (défaut 100)
        validite_residuelle       clause du marché : % minimal de la durée de vie restant à la livraison
                                  (défaut 67 ≈ 2/3, commun à tous les lots)
        nb_max_titulaires_lot     nombre maximal de titulaires (offres retenues) par lot
        capacite_stockage / capacite_froid / capacite_congelation   volumes disponibles (litres)
        nb_livraisons             fréquence unique imposée aux devis sans fréquences (défaut : le modèle
                                  choisit parmi 52, 26, 12, 4 et 1 livraisons par an)
        ignorer_fiabilite         n'évalue pas le risque de rupture (comparaison « au prix affiché »)
        achats_entiers            quantités multiples du conditionnement (défaut False)
        limite_temps              limite de temps Gurobi en secondes (défaut 30)

    Données : medicaments (lots), fournisseurs (lignes de prix, une par offre), conditions_fournisseurs
    (conditions générales : id, nom, fiabilite, seuil_remise, remise_pct, remise_lots_min, remise_lots_pct ;
    à défaut, ces colonnes sont lues sur les lignes de prix), remises_groupees.
    Colonnes des données (seules id, demande / id, medicament_id, prix, capacite sont obligatoires) :
        medicaments      : nom, priorite, stock_initial, volume_unitaire, conservation (ou refrigere),
                           regle_substitution, marque_reference, part_reference, nb_max_titulaires,
                           doses_par_personne, taux_perte, duree_vie (mois ; ancienne colonne :
                           duree_conservation en jours restants à la livraison),
                           prix_depannage
        fournisseurs     : nom, marque, type, frequences (ex. « 52/26/12 » livraisons par an),
                           minimum_commande (par livraison), conditionnement (ancien nom : lot), delai,
                           seuil_remise / remise_pct (paliers, ex. « 30000/60000 » et « 2/5 »), fiabilite,
                           remise_lots_min / remise_lots_pct (paliers), qte_min_remise (par lot),
                           remisable (oui / non : prix net hors remises),
                           palier2_qte, palier2_prix, palier3_qte, palier3_prix (quantités par livraison)
        remises_groupees : id (fournisseur), lots (ex. « L03+L04 »), remise_pct

    Retour : {"statut", "objectif", "solution", "temps"} — objectif = coût d'achat + coût espéré des
    ruptures (coût minimal) ou couverture pondérée en % (demande maximale). En mode automatique,
    solution["mode"] indique le mode retenu et solution["mode_automatique"] la raison du choix.
    """
    if (params or {}).get("mode") == "automatique":
        return _solve_automatique(data, params)
    debut = time.perf_counter()
    ctx = _contexte(data, params)
    env = None
    try:
        env = gp.Env(empty=True)
        env.setParam("OutputFlag", 0)
        env.start()
        return _resoudre(env, ctx, data, params, debut)
    except gp.GurobiError as exc:
        raise ValueError(_message_gurobi(exc)) from exc
    finally:
        if env is not None:
            env.dispose()


def _solve_automatique(data: dict, params: dict) -> dict:
    """Optimisation lexicographique en pratique : on cherche d'abord à couvrir tout le besoin au coût minimal ;
    si c'est impossible (budget, capacités ou règles), on maximise la couverture puis on minimise le coût.
    Si même la couverture maximale n'a pas de solution (marge impossible, stock initial trop volumineux,
    service minimal trop élevé…), on renvoie le diagnostic du coût minimal, plus explicite."""
    debut = time.perf_counter()
    cout = solve(data, {**params, "mode": "cout_minimal"})
    solution = cout["solution"]
    if cout["statut"] != "infaisable" or solution.get("cause") == "temps":
        solution["mode_automatique"] = {"mode_retenu": "cout_minimal", "cause": solution.get("cause")}
        cout["temps"] = round(time.perf_counter() - debut, 4)
        return cout

    couverture = solve(data, {**params, "mode": "demande_maximale", "courbe_budget": False})
    if couverture["statut"] == "infaisable":
        # Crise sévère : les planchers de service ne sont pas tous tenables. Plutôt que de ne rien proposer, on
        # garantit à chaque lot la plus grande fraction commune possible de son plancher (équité max-min).
        adaptatif = solve(data, {**params, "mode": "demande_maximale", "courbe_budget": False,
                                 "planchers_adaptatifs": True})
        if adaptatif["statut"] != "infaisable":
            couverture = adaptatif
    if couverture["statut"] == "infaisable" and solution["cause"] != "budget":
        solution["mode_automatique"] = {"mode_retenu": "cout_minimal", "cause": solution["cause"]}
        cout["temps"] = round(time.perf_counter() - debut, 4)
        return cout

    if solution["cause"] == "budget":
        raison = (f"Budget insuffisant pour couvrir tout le besoin : il faudrait au minimum "
                  f"{_format(solution['budget_minimal'])}.")
    else:
        raison = "Les offres disponibles et les règles fixées ne permettent pas de couvrir tout le besoin."
    resultat = couverture["solution"]
    resultat["courbe_budget"] = solution.get("courbe_budget")  # déjà calculée, inutile de la refaire
    resultat["budget_minimal"] = solution.get("budget_minimal")  # None : impossible quel que soit le budget
    resultat["mode_automatique"] = {"mode_retenu": "demande_maximale", "cause": solution["cause"], "raison": raison,
                                    "budget_necessaire": solution.get("budget_minimal"),
                                    "diagnostic_cout": solution["diagnostic"] if solution["cause"] != "budget" else []}
    resultat["message"] = f"{raison} {resultat['message']}".strip()
    budget = lire_parametres({**params, "mode": "cout_minimal"})["budget"]
    if solution["cause"] != "budget" and couverture["statut"] != "infaisable" and budget is not None:
        # Pénurie : le budget limite-t-il aussi (épidémie) ? On compare avec la couverture sans plafond, et l'on
        # n'affiche des crédits exceptionnels que s'ils améliorent réellement la couverture.
        sans_plafond = solve(data, {**params, "mode": "demande_maximale", "courbe_budget": False, "budget_max": "",
                                    "planchers_adaptatifs": resultat.get("plancher_garanti") is not None})
        if sans_plafond["statut"] != "infaisable" and sans_plafond["objectif"] > couverture["objectif"] + 0.01:
            cout = sans_plafond["solution"]["couts"]["total"]
            resultat["mode_automatique"]["credits_crise"] = {
                "couverture": round(sans_plafond["objectif"], 2), "cout": round(cout, 2),
                "supplement": round(cout - budget, 2)}
    couverture["temps"] = round(time.perf_counter() - debut, 4)
    return couverture


def _message_gurobi(exc: gp.GurobiError) -> str:
    """Traduit une erreur Gurobi en message compréhensible par l'utilisateur."""
    if exc.errno == GRB.Error.SIZE_LIMIT_EXCEEDED:
        return ("Modèle trop grand pour la licence Gurobi installée (version limitée à environ 2000 variables "
                "et contraintes) : réduisez le nombre de lots ou d'offres, ou installez la licence académique.")
    if exc.errno == GRB.Error.NO_LICENSE:
        return "Licence Gurobi absente ou expirée : vérifiez l'installation de la licence."
    return f"Erreur du solveur Gurobi ({exc.errno}) : {exc}"


# ---------------------------------------------------------------------------
# Construction du résultat affiché
# ---------------------------------------------------------------------------

def _ligne_lot(lot: dict, **valeurs) -> dict[str, Any]:
    return {"id": lot["id"], "nom": lot["nom"], "priorite": lot["priorite"], "ven": classe_ven(lot["priorite"]),
            "regle": LIBELLES_REGLES[lot["regle"]], "marque_reference": lot["marque_reference"],
            "part_reference_min": round(100 * lot["part_reference"], 1),
            "demande": round(lot["demande"], 2), "securite": round(lot["securite"], 2),
            "semaines_securite": lot["semaines_securite"], "marge": round(100 * lot["marge"], 1),
            "service_min": round(100 * lot["service_min"], 1),
            "capacite_requise": round((1 + lot["marge"]) * lot["besoin"], 2) if lot["marge"] > 0 else None,
            "stock_initial": lot["stock_initial"], "besoin": round(lot["besoin"], 2),
            "prix_depannage": round(lot["prix_depannage"], 4), "prix_depannage_saisi": lot["prix_depannage_saisi"],
            **valeurs}


def _remarques(ctx) -> list[str]:
    """Informations utiles au décideur : règles non applicables ou remises rendues inaccessibles."""
    p, remarques = ctx["p"], []
    if p["part_max"] < 1:
        for lot in ctx["meds"]:
            # Un lot mono-attributaire est un choix de l'acheteur : rien à signaler. On prévient seulement
            # quand un lot voulu multi-attributaire n'a qu'une source possible.
            if lot["besoin"] <= 0 or lot["diversifie"] or lot["titulaires_max"] == 1:
                continue
            remarques.append(f"{lot['nom']} : source unique ({lot['nb_sources']} fournisseur possible), "
                             "la part maximale par fournisseur ne s'applique pas.")
    # Prix de dépannage estimé (offre la plus chère reçue) sur des lots où le risque de rupture compte.
    estimes = [lot["id"] for lot in ctx["meds"] if lot["prix_depannage_saisi"] is None and any(
        ctx["eligibles"][j]["coef_risque"] > 0 for j in ctx["offres_lot"][lot["id"]])]
    if estimes:
        remarques.append(f"Prix de dépannage estimé à partir de l'offre la plus chère reçue pour {', '.join(estimes)} : "
                         "saisissez le prix d'un achat d'urgence sur le marché si vous le connaissez (le risque de "
                         "rupture en dépend).")
    return remarques


def _solution_commune(ctx: dict, diagnostic: list[str], courbe, analyse_pl) -> dict[str, Any]:
    """Champs présents dans toute solution, réalisable ou non."""
    return {"mode": ctx["p"]["mode"], "diagnostic": diagnostic, "remarques": _remarques(ctx), "courbe_budget": courbe,
            "analyse_pl": analyse_pl, "cause": None, "budget_minimal": None,
            "plancher_garanti": ctx.get("plancher_garanti"),
            "offres_exclues": [{"fournisseur_id": o["fournisseur_id"], "medicament_id": o["medicament_id"],
                                "marque": o["marque"], "raison": o["raison"]}
                               for o in ctx["offres"] if not o["eligible"]]}


def _resultat_infaisable(debut, ctx, message, diagnostic, courbe=None, analyse_pl=None, cause=None,
                         budget_minimal=None):
    vide = dict(quantite=0.0, satisfaction=0.0, cout=0.0, prix_moyen=None, prix_dual=None,
                part_reference=None, part_generiques=None, titulaires=0, stock_max=None, capacite_titulaires=0.0)
    solution = {**_solution_commune(ctx, diagnostic, courbe, analyse_pl), "message": message, "achats": [],
                "par_medicament": [_ligne_lot(lot, **vide) for lot in ctx["meds"]],
                "par_fournisseur": [], "couts": None, "remises_groupees": [],
                "budget": {"max": ctx["p"]["budget"], "consomme": 0.0, "taux": None, "prix_dual": None},
                "stockage": [], "sensibilite": None, "comparaisons": [], "indicateurs": {}, "verification": [],
                # Cause : budget, capacite (le mode automatique passe alors en couverture maximale),
                # regles (contraintes incompatibles) ou temps (limite de calcul atteinte).
                "cause": cause, "budget_minimal": budget_minimal}
    return {"statut": "infaisable", "objectif": 0.0, "solution": solution, "temps": round(time.perf_counter() - debut, 4)}


def _comparaisons(env, ctx: dict, data: dict, params: dict, evaluation: dict) -> list[dict]:
    """Évalue les autres méthodes avec le même calcul de coût réel que la solution Gurobi."""
    p = ctx["p"]
    cout_mode = p["mode"] == "cout_minimal"
    methodes = [heuristique_gloutonne(ctx)]
    if cout_mode:
        methodes += [heuristique_proportionnelle(ctx), modele_de_base(ctx, env),
                     _variante(env, data, params, "Meilleur devis lot par lot (sans effets entre lots)",
                               sans_conditions_croisees=True)]
        if p["marge_capacite"] > 0:
            # Même modèle sans marge de capacité : l'écart mesure le prix de la sécurité d'approvisionnement.
            methodes.append(_variante(env, data, {**params, "marge_capacite": 0},
                                      "Sans marge de capacité (prix de la sécurité)"))
        if any(lot["duree_conservation"] is not None for lot in ctx["meds"]):
            # Même modèle sans contrainte de péremption : l'écart mesure le prix de la fraîcheur.
            methodes.append(_variante(env, data, params, "Sans durée de conservation (prix de la fraîcheur)",
                                      sans_peremption=True))
        if p["achats_entiers"]:
            # Même modèle sans l'intégrité des conditionnements : borne inférieure de l'optimum entier ;
            # l'écart mesure le coût de l'intégrité (plan non applicable : boîtes fractionnées).
            methodes.append(_variante(env, data, {**params, "achats_entiers": False},
                                      "Relaxation continue (borne inférieure)"))
        if any(lot["diversifie"] for lot in ctx["meds"]):
            # Même modèle sans partage imposé dans les lots multi-attributaires : l'écart mesure le prix
            # de la diversification des sources.
            methodes.append(_variante(env, data, {**params, "part_max_fournisseur": 100},
                                      "Sans partage imposé (prix de la diversification)"))
        if any(p[cle] is not None for cle in PARAMETRE_ZONE.values()):
            # Même modèle avec un stockage illimité : l'écart mesure le prix de la place (livraisons plus
            # grosses, donc paliers de prix plus intéressants, quand la place le permet).
            methodes.append(_variante(env, data, {**params, **{cle: "" for cle in PARAMETRE_ZONE.values()}},
                                      "Stockage illimité (prix de la place)"))
    if any(o["coef_risque"] > 0 for o in ctx["eligibles"]):
        # Même modèle sans évaluer la fiabilité : son plan, évalué avec le risque, mesure ce que rapporte
        # le fait de tenir compte des ruptures probables.
        methodes.append(_variante(env, data, {**params, "ignorer_fiabilite": True},
                                  "Choix au prix affiché (fiabilité ignorée)"))
    methodes.append(_variante(env, data, params, "Sans substitution (marques de référence uniquement)",
                              sans_substitution=True))
    reference = evaluation["cout_avec_risque"] if cout_mode else evaluation["couverture"]
    comparaisons = []
    for methode in filter(None, methodes):
        if methode.get("quantites") is None:
            comparaisons.append({"methode": methode["methode"], "objectif": None, "cout": None, "ecart_pct": None,
                                 "realisable": False, "violations": [methode["raison"]], "nb_fournisseurs": 0,
                                 "temps": methode["temps"]})
            continue
        ev = evaluer_plan(methode["quantites"], ctx, methode.get("frequences"))
        valeur = ev["cout_avec_risque"] if cout_mode else ev["couverture"]
        comparaisons.append({
            "methode": methode["methode"], "objectif": valeur, "cout": ev["cout"],
            "ecart_pct": round(100 * (valeur - reference) / abs(reference), 2) if reference else None,
            "realisable": not ev["violations"], "violations": ev["violations"][:6],
            "nb_fournisseurs": ev["nb_fournisseurs"], "temps": methode["temps"]})
    return comparaisons


FACTEUR_ROBUSTESSE = 1.3  # hausse de demande simulée (épidémie)


def _robustesse(ctx: dict, quantites: dict, data: dict, params: dict,
                facteur: float = FACTEUR_ROBUSTESSE) -> dict[str, Any]:
    """Robustesse du plan signé : la demande augmente de `facteur` après la signature des marchés. Sans nouvel appel
    d'offres, seuls les titulaires retenus peuvent livrer plus, dans la limite de leur capacité restante (c'est ce
    que garantit la marge de capacité). On mesure la part du nouveau besoin encore couverte et le surcoût, au prix
    de base des titulaires, les moins chers d'abord. Le stock de sécurité n'est pas compté comme ressource."""
    choc = _contexte(data, {**params, "facteur_demande": ctx["p"]["facteur_demande"] * facteur,
                            "nb_patients_hospitalises": ""})
    besoin_choc = {lot["id"]: lot["besoin"] for lot in choc["meds"]}
    lots, total_besoin, total_couvert, surcout = [], 0.0, 0.0, 0.0
    for lot in ctx["meds"]:
        titulaires = sorted((o for o in ctx["eligibles"] if o["medicament_id"] == lot["id"]
                             and quantites.get(_cle(o), 0.0) > TOLERANCE), key=lambda o: o["prix"])
        achete = sum(quantites[_cle(o)] for o in titulaires)
        besoin = besoin_choc[lot["id"]]
        manque, cout_lot = max(0.0, besoin - achete), 0.0
        for offre in titulaires:  # les titulaires livrent plus, du moins cher au plus cher
            supplement = min(manque, max(0.0, offre["capacite"] - quantites[_cle(offre)]))
            manque -= supplement
            cout_lot += supplement * offre["prix"]
        couvert = besoin - manque
        total_besoin, total_couvert, surcout = total_besoin + besoin, total_couvert + couvert, surcout + cout_lot
        lots.append({"id": lot["id"], "nom": lot["nom"], "ven": classe_ven(lot["priorite"]),
                     "marge": round(100 * lot["marge"], 1), "besoin": round(besoin, 1),
                     "couverture": round(100 * couvert / besoin, 1) if besoin > 0 else 100.0,
                     "manque": round(manque, 1), "surcout": round(cout_lot, 2)})
    return {"facteur": facteur, "surcout": round(surcout, 2), "lots": lots,
            "couverture": round(100 * total_couvert / total_besoin, 1) if total_besoin > 0 else 100.0,
            "en_difficulte": [l for l in lots if l["manque"] > TOLERANCE]}


def _resoudre(env, ctx: dict, data: dict, params: dict, debut: float) -> dict:
    p = ctx["p"]
    diagnostic = _diagnostic_prealable(ctx)
    courbe = _courbe_budget(env, data, params) if p["courbe_budget"] else None
    analyse_pl = analyse_pl_fiche(ctx, env)
    if _bloquant(diagnostic, p):
        cause = "regles" if any(d.startswith(("Stockage", "Marge")) for d in diagnostic) else "capacite"
        return _resultat_infaisable(debut, ctx, "Le besoin ne peut pas être couvert avec les offres disponibles.",
                                    diagnostic, courbe, analyse_pl, cause)
    statut, quantites, frequences, objectif, sensibilite, indicateurs = _resoudre_plan(env, ctx)
    if statut is None:
        message, conflit, cause, minimum = _expliquer_infaisabilite(env, ctx)
        return _resultat_infaisable(debut, ctx, message, diagnostic + conflit, courbe, analyse_pl, cause, minimum)
    evaluation = evaluer_plan(quantites, ctx, frequences)
    servi_lot = defaultdict(float)
    for (m, _, _), qte in quantites.items():
        servi_lot[m] += qte

    achats, achats_lot, achats_f = [], defaultdict(list), defaultdict(list)
    for o in ctx["eligibles"]:
        qte = quantites.get(_cle(o), 0.0)
        if qte <= TOLERANCE:
            continue
        lot = ctx["par_id"][o["medicament_id"]]
        frequence = evaluation["frequences"][_cle(o)]
        par_livraison = qte / frequence
        prix = prix_applique(o, par_livraison)
        achat = {"medicament_id": o["medicament_id"], "medicament": lot["nom"],
                 "frequence": frequence, "quantite_livraison": round(par_livraison, 1),
                 "intervalle_jours": round(365 / frequence, 1),
                 # Point de commande : consommation pendant le délai de livraison + part du stock de sécurité.
                 "point_commande": round(qte / 365 * o["delai"] + lot["securite"] * qte / servi_lot[o["medicament_id"]], 1),
                 "fournisseur_id": o["fournisseur_id"], "fournisseur": o["fournisseur"],
                 "marque": o["marque"], "type": o["type"], "reference": o["reference"],
                 "quantite": round(qte, 2), "lots": round(qte / o["lot"], 2) if p["achats_entiers"] else None,
                 "capacite": o["capacite"], "prix_base": o["prix"], "prix": prix,
                 "palier": [pr for _, pr in o["tranches"]].index(prix) + 1, "nb_paliers": len(o["tranches"]),
                 "cout": round(qte * prix, 2), "risque": round(risque_offre(o, qte, qte * prix), 2),
                 "sature": qte >= o["capacite"] - TOLERANCE}
        achats.append(achat)
        achats_lot[achat["medicament_id"]].append(achat)
        achats_f[achat["fournisseur_id"]].append(achat)

    duals = {d["id"]: d["prix_dual"] for d in (sensibilite or {}).get("demande", [])}
    par_lot = []
    for lot in ctx["meds"]:
        liste = achats_lot[lot["id"]]
        qte, cout = sum(a["quantite"] for a in liste), sum(a["cout"] for a in liste)
        ref = sum(a["quantite"] for a in liste if a["reference"])
        generiques = sum(a["quantite"] for a in liste if a["type"] in TYPES_GENERIQUES)
        par_lot.append(_ligne_lot(
            lot, quantite=round(qte, 2),
            satisfaction=round(100 * min(qte, lot["besoin"]) / lot["besoin"], 1) if lot["besoin"] > 0 else 100.0,
            cout=round(cout, 2), prix_moyen=round(cout / qte, 4) if qte > TOLERANCE else None,
            prix_dual=duals.get(lot["id"]),
            part_reference=round(100 * ref / qte, 1) if qte > TOLERANCE and lot["marque_reference"] else None,
            part_generiques=round(100 * generiques / qte, 1) if qte > TOLERANCE else None,
            titulaires=len(liste), titulaires_max=lot["titulaires_max"],
            capacite_titulaires=round(evaluation["capacite_titulaires"][lot["id"]], 2),
            stock_max=round(stock_maximal(lot, evaluation["livre"].get(lot["id"], 0.0)), 1),
            **quota_de_repli(lot, qte)))

    par_fournisseur = []
    for f, d in evaluation["detail_fournisseurs"].items():
        c, remise = ctx["fournisseurs"][f], d["remise_lots"] + d["remise_groupee"]
        par_fournisseur.append({
            "id": f, "nom": c["nom"], "fiabilite": round(100 * c["fiabilite"], 1),
            "lots": len({a["medicament_id"] for a in achats_f[f]}), "lots_attribues": d["lots_attribues"],
            "montant_brut": round(d["montant_brut"], 2), "montant_remisable": round(d["montant_remisable"], 2),
            "lots_prix_net": d["lots_prix_net"],
            "fin_annee": remise_fin_annee(c["paliers_volume"], d["montant_remisable"]), "paliers_fin_annee": [(s, round(100 * r, 2)) for s, r in c["paliers_volume"]],
            "remise_lots": round(d["remise_lots"], 2),
            "remise_groupee": round(d["remise_groupee"], 2), "remise": round(remise, 2),
            "cout": round(d["montant_brut"] - remise, 2),
            "risque": round(sum(a["risque"] for a in achats_f[f]), 2)})

    volumes = _volumes(ctx, evaluation["livre"])
    stockage = [{"zone": zone, "libelle": LIBELLES_ZONES[zone], "volume": round(volumes[zone], 2),
                 "capacite": p[PARAMETRE_ZONE[zone]],
                 "taux": round(100 * volumes[zone] / p[PARAMETRE_ZONE[zone]], 1) if p[PARAMETRE_ZONE[zone]] else None,
                 "prix_place": None, "limitante": False}
                for zone in ZONES if zone in volumes]
    if p["mode"] == "cout_minimal":
        # Prix de la place, zone par zone : même modèle avec cette seule zone illimitée. Une zone peut limiter
        # la solution sans être pleine (elle interdit par exemple les grosses livraisons à meilleur prix).
        for zone in stockage:
            if zone["capacite"] is None:
                continue
            variante = _variante(env, data, {**params, PARAMETRE_ZONE[zone["zone"]]: ""}, zone["libelle"])
            if variante and variante["quantites"] is not None:
                ev = evaluer_plan(variante["quantites"], ctx, variante["frequences"])
                zone["prix_place"] = round(max(0.0, evaluation["cout_avec_risque"] - ev["cout_avec_risque"]), 2)
                zone["limitante"] = zone["prix_place"] > 0.01

    cout_mode = p["mode"] == "cout_minimal"
    besoin_total = sum(lot["besoin"] for lot in ctx["meds"])
    servi_total = sum(min(l["quantite"], l["besoin"]) for l in par_lot)
    quantite_totale = sum(a["quantite"] for a in achats)
    indicateurs["part_generiques"] = round(100 * sum(a["quantite"] for a in achats if a["type"] in TYPES_GENERIQUES)
                                           / quantite_totale, 1) if quantite_totale > TOLERANCE else None
    messages = []
    if not cout_mode and servi_total + 1e-4 < besoin_total:
        messages.append(f"Ressources limitantes : {_format(100 * servi_total / besoin_total, 1)} % du besoin net est couvert.")
    if statut == "faisable":
        messages.append(f"Limite de temps atteinte : solution réalisable, écart à l'optimum ≤ {indicateurs['ecart_mip']} %.")

    solution = {
        **_solution_commune(ctx, diagnostic, courbe, analyse_pl), "message": " ".join(messages),
        "achats": achats, "par_medicament": par_lot, "par_fournisseur": par_fournisseur,
        "remises_groupees": [{"libelle": g["libelle"], "obtenue": g["libelle"] in evaluation["groupes_obtenus"]}
                             for g in ctx["groupes"]],
        "couts": {"achats_bruts": evaluation["achats_bruts"],
                  "remises": evaluation["remises"], "total": evaluation["cout"], "risque": evaluation["risque"],
                  "remise_fin_annee": evaluation["remise_fin_annee"],
                  "total_apres_avoir": round(evaluation["cout"] - evaluation["remise_fin_annee"], 2),
                  "total_avec_risque": evaluation["cout_avec_risque"]},
        "cout_total": evaluation["cout"],
        "besoin_total": round(besoin_total, 2), "quantite_servie": round(servi_total, 2),
        "budget": {"max": p["budget"], "consomme": evaluation["cout"],
                   "taux": round(100 * evaluation["cout"] / p["budget"], 1) if p["budget"] else None,
                   "prix_dual": (sensibilite or {}).get("ressources", {}).get("Budget")},
        # Budget minimal pour couvrir 100 % du besoin (coût payé minimal, sans plafond) : le chiffre à présenter
        # à la direction pour obtenir les crédits. En demande maximale, il vient du mode coût minimal.
        "budget_minimal": _budget_minimal(env, ctx)[0] if cout_mode else None,
        "robustesse": _robustesse(ctx, quantites, data, params) if cout_mode else None,
        "stockage": stockage, "sensibilite": sensibilite,
        "comparaisons": _comparaisons(env, ctx, data, params, evaluation),
        "indicateurs": indicateurs, "verification": evaluation["violations"],
    }
    return {"statut": statut, "objectif": round(evaluation["cout_avec_risque"] if cout_mode else objectif, 4),
            "solution": solution, "temps": round(time.perf_counter() - debut, 4)}
