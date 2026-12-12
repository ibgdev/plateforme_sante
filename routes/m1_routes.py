"""Routes et outils de persistance du module M1."""
from __future__ import annotations
import csv, io, json, os, re, tempfile
from math import ceil, isfinite
from pathlib import Path
from flask import Blueprint, Response, current_app, jsonify, render_template, request
from modules.m1_cliniques import solve

bp = Blueprint("m1", __name__, url_prefix="/m1")
from routes.storage import writable_dir

DATA_DIR = writable_dir(
    Path(__file__).resolve().parents[1] / "data",
    ("communes.csv", "sites_candidats.csv"),
)
COMMUNE_FIELDS = ["id", "nom", "x", "y", "population"]
SITE_FIELDS = ["id", "nom", "x", "y", "cout_fixe", "type"]


def _read_csv(filename, required):
    path = DATA_DIR / filename
    if not path.is_file():
        raise ValueError(f"Fichier de données absent : {filename}. Ajoutez les CSV communs dans le dossier data.")
    try:
        with path.open(encoding="utf-8-sig", newline="") as stream:
            reader = csv.DictReader(stream)
            if not reader.fieldnames or not set(required).issubset(reader.fieldnames):
                raise ValueError(f"Colonnes requises absentes dans {filename} : {', '.join(required)}.")
            return list(reader)
    except (OSError, UnicodeError, csv.Error) as exc:
        raise ValueError(f"Impossible de lire {filename} : {exc}") from exc


def _load_m1_data():
    communes = _read_csv("communes.csv", COMMUNE_FIELDS)
    sites_raw = _read_csv("sites_candidats.csv", ["id", "x", "y", "type"])
    communes = [c for c in communes if c.get("id") and c.get("nom")]
    sites = [s for s in sites_raw if str(s.get("type") or "clinique").strip().lower() == "clinique"]
    for c in communes:
        try:
            c["x"], c["y"], c["population"] = float(c["x"]), float(c["y"]), float(c["population"])
            if c["population"] <= 0 or not all(isfinite(c[k]) for k in ("x", "y", "population")):
                raise ValueError
            if not (-180 <= c["x"] <= 180 and -90 <= c["y"] <= 90):
                raise ValueError
        except (TypeError, ValueError, KeyError):
            raise ValueError(f"Données invalides pour la commune {c.get('nom') or c.get('id')} (longitude, latitude ou population).") from None
    for s in sites:
        try:
            s["x"], s["y"] = float(s["x"]), float(s["y"])
            s["nom"] = s.get("nom") or f"Site {s['id']}"
            if s.get("cout_fixe") not in (None, ""):
                s["cout_fixe"] = float(s["cout_fixe"])
                if not isfinite(s["cout_fixe"]) or s["cout_fixe"] < 0:
                    raise ValueError
            if not all(isfinite(s[k]) for k in ("x", "y")) or not (-180 <= s["x"] <= 180 and -90 <= s["y"] <= 90):
                raise ValueError
        except (TypeError, ValueError, KeyError):
            raise ValueError(f"Coordonnées ou coût fixe invalide pour le site {s.get('id')}.") from None
    if not communes:
        raise ValueError("Aucune commune valide n'est disponible.")
    if not sites:
        raise ValueError("Aucun site candidat de type clinique n'est disponible.")
    _ensure_unique(communes, "commune")
    _ensure_unique(sites, "site candidat")
    return {"communes": communes, "sites_candidats": sites}


def _ensure_unique(rows, label):
    identifiers = [str(row.get("id", "")).strip() for row in rows]
    if any(not value for value in identifiers) or len(set(identifiers)) != len(identifiers):
        raise ValueError(f"Les identifiants de chaque {label} doivent être présents et uniques.")


def _atomic_write(filename, fields, rows):
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    temp_name = None
    try:
        with tempfile.NamedTemporaryFile("w", encoding="utf-8", newline="", dir=DATA_DIR, suffix=".tmp", delete=False) as stream:
            temp_name = stream.name
            writer = csv.DictWriter(stream, fieldnames=fields, extrasaction="ignore")
            writer.writeheader()
            writer.writerows(rows)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temp_name, DATA_DIR / filename)
    finally:
        if temp_name and os.path.exists(temp_name):
            os.unlink(temp_name)


def _write_communes(rows):
    _ensure_unique(rows, "commune")
    _atomic_write("communes.csv", COMMUNE_FIELDS, rows)


def _write_sites(clinique_rows):
    """Met à jour M1 sans effacer les sites destinés aux autres modules."""
    path = DATA_DIR / "sites_candidats.csv"
    other_types = []
    if path.is_file():
        for row in _read_csv("sites_candidats.csv", ["id", "x", "y", "type"]):
            if str(row.get("type") or "clinique").strip().lower() != "clinique":
                other_types.append(row)
    _ensure_unique(clinique_rows, "site candidat clinique")
    other_ids = {str(row["id"]) for row in other_types}
    if any(str(row["id"]) in other_ids for row in clinique_rows):
        raise ValueError("Un identifiant est déjà utilisé par un site d'un autre module.")
    _atomic_write("sites_candidats.csv", SITE_FIELDS, other_types + clinique_rows)


def _valid_identifier(value):
    value = (value or "").strip()
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,40}", value):
        raise ValueError("L'identifiant doit contenir 1 à 40 caractères : lettres, chiffres, tirets ou soulignés.")
    return value


