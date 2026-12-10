"""Tests unitaires pour le module M7 (affectation des patients aux lits)."""

from io import BytesIO

import pytest

pytest.importorskip("gurobipy")

from app import create_app
from modules.m7_lits import solve


def _data():
    return {
        "patients": [
            {
                "id": "P1",
                "service_requis": "cardiologie",
                "sexe": "F",
                "isolement": False,
            },
            {
                "id": "P2",
                "service_requis": "cardiologie",
                "sexe": "F",
                "isolement": False,
            },
        ],
        "lits": [
            {
                "id": "L1",
                "service": "cardiologie",
                "sexe": "F",
                "isolement": False,
            }
        ],
    }


def test_m7_minimizes_waiting_then_assignment_cost():
    data = _data()
    data["couts_affectation"] = {
        "P1": {"L1": 1},
        "P2": {"L1": 10},
    }

    result = solve(data, params={})

    assert result["statut"] == "optimal"
    assert result["objectif"] == pytest.approx(1)
    assert result["solution"]["affectations"] == {"P1": "L1"}
    assert result["solution"]["liste_attente"] == ["P2"]
    assert result["solution"]["taux_occupation"]["cardiologie|1"] == pytest.approx(1)
    comparison = result["solution"]["comparaison_scipy"]
    assert comparison["objectif"] == pytest.approx(result["objectif"])
    assert comparison["liste_attente"] == ["P2"]
    assert comparison["temps"] >= 0
    assert comparison["contraintes_prises_en_compte"]


def test_m7_prevents_mixed_gender_in_the_same_room():
    data = {
        "patients": [
            {"id": "P-M", "service": "cardiologie", "gender": "M"},
            {"id": "P-F", "service": "cardiologie", "gender": "F"},
        ],
        "lits": [
            {"id": "L1", "service": "cardiologie", "room_id": "R1"},
            {"id": "L2", "service": "cardiologie", "room_id": "R1"},
        ],
        "capacite_chambres": {"R1": 2},
    }

    result = solve(data, params={"horizon_jours": 1})

    assert len(result["solution"]["affectations"]) == 1
    assert len(result["solution"]["liste_attente"]) == 1


def test_m7_hungarian_comparison_is_always_static_reference():
    data = {
        "patients": [
            {
                "id": "P1",
                "service": "cardiologie",
                "arrival_day": 1,
                "stay_duration": 2,
                "max_wait": 1,
            }
        ],
        "lits": [{"id": "L1", "service": "cardiologie"}],
    }

    result = solve(data, params={"horizon_jours": 3})

    comparison = result["solution"]["comparaison_scipy"]
    assert comparison["libelle"] == "Méthode Hongroise (statique 1j)"
    assert comparison["affectations"] == {"P1": "L1"}
    assert comparison["temps"] >= 0


def test_m7_isolation_blocks_other_beds_in_occupancy_indicators():
    data = {
        "patients": [
            {
                "id": "P-ISO",
                "service": "infectiologie",
                "isolation_required": True,
            }
        ],
        "lits": [
            {
                "id": "L-ISO",
                "service": "infectiologie",
                "room_id": "R1",
                "isolation": True,
            },
            {
                "id": "L-NORMAL",
                "service": "infectiologie",
                "room_id": "R1",
            },
        ],
        "capacite_chambres": {"R1": 2},
    }

    result = solve(data, params={"horizon_jours": 1})
    solution = result["solution"]

    assert solution["occupation_par_service_jour"]["infectiologie|1"] == 2
    assert solution["lits_bloques_isolement_par_service_jour"]["infectiologie|1"] == 1
    assert solution["lits_libres_par_service_jour"]["infectiologie|1"] == 0
    assert solution["taux_occupation"]["infectiologie|1"] == pytest.approx(1)


def test_m7_respects_compatibility_and_unavailable_beds():
    data = _data()
    data["lits"].append(
        {
            "id": "L2",
            "service": "cardiologie",
            "sexe": "F",
            "isolement": True,
        }
    )
    data["compatibilites"] = {
        "P1": {"L1": False, "L2": True},
        "P2": {"L1": True, "L2": False},
    }

    result = solve(data, params={"lits_indisponibles": ["L1"]})

    assert result["solution"]["affectations"] == {"P1": "L2"}
    assert result["solution"]["liste_attente"] == ["P2"]


def test_m7_rejects_unknown_unavailable_bed():
    with pytest.raises(ValueError, match="Lits indisponibles inconnus"):
        solve(_data(), params={"lits_indisponibles": ["L999"]})


def test_m7_rejects_duplicate_patient_ids():
    data = _data()
    data["patients"][1]["id"] = "P1"

    with pytest.raises(ValueError, match="identifiants des patients"):
        solve(data, params={})


def test_m7_page_accepts_simple_form():
    client = create_app().test_client()

    response = client.post(
        "/m7/resultats",
        data={
            "mode": "manual",
            "patient_id": ["P1"],
            "patient_service": ["cardiologie"],
            "patient_urgency": ["3"],
            "patient_gender": ["F"],
            "patient_isolation": ["false"],
            "patient_stay": ["2"],
            "patient_arrival": ["1"],
            "patient_wait": ["1"],
            "patient_care_level": ["1"],
            "patient_care_hours": ["1"],
            "patient_equipment": [""],
            "bed_id": ["L1"],
            "bed_hospital_id": ["H1"],
            "bed_service": ["cardiologie"],
            "bed_room_id": ["R1"],
            "bed_isolation": ["false"],
            "bed_equipment": [""],
            "bed_care_level": ["2"],
            "bed_available": ["true"],
            "bed_occupied": ["false"],
            "bed_unavailable_days": [""],
            "bed_cost": ["0"],
            "horizon_jours": ["3"],
            "fermetures_lits": [""],
            "capacite_chambres": ['{"R1":1}'],
            "capacite_soins": [""],
            "capacite_equipements": [""],
        },
    )

    assert response.status_code == 200
    assert "P1".encode() in response.data
    assert "L1".encode() in response.data
    assert b"Calendrier de Planification" in response.data


