"""Tests du modèle et de l'interface Flask du module M6."""

import json

import pytest

from modules.m6_personnel import SERVICES, solve


EXPECTED_KEYS = {"statut", "objectif", "solution", "temps"}


def _parametres(nb_infirmiers=3, nb_jours=7, besoins=None, **supplement):
    params = {
        "nb_infirmiers": nb_infirmiers,
        "nb_jours": nb_jours,
        "besoins_min": besoins or {},
        "limite_temps": 10,
        "nb_workers": 1,
    }
    params.update(supplement)
    return params


def test_solve_refuse_une_periode_non_supportee_sans_solveur():
    with pytest.raises(ValueError, match="7 ou 28"):
        solve({}, {"nb_infirmiers": 3, "nb_jours": 14})


def test_solve_refuse_plus_de_cinq_jours_par_semaine():
    with pytest.raises(ValueError, match="deux repos"):
        solve({}, _parametres(max_jours_semaine=6))


def test_solve_accepte_28_jours_et_couvre_les_quatre_semaines():
    pytest.importorskip("ortools")
    besoins = {service: [0] * 28 for service in SERVICES}
    besoins["matin"] = [1] * 28
    resultat = solve({}, _parametres(3, 28, besoins))
    assert resultat["statut"] in {"optimal", "faisable"}
    assert len(resultat["solution"]["jours"]) == 28
    assert all(len(row["jours"]) == 28 for row in resultat["solution"]["planning"])
    assert all(sum(row["jours"][jour] == "matin"
                   for row in resultat["solution"]["planning"]) == 1
               for jour in range(28))


def test_solve_loggue_la_taille_reelle_du_modele_28_jours(caplog):
    pytest.importorskip("ortools")
    caplog.set_level("INFO", logger="modules.m6_personnel")
    besoins = {service: [0] * 28 for service in SERVICES}
    resultat = solve({}, _parametres(3, 28, besoins))

    assert resultat["statut"] in {"optimal", "faisable"}
    assert "solve reçu: horizon=28 jours" in caplog.text
    assert "variables_decision=252 (attendu=252), contraintes=273" in caplog.text
    assert "jours_retournés=28" in caplog.text


def test_resultat_incoherent_en_effectif_ou_horizon_est_refuse():
    from routes.m6_routes import _verifier_resultat_coherent

    resultat = {"solution": {"jours": list(range(7)), "planning": [
        {"infirmier": "A", "jours": [None] * 7},
    ]}}
    with pytest.raises(RuntimeError, match="configuration"):
        _verifier_resultat_coherent(resultat, 28, [{"id": "A"}, {"id": "B"}])


@pytest.mark.parametrize("nb_infirmiers", [3, 4, 6, 8, 10])
def test_effectifs_reels_sont_planifies_sur_sept_jours(nb_infirmiers):
    pytest.importorskip("ortools")
    besoins = {service: [0] * 7 for service in SERVICES}
    besoins["matin"] = [1] * 7
    personnel = [{"id": f"I{i+1}", "max_jours_semaine": 5, "max_heures_semaine": 40}
                 for i in range(nb_infirmiers)]
    resultat = solve({}, _parametres(nb_infirmiers, 7, besoins, infirmiers=personnel))
    assert resultat["statut"] in {"optimal", "faisable"}
    assert len(resultat["solution"]["planning"]) == nb_infirmiers
    assert all(sum(row["jours"][day] == "matin" for row in resultat["solution"]["planning"]) >= 1
               for day in range(7))


def test_solve_zero_besoin_retourne_un_planning_vide_sur_28_jours():
    pytest.importorskip("ortools")
    resultat = solve({}, _parametres(3, 28, {service: [0] * 28 for service in SERVICES}))
    assert resultat["statut"] == "optimal"
    assert len(resultat["solution"]["jours"]) == 28
    assert all(service is None for row in resultat["solution"]["planning"] for service in row["jours"])
    assert sum(resultat["solution"]["heures_par_infirmier"].values()) == 0


def test_solve_detecte_un_conflit_de_couverture_malgre_une_capacite_horaire_suffisante():
    pytest.importorskip("ortools")
    besoins = {service: [0] * 7 for service in SERVICES}
    besoins["nuit"][0] = 2
    besoins["matin"][1] = 2
    personnel = [{"id": f"I{i+1}", "max_jours_semaine": 5, "max_heures_semaine": 40}
                 for i in range(2)]
    resultat = solve({}, _parametres(2, 7, besoins, infirmiers=personnel))
    assert resultat["statut"] == "infaisable"


def test_preferences_contradictoires_restent_souples():
    pytest.importorskip("ortools")
    besoins = {service: [0] * 7 for service in SERVICES}
    besoins["matin"][0] = 1
    besoins["soir"][0] = 1
    personnel = [{"id": "A"}, {"id": "B"}]
    preferences = [
        {"infirmier": "A", "jour": 0, "service": "matin", "souhaite": True},
        {"infirmier": "A", "jour": 0, "service": "soir", "souhaite": True},
    ]
    resultat = solve({}, _parametres(2, 7, besoins, infirmiers=personnel, preferences=preferences))
    assert resultat["statut"] in {"optimal", "faisable"}
    planning = {row["infirmier"]: row["jours"] for row in resultat["solution"]["planning"]}
    assert sum(planning[personne][0] == service for personne in planning
               for service in ("matin", "soir")) >= 2
    assert sum(planning["A"][0] == pref["service"] for pref in preferences) == 1


@pytest.mark.parametrize("nuit_jour", [6, 13, 20])
def test_repos_apres_nuit_est_applique_aux_frontieres_des_semaines(nuit_jour):
    pytest.importorskip("ortools")
    besoins = {service: [0] * 28 for service in SERVICES}
    besoins["nuit"][nuit_jour] = 1
    besoins["matin"][nuit_jour + 1] = 1
    personnel = [
        {"id": "A", "max_jours_semaine": 5, "max_heures_semaine": 40},
        {"id": "B", "max_jours_semaine": 5, "max_heures_semaine": 40,
         "indisponibilites": [nuit_jour, nuit_jour + 1]},
        {"id": "C", "max_jours_semaine": 5, "max_heures_semaine": 40,
         "indisponibilites": [nuit_jour, nuit_jour + 1]},
    ]
    resultat = solve({}, _parametres(3, 28, besoins, infirmiers=personnel))
    assert resultat["statut"] == "infaisable"


def test_solve_contrat_et_couverture():
    pytest.importorskip("ortools")
    besoins = {"matin": [1] * 7, "soir": [0] * 7, "nuit": [1, 0, 0, 0, 0, 0, 0]}
    resultat = solve({}, _parametres(3, besoins=besoins))

    assert EXPECTED_KEYS.issubset(resultat)
    assert resultat["statut"] in {"optimal", "faisable"}
    assert resultat["temps"] >= 0
    assert len(resultat["solution"]["planning"]) == 3
    planning = {ligne["infirmier"]: ligne["jours"] for ligne in resultat["solution"]["planning"]}
    for jour in range(7):
        assert sum(lignes[jour] == "matin" for lignes in planning.values()) >= 1
        assert sum(lignes[jour] == "nuit" for lignes in planning.values()) >= besoins["nuit"][jour]
    for jours in planning.values():
        assert len(jours) == 7
        assert sum(service is not None for service in jours) <= 5
        for jour in range(6):
            if jours[jour] == "nuit":
                assert jours[jour + 1] is None


def test_solve_retourne_infaisable_si_la_couverture_est_impossible():
    pytest.importorskip("ortools")
    besoins = {"matin": [2, 0, 0, 0, 0, 0, 0]}
    resultat = solve({}, _parametres(1, besoins=besoins))
    assert resultat["statut"] == "infaisable"
    assert EXPECTED_KEYS.issubset(resultat)


def test_solve_signale_une_demande_superieure_a_la_capacite_de_trois_infirmiers():
    pytest.importorskip("ortools")
    besoins = {service: [1] * 7 for service in SERVICES}
    resultat = solve({}, _parametres(3, besoins=besoins))
    assert resultat["statut"] == "infaisable"


def test_couts_et_preferences_sont_configurables():
    pytest.importorskip("ortools")
    besoins = {"matin": [1, 0, 0, 0, 0, 0, 0]}
    params = _parametres(
        2,
        besoins=besoins,
        couts_services={"matin": 2, "soir": 3, "nuit": 4},
        preferences=[{"infirmier": "I1", "jour": 0, "service": "matin", "souhaite": True}],
        penalite_preferences=8,
    )
    resultat = solve({}, params)
    assert resultat["statut"] == "optimal"
    assert resultat["objectif"] == pytest.approx(2)


