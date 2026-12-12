"""Tests du modèle et de l'interface Flask du module M8 (attribution des lots d'un appel d'offres).

Chaque règle du modèle est testée sur un petit cas dont l'optimum se calcule à la main.
"""

import io

import pytest

pytest.importorskip("gurobipy")

from modules.m8_budget import (  # noqa: E402
    conditions_fournisseurs_par_defaut,
    fournisseurs_par_defaut,
    medicaments_par_defaut,
    remises_groupees_par_defaut,
    solve,
)

EXPECTED_KEYS = {"statut", "objectif", "solution", "temps"}

SCENARIO_DEMO = {"taux_securite": 10, "part_max_fournisseur": 80, "achats_entiers": True, "nb_max_titulaires_lot": 2,
                 "nb_livraisons": 12, "capacite_stockage": 2500, "capacite_froid": 40,
                 "capacite_congelation": 2, "budget_max": 250000}


def _lot(id_, demande, **autres):
    return {"id": id_, "nom": f"Lot {id_}", "demande": demande, **autres}


def _offre(fid, mid, prix, capacite, **autres):
    return {"id": fid, "nom": f"Fournisseur {fid}", "medicament_id": mid, "prix": prix, "capacite": capacite, **autres}


def _petit_jeu():
    """Deux lots, deux fournisseurs, sans conditions particulières (PL pur)."""
    return {
        "medicaments": [_lot("A", 100, priorite=1), _lot("B", 50, priorite=3)],
        "fournisseurs": [_offre("F1", "A", 2.0, 60), _offre("F2", "A", 3.0, 100), _offre("F2", "B", 10.0, 80)],
    }


def _quantites(resultat):
    return {(a["medicament_id"], a["fournisseur_id"], a["marque"]): a["quantite"] for a in resultat["solution"]["achats"]}


def _lot_generique(regle="libre", part=0, demande=100):
    """Un lot, un princeps (prix 10) et un générique (prix 6)."""
    return {
        "medicaments": [_lot("A", demande, regle_substitution=regle, marque_reference="Princeps", part_reference=part)],
        "fournisseurs": [_offre("F1", "A", 10, 200, marque="Princeps", type="princeps"),
                         _offre("F2", "A", 6, 200, marque="Générique", type="generique")],
    }


# --- Modèle de base de la fiche -------------------------------------------------------------

def test_cout_minimal_calcule_a_la_main():
    # A : 60 chez F1 (2) + 40 chez F2 (3) = 240 ; B : 50 × 10 = 500 → 740.
    resultat = solve(_petit_jeu(), {})
    assert EXPECTED_KEYS.issubset(resultat)
    assert resultat["statut"] == "optimal"
    assert resultat["objectif"] == pytest.approx(740.0)
    assert resultat["solution"]["indicateurs"]["type"] == "PL"
    duals = {ligne["id"]: ligne["prix_dual"] for ligne in resultat["solution"]["par_medicament"]}
    assert duals["A"] == pytest.approx(3.0)   # une unité de A en plus est achetée chez F2
    assert duals["B"] == pytest.approx(10.0)


def test_budget_insuffisant_donne_le_budget_minimal():
    resultat = solve(_petit_jeu(), {"budget_max": 500})
    assert resultat["statut"] == "infaisable"
    assert "740" in resultat["solution"]["message"]


def test_capacite_insuffisante_est_diagnostiquee():
    resultat = solve(_petit_jeu(), {"facteur_demande": 2})
    assert resultat["statut"] == "infaisable"
    assert resultat["solution"]["diagnostic"]


# --- Règles de substitution -----------------------------------------------------------------

def test_substitution_libre_choisit_le_generique():
    resultat = solve(_lot_generique("libre"), {})
    assert _quantites(resultat) == {("A", "F2", "Générique"): 100}
    assert resultat["objectif"] == pytest.approx(600.0)
    assert resultat["solution"]["indicateurs"]["part_generiques"] == pytest.approx(100.0)


def test_part_minimale_de_la_marque_de_reference():
    # 30 % des patients restent sur le princeps : 30 × 10 + 70 × 6 = 720.
    resultat = solve(_lot_generique("part_minimale", 30), {})
    assert _quantites(resultat) == {("A", "F1", "Princeps"): pytest.approx(30), ("A", "F2", "Générique"): pytest.approx(70)}
    assert resultat["objectif"] == pytest.approx(720.0)


def test_marque_imposee_exclut_les_autres_marques():
    resultat = solve(_lot_generique("imposee"), {})
    assert _quantites(resultat) == {("A", "F1", "Princeps"): 100}
    assert resultat["solution"]["offres_exclues"][0]["raison"] == "marque non autorisée"


def test_comparaison_sans_substitution_chiffre_le_gain_des_generiques():
    resultat = solve(_lot_generique("libre"), {})
    sans = next(c for c in resultat["solution"]["comparaisons"] if c["methode"].startswith("Sans substitution"))
    assert sans["cout"] == pytest.approx(1000.0)
    assert sans["ecart_pct"] == pytest.approx(100 * (1000 - 600) / 600, rel=1e-3)


def test_part_minimale_nulle_refusee():
    with pytest.raises(ValueError, match="entre 1 et 100 %"):
        solve({"medicaments": [_lot("A", 1, regle_substitution="part_minimale", marque_reference="Princeps")],
               "fournisseurs": [_offre("F1", "A", 1, 10, marque="Princeps")]}, {})


def test_marque_de_reference_inconnue_refusee_avec_les_marques_proposees():
    data = _lot_generique("imposee")
    data["medicaments"][0]["marque_reference"] = "Princep"  # faute de frappe
    with pytest.raises(ValueError, match=r"« Princep ».*marques proposées : Générique, Princeps"):
        solve(data, {})
    # Règle libre : la marque est facultative et n'a pas besoin de correspondre à une offre.
    data["medicaments"][0]["regle_substitution"] = "libre"
    assert solve(data, {})["statut"] == "optimal"


@pytest.mark.parametrize("lot, params, jours", [
    ({"duree_vie": 12}, {"validite_residuelle": 50}, 182.5),     # 12 mois × 50 % exigé par le marché
    ({"duree_vie": 6}, {}, 6 * 365 / 12 * 0.67),                  # clause par défaut : 67 % ≈ 2/3
    ({"duree_conservation": 40}, {}, 40.0),                       # ancien format : jours restants à la livraison
    ({}, {}, None),                                               # non périssable
])
def test_validite_restante_a_la_livraison(lot, params, jours):
    from modules import m8_budget as m
    ctx = m._contexte({"medicaments": [_lot("A", 365, **lot)], "fournisseurs": [_offre("F1", "A", 2, 1000)]}, params)
    resultat = ctx["meds"][0]["duree_conservation"]
    assert resultat == (pytest.approx(jours) if jours is not None else None)


@pytest.mark.parametrize("valeur, message", [(0, "entre 0 et 100"), (120, "≤ 100")])
def test_validite_residuelle_incoherente_refusee(valeur, message):
    data = {"medicaments": [_lot("A", 365, duree_vie=6)], "fournisseurs": [_offre("F1", "A", 2, 1000)]}
    with pytest.raises(ValueError, match=message):
        solve(data, {"validite_residuelle": valeur})


def test_validite_residuelle_est_une_clause_commune_a_tous_les_lots():
    # 12 mois de vie × 1/3 exigé à la livraison ≈ 122 jours restants : une livraison semestrielle (182,5 jours
    # de consommation) périmerait, donc 12 livraisons au prix de base.
    data = {"medicaments": [_lot("A", 365, duree_vie=12)],
            "fournisseurs": [_offre("F1", "A", 2, 1000, frequences="12/2", palier2_qte=150, palier2_prix=1.5)]}
    resultat = solve(data, {"validite_residuelle": 100 / 3})
    assert resultat["objectif"] == pytest.approx(730.0)
    assert resultat["solution"]["achats"][0]["frequence"] == 12
    # Clause plus exigeante envers le fournisseur (100 % → 365 jours restants) : 2 livraisons au palier 1,5 €.
    souple = solve(data, {"validite_residuelle": 100})
    assert souple["objectif"] == pytest.approx(547.5)
    assert souple["solution"]["achats"][0]["frequence"] == 2


def test_route_import_ancien_csv_duree_de_conservation(client):
    import io
    from routes.m8_routes import _ancienne_conservation
    lot = _ancienne_conservation({"id": "L10", "duree_conservation": "120"}, 67)
    assert lot["duree_vie"] * 365 / 12 * 0.67 == pytest.approx(120, abs=0.01)
    csv = "id,nom,demande,duree_conservation\nA,Lot A,100,40\n"
    formulaire = _formulaire_demo()
    formulaire["csv_medicaments"] = (io.BytesIO(csv.encode()), "lots.csv")
    page = client.post("/m8/", data=formulaire, content_type="multipart/form-data").get_data(as_text=True)
    attendu = round(40 / (365 / 12) / 0.67, 4)
    assert f'name="med_duree_vie[]" type="number" min="0.1" step="any" value="{attendu}"' in page
    assert "med_validite_residuelle" not in page and 'id="validite_residuelle"' in page


@pytest.mark.parametrize("type_produit", ["princeps", "Princeps"])
def test_princeps_sans_marque_commerciale_refuse(type_produit):
    data = {"medicaments": [_lot("A", 100)], "fournisseurs": [_offre("F1", "A", 2, 1000, type=type_produit)]}
    with pytest.raises(ValueError, match="type princeps doit indiquer sa marque commerciale"):
        solve(data, {})
    # Générique ou biosimilaire sans marque : accepté (ex. soluté vendu sous le nom de la molécule).
    data["fournisseurs"][0]["type"] = "generique"
    assert solve(data, {})["statut"] == "optimal"


def test_regle_sans_marque_de_reference_est_refusee():
    with pytest.raises(ValueError, match="marque de référence"):
        solve({"medicaments": [_lot("A", 1, regle_substitution="imposee")],
               "fournisseurs": [_offre("F1", "A", 1, 10)]}, {})


# --- Attribution et sécurité d'approvisionnement --------------------------------------------

def test_nombre_maximal_de_titulaires_par_lot():
    # Sans limite : 60 × 1 + 40 × 2 = 140. Avec un titulaire unique : seul F3 couvre 100 → 300.
    data = {"medicaments": [_lot("A", 100)],
            "fournisseurs": [_offre("F1", "A", 1, 60), _offre("F2", "A", 2, 60), _offre("F3", "A", 3, 100)]}
    assert solve(data, {})["objectif"] == pytest.approx(140.0)
    resultat = solve(data, {"nb_max_titulaires_lot": 1})
    assert _quantites(resultat) == {("A", "F3", ""): 100}
    assert resultat["objectif"] == pytest.approx(300.0)