def test_m7_input_page_has_two_numbered_tabs():
    client = create_app().test_client()

    # Page 1 (/m7/) displays hospital visualization & editor; Page 2 (/m7/affectation) has Urgent/Planning + 2 numbered tabs
    page1 = client.get("/m7/")
    assert page1.status_code == 200
    assert b"/m7/affectation" in page1.data

    response = client.get("/m7/affectation")
    assert response.status_code == 200
    assert b"Affectation Urgente" in response.data
    assert b"Planification G\xc3\xa9n\xc3\xa9rale" in response.data
    assert b"1. Saisie manuelle" in response.data
    assert b"2. Import CSV / JSON" in response.data
    assert b"role=\"tablist\"" in response.data


def test_m7_results_get_returns_to_input_page():
    client = create_app().test_client()

    response = client.get("/m7/resultats")

    assert response.status_code == 302
    assert response.headers["Location"].endswith("/m7/")


def test_m7_dynamic_model_respects_length_of_stay_and_bed_closure():
    data = {
        "patients": [
            {
                "id": "P1",
                "service": "cardiologie",
                "urgency": 5,
                "arrival_day": 1,
                "stay_duration": 2,
                "max_wait": 2,
            },
            {
                "id": "P2",
                "service": "cardiologie",
                "urgency": 1,
                "arrival_day": 1,
                "stay_duration": 1,
                "max_wait": 3,
            },
        ],
        "lits": [
            {
                "id": "L1",
                "service": "cardiologie",
                "available": True,
                "assignment_cost": 0,
            }
        ],
    }

    result = solve(
        data,
        params={"horizon_jours": 4, "fermetures_lits": {"L1": [1]}},
    )

    assert result["solution"]["dates_admission"] == {"P1": 2, "P2": 4}
    assert result["solution"]["occupation_par_service_jour"]["cardiologie|2"] == 1
    assert result["solution"]["occupation_par_service_jour"]["cardiologie|3"] == 1
    assert result["solution"]["occupation_par_service_jour"]["cardiologie|4"] == 1


def test_m7_urgency_has_priority_over_assignment_cost():
    data = {
        "patients": [
            {
                "id": "urgent",
                "service": "urgences",
                "urgency": 10,
                "arrival_day": 1,
                "stay_duration": 1,
                "max_wait": 0,
            },
            {
                "id": "normal",
                "service": "urgences",
                "urgency": 1,
                "arrival_day": 1,
                "stay_duration": 1,
                "max_wait": 0,
            },
        ],
        "lits": [
            {
                "id": "L1",
                "service": "urgences",
                "available": True,
                "assignment_cost": 100,
            }
        ],
    }

    result = solve(data, params={"horizon_jours": 1})

    assert result["solution"]["affectations"] == {"urgent": "L1"}
    assert result["solution"]["liste_attente"] == ["normal"]


def test_m7_isolation_patient_uses_room_as_single_occupancy():
    data = {
        "patients": [
            {
                "id": "P-ISO",
                "service": "infectiologie",
                "urgency": 5,
                "arrival_day": 1,
                "stay_duration": 1,
                "max_wait": 1,
                "isolation_required": True,
            },
            {
                "id": "P-NORMAL",
                "service": "infectiologie",
                "urgency": 1,
                "arrival_day": 1,
                "stay_duration": 1,
                "max_wait": 1,
            },
        ],
        "lits": [
            {
                "id": "L-ISO",
                "service": "infectiologie",
                "room_id": "R1",
                "isolation": True,
            },
            {
                "id": "L-NORMAL",
                "service": "infectiologie",
                "room_id": "R1",
                "isolation": False,
            },
        ],
        "capacite_chambres": {"R1": 2},
    }

    result = solve(data, params={"horizon_jours": 2})

    admissions = result["solution"]["dates_admission"]
    assert set(admissions) == {"P-ISO", "P-NORMAL"}
    assert admissions["P-ISO"] != admissions["P-NORMAL"]


def test_m7_staff_capacity_can_leave_patient_waiting():
    data = {
        "patients": [
            {
                "id": "P1",
                "service": "cardiologie",
                "daily_care_hours": 4,
                "arrival_day": 1,
                "stay_duration": 1,
            }
        ],
        "lits": [{"id": "L1", "service": "cardiologie"}],
        "capacite_soins": {"cardiologie": {"1": 2}},
    }

    result = solve(data, params={"horizon_jours": 1})

    assert result["solution"]["affectations"] == {}
    assert result["solution"]["liste_attente"] == ["P1"]
    assert "Quota d'heures de soins infirmiers dépassé" in result["solution"][
        "motifs_attente"
    ]["P1"]


def test_m7_waiting_reason_explains_missing_required_equipment():
    data = {
        "patients": [
            {
                "id": "P1",
                "service": "cardiologie",
                "required_equipment": ["respirateur"],
            }
        ],
        "lits": [{"id": "L1", "service": "cardiologie", "equipment": []}],
    }

    result = solve(data, params={"horizon_jours": 1})

    assert result["solution"]["motifs_attente"]["P1"] == (
        "Niveau de soins ou équipement (respirateur) insuffisant"
    )


def test_m7_cleaning_blocks_bed_without_counting_patient_as_hospitalized():
    data = {
        "patients": [
            {
                "id": "P1",
                "service": "cardiologie",
                "arrival_day": 1,
                "stay_duration": 1,
                "max_wait": 0,
            }
        ],
        "lits": [
            {
                "id": "L1",
                "service": "cardiologie",
                "cleaning_days": 1,
            }
        ],
    }

    result = solve(data, params={"horizon_jours": 2})

    assert result["solution"]["occupation_par_service_jour"]["cardiologie|2"] == 1
    assert result["solution"]["patients_hospitalises_service_jour"]["cardiologie|2"] == 0