def _number(value, label, *, positive=False, nonnegative=False, minimum=None, maximum=None):
    try:
        number = float(value)
    except (TypeError, ValueError):
        raise ValueError(f"{label} doit être numérique.") from None
    if not isfinite(number) or (positive and number <= 0) or (nonnegative and number < 0):
        raise ValueError(f"Valeur invalide pour {label}.")
    if (minimum is not None and number < minimum) or (maximum is not None and number > maximum):
        raise ValueError(f"{label} est hors des limites autorisées.")
    return number


def _parse_nb_centres(raw_value) -> int:
    """Valide que P est un entier >= 1 avec un message français explicite."""
    text = "" if raw_value is None else str(raw_value).strip()
    if not text:
        raise ValueError("Le nombre de cliniques (P) doit être un entier supérieur ou égal à 1.")
    try:
        value = int(text)
    except ValueError:
        raise ValueError("Le nombre de cliniques (P) doit être un entier supérieur ou égal à 1.") from None
    if value < 1:
        raise ValueError("Le nombre de cliniques (P) doit être supérieur ou égal à 1.")
    return value


def _parse_optional_params(form) -> dict:
    """Extrait les options avancées de modélisation RO si elles sont renseignées."""
    extra: dict = {}
    raw_budget_max = (form.get("budget_max") or "").strip()
    if raw_budget_max:
        extra["budget_max"] = _number(raw_budget_max, "le budget maximal (DT)", nonnegative=True)
    raw_rayon = (form.get("rayon_max") or "").strip()
    if raw_rayon:
        extra["rayon_max"] = _number(raw_rayon, "le rayon maximal (km)", positive=True)
    raw_cap = (form.get("capacite_max") or "").strip()
    if raw_cap:
        extra["capacite_max"] = _number(raw_cap, "la capacité maximale par clinique", positive=True)
    raw_detour = (form.get("facteur_detour") or "").strip()
    if raw_detour:
        detour = _number(raw_detour, "le facteur de détour routier", minimum=1.0)
        if detour != 1.0:
            extra["facteur_detour"] = detour
    return extra


def _commune_from_form(form):
    return {"id": _valid_identifier(form.get("id")), "nom": (form.get("nom") or "").strip(),
            "x": _number(form.get("longitude"), "la longitude", minimum=-180, maximum=180),
            "y": _number(form.get("latitude"), "la latitude", minimum=-90, maximum=90),
            "population": _number(form.get("population"), "la population", positive=True)}


def _site_from_form(form):
    kind = (form.get("type") or "clinique").strip().lower()
    if kind != "clinique":
        raise ValueError("Seuls les sites de type clinique sont acceptés.")
    return {"id": _valid_identifier(form.get("id")), "nom": (form.get("nom") or "").strip(),
            "x": _number(form.get("longitude"), "la longitude", minimum=-180, maximum=180),
            "y": _number(form.get("latitude"), "la latitude", minimum=-90, maximum=90),
            "cout_fixe": _number(form.get("cout_fixe", "0") or "0", "le coût fixe", nonnegative=True), "type": kind}


def _save_entity(rows, new_row, old_id, kind):
    if not new_row["nom"]:
        raise ValueError("Le nom est obligatoire.")
    e = "e" if kind == "Commune" else ""
    old_id = (old_id or "").strip()
    if old_id:
        index = next((i for i, row in enumerate(rows) if str(row["id"]) == old_id), None)
        if index is None:
            raise ValueError("L'enregistrement à modifier n'existe plus.")
        if any(i != index and str(row["id"]) == new_row["id"] for i, row in enumerate(rows)):
            raise ValueError("Cet identifiant est déjà utilisé.")
        rows[index] = new_row
        return rows, f"{kind} {new_row['id']} modifié{e} avec succès."
    if any(str(row["id"]) == new_row["id"] for row in rows):
        raise ValueError("Cet identifiant est déjà utilisé.")
    rows.append(new_row)
    return rows, f"{kind} {new_row['id']} ajouté{e} avec succès."


def _csv_records(upload, kind):
    if not upload or not upload.filename:
        raise ValueError("Choisissez un fichier CSV à importer.")
    if Path(upload.filename).suffix.lower() != ".csv":
        raise ValueError("Le format du fichier est invalide. Sélectionnez un fichier .csv.")
    raw = upload.read()
    if len(raw) > 2_000_000:
        raise ValueError("Le fichier CSV dépasse la limite de 2 Mo.")
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise ValueError("Le fichier doit être encodé en UTF-8.") from None
    try:
        dialect = csv.Sniffer().sniff(text[:2048], delimiters=",;\t")
    except csv.Error:
        dialect = csv.excel
    reader = csv.DictReader(io.StringIO(text), dialect=dialect)
    if not reader.fieldnames:
        raise ValueError("Le fichier CSV est vide ou ne contient pas d'en-tête.")
    headers = {name.strip().lower(): name for name in reader.fieldnames if name}
    def get(row, *names, default=None):
        for name in names:
            original = headers.get(name)
            if original is not None and row.get(original) not in (None, ""):
                return row[original]
        return default
    rows = []
    for line, row in enumerate(reader, start=2):
        try:
            values = {"id": _valid_identifier(get(row, "id")),
                      "nom": (get(row, "nom", "name") or "").strip(),
                      "x": _number(get(row, "x", "longitude", "lon"), "la longitude", minimum=-180, maximum=180),
                      "y": _number(get(row, "y", "latitude", "lat"), "la latitude", minimum=-90, maximum=90)}
            if not values["nom"]:
                raise ValueError("le nom est obligatoire")
            if kind == "communes":
                values["population"] = _number(get(row, "population", "pop"), "la population", positive=True)
            else:
                values["cout_fixe"] = _number(get(row, "cout_fixe", "cout", "cost", default="0"), "le coût fixe", nonnegative=True)
                values["type"] = (get(row, "type", default="clinique") or "clinique").strip().lower()
                if values["type"] != "clinique":
                    raise ValueError("le type doit être clinique")
            rows.append(values)
        except ValueError as exc:
            raise ValueError(f"Ligne {line} : {exc}") from None
    if not rows:
        raise ValueError("Le fichier ne contient aucune ligne de données.")
    _ensure_unique(rows, "enregistrement importé")
    return rows