def test_titulaires_choisis_lot_par_lot_et_prix_de_la_diversification():
    # A mono-attributaire : tout chez F1 (100 × 1). B multi-attributaire, part max. 80 % : 80 × 1 + 20 × 2.
    data = {"medicaments": [_lot("A", 100, nb_max_titulaires=1), _lot("B", 100, nb_max_titulaires=2)],
            "fournisseurs": [_offre("F1", "A", 1, 200), _offre("F2", "A", 2, 200),
                             _offre("F1", "B", 1, 200), _offre("F2", "B", 2, 200)]}
    resultat = solve(data, {"part_max_fournisseur": 80})
    assert resultat["objectif"] == pytest.approx(100 + 80 + 40)
    assert _quantites(resultat) == {("A", "F1", ""): 100, ("B", "F1", ""): 80, ("B", "F2", ""): 20}
    diversification = next(c for c in resultat["solution"]["comparaisons"]
                           if c["methode"].startswith("Sans partage imposé"))
    assert diversification["objectif"] == pytest.approx(200)  # le second titulaire coûte 20


def test_marche_mono_attributaire_exempte_de_diversification():
    # Un seul titulaire autorisé : la part maximale ne peut pas s'appliquer, le lot reste attribuable.
    resultat = solve(_lot_generique(), {"nb_max_titulaires_lot": 1, "part_max_fournisseur": 80})
    assert resultat["statut"] == "optimal"
    assert _quantites(resultat) == {("A", "F2", "Générique"): 100}
    assert resultat["solution"]["remarques"] == []  # choix normal de l'acheteur : rien à signaler


def test_marque_imposee_en_source_unique_exemptee_de_diversification():
    # Un seul fournisseur vend la marque imposée : avant correction, la part max de 80 % rendait le lot impossible.
    data = _lot_generique("imposee")
    resultat = solve(data, {"part_max_fournisseur": 80})
    assert resultat["statut"] == "optimal"
    assert _quantites(resultat) == {("A", "F1", "Princeps"): 100}
    assert "source unique" in resultat["solution"]["remarques"][0]


def test_diversification_appliquee_si_deux_sources():
    data = {"medicaments": [_lot("A", 100)], "fournisseurs": [_offre("F1", "A", 1, 100), _offre("F2", "A", 2, 100)]}
    resultat = solve(data, {"part_max_fournisseur": 60, "nb_max_titulaires_lot": 2})
    assert resultat["objectif"] == pytest.approx(140.0)  # 60 × 1 + 40 × 2
    assert resultat["solution"]["remarques"] == []


def test_fiabilite_arbitre_entre_prix_et_risque_de_rupture():
    # Sans prix saisi, dépannage = offre la plus chère (10) : F2 coûte 9 + 0,2 × (10 − 9) = 9,2 < 10 → F2.
    data = {"medicaments": [_lot("A", 10)],
            "fournisseurs": [_offre("F1", "A", 10, 100, fiabilite=100), _offre("F2", "A", 9, 100, fiabilite=80)]}
    resultat = solve(data, {})
    assert _quantites(resultat) == {("A", "F2", ""): 10}
    assert resultat["solution"]["couts"]["risque"] == pytest.approx(2.0)  # 0,2 × (10 − 9) × 10
    assert resultat["solution"]["par_medicament"][0]["prix_depannage"] == pytest.approx(10)
    # Dépannage du marché à 20 : F2 coûte 9 + 0,2 × 11 = 11,2 > 10 → F1, fiable, l'emporte.
    data["medicaments"] = [_lot("A", 10, prix_depannage=20)]
    resultat = solve(data, {})
    assert _quantites(resultat) == {("A", "F1", ""): 10}
    assert resultat["solution"]["couts"]["risque"] == pytest.approx(0.0)
    affiche = next(c for c in resultat["solution"]["comparaisons"] if c["methode"].startswith("Choix au prix affiché"))
    assert affiche["cout"] == pytest.approx(90.0) and affiche["objectif"] == pytest.approx(112.0)


def test_source_unique_sans_risque_compte_par_defaut():
    # Une seule offre et aucun prix saisi : pas d'autre source connue, la perte estimée est nulle.
    data = {"medicaments": [_lot("A", 10)], "fournisseurs": [_offre("F1", "A", 5, 100, fiabilite=80)]}
    assert solve(data, {})["solution"]["couts"]["risque"] == pytest.approx(0.0)
    data["medicaments"] = [_lot("A", 10, prix_depannage=8)]
    assert solve(data, {})["solution"]["couts"]["risque"] == pytest.approx(6.0)  # 0,2 × (8 − 5) × 10


def test_diversification_des_fournisseurs():
    data = {"medicaments": [_lot("A", 100)], "fournisseurs": [_offre("F1", "A", 1, 100), _offre("F2", "A", 2, 100)]}
    resultat = solve(data, {"part_max_fournisseur": 60})
    assert resultat["objectif"] == pytest.approx(140.0)  # 60 × 1 + 40 × 2


def test_titulaire_unique_sans_capacite_suffisante_explique_par_iis():
    # Mono-attributaire, mais aucune offre ne couvre seule le besoin de 100 : conflit isolé par l'IIS.
    data = {"medicaments": [_lot("A", 100, nb_max_titulaires=1)],
            "fournisseurs": [_offre("F1", "A", 1, 60), _offre("F2", "A", 2, 60)]}
    resultat = solve(data, {})
    assert resultat["statut"] == "infaisable"
    assert "IIS" in resultat["solution"]["message"]
    assert any(d.startswith("Nombre de titulaires") for d in resultat["solution"]["diagnostic"])


def test_delai_limite_la_frequence_de_livraison():
    # F1 livre en 10 j : 52 livraisons/an (tous les 7 j) impossibles, il reste 26 (tous les 14 j).
    # À prix égal l'outil livrerait le plus souvent (52) ; ici 26 livraisons de 1200/26 ≈ 46 ≥ 20 → palier 0,8.
    data = {"medicaments": [_lot("A", 1200)],
            "fournisseurs": [_offre("F1", "A", 1, 5000, delai=10, frequences="52/26",
                                    palier2_qte=20, palier2_prix=0.8)]}
    resultat = solve(data, {})
    achat = resultat["solution"]["achats"][0]
    assert (achat["frequence"], achat["prix"]) == (26, 0.8)
    data["fournisseurs"][0]["delai"] = 5  # 7 j ≥ 5 j : la livraison hebdomadaire redevient possible
    assert solve(data, {})["solution"]["achats"][0]["frequence"] == 52
    assert resultat["solution"]["verification"] == []
    # Délai de 20 j : aucune des deux fréquences ne convient (7 j et 14 j) → offre écartée, avec la raison.
    data["fournisseurs"][0]["delai"] = 20
    resultat = solve(data, {})
    assert resultat["statut"] == "infaisable"
    ecartee = resultat["solution"]["offres_exclues"][0]
    assert "délai 20 j plus long que l'intervalle entre livraisons" in ecartee["raison"]


# --- Coûts réels ----------------------------------------------------------------------------

def test_relaxation_continue_borne_inferieure():
    # Besoin 45, cartons de 10 à 1 : entier 50 ; relaxation continue 45 (borne inférieure, plan non commandable).
    data = {"medicaments": [_lot("A", 45)], "fournisseurs": [_offre("F1", "A", 1, 100, lot=10)]}
    resultat = solve(data, {"achats_entiers": True})
    assert resultat["objectif"] == pytest.approx(50.0)
    relaxation = next(c for c in resultat["solution"]["comparaisons"] if c["methode"].startswith("Relaxation"))
    assert relaxation["cout"] == pytest.approx(45.0) and not relaxation["realisable"]
    assert relaxation["ecart_pct"] == pytest.approx(-10.0)


def test_minimum_de_commande_peut_justifier_un_surachat():
    data = {"medicaments": [_lot("A", 50)],
            "fournisseurs": [_offre("F1", "A", 2, 100), _offre("F2", "A", 1, 100, minimum_commande=80)]}
    resultat = solve(data, {})
    assert resultat["objectif"] == pytest.approx(80.0)


def test_remise_de_fin_d_annee_ne_pousse_pas_au_surachat():
    # Remise de 10 % dès 1 000 d'achats, versée en fin d'année : elle n'est pas anticipée, on achète le besoin (95).
    data = {"medicaments": [_lot("A", 95)],
            "fournisseurs": [_offre("F1", "A", 10, 200, seuil_remise=1000, remise_pct=10)]}
    resultat = solve(data, {})
    assert resultat["objectif"] == pytest.approx(950.0)
    fin_annee = resultat["solution"]["par_fournisseur"][0]["fin_annee"]
    assert (fin_annee["remise"], fin_annee["seuil_suivant"], fin_annee["manque"]) == (0.0, 1000, 50.0)


def test_conditionnement_entier():
    data = {"medicaments": [_lot("A", 45)], "fournisseurs": [_offre("F1", "A", 1, 100, lot=10)]}
    resultat = solve(data, {"achats_entiers": True})
    assert _quantites(resultat) == {("A", "F1", ""): 50}


# --- Conditions des devis : tranches, remise sur nombre de lots, remise groupée -------------

def test_prix_par_tranches_toutes_unites():
    # F1 : 2,00 ; 1,50 dès 100 unités. F2 : 1,80. Besoin 90 : 90 × 1,80 = 162 > 100 × 1,50 = 150 → surachat chez F1.
    data = {"medicaments": [_lot("A", 90)],
            "fournisseurs": [_offre("F1", "A", 2.0, 200, palier2_qte=100, palier2_prix=1.5), _offre("F2", "A", 1.8, 200)]}
    resultat = solve(data, {})
    assert _quantites(resultat) == {("A", "F1", ""): pytest.approx(100)}
    assert resultat["objectif"] == pytest.approx(150.0)
    achat = resultat["solution"]["achats"][0]
    assert (achat["prix"], achat["palier"], achat["nb_paliers"]) == (1.5, 2, 2)


def test_on_ne_paie_pas_plus_cher_pour_viser_une_remise_de_fin_d_annee():
    # 2 u. en une livraison atteignent le palier 1,76 : montant 3,52 < seuil 4,4 de la remise de 30 %.
    # Deux livraisons de 1 u. au prix de base 2,20 (4,40) ouvriraient un avoir de 30 % (3,08 net), mais la
    # remise de fin d'année n'est pas anticipée : le plan paie le moins cher pendant l'année, 3,52.
    data = {"medicaments": [_lot("A", 2)],
            "fournisseurs": [_offre("F1", "A", 2.2, 10, frequences="1/2", palier2_qte=2, palier2_prix=1.76,
                                    seuil_remise=4.4, remise_pct=30)]}
    resultat = solve(data, {"achats_entiers": True})
    assert resultat["objectif"] == pytest.approx(3.52)
    assert resultat["solution"]["achats"][0]["frequence"] == 1
    assert resultat["solution"]["couts"]["remise_fin_annee"] == 0
    assert resultat["solution"]["verification"] == []