def test_m7_page_accepts_json_file():
    client = create_app().test_client()
    json_content = (
        b'{"patients":[{"id":"P1","service_requis":"cardiologie","sexe":"F",'
        b'"isolement":false}],"lits":[{"id":"L1","service":"cardiologie",'
        b'"sexe":"F","isolement":false}]}'
    )

    response = client.post(
        "/m7/resultats",
        data={
            "mode": "upload",
            "data_file": (BytesIO(json_content), "instance.json"),
            "lits_indisponibles": "",
        },
        content_type="multipart/form-data",
    )

    assert response.status_code == 200
    assert "P1".encode() in response.data
    assert "L1".encode() in response.data


def test_m7_results_page_displays_waiting_reason():
    client = create_app().test_client()
    json_content = (
        b'{"patients":[{"id":"P1","service":"cardiologie",'
        b'"required_equipment":["respirateur"]}],'
        b'"lits":[{"id":"L1","service":"cardiologie","equipment":[]}]}'
    )

    response = client.post(
        "/m7/resultats",
        data={
            "mode": "upload",
            "data_file": (BytesIO(json_content), "instance.json"),
            "lits_indisponibles": "",
        },
        content_type="multipart/form-data",
    )

    assert response.status_code == 200
    assert "Motif du non-placement".encode() in response.data
    assert "Niveau de soins ou équipement (respirateur) insuffisant".encode() in response.data


def test_m7_page_accepts_csv_file():
    client = create_app().test_client()
    csv_content = (
        b"type,id,service,sexe,isolement,hopital_id,couts_affectation\n"
        b'patient,P1,cardiologie,F,false,,"{""L1"":5}"\n'
        b"lit,L1,cardiologie,F,false,H1,\n"
    )

    response = client.post(
        "/m7/resultats",
        data={
            "mode": "upload",
            "data_file": (BytesIO(csv_content), "instance.csv"),
            "lits_indisponibles": "",
        },
        content_type="multipart/form-data",
    )

    assert response.status_code == 200
    assert "P1".encode() in response.data
    assert "L1".encode() in response.data
    assert "5.00".encode() in response.data


def test_m7_saved_hospital_blocks_and_emergency_assignment(tmp_path, monkeypatch):
    import copy
    import routes.m7_routes as m7_routes

    temp_saved = tmp_path / "m7_hopital_saved.json"
    monkeypatch.setattr(m7_routes, "SAVED_HOSPITAL_PATH", temp_saved)
    m7_routes.save_hospital_state(copy.deepcopy(m7_routes.DEFAULT_SAVED_HOSPITAL))

    client = create_app().test_client()
    # 1. Vérifier la Page 1 (/m7/ : KPIs, Vigilance, Services) et la page dédiée (/m7/hopital-plan : Plan & Config)
    dash_page = client.get("/m7/")
    assert dash_page.status_code == 200
    assert "Visualiser l'Hôpital".encode() in dash_page.data
    assert b"/m7/hopital-plan" in dash_page.data
    assert "Occupation par Service Médical".encode() in dash_page.data
    assert "Comparatif des Services & Capacités".encode() in dash_page.data
    assert "État de vigilance & Alertes".encode() in dash_page.data
    assert b'id="m7-hospital-floor"' not in dash_page.data

    plan_page = client.get("/m7/hopital-plan")
    assert plan_page.status_code == 200
    assert "Bloc A".encode() in plan_page.data
    assert "Bloc B".encode() in plan_page.data
    assert "Bloc C".encode() in plan_page.data
    assert b"L-REA-02" in plan_page.data
    assert b'id="m7-open-hospital-editor"' in plan_page.data
    assert b'<dialog class="m7-editor-dialog" id="m7-hospital-editor-modal"' in plan_page.data
    assert b'id="m7-close-hospital-editor"' in plan_page.data
    assert plan_page.data.index(b'<dialog class="m7-editor-dialog"') < plan_page.data.index(
        b'id="m7-hospital-editor"'
    ) < plan_page.data.index(b"</dialog>")

    # 2. Affecter un patient en urgence en se basant sur les données sauvegardées
    urg_resp = client.post(
        "/m7/urgence",
        data={
            "urg_id": "URG-TEST-99",
            "urg_nom": "M. Test Urgence",
            "urg_service": "reanimation",
            "urg_urgency": "10",
            "urg_gender": "M",
            "urg_isolation": "true",
            "urg_care_level": "3",
            "urg_stay": "3",
            "urg_equipment": "monitor,respirator",
            "urg_preferred_bed": "",
            "urg_save_state": "true",
        },
    )
    assert urg_resp.status_code == 200
    assert b"URG-TEST-99" in urg_resp.data
    assert b"L-REA-02" in urg_resp.data

    # 3. Vérifier que le lit L-REA-02 est désormais marqué occupé dans Saved Data
    state = m7_routes.load_saved_hospital()
    bed_rea2 = next(b for b in state["lits"] if b["id"] == "L-REA-02")
    assert bed_rea2["occupied"] is True
    assert "M. Test Urgence" in bed_rea2["occupant_name"]

    # 4. Libérer le lit en 1 clic
    free_resp = client.post(
        "/m7/hopital/lit-etat",
        data={"bed_id": "L-REA-02", "new_status": "free"},
    )
    assert free_resp.status_code == 200
    state_after = m7_routes.load_saved_hospital()
    assert next(b for b in state_after["lits"] if b["id"] == "L-REA-02")["occupied"] is False


def test_m7_supports_pinned_bed_and_arbitrary_horizon():
    data = {
        "patients": [
            {
                "id": "P-VIP",
                "service": "cardiologie",
                "arrival_day": 1,
                "stay_duration": 4,
                "max_wait": 2,
                "preferred_bed": "L2",
            },
            {
                "id": "P-2",
                "service": "cardiologie",
                "arrival_day": 5,
                "stay_duration": 5,
                "max_wait": 3,
            },
        ],
        "lits": [
            {"id": "L1", "service": "cardiologie", "assignment_cost": 1},
            {"id": "L2", "service": "cardiologie", "assignment_cost": 25},
        ],
    }

    result = solve(data, params={"horizon_jours": 14})
    assert result["statut"] == "optimal"
    assert result["solution"]["affectations"]["P-VIP"] == "L2"
    assert result["solution"]["affectations"]["P-2"] == "L1"


