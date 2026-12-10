import csv
import io
import json
from pathlib import Path

from flask import Flask
import pytest

from modules.m1_cliniques import _distance, solve
from routes import m1_routes
from routes.m1_routes import _distance_summary

EXPECTED_KEYS = {"statut", "objectif", "solution", "temps"}


def tiny_data():
    return {
        "communes": [
            {"id": "C1", "nom": "Nord", "x": 0, "y": 0, "population": 100},
            {"id": "C2", "nom": "Sud", "x": 10, "y": 0, "population": 300},
            {"id": "C3", "nom": "Centre", "x": 5, "y": 0, "population": 200},
        ],
        "sites_candidats": [
            {"id": "S1", "x": 0, "y": 0, "cout_fixe": 100},
            {"id": "S2", "x": 10, "y": 0, "cout_fixe": 200},
        ],
    }


def test_m1_rejette_plus_de_centres_que_de_sites():
    with pytest.raises(ValueError, match="seulement 2"):
        solve(tiny_data(), {"nb_centres": 3})


def test_m1_rejette_donnees_absentes():
    with pytest.raises(ValueError, match="Aucune commune"):
        solve({}, {"nb_centres": 1, "budget": 1000})


def test_m1_rejette_population_nulle_ou_invalide():
    data = tiny_data()
    data["communes"][0]["population"] = -1
    with pytest.raises(ValueError, match="Population invalide"):
        solve(data, {"nb_centres": 1, "budget": 1000})
    data["communes"][0]["population"] = None
    with pytest.raises(ValueError, match="Population manquante ou invalide"):
        solve(data, {"nb_centres": 1, "budget": 1000})


def test_m1_rejette_p_invalide():
    with pytest.raises(ValueError, match="nombre de cliniques doit"):
        solve(tiny_data(), {"nb_centres": 0})


def test_m1_solution_p1_et_p2_coherente():
    pytest.importorskip("gurobipy")
    one = solve(tiny_data(), {"nb_centres": 1, "budget": 1000})
    two = solve(tiny_data(), {"nb_centres": 2, "budget": 1000})
    for result, p in ((one, 1), (two, 2)):
        assert EXPECTED_KEYS.issubset(result)
        assert result["statut"] in {"optimal", "faisable"}
        assert len(result["solution"]["sites_ouverts"]) == p
        assert set(result["solution"]["affectations"]) == {"C1", "C2", "C3"}
        assert all(a["site_id"] in {s["id"] for s in result["solution"]["sites_ouverts"]} for a in result["solution"]["affectations"].values())
        assert result["objectif"] >= 0
        sites_by_id = {site["id"]: site for site in tiny_data()["sites_candidats"]}
        independently_calculated = sum(
            commune["population"] * _distance(commune, sites_by_id[result["solution"]["affectations"][commune["id"]]["site_id"]])
            for commune in tiny_data()["communes"]
        )
        criteria = result["analyse_multicritere"]
        cost = sum(site["cout_fixe"] for site in result["solution"]["sites_ouverts"])
        assert criteria["distance_ponderee"] == pytest.approx(independently_calculated)
        assert criteria["cout_total"] == pytest.approx(cost)
        assert result["objectif"] == pytest.approx(0.70 * independently_calculated / criteria["d_ref"] + 0.30 * cost / criteria["c_ref"])
        assert criteria["poids_distance"] == pytest.approx(0.70)
        assert criteria["poids_cout"] == pytest.approx(0.30)
        expected_d_ref = sum(c["population"] * max(_distance(c, site) for site in tiny_data()["sites_candidats"]) for c in tiny_data()["communes"])
        expected_c_ref = sum(sorted((site["cout_fixe"] for site in tiny_data()["sites_candidats"]), reverse=True)[:p])
        assert criteria["d_ref"] == pytest.approx(expected_d_ref)
        assert criteria["c_ref"] == pytest.approx(expected_c_ref)
        solution = result["solution"]
        assert solution["nb_communes"] == len(tiny_data()["communes"])
        assert solution["population_totale"] == sum(c["population"] for c in tiny_data()["communes"])
        weighted_mean = independently_calculated / solution["population_totale"]
        assert solution["distance_moyenne"] == pytest.approx(weighted_mean)
        assert len(solution["affectations"]) == solution["nb_communes"]


def test_m1_une_nouvelle_configuration_est_recalculee():
    pytest.importorskip("gurobipy")
    data = tiny_data()
    first = solve(data, {"nb_centres": 1, "budget": 1000})
    second = solve(data, {"nb_centres": 2, "budget": 1000})
    assert first["solution"]["nb_centres"] == 1
    assert second["solution"]["nb_centres"] == 2
    assert second["objectif"] <= first["objectif"]


def app_client():
    from app import create_app
    app = create_app()
    app.testing = True
    return app.test_client()


def test_m1_route_signale_absence_des_csv(monkeypatch):
    monkeypatch.setattr(m1_routes, "DATA_DIR", Path("dossier_inexistant_m1"))
    response = app_client().get("/m1/")
    assert response.status_code == 200
    assert b"communes.csv" in response.data
    assert b"Fichier de donn" in response.data