def test_duree_de_conservation_interdit_les_grosses_livraisons():
    # Consommation 1 u./jour, validité 40 jours : stock à l'arrivée ≤ 40. Deux livraisons de 182,5 u.
    # donneraient le palier 1,5 (547,5) mais périmeraient ; douze livraisons de 30,4 u. au prix 2 → 730.
    data = {"medicaments": [_lot("A", 365, duree_conservation=40)],
            "fournisseurs": [_offre("F1", "A", 2, 1000, frequences="12/2", palier2_qte=150, palier2_prix=1.5)]}
    resultat = solve(data, {})
    assert resultat["objectif"] == pytest.approx(730.0)
    assert resultat["solution"]["achats"][0]["frequence"] == 12
    fraicheur = next(c for c in resultat["solution"]["comparaisons"] if "fraîcheur" in c["methode"])
    assert fraicheur["objectif"] == pytest.approx(547.5) and not fraicheur["realisable"]
    # Un stock de sécurité de 10 semaines (70 u.) ne peut pas être consommé en 40 jours : diagnostic clair.
    trop = solve(data, {f"semaines_securite_p{k}": 10 for k in range(1, 6)})
    assert trop["statut"] == "infaisable"
    assert trop["solution"]["diagnostic"][0].startswith("Durée de conservation")


def test_zone_de_stockage_limitante_sans_etre_pleine():
    # Congélateur 1 L : une livraison annuelle de 220 doses (2,2 L, palier 18) est impossible ; 4 livraisons de 55
    # (0,55 L, prix 20) → 4400. Zone remplie à 55 % seulement, mais elle coûte 220 × 2 = 440.
    data = {"medicaments": [_lot("V", 220, conservation="congele", volume_unitaire=0.01)],
            "fournisseurs": [_offre("F1", "V", 20, 500, frequences="4/1", palier2_qte=200, palier2_prix=18)]}
    resultat = solve(data, {"capacite_congelation": 1})
    assert resultat["objectif"] == pytest.approx(4400.0)
    zone = next(z for z in resultat["solution"]["stockage"] if z["zone"] == "congele")
    assert zone["taux"] == pytest.approx(55.0)
    assert zone["limitante"] and zone["prix_place"] == pytest.approx(440.0)


def test_paliers_incoherents_refuses():
    with pytest.raises(ValueError, match="dégressifs"):
        solve({"medicaments": [_lot("A", 10)],
               "fournisseurs": [_offre("F1", "A", 2.0, 100, palier2_qte=50, palier2_prix=2.5)]}, {})


def _deux_lots_trois_fournisseurs(**conditions_x):
    """Lots A et B de 100 unités. X : 100 + 104 par lot ; Y : 98 sur A ; Z : 99 sur B."""
    return {
        "medicaments": [_lot("A", 100), _lot("B", 100)],
        "fournisseurs": [_offre("X", "A", 1.00, 200, **conditions_x), _offre("X", "B", 1.04, 200, **conditions_x),
                         _offre("Y", "A", 0.98, 200), _offre("Z", "B", 0.99, 200)],
    }


def test_remise_groupee_rend_un_fournisseur_plus_cher_gagnant():
    # Lot par lot : 98 + 99 = 197. Groupe A+B chez X à −8 % : 204 × 0,92 = 187,68.
    data = _deux_lots_trois_fournisseurs()
    assert solve(data, {})["objectif"] == pytest.approx(197.0)
    data["remises_groupees"] = [{"id": "X", "lots": "A+B", "remise_pct": 8}]
    resultat = solve(data, {})
    assert resultat["objectif"] == pytest.approx(187.68)
    assert resultat["solution"]["remises_groupees"][0]["obtenue"] is True
    lot_par_lot = next(c for c in resultat["solution"]["comparaisons"] if c["methode"].startswith("Meilleur devis"))
    assert lot_par_lot["cout"] == pytest.approx(197.0)
    assert lot_par_lot["ecart_pct"] > 0


def test_remise_sur_nombre_de_lots_obtenus():
    resultat = solve(_deux_lots_trois_fournisseurs(remise_lots_min=2, remise_lots_pct=8), {})
    assert resultat["objectif"] == pytest.approx(187.68)
    fournisseur = resultat["solution"]["par_fournisseur"][0]
    assert fournisseur["lots_attribues"] == ["A", "B"] and fournisseur["remise_lots"] == pytest.approx(16.32)


def test_quantite_minimale_du_devis_pour_compter_un_lot():
    # Sans quantité minimale, X peut prendre 1 u. de A (titulaire) et tout B : 1 + 99 × 0,98 + 104 = 202,02 × 0,92.
    data = _deux_lots_trois_fournisseurs()
    data["remises_groupees"] = [{"id": "X", "lots": "A+B", "remise_pct": 8}]
    assert solve(data, {"part_max_fournisseur": 100})["objectif"] == pytest.approx(187.68)
    # Le devis de X exige 100 u. par lot pour la remise ; avec une part max. de 90 % elle devient inaccessible.
    for offre in data["fournisseurs"][:2]:
        offre["qte_min_remise"] = 100
    resultat = solve(data, {"part_max_fournisseur": 90})
    assert resultat["solution"]["remises_groupees"][0]["obtenue"] is False
    assert resultat["solution"]["verification"] == []


def test_prix_net_ne_compte_pas_dans_la_remise_sur_nombre_de_lots():
    # X : 8 % dès 2 lots ; tout chez X : 204 × 0,92 = 187,68. Si A est à prix net chez X, X ne peut plus obtenir
    # 2 lots remisables : retour au meilleur devis lot par lot, 98 + 99 = 197.
    data = _deux_lots_trois_fournisseurs(remise_lots_min=2, remise_lots_pct=8)
    data["fournisseurs"][0]["remisable"] = "non"
    resultat = solve(data, {})
    assert resultat["objectif"] == pytest.approx(197.0)
    assert resultat["solution"]["verification"] == []


def test_prix_net_exclu_de_l_avoir_de_fin_d_annee():
    # X seul fournisseur : A (100) remisable, B (104) à prix net ; 10 % en fin d'année sur le montant remisable.
    data = {"medicaments": [_lot("A", 100), _lot("B", 100)],
            "fournisseurs": [_offre("X", "A", 1.00, 200, seuil_remise=0, remise_pct=10),
                             _offre("X", "B", 1.04, 200, seuil_remise=0, remise_pct=10, remisable="non")]}
    solution = solve(data, {})["solution"]
    x = solution["par_fournisseur"][0]
    assert (x["montant_brut"], x["montant_remisable"]) == (pytest.approx(204.0), pytest.approx(100.0))
    assert x["fin_annee"]["remise"] == pytest.approx(10.0)
    assert (solution["couts"]["total"], solution["couts"]["total_apres_avoir"]) == (pytest.approx(204.0), pytest.approx(194.0))


def test_marque_a_prix_net_ne_fait_pas_obtenir_le_lot_pour_la_remise():
    # X propose sur A une marque remisable (1,00) et une marque à prix net (0,90) ; 8 % dès 2 lots, un lot ne
    # comptant qu'à partir de 100 unités (devis). Si la marque nette comptait : 90 + 104 × 0,92 = 185,68.
    # Elle ne compte pas : 204 × 0,92 = 187,68. (Sans quantité minimale, 1 unité remisable suffirait à
    # faire compter le lot : 1 + 99 × 0,90 + 104 − 8 % × 105 = 185,70, conforme à la règle « être titulaire ».)
    data = _deux_lots_trois_fournisseurs(remise_lots_min=2, remise_lots_pct=8)
    data["fournisseurs"][0]["qte_min_remise"] = 100
    data["fournisseurs"].append(_offre("X", "A", 0.90, 200, marque="Nette", remisable="non",
                                       remise_lots_min=2, remise_lots_pct=8))
    resultat = solve(data, {"part_max_fournisseur": 100})
    assert resultat["objectif"] == pytest.approx(187.68)
    assert resultat["solution"]["verification"] == []


@pytest.mark.parametrize("valeur, attendu", [("", True), ("oui", True), ("Non", False), ("prix net", False), (0, False)])
def test_lecture_de_la_colonne_remisable(valeur, attendu):
    from modules import m8_budget as m
    assert m._remisable(valeur, "Offre") is attendu


def test_colonne_remisable_invalide_refusee():
    data = _deux_lots_trois_fournisseurs()
    data["fournisseurs"][0]["remisable"] = "peut-être"
    with pytest.raises(ValueError, match="remisable"):
        solve(data, {})


def test_scenario_prix_nets():
    # Paracétamol, amoxicilline et soluté de F4 à prix net : 3 lots remisables (3 % → 1,5 %) et base remisable
    # sous le seuil de 30 000 de la remise de fin d'année : pas d'avoir prévu, il manque 1 143.
    from routes.m8_routes import SCENARIOS, _etat_initial, _resoudre_etat
    etat = _etat_initial()
    SCENARIOS["prix_nets"][2](etat)
    solution = _resoudre_etat(etat)["solution"]
    f4 = next(f for f in solution["par_fournisseur"] if f["id"] == "F4")
    assert f4["lots_prix_net"] == ["L01", "L02", "L08"]
    assert f4["remise_lots"] == pytest.approx(0.015 * f4["montant_remisable"], abs=0.01)
    assert (f4["fin_annee"]["remise"], f4["fin_annee"]["manque"]) == (0.0, pytest.approx(1143.0))
    assert solution["verification"] == []


def test_remise_de_fin_d_annee_par_paliers():
    # Paliers 2 % dès 100, 5 % dès 300 : le palier le plus élevé atteint s'applique à tout le montant.
    from modules import m8_budget as m
    paliers = [(100, 0.02), (300, 0.05)]
    assert m.remise_fin_annee(paliers, 50)["remise"] == 0.0
    estimation = m.remise_fin_annee(paliers, 250)
    assert (estimation["taux"], estimation["remise"], estimation["seuil_suivant"], estimation["manque"]) == (2.0, 5.0, 300, 50.0)
    assert m.remise_fin_annee(paliers, 300)["remise"] == pytest.approx(15.0)
    # Le plan achète le besoin (295, pas de surachat jusqu'à 300) et estime l'avoir à 2 % : 5,90.
    data = {"medicaments": [_lot("A", 295)],
            "fournisseurs": [_offre("F1", "A", 1, 1000, seuil_remise="100/300", remise_pct="2/5")]}
    solution = solve(data, {})["solution"]
    assert solution["couts"]["total"] == pytest.approx(295.0)
    assert solution["couts"]["remise_fin_annee"] == pytest.approx(5.9)