def test_m7_add_bed_to_saved_hospital_and_what_if_crisis(tmp_path, monkeypatch):
    import json
    import routes.m7_routes as m7_routes

    temp_saved = tmp_path / "m7_hopital_saved.json"
    monkeypatch.setattr(m7_routes, "SAVED_HOSPITAL_PATH", temp_saved)
    client = create_app().test_client()

    # 1. Ajout d'un nouveau lit dans le Bloc A sauvegardé
    add_resp = client.post(
        "/m7/hopital/ajouter-lit",
        data={
            "new_bed_bloc": "BLOC-A",
            "new_bed_service": "cardiologie",
            "new_bed_id": "L-CAR-99",
            "new_bed_room": "CH-A199",
            "new_bed_care_level": "3",
            "new_bed_isolation": "true",
            "new_bed_equipment": "monitor,oxygen",
        },
    )
    assert add_resp.status_code == 200
    assert b"L-CAR-99" in add_resp.data

    # 2. Simulation de crise What-If (urgence vitale + panne de lit + pénurie M6)
    scenario_state = {
        "data": m7_routes.EXAMPLE_DATA,
        "horizon": 5,
        "fermetures_lits": {},
        "non_mixite_chambres": True,
        "preset": "normal",
    }
    for crisis_type in ("urgence_vitale", "panne_lit", "penurie_soins"):
        resp = client.post(
            "/m7/simuler-crise",
            data={
                "scenario_state_json": json.dumps(scenario_state),
                "crisis_type": crisis_type,
                "crisis_service": "cardiologie",
                "crisis_bed_id": "L001",
            },
        )
        assert resp.status_code == 200
        assert "Impact mesuré".encode() in resp.data
        assert b"plotly" in resp.data.lower()


def test_m7_digital_twin_map_and_live_optimize_api(tmp_path, monkeypatch):
    import copy
    import routes.m7_routes as m7_routes

    temp_saved = tmp_path / "m7_hopital_saved.json"
    monkeypatch.setattr(m7_routes, "SAVED_HOSPITAL_PATH", temp_saved)
    m7_routes.save_hospital_state(copy.deepcopy(m7_routes.DEFAULT_SAVED_HOSPITAL))
    client = create_app().test_client()

    # 1. Page 1 (/m7/) loads KPIs & analytics; /m7/hopital-plan loads full-width interactive floor plan without Smart Bed Finder
    dash_page = client.get("/m7/")
    assert dash_page.status_code == 200
    assert b"hospital-map.css" in dash_page.data
    assert b"hospital-map.js" in dash_page.data
    assert b"kpi-total-beds" in dash_page.data
    assert b"/m7/hopital-plan" in dash_page.data

    page = client.get("/m7/hopital-plan")
    assert page.status_code == 200
    assert b"hospital-map.css" in page.data
    assert b"hospital-map.js" in page.data
    assert b"m7-hospital-floor" in page.data
    assert b"m7-context-drawer" in page.data
    assert b"Smart Bed Finder" not in page.data

    # 2. Static assets are served properly
    css_resp = client.get("/static/css/hospital-map.css")
    js_resp = client.get("/static/js/hospital-map.js")
    assert css_resp.status_code == 200 and b".m7-hospital-map" in css_resp.data
    assert js_resp.status_code == 200 and b"selectDepartment" in js_resp.data

    # 3. Synchronized hospital state API starts with 0 fake waiting patients
    state_resp = client.get("/m7/api/hospital-state")
    assert state_resp.status_code == 200
    state_json = state_resp.get_json()
    assert state_json["ok"] is True
    assert state_json["state"]["patients_attente_urgences"] == []
    services = {b["service"] for b in state_json["state"]["lits"]}
    assert {"cardiologie", "reanimation", "urgences", "chirurgie", "pediatrie"}.issubset(services)

    # 4. Unallocated emergency admission automatically enters the hospital waiting list with its reason
    unplaced = client.post(
        "/m7/urgence",
        data={
            "urg_id": "URG-WAIT-1",
            "urg_nom": "Mme Attente",
            "urg_service": "infectiologie",
            "urg_urgency": "10",
            "urg_gender": "F",
            "urg_isolation": "true",
            "urg_care_level": "3",
            "urg_stay": "2",
            "urg_equipment": "ecmo_specifique",
            "urg_save_state": "true",
        },
    )
    assert unplaced.status_code == 200
    state_after_wait = m7_routes.load_saved_hospital()
    assert len(state_after_wait["patients_attente_urgences"]) == 1
    assert state_after_wait["patients_attente_urgences"][0]["id"] == "URG-WAIT-1"
    assert "ecmo_specifique" in state_after_wait["patients_attente_urgences"][0]["motif_attente"]

    # Equip a bed with ecmo_specifique so Gurobi live optimization can now allocate URG-WAIT-1!
    client.post(
        "/m7/hopital/modifier-lit",
        data={"bed_id": "L-INF-02", "equipment": "monitor,oxygen,respirator,ecmo_specifique"},
    )
    opt_resp = client.post("/m7/api/optimize", json={"horizon_jours": 5, "commit": True})
    assert opt_resp.status_code == 200
    opt_json = opt_resp.get_json()
    assert opt_json["ok"] is True
    assert opt_json["result"]["statut"] == "optimal"
    assert opt_json["before_after"]["after"]["new_assignments"] == 1
    assert opt_json["state"]["patients_attente_urgences"] == []

    # 5. Page 1 Hospital CRUD: Add a new Block with 2 auto-created beds, edit a bed, and delete a block
    add_bloc = client.post(
        "/m7/hopital/ajouter-bloc",
        data={
            "bloc_id": "BLOC-E",
            "bloc_nom": "Bloc E — Neurologie",
            "bloc_couleur": "#0284c7",
            "bloc_services": "neurologie",
            "bloc_description": "Unité neuro-vasculaire",
            "bloc_nb_lits_init": "2",
        },
    )
    assert add_bloc.status_code == 200
    assert b"Bloc E" in add_bloc.data
    assert b"L-NEU-01" in add_bloc.data

    edit_bed = client.post(
        "/m7/hopital/modifier-lit",
        data={
            "bed_id": "L-NEU-01",
            "room_id": "CH-E99",
            "care_level": "3",
            "isolation": "true",
            "equipment": "monitor,respirator",
            "assignment_cost": "14",
        },
    )
    assert edit_bed.status_code == 200
    assert b"CH-E99" in edit_bed.data

    del_bloc = client.post("/m7/hopital/supprimer-bloc", data={"bloc_id": "BLOC-E"})
    assert del_bloc.status_code == 200
    assert b"L-NEU-01" not in m7_routes.SAVED_HOSPITAL_PATH.read_bytes()