def _handle_management(action):
    if action in ("import_communes", "import_sites"):
        kind = "communes" if action == "import_communes" else "sites"
        rows = _csv_records(request.files.get("fichier_csv"), kind)
        n = len(rows)
        if kind == "communes":
            _write_communes(rows)
            pl = "s" if n > 1 else ""
            return f"{n} commune{pl} importée{pl}."
        _write_sites(rows)
        pl = "s" if n > 1 else ""
        return f"{n} site{pl} candidat{pl} clinique{pl} importé{pl}. Les autres types de sites sont conservés."

    data = _load_m1_data()
    if action == "save_commune":
        rows, message = _save_entity(data["communes"], _commune_from_form(request.form), request.form.get("old_id"), "Commune")
        _write_communes(rows)
    elif action == "delete_commune":
        identifier = request.form.get("id", "")
        rows = [row for row in data["communes"] if str(row["id"]) != identifier]
        if len(rows) == len(data["communes"]):
            raise ValueError("Cette commune n'existe plus.")
        if not rows:
            raise ValueError("La dernière commune ne peut pas être supprimée.")
        _write_communes(rows)
        message = f"Commune {identifier} supprimée."
    elif action == "save_site":
        rows, message = _save_entity(data["sites_candidats"], _site_from_form(request.form), request.form.get("old_id"), "Site candidat")
        _write_sites(rows)
    elif action == "delete_site":
        identifier = request.form.get("id", "")
        rows = [row for row in data["sites_candidats"] if str(row["id"]) != identifier]
        if len(rows) == len(data["sites_candidats"]):
            raise ValueError("Ce site candidat n'existe plus.")
        if not rows:
            raise ValueError("Le dernier site candidat clinique ne peut pas être supprimé.")
        _write_sites(rows)
        message = f"Site candidat {identifier} supprimé."
    else:
        raise ValueError("Action de gestion inconnue.")
    return message


def _make_map(communes, sites, solution=None):
    import folium
    from html import escape
    points = [(float(row["y"]), float(row["x"])) for row in communes + sites]
    center = [sum(point[0] for point in points) / len(points), sum(point[1] for point in points) / len(points)]
    carte = folium.Map(location=center, zoom_start=10, tiles="OpenStreetMap", control_scale=True, prefer_canvas=True)
    opened = {_id(site): site for site in solution["sites_ouverts"]} if solution else {}
    assignments = solution["affectations"] if solution else {}
    commune_color = "#4f46e5"
    excluded_color = "#aebbb4"
    assignment_color = "#6366f1"
    sites_by_id = {_id(site): site for site in sites}
    for commune in communes:
        cid = _id(commune)
        allocation = assignments.get(cid)
        color = commune_color if allocation or not solution else excluded_color
        radius = max(5, min(15, 5 + float(commune["population"]) ** .5 / 45))
        content = f"<b>{escape(str(commune['nom']))}</b><br>Population : {float(commune['population']):,.0f}"
        if allocation:
            assigned_site = sites_by_id.get(str(allocation["site_id"]), {})
            clinic_name = str(assigned_site.get("nom") or allocation["site_id"])
            content += f"<br>Clinique : {escape(clinic_name)}<br>Distance : {float(allocation['distance']):.2f} km"
        elif solution:
            content += "<br>Commune non incluse dans cette optimisation"
        folium.CircleMarker([float(commune["y"]), float(commune["x"])], radius=radius, color=color, fill=True, fill_color=color,
                            fill_opacity=.78, tooltip=escape(str(commune["nom"])), popup=folium.Popup(content, max_width=260)).add_to(carte)
        if allocation and allocation["site_id"] in opened:
            site = opened[allocation["site_id"]]
            folium.PolyLine([[float(commune["y"]), float(commune["x"])], [float(site["y"]), float(site["x"])]],
                            color=assignment_color, weight=2, opacity=.7, tooltip=f"{float(allocation['distance']):.2f} km").add_to(carte)
    for site in sites:
        sid = _id(site)
        selected = sid in opened
        popup = f"<b>{escape(str(site.get('nom') or sid))}</b><br>ID : {escape(sid)}"
        if site.get("cout_fixe") not in (None, ""):
            popup += f"<br>Coût estimatif d'implantation (DT) : {float(site['cout_fixe']):,.0f} DT"
        popup += "<br>Clinique retenue" if selected else "<br>Site candidat"
        folium.Marker([float(site["y"]), float(site["x"])], tooltip=str(site.get("nom") or sid), popup=folium.Popup(popup, max_width=260),
                      icon=folium.Icon(color="orange" if selected else "gray", icon="plus-sign" if selected else "map-marker", prefix="glyphicon")).add_to(carte)
    carte.fit_bounds(points, padding=(24, 24))
    folium.LayerControl().add_to(carte)
    return carte._repr_html_()