def test_cloture_de_fin_d_annee_selon_les_achats_reels():
    # À la clôture, l'avoir dépend des achats réellement facturés : 310 → 5 % ; 90 → rien ; vide → non calculé.
    from modules import m8_budget as m
    data = {"medicaments": [_lot("A", 295)],
            "fournisseurs": [_offre("F1", "A", 1, 1000, seuil_remise="100/300", remise_pct="2/5"),
                             _offre("F2", "A", 1, 1000, seuil_remise=50, remise_pct=3), _offre("F3", "A", 1, 1000)]}
    cloture = {l["id"]: l for l in m.cloture_fin_annee(data, {"F1": "310", "F2": 90, "F3": 500})}
    assert set(cloture) == {"F1", "F2"}  # F3 n'a pas de remise de fin d'année
    assert (cloture["F1"]["taux"], cloture["F1"]["remise"]) == (5.0, pytest.approx(15.5))
    assert cloture["F2"]["remise"] == pytest.approx(2.7)
    with pytest.raises(ValueError, match="numérique"):
        m.cloture_fin_annee(data, {"F1": "beaucoup"})


def test_route_cloture_de_fin_d_annee(client):
    formulaire = _formulaire_demo(action="cloture", cloture_F4="20000", cloture_F5="45000")
    page = client.post("/m8/", data=formulaire).get_data(as_text=True)
    assert 'class="m8-error"' not in page and "Clôture de fin d'année" in page
    # F4 sous son seuil (30 000) : rien ; F5 : 3 % × 45 000 = 1 350.
    total = page.split("Avoir total à récupérer : <strong>", 1)[1].split("</strong>", 1)[0]
    assert total.replace(" ", "").replace(" ", "").replace(" ", "") == "1350,00"


def test_remise_sur_nombre_de_lots_par_paliers():
    # X : 1 % dès 1 lot, 8 % dès 2 lots ; lot par lot 197, tout chez X 204 × 0,92 = 187,68.
    data = _deux_lots_trois_fournisseurs(remise_lots_min="1/2", remise_lots_pct="1/8")
    resultat = solve(data, {})
    assert resultat["objectif"] == pytest.approx(187.68)
    assert resultat["solution"]["par_fournisseur"][0]["remise_lots"] == pytest.approx(16.32)


@pytest.mark.parametrize("seuils, taux, message", [
    ("100/300", "2", "autant de seuils"),
    ("300/100", "2/5", "croissants"),
    ("100/300", "5/2", "croissants"),
])
def test_paliers_de_remise_incoherents_refuses(seuils, taux, message):
    with pytest.raises(ValueError, match=message):
        solve({"medicaments": [_lot("A", 10)],
               "fournisseurs": [_offre("F1", "A", 1, 100, seuil_remise=seuils, remise_pct=taux)]}, {})


def test_remise_groupee_invalide():
    data = _deux_lots_trois_fournisseurs()
    data["remises_groupees"] = [{"id": "Y", "lots": "A+B", "remise_pct": 5}]
    with pytest.raises(ValueError, match="pas fait d'offre"):
        solve(data, {})


# --- Demande, vaccins et stockage -----------------------------------------------------------

def test_besoin_net_avec_stock_initial_et_securite():
    data = {"medicaments": [_lot("A", 100, stock_initial=30)], "fournisseurs": [_offre("F1", "A", 1, 500)]}
    resultat = solve(data, {"taux_securite": 10})
    assert resultat["solution"]["par_medicament"][0]["besoin"] == pytest.approx(80.0)


def test_vaccin_demande_en_personnes_convertie_en_doses():
    # 100 personnes × 2 doses × 1,1 (perte des flacons) = 220 doses, flacons de 6 → 222 doses.
    data = {"medicaments": [_lot("V", 100, doses_par_personne=2, taux_perte=10, conservation="congele",
                                 volume_unitaire=0.01)],
            "fournisseurs": [_offre("F1", "V", 20, 500, lot=6)]}
    resultat = solve(data, {"achats_entiers": True})
    assert resultat["solution"]["par_medicament"][0]["besoin"] == pytest.approx(220.0)
    assert _quantites(resultat) == {("V", "F1", ""): 222}


def test_stockage_congele_et_nombre_de_livraisons():
    # 220 doses × 0,01 L = 2,2 L en une livraison ; en 4 livraisons : 0,55 L.
    data = {"medicaments": [_lot("V", 220, conservation="congele", volume_unitaire=0.01)],
            "fournisseurs": [_offre("F1", "V", 20, 500, frequences="1")]}
    assert solve(data, {"capacite_congelation": 1})["statut"] == "infaisable"
    data["fournisseurs"][0]["frequences"] = "4"
    resultat = solve(data, {"capacite_congelation": 1})
    assert resultat["statut"] == "optimal"
    zone = next(z for z in resultat["solution"]["stockage"] if z["zone"] == "congele")
    assert zone["volume"] == pytest.approx(0.55)
    # Devis sans fréquence : le modèle choisit parmi les fréquences usuelles ; sans palier ni minimum, la plus
    # fréquente (52) domine : 220 / 52 × 0,01 ≈ 0,04 L.
    data["fournisseurs"][0]["frequences"] = ""
    resultat = solve(data, {"capacite_congelation": 1})
    assert resultat["solution"]["achats"][0]["frequence"] == 52
    assert resultat["solution"]["indicateurs"]["type"] == "PL"


# --- Variante à budget limité ---------------------------------------------------------------

def test_demande_maximale_et_prix_dual_du_budget():
    # Les poids de priorité remplacent les anciens points linéaires ; B (priorité 3) reste favorisé par rapport à A.
    resultat = solve(_petit_jeu(), {"mode": "demande_maximale", "budget_max": 700})
    assert resultat["objectif"] == pytest.approx(99.868, abs=1e-3)
    assert resultat["solution"]["budget"]["prix_dual"] == pytest.approx(0.00330033, rel=1e-3)


def test_taux_de_service_minimal():
    resultat = solve(_petit_jeu(), {"mode": "demande_maximale", "budget_max": 500, "taux_service_min": 50})
    couverture = {ligne["id"]: ligne["satisfaction"] for ligne in resultat["solution"]["par_medicament"]}
    assert min(couverture.values()) >= 50 - 1e-6
    trop_peu = solve(_petit_jeu(), {"mode": "demande_maximale", "budget_max": 100, "taux_service_min": 50})
    assert trop_peu["statut"] == "infaisable"
    assert "service minimal" in trop_peu["solution"]["message"]


def test_taux_de_service_minimal_selon_la_priorite():
    # A (priorité 1, besoin 100) sans plancher, B (priorité 3, besoin 50) à 90 % : B 45 u. × 10 = 450.
    # Un taux unique de 50 % coûterait 50 × 2 + 25 × 10 = 350 ; ici le budget 450 va entièrement à B.
    params = {"mode": "demande_maximale", "budget_max": 450, "taux_service_p1": 0, "taux_service_p3": 90}
    resultat = solve(_petit_jeu(), params)
    couverture = {ligne["id"]: ligne for ligne in resultat["solution"]["par_medicament"]}
    assert couverture["B"]["satisfaction"] == pytest.approx(90.0)
    assert couverture["B"]["service_min"] == 90 and couverture["A"]["service_min"] == 0
    assert resultat["objectif"] == pytest.approx(89.1089, abs=1e-3)
    # Les taux par priorité l'emportent sur le taux unique.
    assert solve(_petit_jeu(), {**params, "taux_service_min": 100})["statut"] == "optimal"
    trop_peu = solve(_petit_jeu(), {**params, "budget_max": 400})
    assert trop_peu["statut"] == "infaisable"
    assert "chaque priorité" in trop_peu["solution"]["message"]
    assert "450" in trop_peu["solution"]["message"].replace(" ", " ").replace(" ", "")


def test_demande_maximale_peut_acheter_plus_que_le_besoin_pour_un_conditionnement():
    # Besoin 3, cartons de 2 : avant correction le modèle plafonnait l'achat à 2 (66,7 %) ; il faut acheter 4.
    data = {"medicaments": [_lot("A", 3)], "fournisseurs": [_offre("F1", "A", 1, 10, lot=2)]}
    resultat = solve(data, {"mode": "demande_maximale", "budget_max": 10, "achats_entiers": True})
    assert resultat["objectif"] == pytest.approx(100.0)
    assert _quantites(resultat) == {("A", "F1", ""): 4}
    assert resultat["solution"]["par_medicament"][0]["satisfaction"] == pytest.approx(100.0)


def test_demande_maximale_avec_minimum_de_commande_superieur_au_besoin():
    # Besoin 1, minimum de commande 5 : avant correction le cas était déclaré infaisable.
    data = {"medicaments": [_lot("A", 1)], "fournisseurs": [_offre("F1", "A", 1, 10, minimum_commande=5)]}
    resultat = solve(data, {"mode": "demande_maximale", "budget_max": 10, "taux_service_min": 50})
    assert resultat["statut"] == "optimal"
    assert resultat["objectif"] == pytest.approx(100.0)


# --- Sécurité d'approvisionnement : stock en semaines, marge de capacité, risque, courbe ------

def test_stock_de_securite_en_semaines_selon_la_priorite():
    from modules.m8_budget import classe_priorite

    data = {"medicaments": [_lot("V", 520, priorite=5), _lot("C", 520, priorite=1)],
            "fournisseurs": [_offre("F1", "V", 1, 1000), _offre("F1", "C", 1, 1000)]}
    params = {f"semaines_securite_p{k}": s for k, s in zip(range(1, 6), [1, 1, 2, 3, 4])}
    lignes = {l["id"]: l for l in solve(data, params)["solution"]["par_medicament"]}
    assert lignes["V"]["securite"] == pytest.approx(40.0)   # 520 / 52 × 4 semaines
    assert lignes["C"]["securite"] == pytest.approx(10.0)   # 520 / 52 × 1 semaine
    assert lignes["V"]["besoin"] == pytest.approx(560.0)
    assert [classe_priorite(p) for p in (0.2, 1.4, 2.5, 4.6, 9)] == [1, 1, 3, 5, 5]


def _lot_critique():
    """Lot vital de 100 : F1 (prix 1, capacité 100) suffit en temps normal, mais sans réserve."""
    return {"medicaments": [_lot("A", 100, priorite=5)],
            "fournisseurs": [_offre("F1", "A", 1, 100), _offre("F2", "A", 2, 100)]}


def test_marge_de_capacite_impose_un_titulaire_avec_reserve():
    assert solve(_lot_critique(), {})["objectif"] == pytest.approx(100.0)
    # Marge 20 % : les titulaires doivent totaliser 120 de capacité, donc F2 doit être titulaire. Sans part
    # imposée, il l'est pour un conditionnement (titulaire de secours) : 99 × 1 + 1 × 2.
    resultat = solve(_lot_critique(), {"marge_capacite": 20})
    assert resultat["objectif"] == pytest.approx(101.0)
    assert _quantites(resultat) == {("A", "F1", ""): pytest.approx(99), ("A", "F2", ""): pytest.approx(1)}
    # Avec une part max. de 80 % (lot multi-attributaire), le second titulaire reçoit une vraie part : 80 × 1 + 20 × 2.
    assert solve(_lot_critique(), {"marge_capacite": 20, "part_max_fournisseur": 80})["objectif"] == pytest.approx(120.0)
    ligne = resultat["solution"]["par_medicament"][0]
    assert (ligne["capacite_titulaires"], ligne["capacite_requise"]) == (200.0, 120.0)
    securite = next(c for c in resultat["solution"]["comparaisons"] if c["methode"].startswith("Sans marge"))
    assert securite["objectif"] == pytest.approx(100.0) and not securite["realisable"]
    assert resultat["solution"]["verification"] == []