def test_m7_hospital_manual_entry_and_json_csv_import(tmp_path, monkeypatch):
    from io import BytesIO
    import json
    import routes.m7_routes as m7_routes

    temp_saved = tmp_path / "m7_hopital_saved.json"
    monkeypatch.setattr(m7_routes, "SAVED_HOSPITAL_PATH", temp_saved)
    client = create_app().test_client()

    # 1. Fresh production start has 0 hold/default data; 4-step wizard & format hints are exposed
    fresh_state = m7_routes.load_saved_hospital()
    assert fresh_state["nom_etablissement"] == ""
    assert fresh_state["blocs"] == []
    assert fresh_state["lits"] == []

    plan_page = client.get("/m7/hopital-plan")
    assert plan_page.status_code == 200
    assert b'id="m7-wiz-step-1"' in plan_page.data
    assert b'id="m7-wiz-step-2"' in plan_page.data
    assert b'id="m7-wiz-step-3"' in plan_page.data
    assert b'id="m7-wiz-step-4"' in plan_page.data
    assert b'<select id="new-bed-service-select" name="new_bed_service"' in plan_page.data
    assert "Précédent".encode() in plan_page.data
    assert "Suivant".encode() in plan_page.data
    assert "Forme attendue d'un fichier CSV".encode() in plan_page.data
    assert "Forme attendue d'un fichier JSON".encode() in plan_page.data
    assert client.get("/m7/hopital/modele.csv").status_code == 200
    assert client.get("/m7/hopital/modele.json").status_code == 200

    # 2. Saisie étape par étape via le wizard (avec <select name="m_bed_service_bloc">)
    manual_resp = client.post(
        "/m7/hopital/saisie-manuelle",
        data={
            "manual_hospital_name": "CHU Test Manuel",
            "manual_save_mode": "replace",
            "m_bloc_id": ["BLOC-1"],
            "m_bloc_nom": ["Bloc A"],
            "m_bloc_couleur": ["#0284c7"],
            "m_bloc_desc": ["Pôle coeur"],
            "m_bloc_services": ["cardiologie"],
            "m_bed_service_bloc": ["cardiologie||Bloc A", "cardiologie||Bloc A"],
            "m_bed_id": ["L-MAN-01", "L-MAN-02"],
            "m_bed_room": ["CH-10", "CH-11"],
            "m_bed_care": ["2", "3"],
            "m_bed_iso": ["false", "true"],
            "m_bed_eq": ["monitor", "monitor,oxygen"],
            "m_bed_status": ["libre", "occupe"],
            "m_bed_cost": ["7", "11"],
        },
    )
    assert manual_resp.status_code == 200
    saved_manual = m7_routes.load_saved_hospital()
    assert saved_manual["nom_etablissement"] == "CHU Test Manuel"
    assert [b["id"] for b in saved_manual["lits"]] == ["L-MAN-01", "L-MAN-02"]
    assert saved_manual["lits"][0]["bloc"] == "Bloc A"
    assert saved_manual["lits"][1]["occupied"] is True

    # 3. Vider l'hôpital : revient à un état 100% vierge
    clear_resp = client.post("/m7/hopital/vider")
    assert clear_resp.status_code == 200
    cleared = m7_routes.load_saved_hospital()
    assert cleared["nom_etablissement"] == ""
    assert cleared["lits"] == []
    assert cleared["blocs"] == []

    # 4. Import CSV de l'hôpital
    csv_payload = (
        "type,id,nom,bloc,service,chambre,niveau_soins,isolement,equipements,statut,occupant,cout\n"
        "hopital,HOP-CSV,Hôpital Import CSV,,,,,,,,,\n"
        "lit,L-CSV-1,,Bloc Urgences,urgences,UHCD-1,2,false,monitor|oxygen,libre,,6\n"
        "lit,L-CSV-2,,Bloc Réa,reanimation,BOX-1,3,true,monitor|respirator,maintenance,,14\n"
    ).encode("utf-8")
    csv_resp = client.post(
        "/m7/hopital/importer",
        data={
            "import_mode": "replace",
            "hospital_file": (BytesIO(csv_payload), "mon_hopital.csv"),
        },
        content_type="multipart/form-data",
    )
    assert csv_resp.status_code == 200
    saved_csv = m7_routes.load_saved_hospital()
    assert saved_csv["nom_etablissement"] == "Hôpital Import CSV"
    assert [b["id"] for b in saved_csv["lits"]] == ["L-CSV-1", "L-CSV-2"]
    assert saved_csv["lits"][1]["available"] is False
    assert len(saved_csv["blocs"]) == 2

    # 5. Import JSON de l'hôpital
    json_payload = json.dumps(
        {
            "nom_etablissement": "Clinique JSON",
            "lits": [
                {
                    "id": "L-JSN-1",
                    "bloc": "Pôle Chirurgie",
                    "service": "chirurgie",
                    "room_id": "CH-301",
                    "care_level": 2,
                    "isolation": False,
                    "equipment": ["oxygen"],
                    "statut": "libre",
                    "assignment_cost": 9,
                }
            ],
        }
    ).encode("utf-8")
    json_resp = client.post(
        "/m7/hopital/importer",
        data={
            "import_mode": "replace",
            "hospital_file": (BytesIO(json_payload), "clinique.json"),
        },
        content_type="multipart/form-data",
    )
    assert json_resp.status_code == 200
    saved_json = m7_routes.load_saved_hospital()
    assert saved_json["nom_etablissement"] == "Clinique JSON"
    assert [b["id"] for b in saved_json["lits"]] == ["L-JSN-1"]
    assert client.get("/m7/hopital/exporter.json").get_json()["nom_etablissement"] == "Clinique JSON"