def _make_scenario_comparison_map(data, scenarios):
    import folium
    from html import escape

    points = [(float(row["y"]), float(row["x"])) for row in data["communes"] + data["sites_candidats"]]
    if not points:
        raise ValueError("Aucune coordonnée n'est disponible pour la carte comparative.")
    center = [sum(point[0] for point in points) / len(points), sum(point[1] for point in points) / len(points)]
    carte = folium.Map(location=center, zoom_start=10, tiles="OpenStreetMap", control_scale=True, prefer_canvas=True)
    palette = ["#4f46e5", "#7357c8", "#d97706", "#2563a6", "#bc4c79", "#548235", "#07839a", "#ac6d18"]
    communes = {_id(row): row for row in data["communes"]}
    sites = {_id(row): row for row in data["sites_candidats"]}
    bounds = []
    final_index = next((index for index, item in enumerate(scenarios) if item.get("is_final")), 0)

    for index, scenario in enumerate(scenarios):
        name = str(scenario.get("name") or f"Scénario {index + 1}")
        color = palette[index % len(palette)]
        selected_communes = {str(value) for value in scenario.get("commune_ids", [])}
        selected_sites = {str(value) for value in scenario.get("site_ids", [])}
        solution = scenario.get("solution") or {}
        opened_rows = solution.get("sites_ouverts") or []
        opened = {_id(row): row for row in opened_rows if isinstance(row, dict)}
        assignments = solution.get("affectations") or {}
        if (not opened or not selected_communes.issubset(communes) or not selected_sites.issubset(sites)
                or not set(opened).issubset(selected_sites) or set(assignments) != selected_communes):
            raise ValueError(f"Le scénario {name} ne contient pas de solution cartographique cohérente.")
        if any(cid not in selected_communes or not isinstance(allocation, dict) or allocation.get("site_id") not in opened for cid, allocation in assignments.items()):
            raise ValueError(f"Les affectations du scénario {name} sont invalides.")
        if any(not isfinite(float(allocation.get("distance", -1))) or float(allocation.get("distance", -1)) < 0 for allocation in assignments.values()):
            raise ValueError(f"Les distances du scénario {name} sont invalides.")

        group = folium.FeatureGroup(name=f"{escape(name)} — {len(opened)} clinique(s)", show=index == final_index)
        served_radius = {sid: 0.0 for sid in opened}
        for cid in selected_communes:
            commune = communes[cid]
            allocation = assignments.get(cid)
            radius = max(5, min(15, 5 + float(commune["population"]) ** .5 / 45))
            popup = f"<b>{escape(str(commune['nom']))}</b><br>Population : {float(commune['population']):,.0f}"
            if allocation:
                sid = str(allocation["site_id"])
                distance = float(allocation.get("distance", 0))
                popup += f"<br>Clinique : {escape(sid)}<br>Distance : {distance:.2f} km"
                served_radius[sid] = max(served_radius[sid], distance * 1000)
                site = sites[sid]
                folium.PolyLine([[float(commune["y"]), float(commune["x"])], [float(site["y"]), float(site["x"])]],
                                color=color, weight=2.5, opacity=.7, tooltip=f"{escape(name)} — {distance:.2f} km").add_to(group)
            folium.CircleMarker([float(commune["y"]), float(commune["x"])], radius=radius, color=color,
                                fill=True, fill_color=color, fill_opacity=.78, tooltip=f"{escape(name)} — {escape(str(commune['nom']))}",
                                popup=folium.Popup(popup, max_width=260)).add_to(group)
            bounds.append([float(commune["y"]), float(commune["x"])])
        for sid, site in opened.items():
            location = [float(site["y"]), float(site["x"])]
            folium.CircleMarker(location, radius=9, color=color, weight=3, fill=True, fill_color=color,
                                fill_opacity=.95, tooltip=f"{escape(name)} — Clinique retenue : {escape(str(site.get('nom') or sid))}",
                                popup=folium.Popup(f"<b>{escape(str(site.get('nom') or sid))}</b><br>Scénario : {escape(name)}<br>ID : {escape(sid)}", max_width=260)).add_to(group)
            if served_radius[sid] > 0:
                folium.Circle(location, radius=served_radius[sid], color=color, weight=1, opacity=.42,
                              fill=True, fill_color=color, fill_opacity=.035,
                              tooltip=f"Zone de desserte — {escape(name)}").add_to(group)
            bounds.append(location)
        group.add_to(carte)

    if bounds:
        carte.fit_bounds(bounds, padding=(24, 24))
    folium.LayerControl(collapsed=False).add_to(carte)
    return carte._repr_html_()


def _id(obj):
    return str(obj.get("id", obj.get("nom", "")))


def _result_context(data, result):
    if not result or result.get("statut") == "infaisable" or not result.get("solution", {}).get("affectations"):
        return {}, [], [], None
    solution = result["solution"]
    communes = {_id(row): row for row in data["communes"]}
    sites = {_id(row): row for row in data["sites_candidats"]}
    stats = {sid: {"site": sites[sid], "population": 0.0, "communes": 0, "distances": []} for sid in (_id(row) for row in solution["sites_ouverts"])}
    rows = []
    for cid, allocation in solution["affectations"].items():
        commune = communes[cid]
        sid = allocation["site_id"]
        stats[sid]["population"] += float(commune["population"])
        stats[sid]["communes"] += 1
        stats[sid]["distances"].append(float(allocation["distance"]))
        rows.append({"id": cid, "commune": commune["nom"], "population": float(commune["population"]), "clinique": sid,
                     "clinique_nom": sites[sid].get("nom") or sid, "distance": float(allocation["distance"])})
    rows.sort(key=lambda row: row["distance"], reverse=True)
    clinics = sorted(stats.values(), key=lambda item: item["population"], reverse=True)
    total_population = sum(row["population"] for row in rows)
    analysis = {"population": total_population, "covered": len(rows), "max_distance": rows[0] if rows else None,
                "top_clinic": clinics[0] if clinics else None,
                "mean_distance": sum(row["population"] * row["distance"] for row in rows) / total_population if total_population else 0}
    return stats, clinics, rows, analysis