def test_marge_de_capacite_ne_concerne_que_les_lots_critiques():
    data = _lot_critique()
    data["medicaments"][0]["priorite"] = 2
    assert solve(data, {"marge_capacite": 20, "priorite_min_marge": 4})["objectif"] == pytest.approx(100.0)


def test_marge_de_capacite_impossible_expliquee():
    resultat = solve(_lot_critique(), {"marge_capacite": 150})
    assert resultat["statut"] == "infaisable"
    assert resultat["solution"]["diagnostic"][0].startswith("Marge de capacité impossible")


def test_risque_en_euros_independant_de_la_priorite():
    # Risque unitaire de F2 = (1 − 0,8) × (15 − 9) = 1,2 quelle que soit la priorité : 10,2 > 10 → F1.
    for priorite in (1, 5):
        data = {"medicaments": [_lot("A", 10, priorite=priorite, prix_depannage=15)],
                "fournisseurs": [_offre("F1", "A", 10, 100, fiabilite=100), _offre("F2", "A", 9, 100, fiabilite=80)]}
        resultat = solve(data, {})
        assert _quantites(resultat) == {("A", "F1", ""): 10}
    affiche = next(c for c in resultat["solution"]["comparaisons"] if c["methode"].startswith("Choix au prix"))
    assert affiche["objectif"] == pytest.approx(90 + 0.2 * 6 * 10)  # plan de F2 évalué avec son risque


def test_courbe_budget_couverture():
    resultat = solve(_petit_jeu(), {"courbe_budget": True})
    courbe = resultat["solution"]["courbe_budget"]
    assert courbe["cout_couverture_totale"] == pytest.approx(740.0)
    couvertures = [p["couverture"] for p in courbe["points"] if p["couverture"] is not None]
    assert couvertures == sorted(couvertures)          # plus de budget, jamais moins de couverture
    assert courbe["points"][-1]["couverture"] == pytest.approx(100.0)
    assert courbe["points"][0]["lots_incomplets"]      # à 50 % du budget, des lots sont incomplets
    for point in courbe["points"]:
        assert point["cout"] is None or point["cout"] <= point["budget"] + 1e-6


def test_courbe_budget_disponible_meme_si_le_budget_est_insuffisant():
    resultat = solve(_petit_jeu(), {"budget_max": 500, "courbe_budget": True})
    assert resultat["statut"] == "infaisable"
    assert resultat["solution"]["courbe_budget"]["cout_couverture_totale"] == pytest.approx(740.0)


# --- Programme linéaire de la fiche : analyse duale exacte ----------------------------------

def test_pl_fiche_prix_duals_exacts_et_dualite_forte():
    # Petit jeu : A = 60 × 2 + 40 × 3, B = 50 × 10 → 740.
    pl = solve(_petit_jeu(), {"budget_max": 1000})["solution"]["analyse_pl"]
    assert pl["statut"] == "optimal"
    assert pl["objectif"] == pytest.approx(740.0)
    assert pl["valeur_duale"] == pytest.approx(740.0)            # dualité forte
    duals = {l["id"]: l["prix_dual"] for l in pl["lots"]}
    assert duals == {"A": pytest.approx(3.0), "B": pytest.approx(10.0)}
    capacite_f1 = next(o for o in pl["offres"] if o["fournisseur_id"] == "F1")
    assert capacite_f1["dual_capacite"] == pytest.approx(-1.0)   # une unité chez F1 économise 3 − 2
    assert pl["budget"]["prix_dual"] == pytest.approx(0.0)        # budget non limitant
    assert any("Dualité forte vérifiée" in phrase for phrase in pl["interpretations"])


def test_sensibilite_ecart_de_prix_offre_trop_chere():
    # F2 à 3 contre F1 à 2 (capacité suffisante) : il faudrait baisser F2 de 1 pour qu'il entre dans le plan.
    data = {"medicaments": [_lot("A", 50)], "fournisseurs": [_offre("F1", "A", 2, 100), _offre("F2", "A", 3, 100)]}
    offres = solve(data, {})["solution"]["sensibilite"]["offres"]
    f2 = next(o for o in offres if o["fournisseur_id"] == "F2")
    assert not f2["retenue"] and f2["ecart_prix"] == pytest.approx(1.0)


def test_sensibilite_offre_bon_marche_ecartee_par_une_regle():
    # Lot mono-attributaire : F2 (1,5) est moins cher que F1 (2) mais ne peut pas couvrir seul les 100 unités.
    # Écart négatif : ce n'est pas son prix qui l'écarte, c'est la règle du titulaire unique.
    data = {"medicaments": [_lot("A", 100, nb_max_titulaires=1)],
            "fournisseurs": [_offre("F1", "A", 2, 100), _offre("F2", "A", 1.5, 60)]}
    solution = solve(data, {})["solution"]
    assert solution["sensibilite"]["fixe"]
    f2 = next(o for o in solution["sensibilite"]["offres"] if o["fournisseur_id"] == "F2")
    assert not f2["retenue"] and f2["ecart_prix"] == pytest.approx(-0.5)


def test_route_sensibilite_sans_duals_de_ressources_trompeurs(client):
    page = client.post("/m8/", data=_formulaire_demo()).get_data(as_text=True)
    assert "Prix duals des ressources" not in page        # PLNE : valeur mesurée par réoptimisation
    assert "écartée par une règle" in page and "baisser de" in page


def test_pl_fiche_cout_reduit_d_une_offre_ecartee():
    data = {"medicaments": [_lot("A", 50)], "fournisseurs": [_offre("F1", "A", 2, 100), _offre("F2", "A", 3, 100)]}
    pl = solve(data, {})["solution"]["analyse_pl"]
    ecartee = next(o for o in pl["offres"] if o["fournisseur_id"] == "F2")
    assert ecartee["quantite"] == 0 and ecartee["cout_reduit"] == pytest.approx(1.0)
    assert any("baissait de 1,00, soit sous 2,00" in phrase for phrase in pl["interpretations"])


def test_pl_fiche_variante_budget_limite():
    # Analyse duale recalculée avec les poids exponentiels de priorité.
    pl = solve(_petit_jeu(), {"mode": "demande_maximale", "budget_max": 700})["solution"]["analyse_pl"]
    assert pl["objectif"] == pytest.approx(99.868, abs=1e-3)
    assert pl["valeur_duale"] == pytest.approx(pl["objectif"])
    assert pl["budget"]["prix_dual"] == pytest.approx(0.00330033, rel=1e-3)
    assert any("1 000 de budget en plus" in phrase for phrase in pl["interpretations"])
    assert any("Capacité la plus précieuse" in phrase for phrase in pl["interpretations"])


def test_pl_fiche_infaisable_avec_budget_trop_faible():
    pl = solve(_petit_jeu(), {"budget_max": 500})["solution"]["analyse_pl"]
    assert pl["statut"] == "infaisable" and "740,00" in pl["message"]


# --- Livraisons : fréquence, quantité par livraison, paliers, stock maximal ----------------

def _offre_paliers_livraison(**autres):
    """Besoin 100 ; prix 2, ou 1,5 dès 50 unités PAR LIVRAISON ; 4 ou 2 livraisons par an ; 1 L par unité."""
    return {"medicaments": [_lot("A", 100, volume_unitaire=1)],
            "fournisseurs": [_offre("F1", "A", 2.0, 200, palier2_qte=50, palier2_prix=1.5, frequences="4/2", **autres)]}


def test_livrer_moins_souvent_atteint_le_palier_si_la_place_le_permet():
    # 2 livraisons de 50 → palier 1,5 → 150 ; il faut 50 L de stockage.
    resultat = solve(_offre_paliers_livraison(), {})
    achat = resultat["solution"]["achats"][0]
    assert resultat["objectif"] == pytest.approx(150.0)
    assert (achat["frequence"], achat["quantite_livraison"], achat["prix"]) == (2, 50.0, 1.5)


def test_la_place_limite_la_quantite_par_livraison():
    # Stockage de 30 L : 2 livraisons de 50 ne tiennent pas → 4 livraisons de 25 au prix de base → 200.
    resultat = solve(_offre_paliers_livraison(), {"capacite_stockage": 30})
    achat = resultat["solution"]["achats"][0]
    assert resultat["objectif"] == pytest.approx(200.0)
    assert (achat["frequence"], achat["quantite_livraison"], achat["prix"]) == (4, 25.0, 2.0)
    place = next(c for c in resultat["solution"]["comparaisons"] if c["methode"].startswith("Stockage illimité"))
    assert place["objectif"] == pytest.approx(150.0) and not place["realisable"]  # prix de la place : 50


def test_minimum_par_livraison():
    # 4 livraisons par an et au moins 30 par livraison : il faut acheter 120 (4 × 30) au lieu de 100.
    data = {"medicaments": [_lot("A", 100)],
            "fournisseurs": [_offre("F1", "A", 1.0, 200, frequences="4", minimum_commande=30)]}
    resultat = solve(data, {})
    assert resultat["solution"]["achats"][0]["quantite"] == pytest.approx(120.0)


def test_stock_maximal_regle_du_point_de_commande():
    # Demande 52/an, sécurité 2 semaines (2 unités) : besoin 54, soit 13 livraisons de 54/13.
    # Stock maximal = sécurité + une livraison = 2 + 54/13.
    data = {"medicaments": [_lot("A", 52, volume_unitaire=1, priorite=3)],
            "fournisseurs": [_offre("F1", "A", 1.0, 100, frequences="13", delai=7)]}
    resultat = solve(data, {"semaines_securite_p3": 2})
    lot, achat = resultat["solution"]["par_medicament"][0], resultat["solution"]["achats"][0]
    assert lot["stock_max"] == pytest.approx(2 + 54 / 13, abs=0.05)
    assert achat["point_commande"] == pytest.approx(54 / 365 * 7 + 2, abs=0.05)  # délai + sécurité
    zone = next(z for z in resultat["solution"]["stockage"] if z["zone"] == "ambiante")
    assert zone["volume"] == pytest.approx(2 + 54 / 13, abs=0.01)


def test_a_prix_egal_on_livre_le_plus_souvent():
    data = {"medicaments": [_lot("A", 100)], "fournisseurs": [_offre("F1", "A", 1.0, 200, frequences="52/12/4")]}
    assert solve(data, {})["solution"]["achats"][0]["frequence"] == 52