def test_m7_urgence_confirmation_page_dates_and_optional_duration(tmp_path, monkeypatch):
    import copy
    import routes.m7_routes as m7_routes

    temp_saved = tmp_path / "m7_hopital_saved.json"
    monkeypatch.setattr(m7_routes, "SAVED_HOSPITAL_PATH", temp_saved)
    m7_routes.save_hospital_state(copy.deepcopy(m7_routes.DEFAULT_SAVED_HOSPITAL))
    client = create_app().test_client()

    # 1. Avec durée précisée : affiche la date d'entrée et la date de sortie estimée
    resp_with_stay = client.post(
        "/m7/urgence",
        data={
            "urg_id": "PAT-DATE-1",
            "urg_nom": "Mme Nadia",
            "urg_service": "cardiologie",
            "urg_urgency": "9",
            "urg_gender": "F",
            "urg_isolation": "false",
            "urg_care_level": "2",
            "urg_entry_date": "2026-12-03",
            "urg_stay": "4",
            "urg_equipment": "monitor",
            "urg_preferred_bed": "L-CAR-02",
        },
    )
    assert resp_with_stay.status_code == 200
    assert "Affectation effectuée avec succès".encode() in resp_with_stay.data
    assert b"Mme Nadia" in resp_with_stay.data
    assert b"L-CAR-02" in resp_with_stay.data
    assert b"03/12/2026" in resp_with_stay.data
    assert b"07/12/2026" in resp_with_stay.data

    state1 = m7_routes.load_saved_hospital()
    bed_car2 = next(b for b in state1["lits"] if b["id"] == "L-CAR-02")
    assert bed_car2["admission_date"] == "03/12/2026"
    assert bed_car2["expected_discharge_date"] == "07/12/2026"

    # 2. Sans durée précisée (optionnelle) : pas de date de sortie estimée
    resp_no_stay = client.post(
        "/m7/urgence",
        data={
            "urg_id": "PAT-DATE-2",
            "urg_nom": "M. Samir",
            "urg_service": "urgences",
            "urg_urgency": "8",
            "urg_gender": "M",
            "urg_isolation": "false",
            "urg_care_level": "2",
            "urg_entry_date": "2026-12-03",
            "urg_stay": "",
            "urg_equipment": "monitor",
            "urg_preferred_bed": "L-URG-01",
        },
    )
    assert resp_no_stay.status_code == 200
    assert "Affectation effectuée avec succès".encode() in resp_no_stay.data
    assert b"03/12/2026" in resp_no_stay.data
    assert "Non précisée".encode() in resp_no_stay.data
    assert "Date de sortie estimée".encode() not in resp_no_stay.data

    state2 = m7_routes.load_saved_hospital()
    bed_urg1 = next(b for b in state2["lits"] if b["id"] == "L-URG-01")
    assert bed_urg1["admission_date"] == "03/12/2026"
    assert bed_urg1["expected_discharge_date"] == ""


def test_m7_patients_page_identity_filters_discharge_and_prefill(tmp_path, monkeypatch):
    import copy
    import routes.m7_routes as m7_routes

    temp_saved = tmp_path / "m7_hopital_saved.json"
    monkeypatch.setattr(m7_routes, "SAVED_HOSPITAL_PATH", temp_saved)
    m7_routes.save_hospital_state(copy.deepcopy(m7_routes.DEFAULT_SAVED_HOSPITAL))
    client = create_app().test_client()

    # 1. Affecter un patient avec Nom, Prénom, Âge, Sexe
    resp_assign = client.post(
        "/m7/urgence",
        data={
            "urg_id": "PAT-ID-1",
            "urg_nom": "Benali",
            "urg_prenom": "Karim",
            "urg_age": "47",
            "urg_gender": "M",
            "urg_service": "urgences",
            "urg_urgency": "9",
            "urg_isolation": "false",
            "urg_care_level": "2",
            "urg_entry_date": "2026-12-03",
            "urg_stay": "3",
            "urg_equipment": "monitor",
            "urg_preferred_bed": "L-URG-01",
        },
    )
    assert resp_assign.status_code == 200
    assert b"Karim Benali" in resp_assign.data
    assert b"47 ans" in resp_assign.data
    assert b"Homme" in resp_assign.data

    # 2. Mettre un patient en attente
    resp_wait = client.post(
        "/m7/urgence",
        data={
            "urg_id": "PAT-WAIT-2",
            "urg_nom": "Mansouri",
            "urg_prenom": "Sara",
            "urg_age": "31",
            "urg_gender": "F",
            "urg_service": "cardiologie",
            "urg_urgency": "8",
            "urg_isolation": "false",
            "urg_care_level": "2",
            "urg_entry_date": "2026-12-03",
            "urg_stay": "",
            "urg_action": "wait",
        },
    )
    assert resp_wait.status_code == 200

    # 3. Vérifier la page Liste des Patients (/m7/patients)
    pat_page = client.get("/m7/patients")
    assert pat_page.status_code == 200
    assert b"Benali" in pat_page.data
    assert b"Karim" in pat_page.data
    assert b"Mansouri" in pat_page.data
    assert b"Sara" in pat_page.data
    assert b'id="pat-filter-state"' in pat_page.data
    assert b'id="pat-filter-entry"' in pat_page.data
    assert b'id="pat-filter-exit"' in pat_page.data
    assert b'id="pat-sort-by"' in pat_page.data

    # 4. Vérifier le pré-remplissage depuis le bouton "Affecter" d'un patient en attente
    prefill_page = client.get("/m7/affectation?choix=urgence&patient_id=PAT-WAIT-2")
    assert prefill_page.status_code == 200
    assert b'value="Mansouri"' in prefill_page.data
    assert b'value="Sara"' in prefill_page.data
    assert b'value="31"' in prefill_page.data

    # 5. Enregistrer la sortie du patient affecté (POST /m7/patients/sortie)
    sortie_resp = client.post("/m7/patients/sortie", data={"bed_id": "L-URG-01"}, follow_redirects=True)
    assert sortie_resp.status_code == 200
    state_after = m7_routes.load_saved_hospital()
    bed_urg1 = next(b for b in state_after["lits"] if b["id"] == "L-URG-01")
    assert bed_urg1["occupied"] is False
    assert len(state_after["patients_sortis"]) == 1
    assert state_after["patients_sortis"][0]["nom_complet"] == "Karim Benali"
    assert state_after["patients_sortis"][0]["age"] == 47