def test_route_affiche_formulaire_et_transmet_les_parametres(monkeypatch, tmp_path):
    pytest.importorskip("flask")
    from app import create_app
    from routes import m6_routes

    app = create_app()
    monkeypatch.setattr(m6_routes, "EXCHANGE_STORE", tmp_path / "m6_exchange_store.json")
    reponses = []
    monkeypatch.setattr(m6_routes, "_charger_personnel", lambda: [
        {"id": "I1", "nom": "Test", "prenom": "Infirmier", "contrat": "Temps partiel",
         "indisponibilites": [], "max_jours_semaine": 4, "max_heures_semaine": 32}
    ])

    def faux_solve(data, params):
        reponses.append((data, params))
        return {"statut": "infaisable", "objectif": 0.0, "solution": {}, "temps": 0.01}

    monkeypatch.setattr(m6_routes, "solve", faux_solve)
    client = app.test_client()
    page = client.get("/m6/")
    assert page.status_code == 200
    assert page.content_type == "text/html; charset=utf-8"
    assert page.get_data(as_text=True).count('id="m6-submit"') == 1
    assert "Équipe à planifier" in page.get_data(as_text=True)
    assert "Période" in page.get_data(as_text=True)
    assert "Ã‰quipe" not in page.get_data(as_text=True)
    assert "Générer le planning" in page.get_data(as_text=True)
    assert "+ Ajouter un infirmier" in page.get_data(as_text=True)
    assert "Modifier" in page.get_data(as_text=True)
    assert "I1 – Infirmier Test" in page.get_data(as_text=True)
    assert 'data-contract="Temps partiel"' in page.get_data(as_text=True)
    assert 'data-days-max="4"' in page.get_data(as_text=True)
    assert 'data-hours-max="32"' in page.get_data(as_text=True)

    formulaire = {
        "nb_jours": "7",
        "limite_temps": "5",
        "cout_matin": "1",
        "cout_soir": "1.15",
        "cout_nuit": "1.5",
        "heures_matin": "8",
        "heures_soir": "8",
        "heures_nuit": "8",
        "penalite_preferences": "10",
        "infirmier_id[]": ["I1"],
        "indisponibilites[]": ["2,5"],
        # Même si un client envoie ces anciens champs, le backend doit utiliser le registre.
        "contrat[]": ["Contrat falsifié"],
        "max_jours[]": ["1"],
        "max_heures[]": ["8"],
    }
    for service in SERVICES:
        for jour in range(28):
            formulaire[f"besoin_{service}_{jour}"] = "0"
    formulaire["besoin_matin_0"] = "1"
    reponse = client.post("/m6/", data=formulaire)
    assert reponse.status_code == 200
    assert len(reponses) == 1
    data, params = reponses[0]
    assert data == {}
    assert params["infirmiers"][0]["id"] == "I1"
    assert params["infirmiers"][0]["contrat"] == "Temps partiel"
    assert params["infirmiers"][0]["max_jours_semaine"] == 4
    assert params["infirmiers"][0]["max_heures_semaine"] == 32
    assert params["infirmiers"][0]["indisponibilites"] == [2, 5]
    assert params["nb_jours"] == 7
    assert params["besoins_min"]["matin"][0] == 1


def test_charge_registre_utf8_avec_bom_et_separateur_semicolon(tmp_path, monkeypatch):
    from app import create_app
    from routes import m6_routes

    registre = tmp_path / "personnel.csv"
    registre.write_text(
        "id;nom;prenom;contrat;max_jours_semaine;max_heures_semaine\n"
        "IDE-01;García;Élodie;Temps plein;5;40\n",
        encoding="utf-8-sig",
    )
    monkeypatch.setattr(m6_routes, "PERSONNEL_CSV", registre)

    personnes = m6_routes._charger_personnel()

    assert len(personnes) == 1
    assert personnes[0]["id"] == "IDE-01"
    assert personnes[0]["nom"] == "García"
    assert personnes[0]["prenom"] == "Élodie"
    assert personnes[0]["contrat"] == "Temps plein"
    assert personnes[0]["max_jours_semaine"] == 5
    assert personnes[0]["max_heures_semaine"] == 40
    page = create_app().test_client().get("/m6/")
    assert page.status_code == 200
    assert "IDE-01" in page.get_data(as_text=True)
    assert "Registre du personnel à compléter" not in page.get_data(as_text=True)


def test_registre_absent_est_explique_sans_personnel_fictif(monkeypatch, tmp_path):
    from app import create_app
    from routes import m6_routes

    def registre_absent():
        raise FileNotFoundError("Le fichier data/personnel_m6.csv est absent.")

    monkeypatch.setattr(m6_routes, "_charger_personnel", registre_absent)
    monkeypatch.setattr(m6_routes, "EXCHANGE_STORE", tmp_path / "m6_exchange_store.json")
    page = create_app().test_client().get("/m6/")

    assert page.status_code == 200
    contenu = page.get_data(as_text=True)
    assert "data/personnel_m6.csv est absent" in contenu
    assert "data/personnel_m6.csv" in contenu
    assert "I1" not in contenu


def test_selection_multiple_conserve_ids_et_limites():
    from routes.m6_routes import _personnel_formulaire
    from werkzeug.datastructures import MultiDict

    registre = [
        {"id": "IDE-01", "contrat": "A", "max_jours_semaine": 5, "max_heures_semaine": 40,
         "nom": "Ben Ali", "prenom": "Sana"},
        {"id": "IDE-02", "contrat": "B", "max_jours_semaine": 4, "max_heures_semaine": 32,
         "nom": "Trabelsi", "prenom": "Meriem"},
    ]
    formulaire = MultiDict([
        ("infirmier_id[]", "IDE-01"), ("infirmier_id[]", "IDE-02"),
        ("indisponibilites[]", ""), ("indisponibilites[]", "2"),
    ])

    resultat = _personnel_formulaire(formulaire, registre)

    assert [p["id"] for p in resultat] == ["IDE-01", "IDE-02"]
    assert [p["contrat"] for p in resultat] == ["A", "B"]
    assert [p["max_jours_semaine"] for p in resultat] == [5, 4]
    assert [p["max_heures_semaine"] for p in resultat] == [40.0, 32.0]
    assert [p["indisponibilites"] for p in resultat] == [[], [2]]