def test_lecture_des_frequences():
    from modules.m8_budget import _lire_frequences

    assert _lire_frequences("52;26/12, 12", "test") == [52, 26, 12]
    assert _lire_frequences("", "test") is None
    with pytest.raises(ValueError, match="numérique"):
        _lire_frequences("hebdo", "test")


# --- Mode automatique : coût minimal, puis couverture maximale si nécessaire ----------------

def test_automatique_budget_suffisant_donne_le_cout_minimal():
    auto = solve(_petit_jeu(), {"mode": "automatique", "budget_max": 1000})
    assert auto["statut"] == "optimal" and auto["solution"]["mode"] == "cout_minimal"
    assert auto["objectif"] == pytest.approx(740.0)
    assert auto["solution"]["mode_automatique"]["mode_retenu"] == "cout_minimal"


def test_automatique_budget_insuffisant_passe_en_couverture_maximale():
    auto = solve(_petit_jeu(), {"mode": "automatique", "budget_max": 700})
    solution = auto["solution"]
    assert auto["statut"] == "optimal" and solution["mode"] == "demande_maximale"
    assert solution["mode_automatique"]["cause"] == "budget"
    assert solution["mode_automatique"]["budget_necessaire"] == pytest.approx(740.0)
    assert "il faudrait au minimum 740,00" in solution["message"]
    # Même résultat que le mode demande maximale lancé directement.
    direct = solve(_petit_jeu(), {"mode": "demande_maximale", "budget_max": 700})
    assert auto["objectif"] == pytest.approx(direct["objectif"])


def test_budget_insuffisant_favorise_la_priorite_plus_elevee():
    data = {
        "medicaments": [
            _lot("VITAL", 100, priorite=5),
            _lot("STANDARD", 100, priorite=1),
        ],
        "fournisseurs": [
            _offre("FV", "VITAL", 10, 100),
            _offre("FS", "STANDARD", 10, 100),
        ],
    }

    resultat = solve(data, {"mode": "automatique", "budget_max": 1000})
    couverture = {ligne["id"]: ligne["satisfaction"] for ligne in resultat["solution"]["par_medicament"]}

    assert resultat["solution"]["mode"] == "demande_maximale"
    assert couverture["VITAL"] == pytest.approx(100.0)
    assert couverture["STANDARD"] == pytest.approx(0.0)


def test_priorite_plus_elevee_l_emporte_meme_si_le_lot_standard_est_moins_cher():
    data = {
        "medicaments": [
            _lot("VITAL", 100, priorite=5),
            _lot("STANDARD", 100, priorite=1),
        ],
        "fournisseurs": [
            _offre("FV", "VITAL", 10, 100),
            _offre("FS", "STANDARD", 1, 100),
        ],
    }

    resultat = solve(data, {"mode": "demande_maximale", "budget_max": 1000})
    couverture = {ligne["id"]: ligne["satisfaction"] for ligne in resultat["solution"]["par_medicament"]}

    assert couverture["VITAL"] == pytest.approx(100.0)
    assert couverture["STANDARD"] == pytest.approx(0.0)


def test_automatique_capacite_insuffisante_passe_en_couverture_maximale():
    auto = solve(_petit_jeu(), {"mode": "automatique", "facteur_demande": 2})
    assert auto["statut"] == "optimal" and auto["solution"]["mode"] == "demande_maximale"
    assert auto["solution"]["mode_automatique"]["cause"] == "capacite"
    assert auto["objectif"] < 100


def test_automatique_regles_impossibles_garde_le_diagnostic():
    # Stock initial plus volumineux que le frigo : aucune solution, quel que soit l'objectif.
    data = {"medicaments": [_lot("A", 10, stock_initial=100, volume_unitaire=1, conservation="froid")],
            "fournisseurs": [_offre("F1", "A", 1, 100)]}
    auto = solve(data, {"mode": "automatique", "capacite_froid": 5})
    assert auto["statut"] == "infaisable"
    assert auto["solution"]["diagnostic"][0].startswith("Stockage réfrigéré")


def test_marge_de_capacite_en_penurie_porte_sur_la_quantite_achetee():
    # Capacité totale 100 et marge 25 % : on ne peut acheter que 80 ; en coût minimal c'est infaisable (besoin 100).
    data = {"medicaments": [_lot("A", 100, priorite=5)],
            "fournisseurs": [_offre("F1", "A", 1, 50), _offre("F2", "A", 1, 50)]}
    params = {"marge_capacite": 25}
    assert solve(data, params)["statut"] == "infaisable"
    auto = solve(data, {**params, "mode": "automatique"})
    assert auto["statut"] == "optimal"
    assert auto["solution"]["par_medicament"][0]["quantite"] == pytest.approx(80.0)  # 100 ≥ 1,25 × 80
    assert auto["solution"]["verification"] == []


# --- Robustesse -----------------------------------------------------------------------------

def test_erreur_gurobi_traduite_en_message_clair(monkeypatch):
    import gurobipy as gp
    from gurobipy import GRB

    from modules import m8_budget

    def trop_gros(*args, **kwargs):
        raise gp.GurobiError(GRB.Error.SIZE_LIMIT_EXCEEDED, "Model too large for size-limited license")

    monkeypatch.setattr(m8_budget, "_optimiser", trop_gros)
    with pytest.raises(ValueError, match="licence Gurobi"):
        m8_budget.solve(_petit_jeu(), {})


# --- Non-régression : comparaison avec une énumération exhaustive ---------------------------

def _instance_aleatoire(rng):
    """Petite instance (2 lots, ≤ 3 offres de capacité ≤ 4) mobilisant toutes les règles du modèle."""
    lots, offres = [], []
    for i in range(2):
        regle = rng.choice(["libre", "libre", "part_minimale", "imposee"])
        lots.append(_lot(f"L{i}", rng.randint(1, 4), priorite=rng.randint(1, 5), regle_substitution=regle,
                         marque_reference="R", part_reference=50 if regle == "part_minimale" else 0,
                         volume_unitaire=rng.choice([0, 0.5]), stock_initial=rng.choice([0, 1]),
                         prix_depannage=rng.choice(["", "", 8]), duree_conservation=rng.choice(["", "", 400])))
    conditions = {}
    for f in ("F0", "F1", "F2"):
        # Remises à 0, 1 ou 2 paliers (sur montant et sur nombre de lots).
        seuil, taux = rng.choice([("", ""), (0, 10), (10, 10), ("5/10", "5/10")])
        lots_min, lots_pct = rng.choice([("", 10), (2, 10), ("1/2", "5/10")])
        conditions[f] = {"seuil_remise": seuil, "remise_pct": taux,
                         "fiabilite": rng.choice([100, 80]), "remise_lots_min": lots_min, "remise_lots_pct": lots_pct}
    for lot in lots:
        for k, f in enumerate(rng.sample(sorted(conditions), rng.randint(1, 2))):
            prix = round(rng.uniform(1, 5), 1)
            offre = _offre(f, lot["id"], prix, rng.randint(2, 4), marque="R" if k == 0 else "G",
                           lot=rng.choice([1, 2]), minimum_commande=rng.choice([0, 1, 2]),
                           frequences=rng.choice(["", "1/2", "2"]), qte_min_remise=rng.choice([0, 0, 2]),
                           delai=rng.choice([0, 0, 0, 200]), remisable=rng.choice(["oui", "oui", "non"]),
                           **conditions[f])
            if rng.random() < 0.5:
                offre.update(palier2_qte=2, palier2_prix=round(prix * 0.8, 2))
            offres.append(offre)
    groupes = [{"id": "F0", "lots": "L0+L1", "remise_pct": 15}] if all(
        any(o["id"] == "F0" and o["medicament_id"] == l["id"] for o in offres) for l in lots) else []
    return {"medicaments": lots, "fournisseurs": offres, "remises_groupees": groupes}


@pytest.mark.parametrize("mode", ["cout_minimal", "demande_maximale"])
def test_optimum_identique_a_l_enumeration_exhaustive(mode):
    import itertools
    import random

    from modules import m8_budget as m

    rng = random.Random(2026 if mode == "cout_minimal" else 11)
    comparees = 0
    for _ in range(80):
        data = _instance_aleatoire(rng)
        params = {"mode": mode, "achats_entiers": True,
                  "part_max_fournisseur": rng.choice([100, 70]), "nb_max_titulaires_lot": rng.choice(["", 1]),
                  "budget_max": rng.choice(["", 12]), "capacite_stockage": rng.choice(["", 2]),
                  "taux_service_min": rng.choice([0, 50]),
                  "marge_capacite": rng.choice([0, 0, 20]), "priorite_min_marge": 3,
                  **({f"semaines_securite_p{k}": rng.choice([0, 4, 10]) for k in range(1, 6)} if rng.random() < 0.4 else {})}
        resultat = solve(data, params)
        ctx = m._contexte(data, params)
        meilleur = None
        offres = ctx["eligibles"]
        for combinaison in itertools.product(*[range(int(o["capacite"]) + 1) for o in offres]):
            plan = {m._cle(o): float(q) for o, q in zip(offres, combinaison)}
            # Fréquence de livraison : énumérée pour chaque offre achetée (sans objet sinon).
            menus = [o["menu"] if q > 0 else [o["menu"][0]] for o, q in zip(offres, combinaison)]
            for frequences in itertools.product(*menus):
                ev = m.evaluer_plan(plan, ctx, {m._cle(o): f for o, f in zip(offres, frequences)})
                if ev["violations"]:
                    continue
                cle = ev["cout_avec_risque"] if mode == "cout_minimal" else (-ev["couverture"], ev["cout_avec_risque"])
                meilleur = cle if meilleur is None or cle < meilleur else meilleur
        assert (resultat["statut"] == "infaisable") == (meilleur is None), data
        if meilleur is None:
            continue
        comparees += 1
        assert resultat["solution"]["verification"] == []
        if mode == "cout_minimal":
            assert resultat["objectif"] == pytest.approx(meilleur, abs=1e-4)
        else:
            assert resultat["objectif"] == pytest.approx(-meilleur[0], abs=1e-4)
            assert resultat["solution"]["couts"]["total_avec_risque"] == pytest.approx(meilleur[1], abs=1e-3)
    assert comparees >= 20  # assez d'instances réalisables pour que le test soit significatif


# --- Scénario de démonstration --------------------------------------------------------------

def test_scenario_de_demonstration():
    resultat = solve({}, SCENARIO_DEMO)
    solution = resultat["solution"]
    assert resultat["statut"] == "optimal"
    assert solution["indicateurs"]["type"] == "PLNE"
    assert solution["verification"] == []  # le plan Gurobi respecte toutes les règles
    for ligne in solution["par_medicament"]:
        assert ligne["quantite"] >= ligne["besoin"] - 1e-6
    for comparaison in solution["comparaisons"]:
        if comparaison["realisable"]:
            assert comparaison["objectif"] >= resultat["objectif"] - 1e-6
    sans = next(c for c in solution["comparaisons"] if c["methode"].startswith("Sans substitution"))
    assert sans["cout"] > solution["couts"]["total"]
    vaccin = next(l for l in solution["par_medicament"] if l["id"] == "L10")
    assert vaccin["part_reference"] == pytest.approx(100.0)  # marque imposée respectée