def test_m1_route_transmet_selection_et_parametres(monkeypatch):
    data = {
        "communes": [
            {"id": "C1", "nom": "Nord", "x": 10.0, "y": 35.0, "population": 100.0},
            {"id": "C2", "nom": "Sud", "x": 10.1, "y": 35.1, "population": 200.0},
        ],
        "sites_candidats": [
            {"id": "S1", "x": 10.0, "y": 35.0, "cout_fixe": 100, "type": "clinique"},
            {"id": "S2", "x": 10.1, "y": 35.1, "cout_fixe": 200, "type": "clinique"},
        ],
    }
    captured = {}
    monkeypatch.setattr(m1_routes, "_load_m1_data", lambda: data)

    def fake_solve(actual_data, params):
        captured["data"] = actual_data
        captured["params"] = params
        return {"statut": "optimal", "objectif": .2, "temps": .01, "analyse_multicritere": {"distance_ponderee": 200, "cout_total": 200, "d_ref": 500, "c_ref": 400, "distance_normalisee": .4, "cout_normalise": .5, "contribution_distance": .28, "contribution_cout": .15, "poids_distance": .70, "poids_cout": .30, "score_final": .43}, "solution": {
            "sites_ouverts": [data["sites_candidats"][1]], "nb_centres": 1, "population_totale": 200,
            "distance_moyenne": 1, "affectations": {"C2": {"site_id": "S2", "population": 200, "distance": 1}},
        }}

    monkeypatch.setattr(m1_routes, "solve", fake_solve)
    monkeypatch.setattr(m1_routes, "_make_map", lambda *args: "<div>Carte de test</div>")
    response = app_client().post("/m1/", data={"nb_centres": "1", "budget": "250", "communes_config": "1", "sites_config": "1", "communes": ["C2"], "sites": ["S2"]})
    assert response.status_code == 200
    assert captured["params"] == {"nb_centres": 1, "budget": 250.0}
    assert [c["id"] for c in captured["data"]["communes"]] == ["C2"]
    assert [s["id"] for s in captured["data"]["sites_candidats"]] == ["S2"]
    assert b"Population desservie" in response.data
    assert b"S2" in response.data
    assert b"Nord" in response.data
    assert b'data-selected-count="communes">1' in response.data
    assert b'data-selected-count="sites">1' in response.data
    assert b'data-select-mode="all"' in response.data and b'data-select-mode="none"' in response.data


def test_m1_export_csv(monkeypatch):
    response = app_client().post("/m1/export.csv", data={"export_data": json.dumps([
        {"commune": "Nord", "clinique": "S1", "population": 100, "distance": 2.5}
    ])})
    assert response.status_code == 200
    assert response.mimetype == "text/csv"
    assert b"Nord" in response.data and b"S1" in response.data


def test_m1_export_csv_refuse_charge_invalide():
    response = app_client().post("/m1/export.csv", data={"export_data": "{bad"})
    assert response.status_code == 400


def test_m1_route_affiche_un_statut_infaisable_sans_fausse_affectation(monkeypatch):
    monkeypatch.setattr(m1_routes, "_load_m1_data", lambda: {
        "communes": [{"id": "C1", "nom": "Nord", "x": 10.0, "y": 35.0, "population": 10.0}],
        "sites_candidats": [{"id": "S1", "x": 10.0, "y": 35.0, "type": "clinique"}],
    })
    monkeypatch.setattr(m1_routes, "solve", lambda *args: {"statut": "infaisable", "objectif": None, "temps": 0, "solution": {"sites_ouverts": [], "affectations": {}}})
    monkeypatch.setattr(m1_routes, "_make_map", lambda *args: "<div>Carte</div>")
    response = app_client().post("/m1/", data={"nb_centres": "1", "budget": "1000000", "communes": ["C1"], "sites": ["S1"]})
    assert response.status_code == 200
    assert b"infaisable" in response.data


def test_m1_route_affiche_les_erreurs_de_solveur(monkeypatch):
    monkeypatch.setattr(m1_routes, "_load_m1_data", lambda: {
        "communes": [{"id": "C1", "nom": "Nord", "x": 10.0, "y": 35.0, "population": 10.0}],
        "sites_candidats": [{"id": "S1", "x": 10.0, "y": 35.0, "type": "clinique"}],
    })
    monkeypatch.setattr(m1_routes, "solve", lambda *args: (_ for _ in ()).throw(RuntimeError("Gurobi indisponible")))
    monkeypatch.setattr(m1_routes, "_make_map", lambda *args: "<div>Carte</div>")
    response = app_client().post("/m1/", data={"nb_centres": "1", "budget": "1000000", "communes": ["C1"], "sites": ["S1"]})
    assert response.status_code == 200
    assert b"Gurobi indisponible" in response.data


