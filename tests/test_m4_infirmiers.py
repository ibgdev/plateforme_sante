"""Vérifie le solveur et la page Flask du module M4."""

from modules.m4_infirmiers import solve


def test_tournee_ouverte_avec_attente():
    data = {
        "patients": [
            {"id": "Ahmed", "duree_soin": 30, "fenetre_debut": 500, "fenetre_fin": 540},
            {"id": "Sara", "duree_soin": 20, "fenetre_debut": 570, "fenetre_fin": 600},
        ],
        "temps_trajet": [[0, 20, 35], [20, 0, 15], [35, 15, 0]],
    }

    resultat = solve(data, {"nb_infirmiers": 1, "duree_travail_max": 120})

    assert resultat["statut"] in {"optimal", "faisable"}
    assert resultat["objectif"] == 35
    tournee, = resultat["solution"]["tournees"]
    ahmed, sara = tournee["visites"]
    assert ahmed["patient"] == "Ahmed"
    assert ahmed["debut_soin"] == 500
    assert ahmed["debut_soin_max"] == 510
    assert sara["patient"] == "Sara"
    assert sara["arrivee"] == 545
    assert sara["debut_soin"] == 570
    assert sara["debut_soin_max"] == 580
    assert ahmed["depart_au_plus_tard"] == 555
    assert sara["depart_au_plus_tard"] is None
    assert tournee["fin"] == 590
    assert tournee["duree_travail"] == 110

    impossible = solve(data, {"nb_infirmiers": 1, "duree_travail_max": 109})
    assert impossible["statut"] in {"infaisable", "sans_solution"}
    assert impossible["solution"]["tournees"] == []


def test_repartition_entre_deux_infirmiers():
    data = {
        "patients": [
            {"id": "Ahmed", "duree_soin": 60, "fenetre_debut": 500, "fenetre_fin": 560},
            {"id": "Sara", "duree_soin": 20, "fenetre_debut": 570, "fenetre_fin": 600},
        ],
        "temps_trajet": [[0, 20, 25], [20, 0, 15], [25, 15, 0]],
    }

    resultat = solve(data, {"nb_infirmiers": 2, "duree_travail_max": 110})

    assert resultat["statut"] in {"optimal", "faisable"}
    assert resultat["objectif"] == 45

    tournees = resultat["solution"]["tournees"]
    assert len(tournees) == 2
    assert all(len(tournee["visites"]) == 1 for tournee in tournees)
    assert all(tournee["duree_travail"] <= 110 for tournee in tournees)

    patients_visites = sorted(tournee["visites"][0]["patient"] for tournee in tournees)
    assert patients_visites == ["Ahmed", "Sara"]


def test_page_m4_formulaire_et_calcul():
    from app import app

    formulaire = {
        "nb_infirmiers": "1",
        "debut_journee": "08:00",
        "fin_travail": "09:35",
        "cabinet_x": "0",
        "cabinet_y": "0",
        "vitesse": "60",
        "patient_id": "Ahmed",
        "patient_x": "20",
        "patient_y": "0",
        "patient_duree_soin": "45",
        "patient_fenetre_debut": "08:20",
        "patient_fenetre_fin": "09:05",
    }

    with app.test_client() as client:
        accueil = client.get("/m4/")
        assert accueil.status_code == 200
        assert 'name="nb_infirmiers" min="0" value=""' in accueil.get_data(as_text=True)
        assert 'value="Ahmed"' not in accueil.get_data(as_text=True)
        assert accueil.get_data(as_text=True).count('class="m4-scenario"') == 5
        assert "window.confirm(" not in accueil.get_data(as_text=True)

        reponse = client.post("/m4/", data=formulaire)
        assert reponse.status_code == 200
        assert "20 min" in reponse.get_data(as_text=True)
        assert "Ahmed</th>" in reponse.get_data(as_text=True)

        formulaire["patient_fenetre_fin"] = "09:04"
        reponse = client.post("/m4/", data=formulaire)
        assert reponse.status_code == 200
        assert "<dd>Infaisable</dd>" in reponse.get_data(as_text=True)
        formulaire["patient_fenetre_fin"] = "09:05"

        formulaire["nb_infirmiers"] = "0"
        reponse = client.post("/m4/", data=formulaire)
        assert reponse.status_code == 200
        assert "Aucun infirmier disponible" in reponse.get_data(as_text=True)

        formulaire["nb_infirmiers"] = "-1"
        reponse = client.post("/m4/", data=formulaire)
        assert reponse.status_code == 400
        assert "entier positif ou nul" in reponse.get_data(as_text=True)