def test_accepte_des_dataframes():
    pd = pytest.importorskip("pandas")
    data = {"medicaments": pd.DataFrame(medicaments_par_defaut()),
            "fournisseurs": pd.DataFrame(fournisseurs_par_defaut()),
            "conditions_fournisseurs": pd.DataFrame(conditions_fournisseurs_par_defaut()),
            "remises_groupees": pd.DataFrame(remises_groupees_par_defaut())}
    assert solve(data, {})["objectif"] == pytest.approx(solve({}, {})["objectif"])


def test_donnees_invalides_levent_une_erreur():
    jeu = _petit_jeu()
    jeu["fournisseurs"].append(_offre("F3", "INCONNU", 1, 1))
    with pytest.raises(ValueError, match="n'existe pas"):
        solve(jeu, {})
    with pytest.raises(ValueError, match="Mode inconnu"):
        solve({}, {"mode": "autre"})
    with pytest.raises(ValueError, match="minimum de commande"):
        solve({"medicaments": [_lot("A", 1)], "fournisseurs": [_offre("F1", "A", 1, 10, minimum_commande=20)]}, {})


# --- Interface Flask ------------------------------------------------------------------------

@pytest.fixture
def client():
    pytest.importorskip("flask")
    from app import create_app

    app = create_app()
    app.config["TESTING"] = True
    return app.test_client()


def _formulaire(jeu, **params):
    formulaire = {"action": "resoudre", "mode": params.pop("mode", "cout_minimal"), **{k: str(v) for k, v in params.items()}}
    for colonne in ("id", "nom", "demande", "priorite"):
        formulaire[f"med_{colonne}[]"] = [str(m.get(colonne, "")) for m in jeu["medicaments"]]
    for colonne in ("id", "nom", "medicament_id", "prix", "capacite"):
        formulaire[f"off_{colonne}[]"] = [str(o[colonne]) for o in jeu["fournisseurs"]]
    return formulaire


def test_route_get_affiche_le_formulaire(client):
    page = client.get("/m8/").get_data(as_text=True)
    assert "Résoudre" in page and "L10" in page and "regle_substitution" in page
    assert 'name="achats_entiers"' not in page and 'name="risque_selon_priorite"' not in page


def test_route_post_resout_et_affiche_les_resultats(client):
    reponse = client.post("/m8/", data=_formulaire(_petit_jeu(), budget_max=1000))
    page = reponse.get_data(as_text=True)
    assert reponse.status_code == 200
    assert "m8-status-optimal" in page
    assert "740,00" in page
    assert "Quantité fournie par niveau de priorité" in page
    assert "m8-graph-priorites" in page
    assert "m8-graph-quantites" in page


def _formulaire_demo(**modification):
    """Formulaire complet du scénario de démonstration, tel que la page l'envoie."""
    from routes.m8_routes import (CASES_A_COCHER, COLONNES_CONDITIONS, COLONNES_FOURNISSEURS, COLONNES_GROUPES,
                                  COLONNES_MEDICAMENTS, PARAMETRES_NUMERIQUES, _etat_initial)

    etat = _etat_initial()
    formulaire = {"action": "resoudre", "mode": "cout_minimal", **{k: str(v) for k, v in PARAMETRES_NUMERIQUES.items()},
                  **{case: "on" for case in CASES_A_COCHER}, **modification}
    tableaux = (("med", COLONNES_MEDICAMENTS, "medicaments"), ("off", COLONNES_FOURNISSEURS, "fournisseurs"),
                ("frn", COLONNES_CONDITIONS, "conditions_fournisseurs"), ("grp", COLONNES_GROUPES, "remises_groupees"))
    for prefixe, colonnes, cle in tableaux:
        for colonne in colonnes:
            formulaire[f"{prefixe}_{colonne}[]"] = [str(ligne[colonne]) for ligne in etat[cle]]
    return formulaire


def test_route_scenario_de_demonstration_complet(client):
    page = client.post("/m8/", data=_formulaire_demo()).get_data(as_text=True)
    assert "m8-status-optimal" in page
    assert "Sans substitution" in page and "Meilleur devis lot par lot" in page
    assert "F3 : L03 + L04 + L09 (−6 %) — obtenue" in page
    assert "Livraisons / an" in page and "Point de commande" in page
    assert "Stockage illimité (prix de la place)" in page
    assert "Relaxation continue" in page and "Limitante" in page
    assert "Conditions des fournisseurs" in page and "PharmaNord" in page
    assert 'class="m8-error"' not in page
    assert client.post("/m8/", data={"action": "reinitialiser"}).status_code == 200


@pytest.mark.parametrize("modification", [
    {"budget_max": "150000"},                               # budget insuffisant
    {"part_max_fournisseur": "40"},                         # règles incompatibles (IIS) : 2 × 40 % < 100 %
    {"marge_capacite": "200"},                              # marge impossible
    {"mode": "demande_maximale", "budget_max": "50000"},    # service minimal impossible
])
def test_route_affiche_les_cas_infaisables_sans_erreur(client, modification):
    reponse = client.post("/m8/", data=_formulaire_demo(**modification))
    assert reponse.status_code == 200
    assert "m8-status-infaisable" in reponse.get_data(as_text=True)


def test_conditions_du_fournisseur_saisies_une_seule_fois():
    # Même résultat que les conditions répétées sur chaque offre (ancien format), et elles font foi.
    ancien = _deux_lots_trois_fournisseurs(remise_lots_min=2, remise_lots_pct=8)
    nouveau = _deux_lots_trois_fournisseurs()
    nouveau["conditions_fournisseurs"] = [{"id": "X", "nom": "Fournisseur X", "remise_lots_min": 2, "remise_lots_pct": 8}]
    assert solve(nouveau, {})["objectif"] == pytest.approx(solve(ancien, {})["objectif"]) == pytest.approx(187.68)
    ancien["conditions_fournisseurs"] = [{"id": "X", "remise_lots_pct": ""}]  # le tableau l'emporte : plus de remise
    assert solve(ancien, {})["objectif"] == pytest.approx(197.0)
    with pytest.raises(ValueError, match="une seule ligne"):
        solve({**nouveau, "conditions_fournisseurs": [{"id": "X"}, {"id": "X"}]}, {})


def test_route_import_csv_ancien_format_des_offres(client):
    # Un fichier d'offres qui répète les conditions est accepté : elles passent dans le tableau des fournisseurs.
    formulaire = _formulaire(_petit_jeu())
    contenu = ("id;medicament_id;prix;capacite;fiabilite;seuil_remise;remise_pct\n"
               "F1;A;2;60;100;;\nF2;A;3;100;100;100;10\nF2;B;10;80;100;100;10\n")
    formulaire["csv_fournisseurs"] = (io.BytesIO(contenu.encode()), "fournisseurs.csv")
    page = client.post("/m8/", data=formulaire, content_type="multipart/form-data").get_data(as_text=True)
    assert "m8-status-optimal" in page
    assert 'name="frn_remise_pct[]" value="10"' in page


@pytest.mark.parametrize("cle, valeur", [("nb_max_titulaires_lot", "inf"), ("budget_max", "nan"),
                                         ("facteur_demande", "-inf")])
def test_nombres_infinis_refuses_avec_un_message_clair(cle, valeur):
    # Trouvé par fuzzing : « inf » faisait planter la page (conversion en entier impossible).
    with pytest.raises(ValueError, match="nombre fini"):
        solve(_petit_jeu(), {cle: valeur})


def test_budget_minimal_annonce_porte_sur_le_cout_paye():
    # F1 : 10, fiable ; F2 : 9, fiable à 50 %, dépannage 20 → coût + risque 9 + 0,5 × 11 = 14,5 > 10 : F1 retenu.
    # Mais le budget porte sur le coût payé : couvrir le besoin coûte au minimum 10 × 9 = 90 (et non 100).
    data = {"medicaments": [_lot("A", 10, prix_depannage=20)],
            "fournisseurs": [_offre("F1", "A", 10, 100), _offre("F2", "A", 9, 100, fiabilite=50)]}
    assert solve(data, {})["objectif"] == pytest.approx(100.0)
    trop_peu = solve(data, {"budget_max": 50})
    assert trop_peu["solution"]["budget_minimal"] == pytest.approx(90.0)
    auto = solve(data, {"budget_max": 50, "mode": "automatique"})
    assert auto["solution"]["mode_automatique"]["budget_necessaire"] == pytest.approx(90.0)
    # Budget 95, entre 90 et 100 : tout est couvert. Chaque unité passée de F2 à F1 coûte 1 et retire 5,5 de
    # risque, donc l'outil en met le plus possible chez F1 : 5 × 10 + 5 × 9 = 95.
    juste = solve(data, {"budget_max": 95})
    assert juste["statut"] == "optimal"
    assert _quantites(juste) == {("A", "F1", ""): pytest.approx(5), ("A", "F2", ""): pytest.approx(5)}


def test_budget_minimal_toujours_calcule():
    # F1 : 10, fiable ; F2 : 9, fiable à 50 %, dépannage 20. Le plan optimal (coût + risque) paie 100 avec F1,
    # mais 90 suffisent pour couvrir tout le besoin (avec F2) : c'est le budget minimal affiché.
    data = {"medicaments": [_lot("A", 10, prix_depannage=20)],
            "fournisseurs": [_offre("F1", "A", 10, 100), _offre("F2", "A", 9, 100, fiabilite=50)]}
    resultat = solve(data, {})
    assert resultat["solution"]["couts"]["total"] == pytest.approx(100.0)
    assert resultat["solution"]["budget_minimal"] == pytest.approx(90.0)
    repli = solve(data, {"mode": "automatique", "budget_max": 50})
    assert repli["solution"]["mode_automatique"]["mode_retenu"] == "demande_maximale"
    assert repli["solution"]["budget_minimal"] == pytest.approx(90.0)
    # Capacités insuffisantes : aucun budget ne permet de tout couvrir.
    penurie = solve({"medicaments": [_lot("A", 10)], "fournisseurs": [_offre("F1", "A", 1, 6)]},
                    {"mode": "automatique"})
    assert penurie["solution"]["mode_automatique"]["cause"] == "capacite"
    assert penurie["solution"]["budget_minimal"] is None