@pytest.fixture
def isolated_m1_data(tmp_path, monkeypatch):
    monkeypatch.setattr(m1_routes, "DATA_DIR", tmp_path)
    with (tmp_path / "communes.csv").open("w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(["id", "nom", "x", "y", "population"])
        writer.writerow(["C1", "Ariana", 10.19, 36.86, 12000])
        writer.writerow(["C2", "Tunis", 10.18, 36.80, 30000])
    with (tmp_path / "sites_candidats.csv").open("w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(["id", "nom", "x", "y", "cout_fixe", "type"])
        writer.writerow(["S1", "Clinique 1", 10.19, 36.86, 100000, "clinique"])
        writer.writerow(["S2", "Clinique 2", 10.18, 36.80, 120000, "clinique"])
        writer.writerow(["A1", "Base ambulance", 10.20, 36.81, 50000, "base_ambulance"])
    return tmp_path


def test_m1_crud_commune_ajout_modification_suppression(isolated_m1_data):
    client = app_client()
    added = client.post("/m1/", data={"action": "save_commune", "id": "C3", "nom": "Ben Arous", "latitude": "36.75", "longitude": "10.22", "population": "8000"})
    assert b"Commune C3" in added.data
    assert any(row["id"] == "C3" for row in m1_routes._load_m1_data()["communes"])
    edited = client.post("/m1/", data={"action": "save_commune", "old_id": "C3", "id": "C3", "nom": "Ben Arous centre", "latitude": "36.76", "longitude": "10.23", "population": "9000"})
    assert b"C3" in edited.data
    row = next(row for row in m1_routes._load_m1_data()["communes"] if row["id"] == "C3")
    assert row["nom"] == "Ben Arous centre" and row["population"] == 9000
    deleted = client.post("/m1/", data={"action": "delete_commune", "id": "C3"})
    assert b"Commune C3" in deleted.data
    assert all(row["id"] != "C3" for row in m1_routes._load_m1_data()["communes"])


def test_m1_crud_site_preserve_sites_des_autres_modules(isolated_m1_data):
    client = app_client()
    added = client.post("/m1/", data={"action": "save_site", "id": "S3", "nom": "Clinique La Marsa", "latitude": "36.87", "longitude": "10.32", "cout_fixe": "250000", "type": "clinique"})
    assert b"Site candidat S3" in added.data
    edited = client.post("/m1/", data={"action": "save_site", "old_id": "S3", "id": "S3", "nom": "Clinique Marsa Nord", "latitude": "36.88", "longitude": "10.33", "cout_fixe": "260000", "type": "clinique"})
    assert b"S3" in edited.data
    deleted = client.post("/m1/", data={"action": "delete_site", "id": "S3"})
    assert b"S3" in deleted.data
    with (isolated_m1_data / "sites_candidats.csv").open(encoding="utf-8", newline="") as stream:
        rows = list(csv.DictReader(stream))
    assert [row["id"] for row in rows if row["type"] == "base_ambulance"] == ["A1"]
    assert all(row["id"] != "S3" for row in rows)


def test_m1_import_csv_communes_et_sites(isolated_m1_data):
    client = app_client()
    commune_csv = io.BytesIO("id;nom;latitude;longitude;population\nC8;Test;36.9;10.2;4000\n".encode())
    response = client.post("/m1/", data={"action": "import_communes", "fichier_csv": (commune_csv, "communes.csv")}, content_type="multipart/form-data")
    assert "1 commune importée".encode() in response.data
    communes = m1_routes._load_m1_data()["communes"]
    assert len(communes) == 1 and communes[0]["x"] == 10.2 and communes[0]["y"] == 36.9
    site_csv = io.BytesIO(b"id,nom,x,y,cout_fixe,type\nS9,Site test,10.25,36.85,20000,clinique\n")
    response = client.post("/m1/", data={"action": "import_sites", "fichier_csv": (site_csv, "sites.csv")}, content_type="multipart/form-data")
    assert "1 site candidat clinique importé".encode() in response.data
    with (isolated_m1_data / "sites_candidats.csv").open(encoding="utf-8", newline="") as stream:
        rows = list(csv.DictReader(stream))
    assert {row["id"] for row in rows} == {"S9", "A1"}


def test_m1_refuse_population_invalide_et_identifiant_duplique(isolated_m1_data):
    response = app_client().post("/m1/", data={"action": "save_commune", "id": "C1", "nom": "Doublon", "latitude": "36.8", "longitude": "10.1", "population": "-2"})
    assert "population".encode() in response.data
    assert len(m1_routes._load_m1_data()["communes"]) == 2


def test_m1_distance_haversine_entre_deux_coordonnees_tunisiennes():
    commune = {"x": 10.1815, "y": 36.8065}
    site = {"x": 10.19, "y": 36.8065}
    distance = _distance(commune, site)
    assert 0.7 < distance < 0.9


def test_m1_distance_summary_decrit_donnees_reelles_et_tranches_ex_aequo():
    summary = _distance_summary([{"distance": value} for value in (1, 1, 8, 8, 16)])
    assert summary["total"] == 5
    assert summary["minimum"] == 1 and summary["maximum"] == 16
    assert [band["label"] for band in summary["most_common_bands"]] == ["0-3 km", "6-9 km"]
    assert summary["most_common"]["count"] == 2
    assert summary["farthest"]["label"] == "15-18 km"
    assert "à égalité" in summary["interpretation"]
    assert "15-18 km" in summary["interpretation"]
    assert "1.00 à 16.00 km" in summary["interpretation"]


def test_m1_distance_summary_une_commune_et_aucune_donnee():
    single = _distance_summary([{"distance": 4.25}])
    assert single["total"] == 1
    assert single["minimum"] == single["maximum"] == 4.25
    assert single["most_common"]["count"] == single["farthest"]["count"] == 1
    empty = _distance_summary([])
    assert empty["total"] == 0 and empty["bins"] == []
    assert empty["minimum"] is None and empty["maximum"] is None
    assert "Aucune commune affectée" in empty["interpretation"]


def test_m1_carte_utilise_osm_et_trace_les_affectations(monkeypatch):
    import sys
    from types import SimpleNamespace

    calls = {"markers": [], "circles": [], "lines": []}
    class Layer:
        def add_to(self, target): return self
    class FakeMap:
        def __init__(self, **kwargs):
            calls["map"] = kwargs
            self.bounds = None
        def fit_bounds(self, points, **kwargs): self.bounds = points
        def _repr_html_(self): return "<iframe>OSM fake map</iframe>"
    def marker(*args, **kwargs): calls["markers"].append((args, kwargs)); return Layer()
    def circle(*args, **kwargs): calls["circles"].append((args, kwargs)); return Layer()
    def line(*args, **kwargs): calls["lines"].append((args, kwargs)); return Layer()
    fake_folium = SimpleNamespace(Map=FakeMap, Marker=marker, CircleMarker=circle, PolyLine=line,
        Popup=lambda *args, **kwargs: Layer(), Icon=lambda *args, **kwargs: Layer(), LayerControl=Layer)
    monkeypatch.setitem(sys.modules, "folium", fake_folium)
    communes = [{"id": "C1", "nom": "Commune", "x": 10.0, "y": 36.0, "population": 100}]
    sites = [{"id": "S1", "nom": "Retenu", "x": 10.1, "y": 36.1, "cout_fixe": 10}]
    solution = {"sites_ouverts": sites, "affectations": {"C1": {"site_id": "S1", "distance": 3.2}}}
    rendered = m1_routes._make_map(communes, sites, solution)
    assert rendered == "<iframe>OSM fake map</iframe>"
    assert calls["map"]["tiles"] == "OpenStreetMap"
    assert calls["lines"] and calls["circles"] and calls["markers"]
    assert calls["lines"][0][0][0] == [[36.0, 10.0], [36.1, 10.1]]


def test_m1_peut_importer_les_csv_quand_ils_sont_absents(tmp_path, monkeypatch):
    monkeypatch.setattr(m1_routes, "DATA_DIR", tmp_path)
    client = app_client()
    communes = io.BytesIO(b"id,nom,longitude,latitude,population\nC1,Test,10.2,36.8,100\n")
    first = client.post("/m1/", data={"action": "import_communes", "fichier_csv": (communes, "communes.csv")}, content_type="multipart/form-data")
    assert first.status_code == 200
    assert (tmp_path / "communes.csv").is_file()
    sites = io.BytesIO(b"id,nom,longitude,latitude,cout_fixe,type\nS1,Site,10.2,36.8,1000,clinique\n")
    second = client.post("/m1/", data={"action": "import_sites", "fichier_csv": (sites, "sites.csv")}, content_type="multipart/form-data")
    assert second.status_code == 200
    assert len(m1_routes._load_m1_data()["communes"]) == 1
    assert len(m1_routes._load_m1_data()["sites_candidats"]) == 1


def test_m1_interface_gestion_csv_et_explications_couts(isolated_m1_data):
    response = app_client().get("/m1/")
    assert response.status_code == 200
    html = response.data.decode("utf-8")
    assert 'data-open-manager="sites"' in html
    assert 'data-csv-input' in html and 'accept=".csv,text/csv"' in html
    assert 'data-browse-files' in html and 'data-dropzone' in html
    assert 'data-remove-file' in html and 'data-manager-dialog="sites"' in html
    assert "Comment sont calcul&eacute;es les distances ?" in html
    assert "Co&ucirc;t estimatif d&rsquo;implantation (DT)" in html
    assert "score multicrit&egrave;re" in html
    assert "Co&ucirc;t fixe indicatif" not in html
    assert html.count('data-view-record="commune"') > 0
    assert html.count('data-view-record="site"') > 0
    script = (Path(__file__).resolve().parents[1] / "static" / "js" / "m1.js").read_text(encoding="utf-8")
    assert "input.click()" in script and "new DataTransfer()" in script
    assert "getBoundingClientRect()" in script and "positionRowMenu" in script
    assert "restoreRowMenu" in script and "data-confirm-delete" in html
    stylesheet = (Path(__file__).resolve().parents[1] / "static" / "css" / "m1.css").read_text(encoding="utf-8")
    assert ".m1-row-menu-pop.m1-menu-portal" in stylesheet and "position:fixed" in stylesheet


def test_m1_wizard_restaure_selections_apres_gestion(isolated_m1_data):
    response = app_client().post("/m1/", data={
        "action": "save_commune", "id": "C3", "nom": "Manouba", "latitude": "36.81",
        "longitude": "10.10", "population": "5000", "wizard_step": "2",
        "wizard_nb_centres": "2", "wizard_communes": ["C1"], "wizard_sites": ["S2"],
    })
    assert response.status_code == 200
    html = response.data.decode("utf-8")
    assert 'data-current-step="2"' in html
    assert 'id="nb_centres" name="nb_centres" type="number" form="solve-m1" min="1" max="1" value="2"' in html
    assert 'value="C1" data-selection-checkbox="communes" checked' in html
    assert 'value="C2" data-selection-checkbox="communes" checked' not in html
    assert 'value="S2" data-selection-checkbox="sites" checked' in html


def test_m1_solution_est_presentee_en_etape_quatre_et_nouvelle_implantation_reinitialise(isolated_m1_data):
    pytest.importorskip("gurobipy")
    client = app_client()
    response = client.post("/m1/", data={"action": "solve", "nb_centres": "1", "budget": "1000000", "communes": ["C1", "C2"], "sites": ["S1", "S2"]})
    assert response.status_code == 200
    html = response.data.decode("utf-8")
    assert 'data-current-step="4"' in html
    assert "&Eacute;tape 4 &middot; R&eacute;sultats" in html
    assert "Nouvelle implantation" in html
    assert "Score final Z" in html and "Analyse multicrit&egrave;re" in html
    assert "Distance pond&eacute;r&eacute;e totale" in html and "D_ref" in html and "C_ref" in html
    assert "Contribution g&eacute;ographique (70 %)" in html and "Contribution financi&egrave;re (30 %)" in html
    assert "Affectation des communes" in html
    assert "Interpr&eacute;tation des r&eacute;sultats" in html
    assert "Les distances pr&eacute;sent&eacute;es correspondent &agrave; des distances g&eacute;od&eacute;siques" in html
    assert 'class="m1-distance-observations"' in html and "Tranche la plus &eacute;loign&eacute;e" in html
    fresh = client.get("/m1/?nouvelle=1")
    fresh_html = fresh.data.decode("utf-8")
    assert 'data-current-step="1"' in fresh_html
    assert 'data-wizard-panel="4" hidden' in fresh_html
    assert 'value="C1" data-selection-checkbox="communes" checked' in fresh_html


def test_m1_api_ajax_retourne_solution_reelle_et_carte_interactive(isolated_m1_data):
    pytest.importorskip("gurobipy")
    response = app_client().post("/m1/", data={
        "action": "solve", "nb_centres": "1", "budget": "1000000", "communes": ["C1", "C2"], "sites": ["S1", "S2"],
    }, headers={"X-Requested-With": "XMLHttpRequest", "Accept": "application/json"}, content_type="multipart/form-data")
    assert response.status_code == 200
    assert response.mimetype == "application/json"
    payload = response.get_json()
    assert payload["ok"] is True and payload["step"] == 4
    assert payload["result"]["statut"] in {"optimal", "faisable"}
    assert payload["result"]["objectif"] >= 0
    html = payload["html"]
    assert 'data-current-step="4"' in html and 'id="resultats"' in html
    assert 'id="carte"' in html and "<iframe" in html
    assert "L.circleMarker" in html and "L.marker" in html and "L.polyline" in html
    assert "Affectation des communes" in html and "Score final Z" in html


def test_m1_api_ajax_affiche_erreur_solveur_sans_etape_resultats(isolated_m1_data, monkeypatch):
    def failed_solve(*args, **kwargs):
        raise RuntimeError("Echec solveur de test")
    monkeypatch.setattr(m1_routes, "solve", failed_solve)
    response = app_client().post("/m1/", data={
        "action": "solve", "nb_centres": "1", "budget": "1000000", "communes": ["C1"], "sites": ["S1"],
    }, headers={"X-Requested-With": "XMLHttpRequest", "Accept": "application/json"})
    assert response.status_code == 422
    payload = response.get_json()
    assert payload["ok"] is False and payload["step"] == 3
    assert payload["error"] == "Echec solveur de test"


def test_m1_api_journalise_et_retourne_json_si_le_rendu_echoue(isolated_m1_data, monkeypatch, caplog):
    pytest.importorskip("gurobipy")
    def failed_render(**kwargs):
        raise RuntimeError("Erreur de rendu test")
    monkeypatch.setattr(m1_routes, "_render", failed_render)
    response = app_client().post("/m1/", data={
        "action": "solve", "nb_centres": "1", "budget": "1000000", "communes": ["C1"], "sites": ["S1"],
    }, headers={"X-Requested-With": "XMLHttpRequest", "Accept": "application/json"})
    assert response.status_code == 500
    assert response.mimetype == "application/json"
    assert "Erreur de rendu test" in response.get_json()["error"]
    assert "Erreur lors du rendu des résultats M1" in caplog.text


def test_m1_compare_plusieurs_scenarios_avec_le_vrai_solveur_et_une_carte(isolated_m1_data):
    pytest.importorskip("gurobipy")
    client = app_client()
    first = client.post("/m1/scenarios/solve", json={
        "nb_centres": 1, "budget": 1000000, "commune_ids": ["C1", "C2"], "site_ids": ["S1", "S2"],
    })
    second = client.post("/m1/scenarios/solve", json={
        "nb_centres": 2, "budget": 1000000, "commune_ids": ["C1", "C2"], "site_ids": ["S1", "S2"],
    })
    assert first.status_code == second.status_code == 200
    assert first.mimetype == second.mimetype == "application/json"
    scenario_a = first.get_json()["scenario"]
    scenario_b = second.get_json()["scenario"]
    assert scenario_a["result"]["statut"] in {"optimal", "faisable"}
    assert scenario_b["result"]["statut"] in {"optimal", "faisable"}
    assert scenario_a["result"]["solution"]["nb_centres"] == 1
    assert scenario_b["result"]["solution"]["nb_centres"] == 2
    assert scenario_a["result"]["metrics"]["objective"] >= 0
    assert scenario_b["result"]["metrics"]["covered"] == 2
    initial = {"id": "initial", "name": "Scenario initial", "is_final": True,
               "commune_ids": scenario_a["commune_ids"], "site_ids": scenario_a["site_ids"],
               "solution": scenario_a["result"]["solution"]}
    alternative = {"id": "alternative", "name": "Scenario deux cliniques", "is_final": False,
                   "commune_ids": scenario_b["commune_ids"], "site_ids": scenario_b["site_ids"],
                   "solution": scenario_b["result"]["solution"]}
    mapped = client.post("/m1/scenarios/map", json={"scenarios": [initial, alternative]})
    assert mapped.status_code == 200 and mapped.mimetype == "application/json"
    map_html = mapped.get_json()["map_html"]
    assert "<iframe" in map_html
    assert "L.circleMarker" in map_html and "L.polyline" in map_html and "L.circle(" in map_html
    assert "layer_control" in map_html


def test_m1_resultat_inclut_les_donnees_du_scenario_initial(isolated_m1_data):
    pytest.importorskip("gurobipy")
    response = app_client().post("/m1/", data={
        "action": "solve", "nb_centres": "1", "budget": "1000000", "communes": ["C1", "C2"], "sites": ["S1", "S2"],
    })
    assert response.status_code == 200
    html = response.data.decode("utf-8")
    assert "Comparer les sc&eacute;narios" in html
    assert 'id="m1-initial-scenario"' in html
    assert '"id": "initial"' in html
    assert '"objective":' in html and '"weighted_distance":' in html


def test_m1_import_site_invalide_est_refuse_et_modal_reouvert(isolated_m1_data):
    before = [row["id"] for row in m1_routes._load_m1_data()["sites_candidats"]]
    bad_file = io.BytesIO(b"id,nom,x,y,cost,type\nS7,Invalid,10,36,10,clinique\n")
    response = app_client().post("/m1/", data={"action": "import_sites", "fichier_csv": (bad_file, "sites.txt")}, content_type="multipart/form-data")
    assert response.status_code == 200
    assert b'data-auto-open="true"' in response.data
    assert b"format du fichier" in response.data.lower()
    assert [row["id"] for row in m1_routes._load_m1_data()["sites_candidats"]] == before


def test_m1_import_site_preserve_coordonnees_et_cout(isolated_m1_data):
    site_csv = io.BytesIO(b"id,nom,x,y,cout_fixe,type\nS8,Clinique test,10.456,36.789,345000,clinique\n")
    response = app_client().post("/m1/", data={"action": "import_sites", "fichier_csv": (site_csv, "nouveaux_sites.csv")}, content_type="multipart/form-data")
    assert response.status_code == 200
    assert b'data-auto-open="true"' in response.data
    site = next(row for row in m1_routes._load_m1_data()["sites_candidats"] if row["id"] == "S8")
    assert site["x"] == 10.456 and site["y"] == 36.789
    assert site["cout_fixe"] == 345000


def test_m1_route_refuse_p_superieur_aux_sites_selectionnes(monkeypatch):
    data = {"communes": [{"id": "C1", "nom": "Nord", "x": 10.0, "y": 36.0, "population": 100}],
            "sites_candidats": [{"id": "S1", "nom": "Clinique", "x": 10.1, "y": 36.1, "type": "clinique"}]}
    monkeypatch.setattr(m1_routes, "_load_m1_data", lambda: data)
    monkeypatch.setattr(m1_routes, "_make_map", lambda *args: "<iframe>Carte</iframe>")
    response = app_client().post("/m1/", data={"nb_centres": "2", "budget": "1000000", "communes": ["C1"], "sites": ["S1"]})
    assert response.status_code == 200
    assert b"seulement 1 site candidat" in response.data


def test_m1_resolution_reelle_jusqua_la_carte_et_aux_graphiques(monkeypatch):
    pytest.importorskip("gurobipy")
    pytest.importorskip("folium")
    pytest.importorskip("plotly")
    data = {
        "communes": [
            {"id": "C1", "nom": "Commune Ouest", "x": 10.0, "y": 36.0, "population": 1000.0},
            {"id": "C2", "nom": "Commune Est", "x": 10.1, "y": 36.0, "population": 2000.0},
        ],
        "sites_candidats": [
            {"id": "S1", "nom": "Clinique Ouest", "x": 10.0, "y": 36.0, "cout_fixe": 100000, "type": "clinique"},
            {"id": "S2", "nom": "Clinique Est", "x": 10.1, "y": 36.0, "cout_fixe": 120000, "type": "clinique"},
        ],
    }
    monkeypatch.setattr(m1_routes, "_load_m1_data", lambda: data)
    response = app_client().post("/m1/", data={"action": "solve", "nb_centres": "1", "budget": "1000000", "communes": ["C1", "C2"], "sites": ["S1", "S2"]})
    assert response.status_code == 200
    assert b"Cliniques ouvertes" in response.data
    assert b"Population desservie" in response.data
    assert b"tile.openstreetmap.org" in response.data
    assert b"plotly" in response.data.lower()
    assert b"Score final Z" in response.data
    assert b"Optimisation" in response.data
    assert b"data-clinic-filter" not in response.data
    assert b"R&eacute;partition des communes selon leur distance" in response.data


def test_m1_tranches_de_distance_resument_toutes_les_affectations():
    rows = [{"distance": value} for value in (0.5, 1.2, 2.5, 9.2)]
    summary = m1_routes._distance_summary(rows)
    assert summary["minimum"] == pytest.approx(0.5)
    assert summary["maximum"] == pytest.approx(9.2)
    assert sum(band["count"] for band in summary["bins"]) == len(rows)
    assert summary["most_common"]["label"] == "0-2 km"
    assert summary["most_common"]["count"] == 2
    assert summary["farthest"]["label"] == "8-10 km"
    assert summary["farthest"]["count"] == 1


def test_m1_qa_validations_utf8_dom_et_js(isolated_m1_data):
    """Couvre les corrections QA 2.1 à 2.5 et 4.1–4.2 (CSV, DOM, regex, accents, Plotly, GSAP)."""
    client = app_client()

    # 2.3 : nb_centres=abc retourne un message français explicite sans fuite int()
    bad_p = client.post(
        "/m1/",
        data={"action": "solve", "nb_centres": "abc", "budget": "1000000", "communes": ["C1", "C2"], "sites": ["S1", "S2"]},
        headers={"X-Requested-With": "XMLHttpRequest", "Accept": "application/json"},
    )
    assert bad_p.status_code == 422
    err_msg = bad_p.get_json()["error"]
    assert "invalid literal" not in err_msg
    assert "entier" in err_msg

    # 2.4 : export_csv ne duplique pas charset=utf-8
    csv_resp = client.post("/m1/export.csv", data={"export_data": json.dumps([{"commune": "Radès", "clinique": "S1", "population": 100, "distance": 1.2}])})
    assert csv_resp.status_code == 200
    assert csv_resp.headers["Content-Type"].lower().count("charset=utf-8") == 1

    # 2.4 : data/communes.csv et data/sites_candidats.csv encodés en UTF-8 propre (Radès)
    root = Path(__file__).resolve().parents[1]
    communes_csv = (root / "data" / "communes.csv").read_text(encoding="utf-8")
    sites_csv = (root / "data" / "sites_candidats.csv").read_text(encoding="utf-8")
    assert "Radès" in communes_csv and "Rad?s" not in communes_csv
    assert "Radès" in sites_csv and "Rad?s" not in sites_csv

    # 2.1, 2.2, 2.3, 2.5, 4.1 : structure HTML, novalidate, regex pattern, aria-label, #resultats/#carte indépendants
    html = client.get("/m1/").data.decode("utf-8")
    assert html.count("data-csv-form novalidate") == 2
    assert 'pattern="[A-Za-z0-9_\\-]+"' in html
    assert 'aria-label="Rechercher une commune par nom ou identifiant"' in html
    assert 'aria-label="Rechercher un site candidat par nom ou identifiant"' in html
    assert 'aria-label="Fichier CSV des communes"' in html
    assert 'aria-label="Fichier CSV des sites candidats"' in html
    assert 'id="carte" data-wizard-panel="4"' in html
    assert "gsap.min.js" in html

    # Résultat POST : input recherche d'affectation a bien un aria-label
    solved_html = client.post("/m1/", data={"action": "solve", "nb_centres": "1", "budget": "1000000", "communes": ["C1", "C2"], "sites": ["S1", "S2"]}).data.decode("utf-8")
    assert 'aria-label="Rechercher une commune dans les affectations"' in solved_html

    # 2.2 : .m1 [hidden] dans m1.css et mobile 375px
    css = (root / "static" / "css" / "m1.css").read_text(encoding="utf-8")
    assert ".m1 [hidden]{display:none!important}" in css
    assert ".m1-run-button{min-width:0;width:100%}" in css

    # 4.2 : pas de document.write dans m1.js
    js = (root / "static" / "js" / "m1.js").read_text(encoding="utf-8")
    assert "document.write" not in js and "document.open" not in js
    assert "syncPlotlyTheme" in js


def test_m1_qa_solve_options_avancees_et_sensibilite(isolated_m1_data):
    """Vérifie facteur_detour, rayon_max, capacite_max et l'analyse de sensibilité avec multicritère."""
    pytest.importorskip("gurobipy")
    data = tiny_data()

    base = solve(data, {"nb_centres": 1, "budget": 1000})
    detour = solve(data, {"nb_centres": 1, "budget": 1000, "facteur_detour": 1.3})
    assert detour["statut"] == "optimal"
    assert detour["analyse_multicritere"]["distance_ponderee"] == pytest.approx(base["analyse_multicritere"]["distance_ponderee"] * 1.3)

    # Budget trop faible pour ouvrir 2 cliniques (coûts 100k + 120k = 220k)
    data["sites_candidats"][0]["cout_fixe"] = 100000
    data["sites_candidats"][1]["cout_fixe"] = 120000
    infaisable_budget = solve(data, {"nb_centres": 2, "budget_max": 150000})
    assert infaisable_budget["statut"] == "infaisable"

    # Rayon maximal trop strict -> infaisable
    infaisable_rayon = solve(data, {"nb_centres": 1, "budget": 1000000, "rayon_max": 0.1})
    assert infaisable_rayon["statut"] == "infaisable"

    # Capacité maximale insuffisante pour tout concentrer sur 1 clinique (pop totale = 600)
    infaisable_cap = solve(data, {"nb_centres": 1, "budget": 1000000, "capacite_max": 400})
    assert infaisable_cap["statut"] == "infaisable"
    faisable_cap = solve(data, {"nb_centres": 2, "budget": 1000000, "capacite_max": 400})
    assert faisable_cap["statut"] == "optimal"

    # Route POST avec 2 sites candidats : vérifie sensibilité P=1..2 et tooltips carte sans '?'
    client = app_client()
    resp = client.post("/m1/", data={"action": "solve", "nb_centres": "1", "budget": "1000000", "communes": ["C1", "C2"], "sites": ["S1", "S2"]})
    assert resp.status_code == 200
    html = resp.data.decode("utf-8")
    assert 'id="resultats"' in html and 'id="carte"' in html
    assert html.index('id="resultats"') < html.index('id="carte"')
    assert html.index("</section>", html.index('id="resultats"')) < html.index('id="carte"')
    assert "Analyse de sensibilit&eacute;" in html
    assert "#4f46e5" in html

    # Carte comparative sans '?' corrompu dans les tooltips
    first = client.post("/m1/scenarios/solve", json={"nb_centres": 1, "budget": 1000000, "commune_ids": ["C1", "C2"], "site_ids": ["S1", "S2"]}).get_json()["scenario"]
    mapped = client.post("/m1/scenarios/map", json={"scenarios": [{"id": "initial", "name": "Scénario initial", "is_final": True, "commune_ids": first["commune_ids"], "site_ids": first["site_ids"], "solution": first["result"]["solution"]}]}).get_json()
    assert "Scénario initial ?" not in mapped["map_html"]
    assert "Zone de desserte ?" not in mapped["map_html"]


def test_m1_contrainte_budgetaire_sur_trois_budgets_et_score_multicritere():
    pytest.importorskip("gurobipy")
    data = tiny_data()
    for budget, expected_count in ((99, 0), (100, 1), (300, 2)):
        result = solve(data, {"nb_centres": 1 if budget < 300 else 2, "budget": budget})
        solution = result["solution"]
        if budget == 99:
            assert result["statut"] == "infaisable"
            continue
        assert solution["nb_centres"] == expected_count
        selected_cost = sum(site["cout_fixe"] for site in solution["sites_ouverts"])
        assert selected_cost == solution["cout_total"]
        assert selected_cost <= budget
        objective = sum(c["population"] * _distance(c, next(s for s in solution["sites_ouverts"] if s["id"] == solution["affectations"][c["id"]]["site_id"])) for c in data["communes"])
        criteria = result["analyse_multicritere"]
        assert criteria["distance_ponderee"] == pytest.approx(objective)
        assert result["objectif"] == pytest.approx(0.70 * criteria["distance_ponderee"] / criteria["d_ref"] + 0.30 * selected_cost / criteria["c_ref"])
        assert solution["budget_restant"] == pytest.approx(budget - selected_cost)


def test_m1_refuse_cout_manquant_sans_linventer():
    data = tiny_data()
    del data["sites_candidats"][0]["cout_fixe"]
    with pytest.raises(ValueError, match="manquant pour le site"):
        solve(data, {"nb_centres": 1, "budget": 500})


def test_m1_couts_resultats_correspondent_aux_couts_csv(isolated_m1_data):
    costs = {site["id"]: site["cout_fixe"] for site in m1_routes._load_m1_data()["sites_candidats"]}
    assert costs and all(cost > 0 for cost in costs.values())
    pytest.importorskip("gurobipy")
    response = app_client().post("/m1/", data={"action": "solve", "nb_centres": "1", "budget": "1000000", "communes": ["C1", "C2"], "sites": list(costs)})
    html = response.data.decode("utf-8")
    assert "Analyse multicrit&egrave;re" in html
    assert "Budget restant" in html and "Co&ucirc;t engag&eacute;" in html
    assert response.status_code == 200


def test_m1_resultats_numeriques_restent_disponibles_si_la_carte_echoue(isolated_m1_data, monkeypatch, caplog):
    pytest.importorskip("gurobipy")
    def broken_map(*args, **kwargs):
        raise RuntimeError("Erreur carte reproduite pour diagnostic")
    monkeypatch.setattr(m1_routes, "_make_map", broken_map)
    response = app_client().post("/m1/", data={
        "action": "solve", "nb_centres": "2", "budget": "1200000",
        "communes": ["C1", "C2"], "sites": ["S1", "S2"],
    }, headers={"X-Requested-With": "XMLHttpRequest", "Accept": "application/json"})
    assert response.status_code == 200
    payload = response.get_json()
    assert payload["ok"] is True and payload["step"] == 4
    assert 'id="resultats"' in payload["html"]
    assert "Analyse multicrit&egrave;re" in payload["html"]
    assert "<iframe" not in payload["html"]
    assert "Erreur carte reproduite pour diagnostic" in caplog.text


def test_m1_les_couts_influencent_le_choix_et_le_score_multicritere():
    pytest.importorskip("gurobipy")
    data = {
        "communes": [{"id": "C", "x": 0, "y": 0, "population": 1}],
        "sites_candidats": [
            {"id": "cheap", "x": 1, "y": 0, "cout_fixe": 0},
            {"id": "near", "x": 0, "y": 0, "cout_fixe": 1000},
        ],
    }
    result = solve(data, {"nb_centres": 1, "budget": 1000})
    criteria = result["analyse_multicritere"]
    assert result["solution"]["sites_ouverts"][0]["id"] == "near"
    assert criteria["d_ref"] == pytest.approx(_distance(data["communes"][0], data["sites_candidats"][0]))
    assert criteria["c_ref"] == 1000
    assert criteria["contribution_distance"] == pytest.approx(.70 * criteria["distance_normalisee"])
    assert criteria["contribution_cout"] == pytest.approx(.30 * criteria["cout_normalise"])
    assert result["objectif"] == pytest.approx(criteria["contribution_distance"] + criteria["contribution_cout"])


def test_m1_scenarios_reutilisent_les_references_de_normalisation(isolated_m1_data):
    pytest.importorskip("gurobipy")
    response = app_client().post("/m1/scenarios/solve", json={
        "nb_centres": 1, "budget": 1000000, "d_ref": 12345.0, "c_ref": 700000.0,
        "commune_ids": ["C1", "C2"], "site_ids": ["S1", "S2"],
    })
    assert response.status_code == 200
    payload = response.get_json()["scenario"]
    metrics = payload["result"]["metrics"]
    criteria = payload["result"]["analyse_multicritere"]
    assert payload["d_ref"] == metrics["d_ref"] == criteria["d_ref"] == 12345.0
    assert payload["c_ref"] == metrics["c_ref"] == criteria["c_ref"] == 700000.0
    assert payload["result"]["objectif"] == pytest.approx(
        .70 * criteria["distance_ponderee"] / 12345.0 + .30 * criteria["cout_total"] / 700000.0)


def test_m1_refuse_references_de_normalisation_non_positives():
    with pytest.raises(ValueError, match="strictement positif pour normaliser les distances"):
        solve(tiny_data(), {"nb_centres": 1, "budget": 1000, "d_ref": 0})
    with pytest.raises(ValueError, match="strictement positif pour normaliser"):
        solve(tiny_data(), {"nb_centres": 1, "budget": 1000, "c_ref": 0})