def test_m7_general_planning_calendar_exports_and_landscape_print():
    client = create_app().test_client()

    # 1. Vérifier le modèle JSON téléchargeable pour la planification générale
    sample_resp = client.get("/m7/exemple.json")
    assert sample_resp.status_code == 200
    sample_data = sample_resp.get_json()
    assert len(sample_data["lits"]) >= 1
    assert len(sample_data["patients"]) >= 1

    # 2. Soumettre une planification générale personnalisée (lits + patients + horizon + date début)
    resp = client.post(
        "/m7/resultats",
        data={
            "mode": "manual",
            "horizon_jours": "5",
            "date_debut_planification": "2026-12-10",
            "bed_id": ["L-GEN-1", "L-GEN-2"],
            "bed_hospital_id": ["H001", "H001"],
            "bed_service": ["cardiologie", "cardiologie"],
            "bed_room_id": ["CH-101", "CH-102"],
            "bed_isolation": ["false", "true"],
            "bed_equipment": ["monitor", "monitor,oxygen"],
            "bed_care_level": ["2", "3"],
            "bed_available": ["true", "true"],
            "bed_occupied": ["false", "false"],
            "bed_unavailable_days": ["", ""],
            "bed_cost": ["10", "12"],
            "patient_id": ["PAT-10", "PAT-11"],
            "patient_nom": ["Alami", "Tazi"],
            "patient_prenom": ["Youssef", "Hajar"],
            "patient_age": ["52", "38"],
            "patient_service": ["cardiologie", "cardiologie"],
            "patient_urgency": ["7", "5"],
            "patient_gender": ["M", "F"],
            "patient_isolation": ["false", "true"],
            "patient_stay": ["3", "2"],
            "patient_arrival": ["1", "2"],
            "patient_wait": ["1", "1"],
            "patient_care_level": ["2", "3"],
            "patient_care_hours": ["0", "0"],
            "patient_equipment": ["monitor", "oxygen"],
        },
    )
    assert resp.status_code == 200
    html = resp.data.decode("utf-8")
    assert "Calendrier de Planification" in html
    assert "10/12" in html
    assert "14/12" in html
    assert "L-GEN-1" in html
    assert "L-GEN-2" in html
    assert "PAT-10" in html
    assert "PAT-11" in html
    assert 'id="export-excel-btn"' in html
    assert 'id="export-json-btn"' in html
    assert 'id="print-landscape-btn"' in html
    assert "size: landscape;" in html