def test_route_budget_insuffisant_affiche_le_montant_a_demander(client):
    page = client.post("/m8/", data=_formulaire_demo(mode="automatique", budget_max="200000")).get_data(as_text=True)
    assert "Budget insuffisant : couvrir 100 % du besoin coûte au minimum" in page
    assert "Plan de repli" in page and "manque :" in page
    normal = client.post("/m8/", data=_formulaire_demo(mode="automatique")).get_data(as_text=True)
    assert "Budget minimal pour couvrir 100 % du besoin" in normal and "marge :" in normal


def test_quota_mensuel_du_plan_de_repli():
    # Besoin 120/an (10/mois), budget 60 à 1 : 60 achetés. Quota 5/mois pour tenir l'année ; sans restriction,
    # les 60 unités sont consommées de janvier à juin : plus de stock à partir de juillet.
    data = {"medicaments": [_lot("A", 120, priorite=1)], "fournisseurs": [_offre("F1", "A", 1, 1000)]}
    resultat = solve(data, {"mode": "demande_maximale", "budget_max": 60})
    lot = resultat["solution"]["par_medicament"][0]
    assert lot["satisfaction"] == pytest.approx(50.0)
    assert (lot["quota_mensuel"], lot["conso_mensuelle"], lot["epuisement"]) == (5.0, 10.0, "juillet")
    assert lot["ven"] == "N"
    complet = solve(data, {})["solution"]["par_medicament"][0]
    assert "quota_mensuel" not in complet  # lot couvert à 100 % : pas de quota


@pytest.mark.parametrize("priorite", [0, 6, 2.5, "abc"])
def test_priorite_entiere_de_1_a_5(priorite):
    with pytest.raises(ValueError):
        solve({"medicaments": [_lot("A", 10, priorite=priorite)], "fournisseurs": [_offre("F1", "A", 1, 100)]}, {})


def test_classe_ven_et_colonne_conditionnement():
    from modules.m8_budget import classe_ven
    assert [classe_ven(p) for p in range(1, 6)] == ["N", "E", "E", "V", "V"]
    # Nouveau nom de colonne « conditionnement », ancien nom « lot » toujours accepté : mêmes résultats.
    nouveau = {"medicaments": [_lot("A", 45)], "fournisseurs": [{**_offre("F1", "A", 1, 100), "conditionnement": 10}]}
    ancien = {"medicaments": [_lot("A", 45)], "fournisseurs": [_offre("F1", "A", 1, 100, lot=10)]}
    assert solve(nouveau, {"achats_entiers": True})["objectif"] == solve(ancien, {"achats_entiers": True})["objectif"] == 50


def test_remarque_prix_de_depannage_estime():
    data = {"medicaments": [_lot("A", 10)],
            "fournisseurs": [_offre("F1", "A", 10, 100), _offre("F2", "A", 9, 100, fiabilite=80)]}
    assert any("Prix de dépannage estimé" in r for r in solve(data, {})["solution"]["remarques"])
    data["medicaments"] = [_lot("A", 10, prix_depannage=15)]
    assert not any("Prix de dépannage estimé" in r for r in solve(data, {})["solution"]["remarques"])


def test_robustesse_du_plan_signe():
    # Plan : 100 chez F1 (prix 1, capacité 110). Épidémie +30 % : besoin 130 ; F1 livre 10 de plus (capacité
    # restante), il manque 20. Sans nouvel appel d'offres, F2 (non retenu) ne peut pas aider.
    data = {"medicaments": [_lot("A", 100)], "fournisseurs": [_offre("F1", "A", 1, 110), _offre("F2", "A", 2, 500)]}
    robustesse = solve(data, {})["solution"]["robustesse"]
    lot = robustesse["lots"][0]
    assert (lot["besoin"], lot["manque"], lot["surcout"]) == (130.0, 20.0, 10.0)
    assert lot["couverture"] == pytest.approx(84.6) and robustesse["en_difficulte"][0]["id"] == "A"
    # Avec une marge de capacité de 30 % sur ce lot critique, le second titulaire est retenu : plus de manque.
    data["medicaments"] = [_lot("A", 100, priorite=5)]
    robuste = solve(data, {"marge_capacite": 30, "priorite_min_marge": 4})["solution"]["robustesse"]
    assert robuste["couverture"] == pytest.approx(100.0)


@pytest.mark.parametrize("scenario", ["normal", "epidemie", "rupture", "prix_nets", "budget"])
def test_route_scenarios_de_demonstration(client, scenario):
    page = client.post("/m8/", data={"action": f"scenario:{scenario}"}).get_data(as_text=True)
    assert 'class="m8-status m8-status-optimal"' in page and 'class="m8-error"' not in page
    assert "m8-scenario-actif" in page
    if scenario == "prix_nets":
        assert "prix net : L01, L02, L08" in page
    elif scenario != "normal":
        assert "Plan de repli : quotas mensuels" in page


def test_crise_severe_planchers_adaptatifs_equite_max_min():
    # A et B vitaux (plancher 90 %), besoin 100 chacun ; A ne dispose que de 60. Planchers stricts : aucun plan.
    # Mode automatique : chaque lot reçoit la même part t de son plancher, la plus grande possible :
    # 60 ≥ t × 90 → t = 2/3 ; B est ensuite couvert à 100 %.
    data = {"medicaments": [_lot("A", 100, priorite=5), _lot("B", 100, priorite=5)],
            "fournisseurs": [_offre("F1", "A", 1, 60), _offre("F2", "B", 1, 200)]}
    params = {"taux_service_p5": 90, "budget_max": 1000}
    assert solve(data, {**params, "mode": "demande_maximale"})["statut"] == "infaisable"
    resultat = solve(data, {**params, "mode": "automatique"})
    solution = resultat["solution"]
    assert resultat["statut"] == "optimal"
    assert solution["plancher_garanti"] == pytest.approx(2 / 3, abs=1e-6)
    couverture = {l["id"]: l["satisfaction"] for l in solution["par_medicament"]}
    assert couverture == {"A": pytest.approx(60.0), "B": pytest.approx(100.0)}
    assert solution["verification"] == []


def test_penurie_et_budget_sature_chiffre_les_credits_de_crise():
    # Besoin 100 + 100 ; A limité à 50 par la capacité (pénurie), B à 10 l'unité. Budget 300 : A 50 × 1 = 50,
    # B 25 × 10 = 250 → budget saturé. Sans plafond, B serait couvert à 100 % pour 1 000 + 50 au total.
    data = {"medicaments": [_lot("A", 100, priorite=5), _lot("B", 100, priorite=3)],
            "fournisseurs": [_offre("F1", "A", 1, 50), _offre("F2", "B", 10, 500)]}
    params = {"mode": "automatique", "budget_max": 300, "taux_service_min": 0}
    solution = solve(data, params)["solution"]
    assert solution["mode_automatique"]["cause"] == "capacite"
    crise = solution["mode_automatique"]["credits_crise"]
    assert (crise["cout"], crise["supplement"]) == (pytest.approx(1049.95), pytest.approx(749.95))
    # Budget suffisant pour tout ce qui est disponible : pas de crédits de crise proposés.
    assert "credits_crise" not in solve(data, {**params, "budget_max": 2000})["solution"]["mode_automatique"]


def test_route_import_csv(client):
    formulaire = _formulaire(_petit_jeu())
    formulaire["csv_medicaments"] = (io.BytesIO("id;nom;demande\nA;Lot A;10\nB;Lot B;5\n".encode()), "medicaments.csv")
    page = client.post("/m8/", data=formulaire, content_type="multipart/form-data").get_data(as_text=True)
    assert "70,00" in page  # A : 10 × 2 ; B : 5 × 10


def test_route_affiche_une_erreur_de_saisie(client):
    formulaire = _formulaire(_petit_jeu())
    formulaire["off_prix[]"][0] = "abc"
    page = client.post("/m8/", data=formulaire).get_data(as_text=True)
    assert "m8-error" in page


# --- Retours QA : validation, format français, export, synchronisation M7 -------------------

def test_parametres_invalides_toutes_les_erreurs_en_une_fois():
    from modules.m8_budget import lire_parametres

    with pytest.raises(ValueError) as erreur:
        lire_parametres({"budget_max": "-1000", "facteur_demande": "-5", "part_max_fournisseur": "150"})
    lignes = str(erreur.value).split("\n")
    assert len(lignes) == 3
    assert any("budget_max" in ligne for ligne in lignes)
    assert any("facteur_demande" in ligne for ligne in lignes)
    assert any("part_max_fournisseur" in ligne for ligne in lignes)


def test_format_francais():
    from modules.m8_budget import _format

    assert _format(1234.5) == "1 234,50"
    assert _format(89.456, 1) == "89,5"


def test_route_liste_les_erreurs_et_masque_un_budget_negatif(client):
    page = client.post("/m8/", data=_formulaire(_petit_jeu(), budget_max=-1000, facteur_demande=-5)).get_data(as_text=True)
    assert "2 erreurs à corriger" in page
    assert "budget_max" in page and "facteur_demande" in page
    assert "-1 k" not in page and "Budget invalide" in page
    assert "m8-status-optimal" not in page


def test_route_bandeau_budget_sans_espace_avant_la_virgule(client):
    page = client.post("/m8/", data=_formulaire(_petit_jeu(), budget_max=500, mode="automatique")).get_data(as_text=True)
    assert " , soit" not in page


def test_route_export_csv_bons_de_commande(client):
    reponse = client.post("/m8/", data={**_formulaire(_petit_jeu(), budget_max=1000), "action": "export_csv"})
    assert reponse.status_code == 200 and reponse.mimetype == "text/csv"
    assert "attachment" in reponse.headers["Content-Disposition"]
    texte = reponse.get_data().decode("utf-8")
    assert texte.startswith("﻿") and ";" in texte
    assert "Sous-total" in texte and "Total des bons de commande" in texte
    assert "740,00" in texte


def test_route_export_json_plan(client):
    import json

    reponse = client.post("/m8/", data={**_formulaire(_petit_jeu(), budget_max=1000), "action": "export_json"})
    assert reponse.mimetype == "application/json"
    plan = json.loads(reponse.get_data(as_text=True))
    assert plan["statut"] == "optimal" and plan["achats"]
    assert sum(a["cout"] for a in plan["achats"]) == pytest.approx(740.0)


def test_page_resultats_propose_export_et_animations(client):
    page = client.post("/m8/", data=_formulaire(_petit_jeu(), budget_max=1000)).get_data(as_text=True)
    assert 'value="export_csv"' in page and 'value="export_json"' in page and "window.print()" in page
    assert "gsap.min.js" in page and "prefers-reduced-motion" in page
    assert "@media print" in page


def test_champs_des_tableaux_ont_un_libelle_accessible(client):
    import re

    page = client.get("/m8/").get_data(as_text=True)
    champs = re.findall(r'<input [^>]*name="(?:med|off|frn|grp)_[^"]+\[\]"[^>]*>', page)
    assert champs and all("aria-label=" in champ for champ in champs)
    assert 'aria-label="Prix unitaire — offre ' in page
