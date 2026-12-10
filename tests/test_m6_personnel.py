"""Tests du modèle et de l'interface Flask du module M6."""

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


def test_route_affiche_formulaire_et_transmet_les_parametres(monkeypatch):
    pytest.importorskip("flask")
    from app import create_app
    from routes import m6_routes

    app = create_app()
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
    assert "Demandes et historique des échanges" in page.get_data(as_text=True)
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
    assert _declarer_absence(client, plan_id, "A", 0, "matin", "Maladie").status_code == 302
    store = routes_m6._lire_echanges()
    absence = store["absences"][0]
    assert absence["status"] == "declared"
    assert absence["reason"] == "Maladie"
    assert store["active_plan"]["result"]["solution"]["planning"] == before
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
    assert _chercher_remplacants(client, absence_id).status_code == 302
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
    assert "d\u00e9j\u00e0 une affectation" in candidat["reason"]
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
    assert next(c for c in candidats if c["id"] == "B")["reason"] == "D\u00e9passe le maximum d'heures contractuelles cette semaine."

    client, routes_m6, plan_id, _ = _plan_pour_echange(
        tmp_path, monkeypatch, [(1, "matin"), (0, "nuit")], [(1, "matin"), (0, "nuit")],
    )
    _declarer_absence(client, plan_id, "A", 1, "matin")
    absence_id = routes_m6._lire_echanges()["absences"][-1]["id"]
    _chercher_remplacants(client, absence_id)
    candidats = routes_m6._lire_echanges()["absences"][-1]["candidates"]
    assert "repos obligatoire apr\u00e8s une nuit" in next(c for c in candidats if c["id"] == "B")["reason"]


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
    store = routes_m6._lire_echanges()
    absence = store["absences"][0]
    assert absence["status"] == "confirmed"
    assert absence["replacement_id"] == "B"
    assert absence["reason"] == "Maladie"
    assert store["active_plan"]["id"] != plan_id
    solution = store["active_plan"]["result"]["solution"]
    planning = {line["infirmier"]: line["jours"] for line in solution["planning"]}
    assert planning["A"][0] is None and planning["B"][0] == "matin"
    assert solution["heures_par_infirmier"]["B"] == 16.0
    assert solution["nuits_par_infirmier"] == original["solution"]["nuits_par_infirmier"]
    assert routes_m6._lire_echanges()["absences"][0]["events"][-1]["status"] == "confirmed"
    assert "Bilel Bravo" in client.get("/m6/").get_data(as_text=True)


def test_annulation_absence_conserve_historique_sans_changer_planning(tmp_path, monkeypatch):
    client, routes_m6, plan_id, _ = _plan_pour_echange(
        tmp_path, monkeypatch, [(0, "matin"), (1, "soir")], [(0, "matin"), (1, "soir")],
    )
    before = routes_m6._lire_echanges()["active_plan"]["result"]["solution"]["planning"]
    _declarer_absence(client, plan_id, "A", 0, "matin")
    absence_id = routes_m6._lire_echanges()["absences"][0]["id"]
    assert client.post("/m6/", data={"action": "absence_cancel", "absence_id": absence_id}).status_code == 302
    store = routes_m6._lire_echanges()
    assert store["absences"][0]["status"] == "cancelled"
    assert store["absences"][0]["events"][-1]["status"] == "cancelled"
    assert store["active_plan"]["result"]["solution"]["planning"] == before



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


def test_m6_commence_sur_configuration_meme_avec_plan_sauvegarde(tmp_path, monkeypatch):
    client, routes_m6, _, _ = _plan_pour_echange(
        tmp_path, monkeypatch, [(0, "matin"), (1, "soir")], [(0, "matin"), (1, "soir")],
    )

    page_get = client.get("/m6/").get_data(as_text=True)
    assert 'data-result="false"' in page_get

    page_echange = client.get("/m6/?echange=created").get_data(as_text=True)
    assert 'data-result="true"' in page_echange

    page_absence = client.get("/m6/?absence=abs-1").get_data(as_text=True)
    assert 'data-result="true"' in page_absence

    monkeypatch.setattr(
        routes_m6,
        "_charger_personnel",
        lambda: [
            {"id": "A", "nom": "Alpha", "prenom": "Aya", "contrat": "Plein temps",
             "max_jours_semaine": 5, "max_heures_semaine": 40, "indisponibilites": []},
            {"id": "B", "nom": "Bravo", "prenom": "Bilel", "contrat": "Temps partiel",
             "max_jours_semaine": 5, "max_heures_semaine": 40, "indisponibilites": []},
        ],
    )
    donnees_post = {
        "nb_jours": "7",
        "infirmier_id[]": ["A", "B"],
        "indisponibilites[]": ["", ""],
        "cout_matin": "1",
        "cout_soir": "1.15",
        "cout_nuit": "1.5",
        "heures_matin": "8",
        "heures_soir": "8",
        "heures_nuit": "8",
        "limite_temps": "5",
        "penalite_preferences": "10",
        "preferences_json": "[]",
    }
    for j in range(7):
        donnees_post[f"besoin_matin_{j}"] = "1" if j == 0 else "0"
        donnees_post[f"besoin_soir_{j}"] = "0"
        donnees_post[f"besoin_nuit_{j}"] = "0"

    page_post = client.post("/m6/", data=donnees_post).get_data(as_text=True)
    assert 'data-result="true"' in page_post