def test_ajout_modification_et_detection_doublons_csv(tmp_path, monkeypatch):
    from routes import m6_routes

    registre = tmp_path / "personnel.csv"
    registre.write_text(
        "id,nom,prenom,contrat,max_jours_semaine,max_heures_semaine\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(m6_routes, "PERSONNEL_CSV", registre)
    ajout = {"personnel_action": "ajouter", "id": "IDE-01", "nom": "Ben Ali",
             "prenom": "Sana", "contrat": "Temps plein", "max_jours_semaine": "5",
             "max_heures_semaine": "40"}

    assert m6_routes._enregistrer_personnel(ajout) == "ajoute"
    assert registre.read_text(encoding="utf-8").count("IDE-01") == 1
    with pytest.raises(ValueError, match="existe déjà"):
        m6_routes._enregistrer_personnel(ajout)

    ajout_second = {**ajout, "id": "IDE-02", "nom": "Trabelsi"}
    m6_routes._enregistrer_personnel(ajout_second)
    modification = {**ajout_second, "action": "enregistrer_personnel", "personnel_action": "modifier",
                    "original_id": "IDE-02", "prenom": "Meriem", "max_heures_semaine": "36"}
    assert m6_routes._enregistrer_personnel(modification) == "modifie"
    personnes = m6_routes._charger_personnel()
    assert [p["id"] for p in personnes] == ["IDE-01", "IDE-02"]
    assert personnes[1]["prenom"] == "Meriem"
    assert personnes[1]["max_heures_semaine"] == 36

    doublon = {**modification, "id": "IDE-01"}
    with pytest.raises(ValueError, match="déjà utilisé"):
        m6_routes._enregistrer_personnel(doublon)


def test_interface_enregistre_et_recharge_un_infirmier(tmp_path, monkeypatch):
    from app import create_app
    from routes import m6_routes

    registre = tmp_path / "personnel.csv"
    registre.write_text(
        "id,nom,prenom,contrat,max_jours_semaine,max_heures_semaine\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(m6_routes, "PERSONNEL_CSV", registre)
    client = create_app().test_client()
    ajout = {"action": "enregistrer_personnel", "personnel_action": "ajouter", "id": "IDE-77",
             "nom": "Khalfallah", "prenom": "Amel", "contrat": "Temps plein",
             "max_jours_semaine": "5", "max_heures_semaine": "40"}

    reponse = client.post("/m6/", data=ajout, follow_redirects=True)
    assert reponse.status_code == 200
    assert "IDE-77" in reponse.get_data(as_text=True)
    assert "L’infirmier a été ajouté au registre." in reponse.get_data(as_text=True)

    modification = {**ajout, "personnel_action": "modifier", "original_id": "IDE-77",
                    "prenom": "Amel-Sana", "max_heures_semaine": "36"}
    reponse = client.post("/m6/", data=modification, follow_redirects=True)
    assert "Amel-Sana" in reponse.get_data(as_text=True)
    assert len(m6_routes._charger_personnel()) == 1


def _plan_pour_echange(tmp_path, monkeypatch, assignments, besoins, *, max_heures=None,
                       indisponibilites=None, heures_services=None, extra_assignments=()):
    from app import create_app
    from routes import m6_routes

    monkeypatch.setattr(m6_routes, "EXCHANGE_STORE", tmp_path / "m6_exchange_store.json")
    staff = [
        {"id": "A", "nom": "Alpha", "prenom": "Aya", "contrat": "Plein temps",
         "max_jours_semaine": 5, "max_heures_semaine": (max_heures or {}).get("A", 40),
         "indisponibilites": (indisponibilites or {}).get("A", [])},
        {"id": "B", "nom": "Bravo", "prenom": "Bilel", "contrat": "Temps partiel",
         "max_jours_semaine": 5, "max_heures_semaine": (max_heures or {}).get("B", 40),
         "indisponibilites": (indisponibilites or {}).get("B", [])},
    ]
    besoins_min = {service: [0] * 7 for service in SERVICES}
    for jour, service in besoins:
        besoins_min[service][jour] += 1
    contexte = {
        "nb_jours": 7, "nb_infirmiers": 2, "infirmiers": staff,
        "besoins_min": besoins_min, "couts_services": {"matin": 1, "soir": 1.15, "nuit": 1.5},
        "heures_services": heures_services or {"matin": 8, "soir": 8, "nuit": 8},
        "penalite_preferences": 10, "preferences": [], "limite_temps": 5, "nb_workers": 1,
        "max_jours_semaine": 5, "max_heures_semaine": 40,
    }
    fixed = [{"infirmier": person["id"], "jour": day, "service": None}
             for person in staff for day in range(7)]
    for person, (day, service) in zip(staff, assignments):
        fixed[staff.index(person) * 7 + day]["service"] = service
    for person_id, day, service in extra_assignments:
        person_index = next(i for i, person in enumerate(staff) if person["id"] == person_id)
        fixed[person_index * 7 + day]["service"] = service
    contexte["affectations_fixes"] = fixed
    resultat = solve({}, contexte)
    assert resultat["statut"] == "optimal"
    plan_id = m6_routes._sauvegarder_planning(contexte, resultat)
    return create_app().test_client(), m6_routes, plan_id, resultat


def _creer_echange(client, plan_id, demandeur, poste_a, destinataire, poste_b):
    reponse = client.post("/m6/", data={
        "action": "exchange_create", "plan_id": plan_id,
        "demandeur": demandeur, "poste_demandeur": f"{poste_a[0]}|{poste_a[1]}",
        "destinataire": destinataire, "poste_destinataire": f"{poste_b[0]}|{poste_b[1]}",
        "motif": "Contrainte familiale", "commentaire": "Demande de test",
    })
    return reponse


def _repondre_echange(client, request_id, actor_id, action="accept"):
    return client.post("/m6/", data={
        "action": f"exchange_{action}", "request_id": request_id, "actor_id": actor_id,
    })


def test_echange_valide_recalcule_heures_nuits_et_historique(tmp_path, monkeypatch):
    client, routes_m6, plan_id, _ = _plan_pour_echange(
        tmp_path, monkeypatch, [(0, "matin"), (0, "nuit")],
        [(0, "matin"), (0, "nuit")], heures_services={"matin": 8, "soir": 8, "nuit": 10},
    )
    assert _creer_echange(client, plan_id, "A", (0, "matin"), "B", (0, "nuit")).status_code == 302
    store = routes_m6._lire_echanges()
    demande = store["requests"][0]

    assert _repondre_echange(client, demande["id"], "B").status_code == 302
    store = routes_m6._lire_echanges()
    demande = store["requests"][0]
    assert demande["status"] == "validated"
    assert [event["status"] for event in demande["events"]] == ["pending", "accepted", "validated"]
    solution = store["active_plan"]["result"]["solution"]
    planning = {row["infirmier"]: row["jours"] for row in solution["planning"]}
    assert planning["A"][0] == "nuit" and planning["B"][0] == "matin"
    original_planning = {row["infirmier"]: row["jours"]
                         for row in store["active_plan"]["original_result"]["solution"]["planning"]}
    assert original_planning["A"][0] == "matin" and original_planning["B"][0] == "nuit"
    assert solution["heures_par_infirmier"] == {"A": 10.0, "B": 8.0}
    assert solution["nuits_par_infirmier"] == {"A": 1, "B": 0}
    assert demande["offer"]["reason"] == "Contrainte familiale"
    assert demande["resulting_assignments"]["A"] == {"day": 0, "service": "nuit"}
    page = client.get("/m6/")
    page_html = page.get_data(as_text=True)
    assert "Gestion des échanges" in page_html
    assert 'id="m6-exchange-filter"' in page_html
    assert 'id="m6-exchange-search"' in page_html
    assert 'class="m6-exchange-card" data-status="accepted"' in page_html
    assert "Échange appliqué" in page.get_data(as_text=True)
    assert "Échange accepté : toutes les contraintes du planning sont respectées." in page.get_data(as_text=True)
    assert "A – Aya Alpha" in page.get_data(as_text=True)
    assert "B – Bilel Bravo" in page.get_data(as_text=True)
    _repondre_echange(client, demande["id"], "B")
    assert routes_m6._lire_echanges()["active_plan"]["result"]["solution"]["planning"] == solution["planning"]


def test_refus_annulation_et_demandes_en_double(tmp_path, monkeypatch):
    client, routes_m6, plan_id, _ = _plan_pour_echange(
        tmp_path, monkeypatch, [(0, "matin"), (0, "soir")], [(0, "matin"), (0, "soir")],
    )
    assert _creer_echange(client, plan_id, "A", (0, "matin"), "B", (0, "soir")).status_code == 302
    store = routes_m6._lire_echanges()
    demande = store["requests"][0]
    page = client.get("/m6/").get_data(as_text=True)
    assert 'id="m6-picker-dialog"' in page
    assert 'id="m6-own-summary"' in page
    assert '"A|0|matin"' in page and '"B|0|soir"' in page
    doublon = _creer_echange(client, plan_id, "A", (0, "matin"), "B", (0, "soir"))
    assert doublon.status_code == 200
    assert "Une des affectations appartient" in doublon.get_data(as_text=True)
    assert _repondre_echange(client, demande["id"], "B", "decline").status_code == 302
    assert routes_m6._lire_echanges()["requests"][0]["status"] == "declined"

    # Nouvelle demande en attente annulée par son demandeur.
    plan = routes_m6._lire_echanges()["active_plan"]
    assert _creer_echange(client, plan["id"], "A", (0, "matin"), "B", (0, "soir")).status_code == 302
    nouvelle = routes_m6._lire_echanges()["requests"][-1]
    assert _repondre_echange(client, nouvelle["id"], "A", "cancel").status_code == 302
    assert routes_m6._lire_echanges()["requests"][-1]["status"] == "cancelled"


def test_une_nouvelle_version_perime_les_demandes_en_attente(tmp_path, monkeypatch):
    client, routes_m6, plan_id, _ = _plan_pour_echange(
        tmp_path, monkeypatch, [(0, "matin"), (0, "soir")], [(0, "matin"), (0, "soir")],
    )
    assert _creer_echange(client, plan_id, "A", (0, "matin"), "B", (0, "soir")).status_code == 302
    store = routes_m6._lire_echanges()
    next_id = routes_m6._sauvegarder_planning(store["active_plan"]["context"], store["active_plan"]["result"])
    updated = routes_m6._lire_echanges()
    assert next_id != plan_id
    assert updated["requests"][0]["status"] == "rejected_system"
    assert "planning a changé" in updated["requests"][0]["message"]


def test_echange_entre_jours_conserve_la_couverture_minimale(tmp_path, monkeypatch):
    client, routes_m6, plan_id, original = _plan_pour_echange(
        tmp_path, monkeypatch, [(0, "matin"), (1, "soir")], [(0, "matin"), (1, "soir")],
    )
    assert _creer_echange(client, plan_id, "A", (0, "matin"), "B", (1, "soir")).status_code == 302
    demande = routes_m6._lire_echanges()["requests"][0]
    _repondre_echange(client, demande["id"], "B")
    store = routes_m6._lire_echanges()

    assert store["requests"][0]["status"] == "validated"
    swapped = {row["infirmier"]: row["jours"] for row in store["active_plan"]["result"]["solution"]["planning"]}
    assert swapped["A"][0] is None and swapped["A"][1] == "soir"
    assert swapped["B"][0] == "matin" and swapped["B"][1] is None
    assert store["active_plan"]["original_result"]["solution"]["planning"] == original["solution"]["planning"]


def test_echange_qui_creerait_deux_postes_le_meme_jour_est_refuse(tmp_path, monkeypatch):
    client, routes_m6, plan_id, original = _plan_pour_echange(
        tmp_path, monkeypatch, [(0, "matin"), (0, "nuit")],
        [(0, "matin"), (0, "nuit"), (1, "soir")],
        extra_assignments=[("A", 1, "soir")],
    )
    assert _creer_echange(client, plan_id, "A", (1, "soir"), "B", (0, "nuit")).status_code == 302
    demande = routes_m6._lire_echanges()["requests"][0]
    _repondre_echange(client, demande["id"], "B")
    store = routes_m6._lire_echanges()

    assert store["requests"][0]["status"] == "rejected_system"
    assert "deux affectations le même jour" in store["requests"][0]["message"]
    assert store["active_plan"]["result"]["solution"]["planning"] == original["solution"]["planning"]


def test_libelle_infirmier_garde_l_id_et_gere_les_noms_absents():
    from routes.m6_routes import _libelle_personnel

    assert _libelle_personnel({"id": "I1", "prenom": "eya", "nom": "abbes"}) == "I1 – Eya Abbes"
    assert _libelle_personnel({"id": "I9", "prenom": "", "nom": ""}) == "I9"


def test_echange_qui_rompt_le_repos_apres_nuit_est_refuse(tmp_path, monkeypatch):
    client, routes_m6, plan_id, original = _plan_pour_echange(
        tmp_path, monkeypatch, [(1, "matin"), (2, "soir")],
        [(0, "nuit"), (1, "matin"), (2, "soir")],
        extra_assignments=[("B", 0, "nuit")],
    )
    assert _creer_echange(client, plan_id, "A", (1, "matin"), "B", (2, "soir")).status_code == 302
    demande = routes_m6._lire_echanges()["requests"][0]
    _repondre_echange(client, demande["id"], "B")
    store = routes_m6._lire_echanges()

    assert store["requests"][0]["status"] == "rejected_system"
    assert "repos obligatoire après une nuit" in store["requests"][0]["message"]
    assert store["active_plan"]["result"]["solution"]["planning"] == original["solution"]["planning"]


@pytest.mark.parametrize(
    "assignments,needs,max_hours,unavailable,hours,requester,recipient,reason",
    [
        ([(0, "matin"), (0, "soir")], [(0, "matin"), (0, "soir")], {"A": 8, "B": 10}, None,
         {"matin": 8, "soir": 10, "nuit": 8}, "A", "B", "heures"),
        ([(0, "matin"), (1, "soir")], [(0, "matin"), (1, "soir")], None, {"A": [1]},
         None, "A", "B", "indisponibilités"),
    ],
)
def test_echange_invalide_est_rejete_sans_modifier_le_planning(
    tmp_path, monkeypatch, assignments, needs, max_hours, unavailable, hours,
    requester, recipient, reason,
):
    client, routes_m6, plan_id, original = _plan_pour_echange(
        tmp_path, monkeypatch, assignments, needs, max_heures=max_hours,
        indisponibilites=unavailable, heures_services=hours,
    )
    assignment_by_id = dict(zip(("A", "B"), assignments))
    assert _creer_echange(client, plan_id, requester, assignment_by_id[requester],
                          recipient, assignment_by_id[recipient]).status_code == 302
    demande = routes_m6._lire_echanges()["requests"][0]
    _repondre_echange(client, demande["id"], recipient)
    store = routes_m6._lire_echanges()
    assert store["requests"][0]["status"] == "rejected_system"
    assert reason in store["requests"][0]["message"]
    assert store["active_plan"]["result"]["solution"]["planning"] == original["solution"]["planning"]



def _declarer_absence(client, plan_id, infirmier, jour, service, motif=""):
    return client.post("/m6/", data={
        "action": "absence_declare", "plan_id": plan_id,
        "infirmier": infirmier, "jour": str(jour), "service": service, "motif": motif,
    })


def _chercher_remplacants(client, absence_id):
    return client.post("/m6/", data={"action": "absence_search", "absence_id": absence_id})


def test_declaration_absence_ne_change_pas_le_planning_et_refuse_doublon(tmp_path, monkeypatch):
    client, routes_m6, plan_id, _ = _plan_pour_echange(
        tmp_path, monkeypatch, [(0, "matin"), (1, "soir")], [(0, "matin"), (1, "soir")],
    )
    before = routes_m6._lire_echanges()["active_plan"]["result"]["solution"]["planning"]
    declaration = _declarer_absence(client, plan_id, "A", 0, "matin", "Maladie")
    assert declaration.status_code == 302
    store = routes_m6._lire_echanges()
    absence = store["absences"][0]
    assert f"#m6-absence-{absence['id']}" in declaration.headers["Location"]
    assert absence["status"] == "declared"
    assert absence["reason"] == "Maladie"
    assert store["active_plan"]["result"]["solution"]["planning"] == before
    calendar_page = client.get("/m6/").get_data(as_text=True)
    assert "m6-calendar-slot m6-slot-matin is-absence" in calendar_page
    assert 'class="m6-absence-flag">Absence</span>' in calendar_page
    assert _declarer_absence(client, plan_id, "A", 0, "matin").status_code == 200
    assert len(routes_m6._lire_echanges()["absences"]) == 1


def test_recherche_remplacant_compatible_classe_et_sans_mutation_avant_confirmation(tmp_path, monkeypatch):
    client, routes_m6, plan_id, _ = _plan_pour_echange(
        tmp_path, monkeypatch, [(0, "matin"), (1, "soir")], [(0, "matin"), (1, "soir")],
    )
    _declarer_absence(client, plan_id, "A", 0, "matin")
    store = routes_m6._lire_echanges()
    absence_id = store["absences"][0]["id"]
    before = store["active_plan"]["result"]["solution"]["planning"]
    recherche = _chercher_remplacants(client, absence_id)
    assert recherche.status_code == 302
    assert f"#m6-absence-{absence_id}" in recherche.headers["Location"]
    store = routes_m6._lire_echanges()
    absence = store["absences"][0]
    assert absence["status"] == "pending"
    assert absence["candidates"][0]["id"] == "B"
    assert absence["candidates"][0]["status"] == "compatible"
    assert store["active_plan"]["result"]["solution"]["planning"] == before
    page = client.get("/m6/?absence=" + absence_id).get_data(as_text=True)
    assert "Gestion des absences" in page
    assert "Confirmer le remplacement" in page
    assert "Bilel Bravo" in page


def test_recherche_refuse_candidat_deja_affecte_ce_jour(tmp_path, monkeypatch):
    client, routes_m6, plan_id, _ = _plan_pour_echange(
        tmp_path, monkeypatch, [(0, "matin"), (0, "soir")], [(0, "matin"), (0, "soir")],
    )
    _declarer_absence(client, plan_id, "A", 0, "matin")
    absence_id = routes_m6._lire_echanges()["absences"][0]["id"]
    _chercher_remplacants(client, absence_id)
    absence = routes_m6._lire_echanges()["absences"][0]
    candidat = next(c for c in absence["candidates"] if c["id"] == "B")
    assert candidat["status"] == "incompatible"
    assert "déjà une affectation" in candidat["reason"]
    assert absence["status"] == "no_candidate"
    assert "sous-effectif" in absence["message"]


def test_recherche_refuse_depassement_heures_et_repos_apres_nuit(tmp_path, monkeypatch):
    client, routes_m6, plan_id, _ = _plan_pour_echange(
        tmp_path, monkeypatch, [(0, "matin"), (1, "soir")], [(0, "matin"), (1, "soir")],
        max_heures={"B": 8},
    )
    _declarer_absence(client, plan_id, "A", 0, "matin")
    absence_id = routes_m6._lire_echanges()["absences"][-1]["id"]
    _chercher_remplacants(client, absence_id)
    candidats = routes_m6._lire_echanges()["absences"][-1]["candidates"]
    assert next(c for c in candidats if c["id"] == "B")["reason"] == "Dépasse le maximum d'heures contractuelles cette semaine."

    client, routes_m6, plan_id, _ = _plan_pour_echange(
        tmp_path, monkeypatch, [(1, "matin"), (0, "nuit")], [(1, "matin"), (0, "nuit")],
    )
    _declarer_absence(client, plan_id, "A", 1, "matin")
    absence_id = routes_m6._lire_echanges()["absences"][-1]["id"]
    _chercher_remplacants(client, absence_id)
    candidats = routes_m6._lire_echanges()["absences"][-1]["candidates"]
    assert "repos obligatoire après une nuit" in next(c for c in candidats if c["id"] == "B")["reason"]


def test_confirmation_remplacement_met_a_jour_planning_statistiques_et_historique(tmp_path, monkeypatch):
    client, routes_m6, plan_id, original = _plan_pour_echange(
        tmp_path, monkeypatch, [(0, "matin"), (1, "soir")], [(0, "matin"), (1, "soir")],
    )
    _declarer_absence(client, plan_id, "A", 0, "matin", "Maladie")
    absence_id = routes_m6._lire_echanges()["absences"][0]["id"]
    _chercher_remplacants(client, absence_id)
    reponse = client.post("/m6/", data={
        "action": "absence_confirm", "absence_id": absence_id, "candidat_id": "B", "plan_id": plan_id,
    })
    assert reponse.status_code == 302
    assert f"#m6-absence-{absence_id}" in reponse.headers["Location"]
    store = routes_m6._lire_echanges()
    absence = store["absences"][0]
    assert absence["status"] == "confirmed"
    assert absence["replacement_id"] == "B"
    assert absence["reason"] == "Maladie"
    assert absence["original_assignment"] == {
        "plan_id": plan_id, "generation_id": store["active_plan"]["generation_id"],
        "infirmier": "A", "jour": 0, "service": "matin"}
    assert absence["replacement_assignment"]["infirmier"] == "B"
    assert absence["replacement_assignment"]["jour"] == 0
    assert absence["replacement_assignment"]["service"] == "matin"
    assert store["active_plan"]["id"] != plan_id
    solution = store["active_plan"]["result"]["solution"]
    planning = {line["infirmier"]: line["jours"] for line in solution["planning"]}
    assert planning["A"][0] is None and planning["B"][0] == "matin"
    assert solution["heures_par_infirmier"]["B"] == 16.0
    assert solution["nuits_par_infirmier"] == original["solution"]["nuits_par_infirmier"]
    assert routes_m6._lire_echanges()["absences"][0]["events"][-1]["status"] == "confirmed"
    assert "Bilel Bravo" in client.get("/m6/").get_data(as_text=True)

    personnel = store["active_plan"]["context"]["infirmiers"]
    monkeypatch.setattr(routes_m6, "_charger_personnel", lambda: personnel)
    form = {"nb_jours": "7", "period_choice": "7", "limite_temps": "5",
            "preferences_json": "[]", "penalite_preferences": "10",
            "infirmier_id[]": ["A", "B"], "indisponibilites[]": ["", ""]}
    for service in SERVICES:
        for day in range(28):
            form[f"besoin_{service}_{day}"] = "1" if (day, service) in {
                (0, "matin"), (1, "soir")} else "0"
        form[f"cout_{service}"] = "1"
        form[f"heures_{service}"] = "8"
    assert client.post("/m6/", data=form).status_code == 200
    updated = routes_m6._lire_echanges()
    absence = updated["absences"][0]
    assert absence["status"] == "confirmed"
    assert absence["generation_id"] != updated["active_plan"]["generation_id"]
    assert absence["replacement_assignment"]["generation_id"] == absence["generation_id"]
    new_plan_people = {person["id"]: person for person in updated["active_plan"]["context"]["infirmiers"]}
    assert new_plan_people["A"]["indisponibilites"] == []
    current_page = client.get("/m6/").get_data(as_text=True)
    assert "m6-replacement-flag" not in current_page
    archived = next(g for g in updated["generations"]
                    if g["generation_id"] == absence["generation_id"])
    assert archived["absences"][0]["replacement_id"] == "B"


def test_nouvelle_generation_isole_les_absences_de_lancien_cycle(tmp_path, monkeypatch):
    client, routes_m6, plan_id, _ = _plan_pour_echange(
        tmp_path, monkeypatch, [(0, "matin"), (1, "soir")], [(0, "matin"), (1, "soir")],
    )
    personnel = routes_m6._lire_echanges()["active_plan"]["context"]["infirmiers"]
    monkeypatch.setattr(routes_m6, "_charger_personnel", lambda: personnel)
    _declarer_absence(client, plan_id, "A", 0, "matin", "Maladie")

    old_store = routes_m6._lire_echanges()
    old_generation = old_store["active_plan"]["generation_id"]
    form = {"nb_jours": "7", "period_choice": "7", "limite_temps": "5",
            "preferences_json": "[]", "penalite_preferences": "10",
            "infirmier_id[]": ["A", "B"], "indisponibilites[]": ["", ""]}
    for service in SERVICES:
        for day in range(28):
            form[f"besoin_{service}_{day}"] = "1" if (day, service) in {
                (0, "matin"), (1, "soir")} else "0"
        form[f"cout_{service}"] = "1"
        form[f"heures_{service}"] = "8"
    response = client.post("/m6/", data=form)
    assert response.status_code == 200
    store = routes_m6._lire_echanges()
    absence = store["absences"][0]
    assert absence["status"] == "declared"
    assert absence["generation_id"] == old_generation
    assert absence["plan_id"] != store["active_plan"]["id"]
    assert store["active_plan"]["generation_id"] != old_generation
    # Previous-cycle absences are archived and are not added to the new solver inputs.
    current = client.get("/m6/").get_data(as_text=True)
    assert 'class="m6-rest-card m6-absence-card-cell"' not in current
    archived = next(g for g in store["generations"] if g["generation_id"] == old_generation)
    assert [item["id"] for item in archived["absences"]] == [absence["id"]]
    assert "Consulter le planning et ses opérations" in current

    second_plan = store["active_plan"]
    second_generation = second_plan["generation_id"]
    assigned = next((row["infirmier"], day, service)
                    for row in second_plan["result"]["solution"]["planning"]
                    for day, service in enumerate(row["jours"]) if service)
    _declarer_absence(client, second_plan["id"], *assigned, "Nouvelle absence")
    second_absence = routes_m6._lire_echanges()["absences"][-1]
    assert second_absence["generation_id"] == second_generation

    assert client.post("/m6/", data=form).status_code == 200
    third_store = routes_m6._lire_echanges()
    assert third_store["active_plan"]["generation_id"] not in {old_generation, second_generation}
    assert third_store["absences"][0]["generation_id"] == old_generation
    assert third_store["absences"][1]["generation_id"] == second_generation
    second_archive = next(g for g in third_store["generations"]
                          if g["generation_id"] == second_generation)
    assert [item["id"] for item in second_archive["absences"]] == [second_absence["id"]]
    third_page = client.get("/m6/").get_data(as_text=True)
    assert 'class="m6-rest-card m6-absence-card-cell"' not in third_page
    assert old_generation[:8] in third_page and second_generation[:8] in third_page


def test_annulation_absence_conserve_historique_sans_changer_planning(tmp_path, monkeypatch):
    client, routes_m6, plan_id, _ = _plan_pour_echange(
        tmp_path, monkeypatch, [(0, "matin"), (1, "soir")], [(0, "matin"), (1, "soir")],
    )
    before = routes_m6._lire_echanges()["active_plan"]["result"]["solution"]["planning"]
    _declarer_absence(client, plan_id, "A", 0, "matin")
    absence_id = routes_m6._lire_echanges()["absences"][0]["id"]
    _chercher_remplacants(client, absence_id)
    assert routes_m6._lire_echanges()["absences"][0]["candidates"]
    reponse = client.post("/m6/", data={"action": "absence_cancel", "absence_id": absence_id})
    assert reponse.status_code == 302
    assert "#m6-absence-section" in reponse.headers["Location"]
    store = routes_m6._lire_echanges()
    assert store["absences"][0]["status"] == "cancelled"
    assert store["absences"][0]["candidates"] == []
    assert store["absences"][0]["events"][-1]["status"] == "cancelled"
    assert store["active_plan"]["result"]["solution"]["planning"] == before
    page = client.get("/m6/?absence=" + absence_id).get_data(as_text=True)
    assert "Annulée" in page
    assert 'class="m6-candidate-grid"' not in page
    assert "Aucun poste sélectionné." in page


def test_nouvelle_absence_apres_annulation_ne_reutilise_pas_les_anciens_candidats(tmp_path, monkeypatch):
    client, routes_m6, plan_id, _ = _plan_pour_echange(
        tmp_path, monkeypatch, [(0, "matin"), (1, "soir")], [(0, "matin"), (1, "soir")],
    )
    _declarer_absence(client, plan_id, "A", 0, "matin")
    planning_initial = routes_m6._lire_echanges()["active_plan"]["result"]["solution"]["planning"]
    ancienne_id = routes_m6._lire_echanges()["absences"][0]["id"]
    _chercher_remplacants(client, ancienne_id)
    anciens_candidats = routes_m6._lire_echanges()["absences"][0]["candidates"]
    assert anciens_candidats
    client.post("/m6/", data={"action": "absence_cancel", "absence_id": ancienne_id})

    _declarer_absence(client, plan_id, "B", 1, "soir")
    store = routes_m6._lire_echanges()
    nouvelle = store["absences"][1]
    assert nouvelle["candidates"] == []
    _chercher_remplacants(client, nouvelle["id"])
    store = routes_m6._lire_echanges()
    assert store["absences"][0]["candidates"] == []
    assert store["absences"][0]["status"] == "cancelled"
    assert store["absences"][1]["id"] == nouvelle["id"]
    assert store["absences"][1]["status"] == "pending"
    assert next(candidate for candidate in store["absences"][1]["candidates"]
                if candidate["id"] == "B")["status"] == "incompatible"
    assert next(candidate for candidate in store["absences"][1]["candidates"]
                if candidate["id"] == "A")["status"] == "compatible"
    assert store["active_plan"]["result"]["solution"]["planning"] == planning_initial
    contexte = store["active_plan"]["context"]
    actives = routes_m6._appliquer_absences_persistantes(contexte, store)
    assert all(absence["id"] != ancienne_id for absence in actives)
    assert not any(entry == {"jour": 0, "service": "matin"}
                   for personne in contexte["infirmiers"] if personne["id"] == "A"
                   for entry in personne["indisponibilites"])



def test_recherche_identifie_un_candidat_indisponible(tmp_path, monkeypatch):
    client, routes_m6, plan_id, _ = _plan_pour_echange(
        tmp_path, monkeypatch, [(0, "matin"), (1, "soir")], [(0, "matin"), (1, "soir")],
        indisponibilites={"B": [0]},
    )
    _declarer_absence(client, plan_id, "A", 0, "matin")
    absence_id = routes_m6._lire_echanges()["absences"][-1]["id"]
    _chercher_remplacants(client, absence_id)
    absence = routes_m6._lire_echanges()["absences"][-1]
    candidat = next(candidate for candidate in absence["candidates"] if candidate["id"] == "B")
    assert candidat["status"] == "unavailable"
    assert "indisponible" in candidat["reason"]
    assert absence["status"] == "no_candidate"


def test_route_transmet_les_28_jours_sans_perdre_le_jour_8(monkeypatch, tmp_path):
    from app import create_app
    from routes import m6_routes

    monkeypatch.setattr(m6_routes, "EXCHANGE_STORE", tmp_path / "m6_exchange_store.json")
    monkeypatch.setattr(m6_routes, "_charger_personnel", lambda: [
        {"id": "I1", "nom": "Test", "prenom": "A", "contrat": "Plein temps",
         "indisponibilites": [], "max_jours_semaine": 5, "max_heures_semaine": 40}
    ])
    captures = []
    monkeypatch.setattr(m6_routes, "solve", lambda data, params: (
        captures.append(params) or {"statut": "infaisable", "objectif": 0, "solution": {}, "temps": 0.01}
    ))
    form = {"nb_jours": "28", "limite_temps": "1", "infirmier_id[]": ["I1"],
            "indisponibilites[]": [""]}
    for service in SERVICES:
        for day in range(28):
            form[f"besoin_{service}_{day}"] = "1" if (service, day) == ("matin", 7) else "0"
            form[f"cout_{service}"] = "1"
            form[f"heures_{service}"] = "8"
    response = create_app().test_client().post("/m6/", data=form)
    assert response.status_code == 200
    assert captures[0]["nb_jours"] == 28
    assert len(captures[0]["besoins_min"]["matin"]) == 28
    assert captures[0]["besoins_min"]["matin"][7] == 1
    assert "Jour 8 (Semaine 2)" in response.get_data(as_text=True)


def test_route_genere_et_persiste_un_vrai_planning_28_jours_apres_un_plan_7_jours(monkeypatch, tmp_path, caplog):
    pytest.importorskip("ortools")
    from app import create_app
    from routes import m6_routes

    monkeypatch.setattr(m6_routes, "EXCHANGE_STORE", tmp_path / "m6_exchange_store.json")
    personnel = [
        {"id": f"I{i}", "nom": "Test", "prenom": f"Infirmier{i}", "contrat": "Plein temps",
         "indisponibilites": [], "max_jours_semaine": 5, "max_heures_semaine": 40}
        for i in range(1, 4)
    ]
    monkeypatch.setattr(m6_routes, "_charger_personnel", lambda: personnel)
    caplog.set_level("INFO")
    client = create_app().test_client()
    preferences = [{"infirmier": "I1", "jour": 27, "service": "matin", "souhaite": True}]

    def formulaire(nb_jours):
        form = {"nb_jours": str(nb_jours), "period_choice": str(nb_jours), "limite_temps": "5",
            "preferences_json": json.dumps(preferences) if nb_jours == 28 else "[]",
                "infirmier_id[]": [p["id"] for p in personnel],
                "indisponibilites[]": ["", "", ""]}
        for service in SERVICES:
            for day in range(28):
                besoin = int(service == "matin" and day < nb_jours)
                if nb_jours == 28 and service == "matin" and day == 7:
                    besoin = 2
                if nb_jours == 28 and service == "soir" and day == 14:
                    besoin = 1
                form[f"besoin_{service}_{day}"] = str(besoin)
            form[f"cout_{service}"] = "1"
            form[f"heures_{service}"] = "8"
        return form

    assert client.post("/m6/", data=formulaire(7)).status_code == 200
    ancien_plan = m6_routes._lire_echanges()["active_plan"]
    assert len(ancien_plan["result"]["solution"]["jours"]) == 7
    ancien_generation = ancien_plan["generation_id"]

    response = client.post("/m6/", data=formulaire(28))
    assert response.status_code == 200
    store = m6_routes._lire_echanges()
    plan = store["active_plan"]
    solution = plan["result"]["solution"]
    planning = solution["planning"]
    assert plan["id"] != ancien_plan["id"]
    assert plan["generation_id"] != ancien_generation
    assert store["last_successful_generation_id"] == plan["generation_id"]
    assert [generation["status"] for generation in store["generations"][-2:]] == ["succeeded", "succeeded"]
    assert store["generations"][-1]["configuration"]["period_days"] == 28
    assert store["generations"][-1]["configuration"]["needs"]["matin"][7] == 2
    assert store["generations"][-1]["configuration"]["preferences"] == preferences
    assert "period_choice='28', nb_jours='28', infirmiers_reçus=3, champs_besoin=84" in caplog.text
    assert "paramètres solveur construits: horizon=28 jours" in caplog.text
    assert "résultat solveur reçu par Flask: horizon_demandé=28, jours_retournés=28" in caplog.text
    assert "préparation template: jours_transmis=28" in caplog.text
    assert plan["context"]["nb_jours"] == 28
    assert len(solution["jours"]) == 28
    assert all(len(row["jours"]) == 28 for row in planning)
    assert all(sum(row["jours"][day] == "matin" for row in planning) >= 1
               for day in range(28))
    assert sum(row["jours"][7] == "matin" for row in planning) == 2
    assert sum(row["jours"][14] == "soir" for row in planning) == 1
    assert sum(solution["heures_par_infirmier"].values()) == pytest.approx(240)

    page = response.get_data(as_text=True)
    assert 'data-days="28"' in page
    assert 'data-result-week="3"' in page
    assert 'data-day="27" data-week-index="3"' in page
    assert "Postes affectés</span><strong>30" in page
    assert "Heures planifiées</span><strong>240.0 h" in page
    assert "Préférences satisfaites</span><strong>1/1" in page
    refreshed = client.get("/m6/").get_data(as_text=True)
    assert 'data-days="28"' in refreshed
    assert 'data-result-week="3"' in refreshed
    assert f'data-generation-id="{plan["generation_id"]}"' in refreshed

    plan_28_id = plan["id"]
    retour_7 = client.post("/m6/", data=formulaire(7))
    plan_7 = m6_routes._lire_echanges()["active_plan"]
    assert retour_7.status_code == 200
    assert plan_7["id"] != plan_28_id
    assert plan_7["context"]["nb_jours"] == 7
    assert len(plan_7["result"]["solution"]["jours"]) == 7
    assert 'data-days="7"' in client.get("/m6/").get_data(as_text=True)


def test_parcours_reel_ancien_plan_8_et_7_vers_selection_18_et_28(monkeypatch, tmp_path, caplog):
    pytest.importorskip("ortools")
    from app import create_app
    from routes import m6_routes

    monkeypatch.setattr(m6_routes, "EXCHANGE_STORE", tmp_path / "m6_exchange_store.json")
    personnel = m6_routes._charger_personnel()
    assert len(personnel) == 18
    client = create_app().test_client()
    form_7 = {"nb_jours": "7", "period_choice": "7", "limite_temps": "5",
              "preferences_json": "[]", "penalite_preferences": "10",
              "infirmier_id[]": [personne["id"] for personne in personnel[:8]],
              "indisponibilites[]": [""] * 8}
    for service in SERVICES:
        for jour in range(28):
            form_7[f"besoin_{service}_{jour}"] = "0"
        form_7[f"cout_{service}"] = "1"
        form_7[f"heures_{service}"] = "8"
    assert client.post("/m6/", data=form_7).status_code == 200
    ancien_plan = m6_routes._lire_echanges()["active_plan"]
    ancienne_generation_id = ancien_plan["generation_id"]
    page_initiale = client.get("/m6/").get_data(as_text=True)
    assert 'data-days="7"' in page_initiale
    assert len(ancien_plan["context"]["infirmiers"]) == 8
    assert ancien_plan["context"]["nb_jours"] == 7

    besoins = {service: [0] * 28 for service in SERVICES}
    besoins["matin"] = [1] * 28
    besoins["matin"][7] = 2
    besoins["soir"][14] = 1
    besoins["nuit"][21] = 1
    preferences = [{"infirmier": personnel[0]["id"], "jour": 27,
                    "service": "matin", "souhaite": True}]
    form = {"nb_jours": "28", "period_choice": "28", "limite_temps": "5",
            "preferences_json": json.dumps(preferences),
            "penalite_preferences": "10",
            "infirmier_id[]": [personne["id"] for personne in personnel],
            "indisponibilites[]": [""] * 18}
    for service in SERVICES:
        for jour in range(28):
            form[f"besoin_{service}_{jour}"] = str(besoins[service][jour])
        form[f"cout_{service}"] = "1"
        form[f"heures_{service}"] = "8"

    caplog.set_level("INFO")
    response = client.post("/m6/", data=form)
    saved = m6_routes._lire_echanges()["active_plan"]
    solution = saved["result"]["solution"]
    assert response.status_code == 200
    assert saved["generation_id"] != ancienne_generation_id
    generations = m6_routes._lire_echanges()["generations"]
    assert generations[-2]["configuration"]["staff_count"] == 8
    assert generations[-2]["configuration"]["period_days"] == 7
    assert generations[-1]["configuration"]["staff_count"] == 18
    assert generations[-1]["configuration"]["period_days"] == 28
    assert generations[-1]["configuration"]["needs"]["soir"][14] == 1
    assert generations[-1]["configuration"]["preferences"] == preferences
    assert f'data-generation-id="{saved["generation_id"]}"' in response.get_data(as_text=True)
    assert saved["context"]["nb_jours"] == 28
    assert [personne["id"] for personne in saved["context"]["infirmiers"]] == [p["id"] for p in personnel]
    assert len(solution["jours"]) == 28
    assert [ligne["infirmier"] for ligne in solution["planning"]] == [p["id"] for p in personnel]
    assert all(len(ligne["jours"]) == 28 for ligne in solution["planning"])
    for service in SERVICES:
        for jour, besoin in enumerate(besoins[service]):
            assert sum(ligne["jours"][jour] == service for ligne in solution["planning"]) >= besoin
    assert len(saved["context"]["preferences"]) == 1
    assert "infirmiers_reçus=18" in caplog.text
    assert "infirmiers_transmis=18" in caplog.text
    assert "infirmiers_retournés=18" in caplog.text
    assert "jours_retournés=28" in caplog.text
    assert "data-days=\"28\"" in response.get_data(as_text=True)
    assert "Infirmiers</span><strong>18" in response.get_data(as_text=True)
    page_28_rechargee = client.get("/m6/").get_data(as_text=True)
    assert 'data-days="28"' in page_28_rechargee
    assert page_28_rechargee.count('data-person-row') == 18
    assert saved["context"]["couts_services"]["matin"] == 1
    assert saved["context"]["heures_services"]["matin"] == 8
    assert 'name="cout_matin"' in page_28_rechargee and 'value="1.0"' in page_28_rechargee
    assert 'name="heures_matin"' in page_28_rechargee and 'value="8.0"' in page_28_rechargee

    form_7 = {"nb_jours": "7", "period_choice": "7", "limite_temps": "5",
              "preferences_json": "[]", "penalite_preferences": "10",
              "infirmier_id[]": [personne["id"] for personne in personnel],
              "indisponibilites[]": [""] * 18}
    for service in SERVICES:
        for jour in range(28):
            form_7[f"besoin_{service}_{jour}"] = "1" if service == "matin" and jour < 7 else "0"
        form_7[f"cout_{service}"] = "1"
        form_7[f"heures_{service}"] = "8"
    response_7 = client.post("/m6/", data=form_7)
    saved_7 = m6_routes._lire_echanges()["active_plan"]
    assert response_7.status_code == 200
    assert saved_7["context"]["nb_jours"] == 7
    assert [personne["id"] for personne in saved_7["context"]["infirmiers"]] == [p["id"] for p in personnel]
    assert len(saved_7["result"]["solution"]["jours"]) == 7
    assert len(saved_7["result"]["solution"]["planning"]) == 18
    assert 'data-days="7"' in client.get("/m6/").get_data(as_text=True)


def test_echec_de_generation_ne_reaffiche_pas_l_ancien_planning_comme_resultat(monkeypatch, tmp_path):
    client, routes_m6, plan_id, _ = _plan_pour_echange(
        tmp_path, monkeypatch, [(0, "matin"), (1, "soir")], [(0, "matin"), (1, "soir")],
    )
    personnel = routes_m6._lire_echanges()["active_plan"]["context"]["infirmiers"]
    ancienne_generation_id = routes_m6._lire_echanges()["active_plan"]["generation_id"]
    monkeypatch.setattr(routes_m6, "_charger_personnel", lambda: personnel)

    def delai_solveur(data, params):
        raise RuntimeError("Le délai de calcul est atteint.")

    monkeypatch.setattr(routes_m6, "solve", delai_solveur)
    form = {"nb_jours": "28", "limite_temps": "0.1", "preferences_json": "[]",
            "infirmier_id[]": [personne["id"] for personne in personnel],
            "indisponibilites[]": ["" for _ in personnel]}
    for service in SERVICES:
        for day in range(28):
            form[f"besoin_{service}_{day}"] = "0"
        form[f"cout_{service}"] = "1"
        form[f"heures_{service}"] = "8"

    response = client.post("/m6/", data=form)
    page = response.get_data(as_text=True)
    assert response.status_code == 200
    assert "Le délai de calcul est atteint." in page
    assert 'data-result="true"' not in page
    assert 'id="m6-calendar-grid"' not in page
    store = routes_m6._lire_echanges()
    assert store["active_plan"] is None
    assert store["last_successful_generation_id"] == ancienne_generation_id
    assert store["generations"][-1]["status"] == "failed"
    assert store["generations"][-1]["error"] == "Le délai de calcul est atteint."
    assert store["generations"][-1]["generation_id"] != ancienne_generation_id
    assert store["generations"][-2]["plan_id"] == plan_id
    page_apres_rafraichissement = client.get("/m6/").get_data(as_text=True)
    assert 'data-result="false"' in page_apres_rafraichissement
    assert 'id="m6-calendar-grid"' not in page_apres_rafraichissement
    assert "Dernière génération échouée" in page_apres_rafraichissement
    assert "Période de 7 jours" not in page_apres_rafraichissement


def test_generation_plus_ancienne_ne_peut_pas_remplacer_une_demande_plus_recente(tmp_path, monkeypatch):
    _, routes_m6, _, resultat = _plan_pour_echange(
        tmp_path, monkeypatch, [(0, "matin"), (1, "soir")], [(0, "matin"), (1, "soir")],
    )
    contenu = routes_m6._lire_echanges()
    configuration = contenu["active_plan"]["context"]
    premier_id = routes_m6._commencer_generation({"nb_jours": ["7"]})
    second_id = routes_m6._commencer_generation({"nb_jours": ["28"]})

    assert routes_m6._sauvegarder_planning(configuration, resultat, premier_id) is None
    store = routes_m6._lire_echanges()
    assert store["active_plan"] is None
    assert store["generations"][-2]["status"] == "superseded"
    assert store["latest_generation_id"] == second_id

    active_plan_id = routes_m6._sauvegarder_planning(configuration, resultat, second_id)
    store = routes_m6._lire_echanges()
    assert active_plan_id == store["active_plan"]["id"]
    assert store["active_plan"]["generation_id"] == second_id
    assert store["generations"][-1]["status"] == "succeeded"


def test_planning_28_jours_est_rendu_par_semaines_et_absences_par_calendrier(monkeypatch, tmp_path):
    from app import create_app
    from routes import m6_routes

    monkeypatch.setattr(m6_routes, "EXCHANGE_STORE", tmp_path / "m6_exchange_store.json")
    monkeypatch.setattr(m6_routes, "_charger_personnel", lambda: [
        {"id": "I1", "nom": "Test", "prenom": "A", "contrat": "Plein temps",
         "indisponibilites": [], "max_jours_semaine": 5, "max_heures_semaine": 40}
    ])
    jours = ["matin"] * 28
    solution = {"planning": [{"infirmier": "I1", "jours": jours}], "jours": list(range(28)),
                "services": list(SERVICES), "heures_par_infirmier": {"I1": 224},
                "nuits_par_infirmier": {"I1": 0}, "jours_travailles_par_infirmier": {"I1": 28},
                "equite": {"moyenne_heures": 224, "ecart_max_min_heures": 0}}
    monkeypatch.setattr(m6_routes, "solve", lambda data, params: {
        "statut": "optimal", "objectif": 28, "solution": solution, "temps": .01,
    })
    form = {"nb_jours": "28", "limite_temps": "1", "infirmier_id[]": ["I1"],
            "indisponibilites[]": [""], "preferences_json": "[]"}
    for service in SERVICES:
        for day in range(28):
            form[f"besoin_{service}_{day}"] = "1" if service == "matin" else "0"
        form[f"cout_{service}"] = "1"
        form[f"heures_{service}"] = "8"
    page = create_app().test_client().post("/m6/", data=form).get_data(as_text=True)
    assert 'id="m6-result-week-tabs"' in page
    assert 'data-day="27" data-week-index="3"' in page
    assert "Jour 28" in page
    assert 'id="m6-calendar-grid"' in page
    assert "m6-generate-inline" not in page
    assert 'id="m6-submit"' in page
    assert 'id="m6-planning-summary"' in page
    assert "Couverture" in page and "Postes affectés" in page
    assert "Heures planifiées" in page
    assert "Préférences satisfaites" in page
    assert "Répartition des postes" not in page
    assert "Charge par infirmier" not in page
    assert "Détail de l’équipe" not in page
    assert 'id="m6-print"' in page and 'id="m6-csv"' in page
    assert 'id="m6-absence-calendar-dialog"' in page
    assert 'id="m6-absence-affectation"' in page
    assert 'id="m6-absence-calendar-grid"' in page
    assert '"nb_jours": 28' in page


def test_absences_et_remplacements_multiples_restent_distincts_dans_les_quatre_semaines(monkeypatch, tmp_path):
    from app import create_app
    from routes import m6_routes

    monkeypatch.setattr(m6_routes, "EXCHANGE_STORE", tmp_path / "m6_exchange_store.json")
    personnel = [
        {"id": identifiant, "nom": nom, "prenom": prenom, "contrat": "Plein temps",
         "indisponibilites": [], "max_jours_semaine": 5, "max_heures_semaine": 40}
        for identifiant, nom, prenom in (
            ("A", "Alpha", "Aya"), ("B", "Bravo", "Bilel"),
            ("C", "Charlie", "Chloé"), ("D", "Delta", "Dina"),
            ("E", "Echo", "Emma"),
        )
    ]
    monkeypatch.setattr(m6_routes, "_charger_personnel", lambda: personnel)
    jours = list(range(28))
    planning = []
    for identifiant in ("A", "B", "C", "D", "E"):
        affectations = [None] * 28
        if identifiant == "B":
            affectations[0] = "matin"
        if identifiant == "D":
            affectations[14] = "soir"
        planning.append({"infirmier": identifiant, "jours": affectations})
    resultat = {"statut": "optimal", "objectif": 0, "temps": 0.01, "solution": {
        "planning": planning, "jours": jours, "services": list(SERVICES),
        "heures_par_infirmier": {identifiant: 8 for identifiant in ("A", "B", "C", "D", "E")},
        "nuits_par_infirmier": {identifiant: 0 for identifiant in ("A", "B", "C", "D", "E")},
        "jours_travailles_par_infirmier": {identifiant: 1 for identifiant in ("A", "B", "C", "D", "E")},
        "equite": {"moyenne_heures": 8, "ecart_max_min_heures": 0},
    }}
    contexte = {"nb_jours": 28, "nb_infirmiers": 5, "infirmiers": personnel,
                "besoins_min": {service: [0] * 28 for service in SERVICES},
                "couts_services": {service: 1 for service in SERVICES},
                "heures_services": {service: 8 for service in SERVICES}, "preferences": []}
    plan_id = m6_routes._sauvegarder_planning(contexte, resultat)
    store = m6_routes._lire_echanges()
    store["absences"] = [
        {"id": "absence-a", "plan_id": plan_id, "created_at": "2026-12-04T10:00:00+00:00", "infirmier": "A", "infirmier_name": "A – Aya Alpha",
         "jour": 0, "service": "matin", "duree": 8, "reason": "Maladie", "status": "confirmed",
         "replacement_id": "B", "replacement_name": "B – Bilel Bravo",
         "replacement_assignment": {"plan_id": plan_id, "infirmier": "B", "jour": 0, "service": "matin"}},
        {"id": "absence-c", "plan_id": plan_id, "created_at": "2026-12-04T11:00:00+00:00", "infirmier": "C", "infirmier_name": "C – Chloé Charlie",
         "jour": 14, "service": "soir", "duree": 8, "reason": "Absence autorisée", "status": "confirmed",
         "replacement_id": "D", "replacement_name": "D – Dina Delta",
         "replacement_assignment": {"plan_id": plan_id, "infirmier": "D", "jour": 14, "service": "soir"}},
        {"id": "absence-e", "plan_id": plan_id, "created_at": "2026-12-04T12:00:00+00:00", "infirmier": "E", "infirmier_name": "E – Emma Echo",
         "jour": 21, "service": "nuit", "duree": 8, "reason": "Maladie", "status": "declared"},
    ]
    m6_routes._ecrire_echanges(store)

    client = create_app().test_client()
    page = client.get("/m6/").get_data(as_text=True)
    assert page.count('data-result-week="') == 4
    assert 'data-day="21" data-week-index="3"' in page
    assert page.count('class="m6-calendar-slot m6-slot-matin is-replacement"') == 1
    assert page.count('class="m6-calendar-slot m6-slot-soir is-replacement"') == 1
    assert "Remplacement de A – Aya Alpha" in page
    assert "Remplacement de C – Chloé Charlie" in page
    assert "Absence" in page and "Repos" in page
    refreshed = client.get("/m6/").get_data(as_text=True)
    assert "Remplacement de A – Aya Alpha" in refreshed
    assert "Remplacement de C – Chloé Charlie" in refreshed


def test_planning_sauvegarde_est_recharge_dans_le_formulaire(tmp_path, monkeypatch):
    client, routes_m6, plan_id, resultat = _plan_pour_echange(
        tmp_path, monkeypatch, [(0, "matin"), (1, "soir")], [(0, "matin"), (1, "soir")],
    )
    monkeypatch.setattr(routes_m6, "_charger_personnel", lambda: routes_m6._lire_echanges()["active_plan"]["context"]["infirmiers"])
    page = client.get("/m6/").get_data(as_text=True)
    assert 'data-result="false"' in page
    assert 'data-planning-state="generated"' in page
    assert 'data-days="7"' in page
    import re
    assert re.search(r'value="A"[^>]*checked', page)
    assert re.search(r'name="besoin_matin_7" type="number" min="0" value="2"', page)
    assert "Préférences satisfaites" in page
    assert routes_m6._lire_echanges()["active_plan"]["id"] == plan_id


def test_infaisabilite_archive_les_absences_et_desactive_l_ancien_planning(tmp_path, monkeypatch):
    client, routes_m6, plan_id, _ = _plan_pour_echange(
        tmp_path, monkeypatch, [(0, "matin"), (1, "soir")], [(0, "matin"), (1, "soir")],
    )
    _declarer_absence(client, plan_id, "A", 0, "matin")
    monkeypatch.setattr(routes_m6, "_charger_personnel", lambda: routes_m6._lire_echanges()["active_plan"]["context"]["infirmiers"])
    monkeypatch.setattr(routes_m6, "solve", lambda data, params: {
        "statut": "infaisable", "objectif": 0, "solution": {}, "temps": 0.01,
    })
    form = {"nb_jours": "7", "limite_temps": "1", "infirmier_id[]": ["A"],
            "indisponibilites[]": [""]}
    for service in SERVICES:
        for day in range(28):
            form[f"besoin_{service}_{day}"] = "0"
        form[f"cout_{service}"] = "1"
        form[f"heures_{service}"] = "8"
    response = client.post("/m6/", data=form)
    assert response.status_code == 200
    store = routes_m6._lire_echanges()
    assert store["active_plan"] is None
    assert store["absences"][0]["plan_id"] == plan_id
    assert store["absences"][0]["status"] == "declared"
    assert store["generations"][-1]["status"] == "infeasible"
    assert store["generations"][-1]["result"]["statut"] == "infaisable"
    assert "Gestion des absences" not in response.get_data(as_text=True)
    assert "Demande : 0.0 h" in response.get_data(as_text=True)


def test_bouton_nouveau_planning_supprime_ancien_cycle_et_restaure_un_brouillon(tmp_path, monkeypatch):
    from pathlib import Path
    js_source = Path("static/js/m6.js").read_text(encoding="utf-8")
    assert "fetch(form.action" not in js_source
    assert "if(submit?.value==='generation_new'){return}" in js_source
    client, routes_m6, old_plan_id, _ = _plan_pour_echange(
        tmp_path, monkeypatch, [(0, "matin"), (1, "soir")], [(0, "matin"), (1, "soir")],
    )
    personnel = routes_m6._lire_echanges()["active_plan"]["context"]["infirmiers"]
    monkeypatch.setattr(routes_m6, "_charger_personnel", lambda: personnel)
    _declarer_absence(client, old_plan_id, "A", 0, "matin", "Maladie")
    absence_id = routes_m6._lire_echanges()["absences"][0]["id"]
    _chercher_remplacants(client, absence_id)
    assert client.post("/m6/", data={
        "action": "absence_confirm", "absence_id": absence_id,
        "candidat_id": "B", "plan_id": old_plan_id,
    }).status_code == 302
    old_generation = routes_m6._lire_echanges()["active_plan"]["generation_id"]

    reset_form = {"action": "generation_new", "nb_jours": "7", "period_choice": "7",
                  "limite_temps": "5", "preferences_json": "[]",
                  "penalite_preferences": "10", "infirmier_id[]": ["A", "B"],
                  "indisponibilites[]": ["", ""]}
    for service in SERVICES:
        for day in range(28):
            reset_form[f"besoin_{service}_{day}"] = "1" if (day, service) in {
                (0, "matin"), (1, "soir")} else "0"
        reset_form[f"cout_{service}"] = "1"
        reset_form[f"heures_{service}"] = "8"
    reset = client.post("/m6/", data=reset_form)
    assert reset.status_code == 302
    assert reset.headers["Location"].endswith("#m6-first-step")
    store = routes_m6._lire_echanges()
    assert store["active_plan"] is None
    assert store["requests"] == []
    assert store["absences"] == []
    assert store["generations"] == []
    assert store["latest_generation_id"] is None
    assert store["last_successful_generation_id"] is None
    assert store["last_generation_id"] is None
    reset_page = client.get("/m6/").get_data(as_text=True)
    assert 'data-planning-state="not_generated"' in reset_page
    assert old_generation[:8] not in reset_page
    assert ("G"+chr(233)+"n"+chr(233)+"rer le planning") in reset_page
    assert ("G"+chr(233)+"n"+chr(233)+"rer un nouveau planning") not in reset_page
    assert 'value="28"' in reset_page

    reset_form.pop("action")
    reset_form["infirmier_id[]"] = ["B"]
    reset_form["indisponibilites[]"] = [""]
    reset_form["nb_jours"] = "28"
    reset_form["period_choice"] = "28"
    for service in SERVICES:
        for day in range(28):
            reset_form[f"besoin_{service}_{day}"] = "1" if (day, service) == (27, "nuit") else "0"
    generated = client.post("/m6/", data=reset_form)
    assert generated.status_code == 200
    store = routes_m6._lire_echanges()
    plan = store["active_plan"]
    assert plan["generation_id"] != old_generation
    assert len(plan["result"]["solution"]["jours"]) == 28
    assert [personne["id"] for personne in plan["context"]["infirmiers"]] == ["B"]
    assert all(row["jours"][0] is None and row["jours"][1] is None
               for row in plan["result"]["solution"]["planning"])
    assert sum(service is not None for row in plan["result"]["solution"]["planning"]
               for service in row["jours"]) == 1
    assert sum(service == "nuit" for row in plan["result"]["solution"]["planning"]
               for service in row["jours"]) == 1
    assert store["absences"] == []
    result_page = generated.get_data(as_text=True)
    assert "m6-replacement-flag" not in result_page
    assert 'data-planning-state="generated"' in result_page
    assert 'name="action" value="generation_new"' in result_page
    assert 'type="submit"' in result_page[result_page.index('id="m6-submit"')-100:result_page.index('id="m6-submit"')]
    assert 'data-action="generation_new"' in result_page
    assert ("G"+chr(233)+"n"+chr(233)+"rer un nouveau planning") in result_page
    assert ("G"+chr(233)+"n"+chr(233)+"rer le planning") not in result_page
    refreshed = client.get("/m6/").get_data(as_text=True)
    assert 'data-planning-state="generated"' in refreshed
    assert old_generation[:8] not in refreshed


def test_reinitialisation_cycle_retourne_la_cause_backend_et_la_journalise(tmp_path, monkeypatch, caplog):
    from app import create_app
    from routes import m6_routes

    monkeypatch.setattr(m6_routes, "EXCHANGE_STORE", tmp_path / "m6_exchange_store.json")
    def echec_stockage(_configuration):
        raise OSError("stockage M6 indisponible")
    monkeypatch.setattr(m6_routes, "_reinitialiser_cycle", echec_stockage)
    response = create_app().test_client().post("/m6/", data={
        "action": "generation_new", "nb_jours": "7", "preferences_json": "[]",
    })
    assert response.status_code == 500
    assert response.json["error"] == "cycle_reset_failed"
    assert response.json["message"] == "stockage M6 indisponible"
    assert "[M6]" in caplog.text and "stockage M6 indisponible" in caplog.text