def test_m7_hospital_annual_calendar_and_scheduled_allocation_with_cleaning(tmp_path, monkeypatch):
    import routes.m7_routes as m7_routes

    temp_saved = tmp_path / "m7_hopital_saved.json"
    monkeypatch.setattr(m7_routes, "SAVED_HOSPITAL_PATH", temp_saved)
    m7_routes.save_hospital_state(
        {
            "nom_etablissement": "CHU Calendrier Test",
            "blocs": [
                {
                    "id": "BLOC-A",
                    "nom": "Bloc A",
                    "couleur": "#0284c7",
                    "services": ["pneumologie"],
                    "description": "",
                }
            ],
            "lits": [
                {
                    "id": "L-ISO-01",
                    "hospital_id": "CHU-1",
                    "bloc": "Bloc A",
                    "service": "pneumologie",
                    "room_id": "CH-ISO-1",
                    "isolation": True,
                    "equipment": ["monitor", "oxygen"],
                    "care_level": 3,
                    "available": True,
                    "occupied": True,
                    "occupant_id": "ACT-01",
                    "occupant_nom": "Actif",
                    "occupant_prenom": "Ali",
                    "occupant_age": 60,
                    "occupant_name": "Ali Actif (ACT-01)",
                    "occupied_gender": "M",
                    "occupied_isolation": True,
                    "admission_date": "01/12/2026",
                    "admission_date_iso": "2026-12-01",
                    "stay_duration": 4,
                    "expected_discharge_date": "05/12/2026",
                    "expected_discharge_iso": "2026-12-05",
                    "cleaning_days": 1,
                    "assignment_cost": 12,
                },
                {
                    "id": "L-STD-02",
                    "hospital_id": "CHU-1",
                    "bloc": "Bloc A",
                    "service": "pneumologie",
                    "room_id": "CH-STD-2",
                    "isolation": False,
                    "equipment": ["monitor"],
                    "care_level": 2,
                    "available": True,
                    "occupied": False,
                    "cleaning_days": 0,
                    "assignment_cost": 8,
                },
            ],
            "patients_attente_urgences": [],
            "historique_urgences": [],
            "patients_sortis": [],
            "reservations_lits": [],
        }
    )

    client = create_app().test_client()

    # 1. Calendrier annuel (12 mois) : Décembre 2026 affiche le séjour actif + le jour de nettoyage (05/12)
    cal_resp = client.get("/m7/calendrier?annee=2026&mois=12")
    assert cal_resp.status_code == 200
    cal_html = cal_resp.data.decode("utf-8")
    assert "Janvier" in cal_html and "Décembre" in cal_html
    assert "L-ISO-01" in cal_html
    assert "Nettoyage" in cal_html

    # 2. API disponibilité sur période : le 05/12/2026 est bloqué par le jour de nettoyage isolement de L-ISO-01
    api_conflict = client.post(
        "/m7/api/lits-disponibles-periode",
        json={
            "service": "pneumologie",
            "care_level": 3,
            "isolation_required": True,
            "required_equipment": "monitor,oxygen",
            "gender": "F",
            "date_debut": "2026-12-05",
            "duree_jours": 3,
        },
    )
    assert api_conflict.status_code == 200
    d_conf = api_conflict.get_json()
    assert len(d_conf["available"]) == 0
    assert any("nettoyage" in u["reason"].lower() for u in d_conf["unavailable"])

    # 3. À partir du 06/12/2026 (après le jour de nettoyage), L-ISO-01 est disponible !
    api_ok = client.post(
        "/m7/api/lits-disponibles-periode",
        json={
            "service": "pneumologie",
            "care_level": 3,
            "isolation_required": True,
            "required_equipment": "monitor,oxygen",
            "gender": "F",
            "date_debut": "2026-12-06",
            "duree_jours": 3,
        },
    )
    assert api_ok.status_code == 200
    d_ok = api_ok.get_json()
    assert [b["id"] for b in d_ok["available"]] == ["L-ISO-01"]
    assert d_ok["available"][0]["cleaning_days"] == 1

    # 4. Créer l'affectation programmée (06/12 -> 09/12 + 1j nettoyage = 10/12)
    prg_post = client.post(
        "/m7/affectation-programmee",
        data={
            "prg_id": "PRG-01",
            "prg_nom": "Idrissi",
            "prg_prenom": "Nadia",
            "prg_age": "44",
            "prg_gender": "F",
            "prg_service": "pneumologie",
            "prg_care_level": "3",
            "prg_isolation": "true",
            "prg_equipment": "monitor,oxygen",
            "prg_start_date": "2026-12-06",
            "prg_duration": "3",
            "prg_bed_id": "L-ISO-01",
        },
        follow_redirects=True,
    )
    assert prg_post.status_code == 200
    state_after = m7_routes.load_saved_hospital()
    assert len(state_after["reservations_lits"]) == 1
    res = state_after["reservations_lits"][0]
    assert res["lit_id"] == "L-ISO-01"
    assert res["jours_nettoyage"] == 1
    assert res["date_fin_nettoyage_iso"] == "2026-12-10"

    # 4b. Vérifier que le patient planifié apparaît dans la Liste des Patients (/m7/patients) avec l'état "Planifié"
    pat_resp = client.get("/m7/patients")
    assert pat_resp.status_code == 200
    pat_html = pat_resp.data.decode("utf-8")
    assert "Idrissi" in pat_html
    assert "Nadia" in pat_html
    assert "Planifié" in pat_html

    # 5. Annuler la réservation
    cancel_resp = client.post(
        "/m7/affectation-programmee/annuler",
        data={"res_id": res["id"], "next": "programmee"},
        follow_redirects=True,
    )
    assert cancel_resp.status_code == 200
    assert len(m7_routes.load_saved_hospital()["reservations_lits"]) == 0


def test_m7_qa_grouped_validation_accents_and_waiting_names():
    """Vérifie la validation groupée, les libellés accentués et l'affichage du nom dans la liste d'attente."""
    from routes import m7_routes

    # 1. Dictionnaire centralisé des libellés accentués
    assert m7_routes.format_service_label("pediatrie") == "Pédiatrie"
    assert m7_routes.format_service_label("reanimation") == "Réanimation"
    assert m7_routes.format_service_label("medecine") == "Médecine"

    client = create_app().test_client()

    # 2. Validation groupée sur Planification Générale : horizon=0, 0 lit, 0 patient -> les 3 erreurs ensemble
    resp_err = client.post(
        "/m7/resultats",
        data={"mode": "manual", "horizon_jours": "0", "use_saved_hospital_beds": "false"},
    )
    assert resp_err.status_code == 200
    err_html = resp_err.data.decode("utf-8")
    assert "horizon_jours" in err_html
    assert "Au moins un lit" in err_html
    assert "Au moins un patient" in err_html

    # 3. Carte d'attente sur /m7/resultats : affiche PAT-02 (Beta) + service accentué
    payload = (
        b'{"patients":['
        b'{"id":"PAT-01","nom":"Alpha","service":"pediatrie","urgency":10,"stay_duration":5,"arrival_day":1,"max_wait":0},'
        b'{"id":"PAT-02","nom":"Beta","service":"pediatrie","urgency":5,"stay_duration":5,"arrival_day":1,"max_wait":0}'
        b'],"lits":[{"id":"L-PED-01","service":"pediatrie","care_level":3,"available":true,"occupied":false}]}'
    )
    resp_wait = client.post(
        "/m7/resultats",
        data={
            "mode": "upload",
            "horizon_jours": "5",
            "data_file": (BytesIO(payload), "test_wait.json"),
        },
        content_type="multipart/form-data",
    )
    assert resp_wait.status_code == 200
    wait_html = resp_wait.data.decode("utf-8")
    assert "PAT-02 (Beta)" in wait_html
    assert "Pédiatrie" in wait_html

    # 4. Page /m7/affectation : validation urgence (0 <= age <= 120) présente
    aff_html = client.get("/m7/affectation").data.decode("utf-8")
    assert 'max="120"' in aff_html
    assert "validateEmergencyForm" in aff_html