def _distance_summary(rows):
    if not rows:
        return {"minimum": None, "maximum": None, "total": 0, "width": None, "bins": [],
                "most_common": {"label": "-", "count": 0}, "most_common_bands": [],
                "farthest": {"label": "-", "count": 0},
                "interpretation": "Aucune commune affectée ne dispose d’une distance à interpréter pour cette optimisation."}
    distances = [float(row["distance"]) for row in rows]
    minimum, maximum = min(distances), max(distances)
    width = max(1, ceil(maximum / 6))
    count = max(1, ceil(maximum / width))
    bins = [{"low": index * width, "high": (index + 1) * width,
             "label": f"{index * width}-{(index + 1) * width} km", "count": 0} for index in range(count)]
    for distance in distances:
        index = min(int(distance // width), count - 1)
        bins[index]["count"] += 1
    max_count = max(band["count"] for band in bins)
    most_common_bands = [band for band in bins if band["count"] == max_count]
    most_common = most_common_bands[0]
    farthest = next((band for band in reversed(bins) if band["count"]), bins[-1])
    total = len(rows)
    if len(most_common_bands) > 1:
        labels = " et ".join(band["label"] for band in most_common_bands)
        frequency_text = f"Les tranches {labels} sont à égalité au premier rang, avec {max_count} commune(s) chacune sur {total}."
    else:
        frequency_text = f"La tranche la plus fréquente est {most_common['label']}, avec {max_count} commune(s) sur {total}."
    farthest_text = f"La tranche la plus éloignée qui contient des communes est {farthest['label']} ({farthest['count']} commune(s))."
    distance_text = f"Les distances observées vont de {minimum:.2f} à {maximum:.2f} km."
    attention_text = (" Ces communes sont les plus éloignées selon les distances calculées; leur accessibilité géographique peut être examinée plus en détail."
                      if farthest["count"] < total or farthest["low"] > 0 else "")
    return {"minimum": minimum, "maximum": maximum, "total": total, "width": width, "bins": bins,
            "most_common": most_common, "most_common_bands": most_common_bands,
            "farthest": farthest, "interpretation": f"{frequency_text} {farthest_text} {distance_text}{attention_text}"}


def _charts(distance_summary):
    bins = distance_summary.get("bins", [])
    if not bins:
        return None
    try:
        import plotly.graph_objects as go
    except ImportError:
        return None
    figure = go.Figure(go.Bar(x=[band["label"] for band in bins], y=[band["count"] for band in bins],
                              text=[band["count"] for band in bins], textposition="outside",
                              marker_color="#4f46e5", hovertemplate="%{x}<br>%{y} commune(s)<extra></extra>"))
    figure.update_layout(
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        height=390,
        margin=dict(l=55, r=25, t=24, b=65),
        xaxis_title="Distance géodésique (km)",
        yaxis_title="Nombre de communes",
        xaxis=dict(gridcolor="rgba(148, 163, 184, 0.24)", zerolinecolor="rgba(148, 163, 184, 0.3)"),
        yaxis=dict(rangemode="tozero", dtick=1, gridcolor="rgba(148, 163, 184, 0.24)", zerolinecolor="rgba(148, 163, 184, 0.3)"),
        bargap=.22,
        font=dict(family="Inter, system-ui, sans-serif", color="#475569"),
    )
    return figure.to_html(full_html=False, include_plotlyjs=False, config={"displayModeBar": False, "responsive": True})


def _sensitivity_analysis(subset, base_params, base_result):
    """Calcule la sensibilité distance moyenne / coût total pour P = 1..min(|sites|, 12)."""
    if not base_result or getattr(solve, "__module__", "") != "modules.m1_cliniques":
        return []
    sites = subset.get("sites_candidats") or []
    max_p = min(len(sites), 12)
    if max_p < 2:
        return []
    rows = []
    chosen_p = base_params.get("nb_centres")
    for p_val in range(1, max_p + 1):
        if p_val == chosen_p:
            res = base_result
        else:
            p_params = {**base_params, "nb_centres": p_val}
            try:
                res = solve(subset, p_params)
            except (ValueError, RuntimeError):
                rows.append({"p": p_val, "faisable": False, "distance_moyenne": None, "cout_total": None})
                continue
        sol = res.get("solution") or {}
        if res.get("statut") == "infaisable" or not sol.get("affectations"):
            rows.append({"p": p_val, "faisable": False, "distance_moyenne": None, "cout_total": None})
            continue
        opened = sol.get("sites_ouverts") or []
        costs = [float(s["cout_fixe"]) for s in opened if s.get("cout_fixe") not in (None, "")]
        cost_total = sum(costs) if opened and len(costs) == len(opened) else None
        rows.append({
            "p": p_val,
            "faisable": True,
            "distance_moyenne": round(float(sol.get("distance_moyenne", 0.0)), 3),
            "cout_total": cost_total,
        })
    return rows


def _sensitivity_chart(rows):
    feasible = [row for row in rows if row.get("faisable")]
    if len(feasible) < 2:
        return None
    try:
        import plotly.graph_objects as go
        from plotly.subplots import make_subplots
    except ImportError:
        return None
    has_costs = any(row.get("cout_total") is not None for row in feasible)
    fig = make_subplots(specs=[[{"secondary_y": has_costs}]])
    x_vals = [f"P={row['p']}" for row in feasible]
    fig.add_trace(
        go.Scatter(
            x=x_vals,
            y=[row["distance_moyenne"] for row in feasible],
            mode="lines+markers",
            name="Distance moyenne (km)",
            line=dict(color="#4f46e5", width=3),
            marker=dict(size=8, color="#4f46e5"),
            hovertemplate="%{x}<br>Distance moy. : %{y:.2f} km<extra></extra>",
        ),
        secondary_y=False,
    )
    if has_costs:
        fig.add_trace(
            go.Scatter(
                x=x_vals,
                y=[row["cout_total"] for row in feasible],
                mode="lines+markers",
                name="Coût d'implantation (DT)",
                line=dict(color="#d97706", width=2.5, dash="dot"),
                marker=dict(size=7, color="#d97706"),
                hovertemplate="%{x}<br>Coût : %{y:,.0f} DT<extra></extra>",
            ),
            secondary_y=True,
        )
        fig.update_yaxes(title_text="Coût total (DT)", secondary_y=True, showgrid=False)
    fig.update_yaxes(
        title_text="Distance moyenne pondérée (km)",
        secondary_y=False,
        rangemode="tozero",
        gridcolor="rgba(148, 163, 184, 0.24)",
        zerolinecolor="rgba(148, 163, 184, 0.3)",
    )
    fig.update_xaxes(title_text="Nombre de cliniques ouvertes (P)", gridcolor="rgba(148, 163, 184, 0.24)")
    fig.update_layout(
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        height=360,
        margin=dict(l=55, r=55 if has_costs else 25, t=30, b=55),
        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1),
        font=dict(family="Inter, system-ui, sans-serif", color="#475569"),
    )
    return fig.to_html(full_html=False, include_plotlyjs=False, config={"displayModeBar": False, "responsive": True})


def _render(data=None, params=None, result=None, error=None, notice=None, selected_communes=None, selected_sites=None, manager_kind=None, manager_view=None, current_step=1, sensitivity_rows=None):
    data = data or {"communes": [], "sites_candidats": []}
    communes, sites = data["communes"], data["sites_candidats"]
    selected_communes = set(selected_communes if selected_communes is not None else (_id(row) for row in communes))
    selected_sites = set(selected_sites if selected_sites is not None else (_id(row) for row in sites))
    stats, clinics, assignments, analysis = _result_context(data, result)
    map_error = None
    try:
        map_html = _make_map(communes, sites, result["solution"] if result and result.get("statut") != "infaisable" else None) if communes and sites else None
    except ImportError:
        map_html = None
        map_error = "Folium n'est pas disponible dans l'environnement Python actif. Les résultats numériques restent affichés."
        current_app.logger.exception("Folium indisponible lors du rendu de la carte M1")
    except Exception as exc:
        map_html = None
        map_error = "La carte n'a pas pu être générée. Les résultats numériques restent affichés."
        current_app.logger.exception("Échec de génération de la carte M1 : %s", exc)
    distance_summary = _distance_summary(assignments)
    graph_html = _charts(distance_summary)
    sensitivity_rows = sensitivity_rows or []
    sensitivity_graph_html = _sensitivity_chart(sensitivity_rows)
    export_json = json.dumps([{key: row[key] for key in ("commune", "clinique", "population", "distance")} for row in assignments], ensure_ascii=False)
    communes_population = sum(float(row["population"]) for row in communes)
    site_costs = [float(site["cout_fixe"]) for site in sites if site.get("cout_fixe") not in (None, "")]
    sites_cost_total = sum(site_costs) if len(site_costs) == len(sites) and sites else None
    opened_sites = result.get("solution", {}).get("sites_ouverts", []) if result else []
    opened_costs = [float(site["cout_fixe"]) for site in opened_sites if site.get("cout_fixe") not in (None, "")]
    result_cost_total = sum(opened_costs) if opened_sites and len(opened_costs) == len(opened_sites) else (0.0 if result and result.get("statut") == "infaisable" else None)
    raw_budget = (params or {}).get("budget")
    if raw_budget in (None, ""):
        raw_budget = result.get("solution", {}).get("budget", 0) if result else 0
    budget = float(raw_budget or 0)
    remaining_budget = max(0.0, budget - result_cost_total) if result_cost_total is not None else None
    budget_used_percent = (100 * result_cost_total / budget) if budget > 0 and result_cost_total is not None else (0.0 if result_cost_total == 0 else None)
    criteria = (result.get("analyse_multicritere") or {}) if result else {}
    initial_scenario_metrics = {
        "clinics": result.get("solution", {}).get("nb_centres") if result else None,
        "covered": len(assignments),
        "population": analysis["population"] if analysis else None,
        "weighted_distance": criteria.get("distance_ponderee") if criteria else (analysis["mean_distance"] if analysis else None),
        "max_distance": max((row["distance"] for row in assignments), default=None),
        "cost_total": result_cost_total,
        "budget": budget,
        "budget_remaining": remaining_budget,
        "d_ref": criteria.get("d_ref") if criteria else None,
        "c_ref": criteria.get("c_ref") if criteria else None,
        "objective": result.get("objectif") if result else None,
    }
    return render_template(
        "m1_cliniques.html", communes=communes, sites=sites, params=params or {"nb_centres": 1, "budget": ""},
        result=result, error=error, notice=notice, carte_html=map_html, map_error=map_error,
        graph_html=graph_html, sensitivity_rows=sensitivity_rows, sensitivity_graph_html=sensitivity_graph_html,
        stats=stats, clinics=clinics, assignments=assignments, analysis=analysis, distance_summary=distance_summary,
        selected_communes=selected_communes, selected_sites=selected_sites, export_json=export_json,
        manager_kind=manager_kind, manager_view=manager_view, communes_population=communes_population,
        sites_cost_total=sites_cost_total, result_cost_total=result_cost_total, budget=budget,
        remaining_budget=remaining_budget, budget_used_percent=budget_used_percent,
        initial_scenario_metrics=initial_scenario_metrics, initial_scenario_assignments=assignments,
        current_step=current_step,
    )


@bp.route("/", methods=["GET", "POST"])
def page_m1():
    data, error, result, notice = None, None, None, None
    params = {"nb_centres": 1, "budget": ""}
    selected_communes = selected_sites = None
    manager_kind = manager_view = None
    sensitivity_rows = []
    current_step = 1
    try:
        data = _load_m1_data()
    except ValueError as exc:
        error = str(exc)
    if request.method == "GET" and request.args.get("nouvelle") == "1":
        # A new run is a fresh request: selections/results live only in the previous response.
        selected_communes = selected_sites = None
    if request.method == "POST":
        action = request.form.get("action", "solve")
        if action != "solve":
            manager_kind = "communes" if "commune" in action else "sites"
            manager_view = "import" if action.startswith("import_") else "overview"
            try:
                current_step = int(request.form.get("wizard_step", "1"))
            except ValueError:
                current_step = 1
            current_step = min(3, max(1, current_step))
            try:
                params["nb_centres"] = _parse_nb_centres(request.form.get("wizard_nb_centres", "1"))
                params["budget"] = request.form.get("wizard_budget", "")
            except ValueError:
                params["nb_centres"] = 1
            try:
                notice = _handle_management(action)
                data = _load_m1_data()
                error = None
            except (ValueError, OSError) as exc:
                error = str(exc)
                if action.startswith("import_"):
                    manager_view = "import"
                if data is None:
                    try: data = _load_m1_data()
                    except ValueError: pass
            if data:
                available_communes = {_id(row) for row in data["communes"]}
                available_sites = {_id(row) for row in data["sites_candidats"]}
                if "wizard_communes" in request.form:
                    selected_communes = set(request.form.getlist("wizard_communes")) & available_communes
                if "wizard_sites" in request.form:
                    selected_sites = set(request.form.getlist("wizard_sites")) & available_sites
        elif data:
            current_step = 3
            selected_communes = set(request.form.getlist("communes"))
            selected_sites = set(request.form.getlist("sites"))
            try:
                params["nb_centres"] = _parse_nb_centres(request.form.get("nb_centres", ""))
                raw_budget = request.form.get("budget")
                if raw_budget in (None, "") and (request.form.get("budget_max") or "").strip():
                    raw_budget = request.form.get("budget_max")
                params["budget"] = _number(raw_budget, "le budget total", nonnegative=True)
                params.update(_parse_optional_params(request.form))
                if not selected_communes: raise ValueError("Sélectionnez au moins une commune.")
                if not selected_sites: raise ValueError("Sélectionnez au moins un site candidat.")
                subset = {"communes": [row for row in data["communes"] if _id(row) in selected_communes],
                          "sites_candidats": [row for row in data["sites_candidats"] if _id(row) in selected_sites]}
                if len(subset["communes"]) != len(selected_communes) or len(subset["sites_candidats"]) != len(selected_sites):
                    raise ValueError("La sélection contient des éléments qui ne sont plus disponibles.")
                result = solve(subset, params)
                sensitivity_rows = _sensitivity_analysis(subset, params, result)
                current_step = 4
            except Exception as exc:
                error = str(exc)
                current_step = 1 if not selected_communes else (2 if not selected_sites else 3)
    expects_json = (request.headers.get("X-Requested-With", "").lower() == "xmlhttprequest"
                    or request.accept_mimetypes["application/json"] > request.accept_mimetypes["text/html"])
    try:
        rendered = _render(data=data, params=params, result=result, error=error, notice=notice,
                           selected_communes=selected_communes, selected_sites=selected_sites,
                           manager_kind=manager_kind, manager_view=manager_view, current_step=current_step,
                           sensitivity_rows=sensitivity_rows)
    except Exception as exc:
        current_app.logger.exception("Erreur lors du rendu des résultats M1")
        if expects_json:
            return jsonify(ok=False, error=f"Les résultats ont été calculés, mais leur affichage a échoué : {exc}"), 500
        raise
    if expects_json:
        if error or result is None:
            return jsonify(ok=False, error=error or "Le calcul n'a pas retourné de résultat.", step=current_step), 422
        has_result_panel = 'id="resultats"' in rendered
        if not has_result_panel:
            current_app.logger.error("M1: panneau des résultats absent après optimisation (statut=%s)", result.get("statut"))
            return jsonify(ok=False, error="Le solveur a terminé, mais le panneau des résultats n'a pas pu être rendu.", step=3), 500
        return jsonify(ok=True, step=4, result={
            "statut": result.get("statut"),
            "objectif": result.get("objectif"),
            "analyse_multicritere": result.get("analyse_multicritere"),
            "temps": result.get("temps"),
        }, html=rendered)
    return rendered


@bp.post("/scenarios/solve")
def solve_scenario():
    """Exécute le véritable solveur P-Médian multicritère pour un scénario de comparaison."""
    payload = request.get_json(silent=True) or {}
    try:
        data = _load_m1_data()
        commune_ids = [str(value) for value in payload.get("commune_ids", [])]
        site_ids = [str(value) for value in payload.get("site_ids", [])]
        if not commune_ids or not site_ids:
            raise ValueError("Sélectionnez au moins une commune et un site candidat.")
        if len(set(commune_ids)) != len(commune_ids) or len(set(site_ids)) != len(site_ids):
            raise ValueError("Les sélections contiennent des identifiants en double.")
        communes_by_id = {_id(row): row for row in data["communes"]}
        sites_by_id = {_id(row): row for row in data["sites_candidats"]}
        if not set(commune_ids).issubset(communes_by_id) or not set(site_ids).issubset(sites_by_id):
            raise ValueError("Une commune ou un site sélectionné n'est plus disponible.")
        subset = {"communes": [communes_by_id[cid] for cid in commune_ids],
                  "sites_candidats": [sites_by_id[sid] for sid in site_ids]}
        params = {
            "nb_centres": _parse_nb_centres(payload.get("nb_centres")),
            "budget": payload.get("budget"),
            "d_ref": payload.get("d_ref"),
            "c_ref": payload.get("c_ref"),
        }
        for key in ("rayon_max", "capacite_max", "facteur_detour", "budget_max"):
            if payload.get(key) not in (None, ""):
                params[key] = payload.get(key)
        result = solve(subset, params)
        if result.get("statut") == "infaisable" or not result.get("solution", {}).get("affectations"):
            raise ValueError("Le modèle P-Médian n'a pas trouvé de solution faisable pour ce scénario.")
        _, clinics, assignments, analysis = _result_context(subset, result)
        opened = result["solution"].get("sites_ouverts", [])
        costs = [float(site["cout_fixe"]) for site in opened if site.get("cout_fixe") not in (None, "")]
        cost_total = sum(costs) if opened and len(costs) == len(opened) else 0.0
        solution = result["solution"]
        criteria = result.get("analyse_multicritere") or {}
        budget_val = float(params["budget"])
        scenario_result = {
            "statut": result["statut"],
            "objectif": result.get("objectif"),
            "analyse_multicritere": criteria,
            "temps": result.get("temps"),
            "solution": {
                "sites_ouverts": opened, "affectations": solution["affectations"],
                "nb_centres": solution.get("nb_centres"), "nb_communes": solution.get("nb_communes"),
                "population_totale": solution.get("population_totale"),
                "distance_moyenne": solution.get("distance_moyenne"),
                "distance_maximale": solution.get("distance_maximale"),
            },
            "metrics": {
                "clinics": solution.get("nb_centres"), "covered": len(assignments),
                "population": analysis["population"],
                "weighted_distance": criteria.get("distance_ponderee"),
                "max_distance": max((row["distance"] for row in assignments), default=None),
                "distance_ponderee": criteria.get("distance_ponderee"),
                "d_ref": criteria.get("d_ref"), "c_ref": criteria.get("c_ref"),
                "cost_total": cost_total, "budget": budget_val,
                "budget_remaining": budget_val - cost_total,
                "objective": result.get("objectif"),
            },
            "assignments": assignments,
        }
        return jsonify(ok=True, scenario={
            "result": scenario_result, "commune_ids": commune_ids, "site_ids": site_ids,
            "nb_centres": int(params["nb_centres"]), "budget": budget_val,
            "d_ref": criteria.get("d_ref"), "c_ref": criteria.get("c_ref"),
        })
    except (ValueError, TypeError) as exc:
        return jsonify(ok=False, error=str(exc)), 400
    except Exception as exc:
        current_app.logger.exception("Échec du calcul d'un scénario de comparaison M1")
        return jsonify(ok=False, error=f"Le solveur P-Médian n'a pas pu calculer ce scénario : {exc}"), 500


@bp.post("/scenarios/map")
def scenario_comparison_map():
    """Construit la carte Folium comparant les solutions réellement calculées."""
    payload = request.get_json(silent=True) or {}
    try:
        data = _load_m1_data()
        scenarios = payload.get("scenarios") or []
        if not scenarios:
            raise ValueError("Aucun scénario calculé à afficher.")
        map_html = _make_scenario_comparison_map(data, scenarios)
        if "<iframe" not in map_html:
            raise ValueError("Folium n'a pas rendu la carte interactive.")
        return jsonify(ok=True, map_html=map_html)
    except (ValueError, TypeError) as exc:
        return jsonify(ok=False, error=str(exc)), 400
    except ImportError:
        current_app.logger.exception("Folium indisponible pour la carte de comparaison")
        return jsonify(ok=False, error="La carte comparative est indisponible : Folium n'est pas installé."), 500
    except Exception as exc:
        current_app.logger.exception("Échec du rendu de la carte comparative")
        return jsonify(ok=False, error=f"La carte comparative n'a pas pu être rendue : {exc}"), 500


@bp.post("/export.csv")
def export_csv():
    try:
        rows = json.loads(request.form.get("export_data", ""))
        if not isinstance(rows, list): raise ValueError
    except (ValueError, TypeError):
        return Response("Données d'export invalides.", status=400, mimetype="text/plain")
    stream = io.StringIO(newline="")
    writer = csv.writer(stream)
    writer.writerow(["Commune", "Clinique affectée", "Population", "Distance (km)"])
    for row in rows:
        if isinstance(row, dict): writer.writerow([row.get(key, "") for key in ("commune", "clinique", "population", "distance")])
    return Response("\ufeff" + stream.getvalue(), mimetype="text/csv", headers={"Content-Disposition": "attachment; filename=resultats_m1.csv"})
