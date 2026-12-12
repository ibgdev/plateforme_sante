"""Routes Flask — Module M3 : Tournées d'ambulances."""

import json
import math
from pathlib import Path

import folium
import pandas as pd
import plotly.graph_objects as go
from flask import Blueprint, render_template, request
from plotly.subplots import make_subplots

from modules.m3_commun import CIBLES, indicateurs
from modules.m3_donnees import charger_donnees
from modules.m3_glouton import solve_glouton
from modules.m3_replanification import simuler_urgence
from modules.m3_simulation import injecter_simulation
from modules.m3_tournees_amb import solve

bp = Blueprint("m3", __name__, url_prefix="/m3")

PARAMS_DEFAUT = {"par_base": 1, "duree_max": 480, "nb_patients": 15, "bases_ids": [],   # vide = toutes les bases
                 "taux_lits_libres": 5, "temps_hopital": 10, "vitesse_kmh": 50, "limite_temps": 5,
                 "urg_commune": "", "urg_gravite": 1, "urg_heure": 30}
TEMPS_SERVICE = 10        # minutes de prise en charge chez le patient
MAX_PATIENTS_EXACT = 12   # au-delà, Gurobi devient trop lent pour une page web
LIMITE_EXACT = 20         # secondes max laissées à Gurobi sur la page
FICHIER_BENCHMARK = Path(__file__).resolve().parent.parent / "docs" / "m3_benchmark.csv"
from routes.storage import writable_path

RELAIS_M2_M3 = writable_path(Path(__file__).resolve().parent.parent / "data" / "m2_to_m3_bases.json")


def _charger_relais_m2():
    """Lit les dernières bases ouvertes envoyées par M2 (`data/m2_to_m3_bases.json`), ou None."""
    if not RELAIS_M2_M3.exists():
        return None
    try:
        contenu = json.loads(RELAIS_M2_M3.read_text(encoding="utf-8"))
        bases = contenu.get("bases")
        if not isinstance(bases, list) or not bases:
            return None
        bases_propres = [
            {"id": b["id"], "x": float(b["x"]), "y": float(b["y"]), "type": "base_ambulance"}
            for b in bases
            if "id" in b and "x" in b and "y" in b
        ]
        if not bases_propres:
            return None
        return {**contenu, "bases": bases_propres}
    except (OSError, ValueError, TypeError, KeyError):
        return None

COULEURS_AMB = ["#e6194b", "#4363d8", "#3cb44b", "#f58231", "#911eb4", "#008080", "#9a6324", "#800000"]
COULEURS_URG = {1: "#d62728", 2: "#ff7f0e", 3: "#2ca02c"}
LIBELLES_URG = {1: "Critique", 2: "Urgent", 3: "Normal"}
LIBELLES_STATUT = {"optimal": "Optimale", "faisable": "Réalisable", "infaisable": "Infaisable"}


# ---------------------------------------------------------------------------
# Utilitaires
# ---------------------------------------------------------------------------
def _df(data, cle):
    return pd.DataFrame(data[cle])


def _urg(valeur):
    try:
        return int(valeur)
    except (TypeError, ValueError):
        return 3


def _entier(valeur, defaut, mini, maxi):
    try:
        v = int(float(valeur))
    except (TypeError, ValueError):
        return defaut
    return max(mini, min(maxi, v))


def _id_patient(valeur):
    try:
        return str(int(float(valeur)))
    except (TypeError, ValueError):
        return str(valeur)


def _patients_editeur(data, choix_form=None):
    """Prépare les valeurs d'urgence affichées, sans modifier les données sources."""
    choix_form = choix_form or {}
    communes = {_id_patient(c["id"]): c["nom"] for c in _df(data, "communes").to_dict("records")}
    patients = _df(data, "patients")
    lignes = []
    for index, patient in enumerate(patients.to_dict("records"), start=1):
        pid = _id_patient(patient["id"])
        gravite = _urg(patient.get("urgence"))
        lignes.append({"index": index, "id": pid,
                       "commune": communes.get(_id_patient(patient.get("commune")), str(patient.get("commune", "—"))),
                       "urgence": gravite, "libelle": LIBELLES_URG[gravite],
                       "choix": choix_form.get(f"urgence_patient_{pid}", "auto")})
    return lignes


def _appliquer_urgences_personnalisees(data, choix_form, nb_patients):
    """Applique les choix explicites à une copie du jeu M3; « auto » garde la valeur générée."""
    patients = _df(data, "patients").copy(deep=True)
    for index, patient in patients.head(nb_patients).iterrows():
        pid = _id_patient(patient["id"])
        choix = choix_form.get(f"urgence_patient_{pid}", "auto")
        if choix in ("1", "2", "3"):
            patients.loc[index, "urgence"] = int(choix)
    return {**data, "patients": patients}


def _lire_formulaire(form, nb_patients_disponibles=40):
    return {
        "par_base": _entier(form.get("par_base"), 1, 1, 3),
        "duree_max": _entier(form.get("duree_max"), 480, 60, 720),
        "nb_patients": _entier(form.get("nb_patients"), 15, 1, max(1, min(40, nb_patients_disponibles))),
        "bases_ids": form.getlist("bases_ids"),
        "taux_lits_libres": _entier(form.get("taux_lits_libres"), 5, 1, 100),
        "temps_hopital": _entier(form.get("temps_hopital"), 10, 0, 60),
        "vitesse_kmh": _entier(form.get("vitesse_kmh"), 50, 20, 120),
        "limite_temps": _entier(form.get("limite_temps"), 5, 1, 30),
        "urg_commune": form.get("urg_commune", ""),
        "urg_gravite": _entier(form.get("urg_gravite"), 1, 1, 3),
        "urg_heure": _entier(form.get("urg_heure"), 30, 0, 720),
        "cible_critique": _entier(form.get("cible_critique"), 30, 1, 180),
        "cible_urgent": _entier(form.get("cible_urgent"), 60, 1, 240),
        "cible_normal": _entier(form.get("cible_normal"), 120, 1, 360),
        "penalite_critique": _entier(form.get("penalite_critique"), 50, 1, 10000),
        "penalite_urgent": _entier(form.get("penalite_urgent"), 10, 1, 10000),
        "penalite_normal": _entier(form.get("penalite_normal"), 2, 1, 10000),
    }


def _params_solveur(form, nb_patients=None):
    """Paramètres de `solve` à partir du formulaire (bases_ids vide = toutes les bases)."""
    return {
        "par_base": form["par_base"], "bases_ids": form["bases_ids"] or None,
        "duree_max": form["duree_max"], "nb_patients": nb_patients or form["nb_patients"],
        "taux_lits_libres": form["taux_lits_libres"] / 100, "temps_hopital": form["temps_hopital"],
        "vitesse_kmh": form["vitesse_kmh"], "limite_temps": form["limite_temps"],
        "temps_service": TEMPS_SERVICE,
        "cibles": {1: form["cible_critique"], 2: form["cible_urgent"], 3: form["cible_normal"]},
        "penalites_retard": {1: form["penalite_critique"], 2: form["penalite_urgent"], 3: form["penalite_normal"]},
    }


# ---------------------------------------------------------------------------
# Carte (Folium) — coordonnées en km : repère simple, sans fond de carte réel
# ---------------------------------------------------------------------------
def _fleche(m, p1, p2, couleur, taille=20, opacite=1.0):
    """Petite flèche au milieu du segment p1 -> p2 (points en (y, x)), orientée dans le sens du déplacement."""
    (y1, x1), (y2, x2) = p1, p2
    if abs(x2 - x1) + abs(y2 - y1) < 1e-9:
        return
    angle = math.degrees(math.atan2(-(y2 - y1), x2 - x1))   # l'axe y de l'écran est inversé
    html = (f'<div style="transform:rotate({angle:.1f}deg);font-size:{taille}px;line-height:{taille}px;'
            f'width:{taille}px;height:{taille}px;text-align:center;color:{couleur};opacity:{opacite};'
            f'text-shadow:0 0 3px #fff,0 0 3px #fff,0 0 3px #fff;">&#9654;</div>')
    folium.Marker([(y1 + y2) / 2, (x1 + x2) / 2],
                  icon=folium.DivIcon(html=html, icon_size=(taille, taille),
                                      icon_anchor=(taille / 2, taille / 2))).add_to(m)


def _segment(m, p1, p2, couleur, genre, texte, attenue=False):
    """Trait + flèche. genre : 'approche' (vers le patient), 'transport' (patient -> hôpital), 'retour' (base)."""
    styles = {"approche": dict(weight=4, opacity=0.9),
              "transport": dict(weight=5, opacity=0.95, dash_array="10,8"),
              "retour": dict(weight=2, opacity=0.55, dash_array="2,6")}
    style = dict(styles[genre])
    if attenue:      # mission déjà engagée avant l'appel de la nouvelle urgence
        style["opacity"] = round(style["opacity"] * 0.4, 2)
    folium.PolyLine([p1, p2], color=couleur, tooltip=texte, **style).add_to(m)
    _fleche(m, p1, p2, couleur, 15 if genre == "retour" else 20, 0.45 if attenue else 1.0)


def _carte(data, solution, extras=None):
    communes = _df(data, "communes")
    bases, hopitaux = solution["bases"], solution["hopitaux"]
    coord_base = {str(b["id"]): (b["x"], b["y"]) for b in bases}
    patients_xy = [(a["x"], a["y"]) for r in solution["routes"] for a in r["arrets"]]

    xs = list(communes["x"]) + [b["x"] for b in bases] + [h["x"] for h in hopitaux] + [p[0] for p in patients_xy]
    ys = list(communes["y"]) + [b["y"] for b in bases] + [h["y"] for h in hopitaux] + [p[1] for p in patients_xy]
    xmin, xmax, ymin, ymax = min(xs) - 5, max(xs) + 5, min(ys) - 5, max(ys) + 5

    m = folium.Map(location=[(ymin + ymax) / 2, (xmin + xmax) / 2], zoom_start=3,
                   crs="Simple", tiles=None, zoom_control=True)
    folium.Rectangle(bounds=[[ymin, xmin], [ymax, xmax]], color="#b8c4cc", weight=1,
                     fill=True, fill_color="#eef3f6", fill_opacity=1).add_to(m)

    # Communes (taille selon la population)
    for _, c in communes.iterrows():
        rayon = 3 + (float(c["population"]) ** 0.5) / 40
        folium.CircleMarker([float(c["y"]), float(c["x"])], radius=rayon, color="#8a98a3",
                            weight=1, fill=True, fill_color="#aab6bf", fill_opacity=0.6,
                            tooltip=f"{c['nom']} — {int(c['population']):,} hab.".replace(",", " ")).add_to(m)

    # Hôpitaux et bases d'ambulances
    for h in hopitaux:
        folium.Marker([h["y"], h["x"]], icon=folium.Icon(color="darkblue", icon="plus", prefix="fa"),
                      tooltip=f"{h['nom']} — {h['recus']} patient(s) reçu(s) / {h['capacite']} lits libres").add_to(m)
    for b in bases:
        folium.Marker([b["y"], b["x"]], icon=folium.Icon(color="green", icon="ambulance", prefix="fa"),
                      tooltip=f"Base d'ambulances {b['id']}").add_to(m)

    # Un groupe de calques par ambulance : on peut masquer une ambulance avec ses traits, flèches et patients
    couleur_amb = {r["ambulance"]: COULEURS_AMB[i % len(COULEURS_AMB)] for i, r in enumerate(solution["routes"])}
    groupes, noms_patients = {}, {}

    # Tournées : base -> patient -> hôpital -> patient -> ... -> base
    for i, r in enumerate(solution["routes"]):
        col = COULEURS_AMB[i % len(COULEURS_AMB)]
        grp = folium.FeatureGroup(name=f"Ambulance {r['ambulance']}")
        grp.add_to(m)
        groupes[r["ambulance"]] = grp
        bx, by = coord_base[str(r["base_id"])]
        nom, pos = f"Ambulance {r['ambulance']}", (by, bx)
        for a in r["arrets"]:
            pat, hop = (a["y"], a["x"]), (a["hopital_y"], a["hopital_x"])
            att = bool(a.get("fige"))
            _segment(grp, pos, pat, col, "approche",
                     f"{nom} : en route vers le patient {a['patient_id']} (arrivée {a['arrivee_min']} min)", att)
            _segment(grp, pat, hop, col, "transport",
                     f"{nom} : patient {a['patient_id']} → hôpital {a['hopital_id']} "
                     f"(arrivée {a['arrivee_hopital_min']} min)", att)
            pos = hop
        _segment(grp, pos, (by, bx), col, "retour", f"{nom} : retour à la base {r['base_id']}")

    # Patients (le numéro dans le cercle est l'identifiant du patient)
    for i, r in enumerate(solution["routes"]):
        col = COULEURS_AMB[i % len(COULEURS_AMB)]
        for ordre, a in enumerate(r["arrets"], start=1):
            u = _urg(a["urgence"])
            html = (f'<div style="background:{COULEURS_URG.get(u, "#888")};border:3px solid {col};color:#fff;'
                    f'font:700 11px sans-serif;width:26px;height:26px;border-radius:50%;display:flex;'
                    f'align-items:center;justify-content:center;opacity:{0.5 if a.get("fige") else 1};">'
                    f'{a["patient_id"]}</div>')
            marqueur = folium.Marker([a["y"], a["x"]],
                                     icon=folium.DivIcon(html=html, icon_size=(26, 26), icon_anchor=(13, 13)),
                                     tooltip=f"Patient {a['patient_id']} · {LIBELLES_URG.get(u, '')} · mission n°{ordre} de "
                                             f"l'ambulance {r['ambulance']} · arrivée {a['arrivee_min']} min"
                                             + (" (déjà engagée à l'appel)" if a.get("fige") else ""))
            marqueur.add_to(groupes[r["ambulance"]])
            noms_patients[str(a["patient_id"])] = marqueur.get_name()

    # Re-planification : position des ambulances à l'instant de l'appel et nouvelle urgence entourée
    extras_sim = dict(extras) if extras else None
    if extras:
        for amb, e in extras["positions"].items():
            folium.CircleMarker([e["y"], e["x"]], radius=7, color=couleur_amb.get(amb, "#444"), weight=3, fill=True,
                                fill_color="#fff", fill_opacity=1,
                                tooltip=f"Ambulance {amb} à l'instant de l'appel ({extras['appel']} min) — "
                                        f"disponible à {int(e['libre'])} min").add_to(groupes.get(amb, m))
        u = extras["urgence"]
        if u:
            anneau = folium.CircleMarker([u["y"], u["x"]], radius=18, color="#d62728", weight=3, fill=False,
                                         tooltip=f"Nouvelle urgence : patient {u['id']} (appel à {extras['appel']} min)")
            anneau.add_to(m)
            extras_sim["anneau"] = anneau.get_name()

    m.fit_bounds([[ymin, xmin], [ymax, xmax]])

    trait = ('<span style="display:inline-block;width:34px;border-top:{style};border-color:#555;'
             'vertical-align:middle;margin-right:6px;"></span>')
    legende = ('<div style="position:fixed;bottom:18px;left:18px;z-index:9999;background:#fff;padding:10px 14px;'
               'border-radius:8px;box-shadow:0 1px 6px rgba(0,0,0,.25);font:13px sans-serif;">'
               '<b>Trajets (la flèche donne le sens)</b><br>'
               + trait.format(style="4px solid") + 'vers le patient<br>'
               + trait.format(style="5px dashed") + 'patient → hôpital<br>'
               + trait.format(style="2px dotted") + 'retour à la base<br>'
               '<b>Gravité</b><br>'
               + "".join(f'<span style="color:{COULEURS_URG[k]};">●</span> {LIBELLES_URG[k]}<br>' for k in (1, 2, 3))
               + '<small>Numéro dans le cercle = n° du patient</small>'
               + ("<br><small>Traits pâles = missions déjà engagées à l'appel<br>cercle blanc = position de l'ambulance à l'appel"
                  "<br>anneau rouge = nouvelle urgence</small>" if extras else "") + '</div>')
    m.get_root().html.add_child(folium.Element(legende))
    injecter_simulation(m, solution, couleur_amb, groupes, noms_patients, extras_sim)   # panneau « Simulation »
    return m._repr_html_()


# ---------------------------------------------------------------------------
# Planning (Plotly) — un « Gantt » par ambulance
# ---------------------------------------------------------------------------
def _nom_amb(r):
    return f"Ambulance {r['ambulance']} · base {r['base_id']}"


def _gantt(solution, appel=None):
    routes = solution["routes"]
    s, s_h = solution["service"], solution["temps_hopital"]
    fig = go.Figure()

    # Durée totale de chaque tournée (fond gris)
    fig.add_trace(go.Bar(y=[_nom_amb(r) for r in routes], x=[r["duree_min"] for r in routes],
                         base=[0] * len(routes), orientation="h", marker=dict(color="rgba(150,150,150,0.22)"),
                         hoverinfo="skip", showlegend=False))

    # Transport patient -> hôpital
    y, x, base = [], [], []
    for r in routes:
        for a in r["arrets"]:
            y.append(_nom_amb(r))
            base.append(a["arrivee_min"] + s)
            x.append(a["arrivee_hopital_min"] - a["arrivee_min"] - s)
    fig.add_trace(go.Bar(y=y, x=x, base=base, orientation="h", name="Transport vers l'hôpital",
                         marker=dict(color="rgba(67,99,216,0.35)"),
                         hovertemplate="Transport : %{x} min<extra></extra>"))

    # Prise en charge chez le patient, colorée par gravité
    for u in (1, 2, 3):
        y, x, base, texte = [], [], [], []
        for r in routes:
            for a in r["arrets"]:
                if _urg(a["urgence"]) == u:
                    y.append(_nom_amb(r))
                    x.append(s)
                    base.append(a["arrivee_min"])
                    texte.append(f"#{a['patient_id']}")
        if y:
            fig.add_trace(go.Bar(y=y, x=x, base=base, orientation="h", name=f"Patient {LIBELLES_URG[u].lower()}",
                                 marker=dict(color=COULEURS_URG[u]), text=texte, textposition="inside",
                                 hovertemplate="Patient %{text}<br>Arrivée : %{base} min<extra></extra>"))

    # Dépose à l'hôpital
    y, x, base, texte = [], [], [], []
    for r in routes:
        for a in r["arrets"]:
            y.append(_nom_amb(r))
            x.append(s_h)
            base.append(a["arrivee_hopital_min"])
            texte.append(f"H{a['hopital_id']}")
    fig.add_trace(go.Bar(y=y, x=x, base=base, orientation="h", name="Dépose à l'hôpital",
                         marker=dict(color="#1a5f7a"), text=texte, textposition="inside",
                         hovertemplate="Hôpital %{text}<br>Arrivée : %{base} min<extra></extra>"))

    if appel is not None:
        fig.add_vline(x=appel, line_dash="dash", line_color="#d62728", annotation_text="Appel de la nouvelle urgence",
                      annotation_position="top")
    fig.update_layout(barmode="overlay", template="plotly_white", height=90 * len(routes) + 160,
                      xaxis_title="Temps écoulé depuis l'alerte (min)", yaxis=dict(autorange="reversed"),
                      legend=dict(orientation="h", y=1.2), margin=dict(l=10, r=10, t=40, b=40))
    return fig.to_html(full_html=False, include_plotlyjs="cdn")


# ---------------------------------------------------------------------------
# Résultats
# ---------------------------------------------------------------------------
def _preparer_resultats(data, res, extras=None, appel=None, params=None):
    solution = res["solution"]
    routes = solution.get("routes", [])
    erreur = solution.get("erreur") if res["statut"] == "infaisable" else None
    if erreur or not routes:
        return {"resultat": res, "solution": solution, "erreur": erreur, "kpis": None,
                "lignes": [], "cibles": [], "carte_html": "", "gantt_html": ""}

    arrets = [a for r in routes for a in r["arrets"]]
    critiques = [a["attente_min"] for a in arrets if _urg(a["urgence"]) == 1]
    kpis = {
        "statut": LIBELLES_STATUT.get(res["statut"], res["statut"]),
        "temps_total": solution["temps_total_min"],
        "servis": len(arrets),
        "total": len(arrets) + len(solution["non_servis"]),
        "ambulances_utilisees": len(routes),
        "ambulances_total": solution["nb_ambulances"],
        "attente_critique": round(sum(critiques) / len(critiques), 1) if critiques else None,
        "attente_max": max(a["attente_min"] for a in arrets),
        "temps_calcul": res["temps"],
    }
    # Respect des délais cibles, par gravité (un patient non servi compte comme délai non respecté)
    cibles, total_ok, total = [], 0, 0
    for u in (1, 2, 3):
        servis_u = [a for a in arrets if _urg(a["urgence"]) == u]
        non = solution["non_servis_par_gravite"].get(u, 0)
        if not servis_u and not non:
            continue
        valeur_cible = (params or {}).get("cibles", {}).get(u, CIBLES[u])
        ok = sum(1 for a in servis_u if a["attente_min"] <= valeur_cible)
        cibles.append({"gravite": LIBELLES_URG[u], "cible": valeur_cible, "total": len(servis_u) + non,
                       "servis": len(servis_u), "dans_cible": ok, "non_servis": non,
                       "pct": round(100 * ok / (len(servis_u) + non))})
        total_ok += ok
        total += len(servis_u) + non
    kpis["pct_cibles"] = round(100 * total_ok / total) if total else None

    lignes = [{"couleur": COULEURS_AMB[(int(r["ambulance"]) - 1) % len(COULEURS_AMB)], **r} for r in routes]
    ambulances_actives = {int(r["ambulance"]) for r in routes}
    bases = solution.get("bases", [])
    par_base = max(1, int((params or {}).get("par_base", 1)))
    for numero in range(1, int(solution.get("nb_ambulances", 0)) + 1):
        if numero in ambulances_actives:
            continue
        index_base = min((numero - 1) // par_base, len(bases) - 1)
        base_id = bases[index_base]["id"] if bases else "—"
        lignes.append({"ambulance": numero, "base_id": base_id, "arrets": [], "duree_min": 0,
                       "distance_km": 0, "couleur": COULEURS_AMB[(numero - 1) % len(COULEURS_AMB)],
                       "disponible": True})
    return {"resultat": res, "solution": solution, "erreur": None, "kpis": kpis, "lignes": lignes,
            "cibles": cibles, "carte_html": _carte(data, solution, extras), "gantt_html": _gantt(solution, appel)}


# ---------------------------------------------------------------------------
# Nouvelle urgence en cours de route (re-planification)
# ---------------------------------------------------------------------------
def _extras_carte(sim):
    nouvelle = next((a for r in sim["apres"]["solution"]["routes"] for a in r["arrets"]
                     if str(a["patient_id"]) == str(sim["id_urgence"])), None)
    return {"appel": sim["appel"], "positions": sim["etats"],
            "urgence": {"id": sim["id_urgence"], "x": nouvelle["x"], "y": nouvelle["y"]} if nouvelle else None}


def _presenter_urgence(sim, data, form):
    an = sim["analyse"]
    communes = _df(data, "communes")
    nom = communes[communes["id"].astype(str) == str(form["urg_commune"])]["nom"]
    base_de = {r["ambulance"]: r["base_id"] for r in sim["avant"]["solution"]["routes"]}
    etats = []
    for amb, e in sorted(sim["etats"].items()):
        etats.append({"ambulance": amb, "base_id": base_de.get(amb), "x": round(e["x"], 1), "y": round(e["y"], 1),
                      "libre": int(e["libre"]), "engagees": len(e["arrets"]),
                      "statut": "en mission, libre à partir de" if e["libre"] > sim["appel"]
                                else "disponible (retour à la base), libre dès"})
    return {"id": sim["id_urgence"], "commune": nom.iloc[0] if len(nom) else form["urg_commune"],
            "gravite": LIBELLES_URG[form["urg_gravite"]], "appel": sim["appel"], "info": an["urgence"],
            "etats": etats, "changements": an["changements"], "nb_figes": an["nb_figes"],
            "non_servis": an["non_servis_apres"], "cout_avant": an["cout_avant"], "cout_apres": an["cout_apres"]}


# ---------------------------------------------------------------------------
# Apport de l'optimisation : OR-Tools contre une règle de répartition simple (glouton)
# ---------------------------------------------------------------------------
def _gain_vs_glouton(res_ortools, res_glouton, params=None):
    """Tableau comparatif ligne par ligne ; None si l'une des deux solutions est inutilisable."""
    if "cout" not in res_ortools["solution"] or "cout" not in res_glouton["solution"]:
        return None
    o, g = indicateurs(res_ortools["solution"], params), indicateurs(res_glouton["solution"], params)
    definitions = [  # (libellé, clé, plus petit = mieux, unité affichée, écart relatif ?)
        ("Coût total (objectif)", "cout", True, "", True),
        ("Temps total des tournées", "temps_total", True, " min", False),
        ("Patients servis", "servis", False, "", False),
        ("Attente moyenne des cas critiques", "attente_critique", True, " min", False),
        ("Délais cibles respectés", "pct_cibles", False, " %", False),
    ]
    lignes = []
    for libelle, cle, petit_mieux, unite, relatif in definitions:
        vg, vo = g[cle], o[cle]
        if vg is None or vo is None:
            lignes.append({"libelle": libelle, "glouton": "—", "ortools": "—", "delta": "—", "classe": ""})
            continue
        diff = vo - vg
        if relatif:
            variation_arrondie = round(100 * diff / vg) if vg else None
            delta = f"{variation_arrondie:+d} %" if variation_arrondie is not None else "—"
            if variation_arrondie == 0:
                delta = "="
        else:
            delta = f"{diff:+g}{' pts' if unite == ' %' else unite}"
        if diff == 0:
            delta = "="
        classe = "" if diff == 0 else ("m3-mieux" if (diff < 0) == petit_mieux else "m3-moins")
        lignes.append({"libelle": libelle, "glouton": f"{vg}{unite}", "ortools": f"{vo}{unite}",
                       "delta": delta, "classe": classe})
    return lignes


# ---------------------------------------------------------------------------
# Comparaison OR-Tools (heuristique) / Gurobi (exact) / glouton
# ---------------------------------------------------------------------------
def _resume(res):
    sol = res["solution"]
    return {"statut": LIBELLES_STATUT.get(res["statut"], res["statut"]), "cout": res["objectif"],
            "temps": res["temps"], "erreur": sol.get("erreur"),
            "ecart_optimalite": (sol.get("exact") or {}).get("ecart_pct")}


def _comparaison(data, form):
    """Lance les deux approches sur la même instance (nombre de patients plafonné pour Gurobi)."""
    try:
        from modules.m3_exact import comparer  # import paresseux : gurobipy peut être absent
    except ImportError:
        return {"erreur": "gurobipy n'est pas installé : impossible de lancer l'approche exacte."}
    nb = min(form["nb_patients"], MAX_PATIENTS_EXACT)
    params = _params_solveur(form, nb_patients=nb)
    params["limite_temps"] = form["limite_temps"]
    c = comparer(data, params)
    g = solve_glouton(data, params)
    objectifs_valides = [
        resultat["objectif"] for resultat in (c["exact"], c["heuristique"])
        if resultat.get("statut") in ("optimal", "faisable") and resultat.get("objectif") is not None
    ]
    meilleur = min(objectifs_valides) if objectifs_valides else None
    ecart_glouton = round(100 * (g["objectif"] - meilleur) / meilleur, 1) if meilleur and meilleur > 0 else None
    if ecart_glouton == 0:
        ecart_glouton = 0.0  # évite l'affichage « -0.0 % » après arrondi
    ecart_ortools = c["ecart_cout_pct"]
    if ecart_ortools == 0:
        ecart_ortools = 0.0
    return {"erreur": None, "nb_patients": nb, "plafonne": form["nb_patients"] > MAX_PATIENTS_EXACT,
            "heuristique": _resume(c["heuristique"]), "exact": _resume(c["exact"]), "glouton": _resume(g),
            "ecart_pct": ecart_ortools, "ecart_glouton_pct": ecart_glouton}


def _graphique_benchmark_brut():
    """Courbes issues du banc d'essai (docs/m3_benchmark.csv, produit par `python -m modules.m3_benchmark`)."""
    if not FICHIER_BENCHMARK.exists():
        return ""
    df = pd.read_csv(FICHIER_BENCHMARK)
    fig = make_subplots(rows=1, cols=2, subplot_titles=("Temps de résolution de Gurobi (s)", "Coût de la solution"))
    fig.add_trace(go.Scatter(x=df["patients"], y=df["Gurobi temps (s)"], mode="lines+markers",
                             name="Gurobi (temps)", line=dict(color="#1a5f7a")), row=1, col=1)
    limite = df[df["Gurobi statut"] != "optimal"]
    if not limite.empty:
        fig.add_trace(go.Scatter(x=limite["patients"], y=limite["Gurobi temps (s)"], mode="markers",
                                 name="Optimalité non prouvée (limite de temps ou de licence)",
                                 marker=dict(color="#d62728", size=12, symbol="diamond")), row=1, col=1)
    fig.update_yaxes(type="log", row=1, col=1)
    fig.add_trace(go.Bar(x=df["patients"], y=df["OR-Tools coût"], name="OR-Tools", marker_color="#f58231"), row=1, col=2)
    fig.add_trace(go.Bar(x=df["patients"], y=df["Gurobi coût"], name="Gurobi", marker_color="#1a5f7a"), row=1, col=2)
    if "Glouton coût" in df.columns:
        fig.add_trace(go.Bar(x=df["patients"], y=df["Glouton coût"], name="Règle simple (glouton)",
                             marker_color="#8a98a3"), row=1, col=2)
    fig.update_xaxes(title_text="Nombre de patients")
    fig.update_layout(barmode="group", template="plotly_white", height=380,
                      legend=dict(orientation="h", y=-0.25), margin=dict(l=10, r=10, t=50, b=40))
    return fig.to_html(full_html=False, include_plotlyjs="cdn")


def _graphique_benchmark():
    try:
        return _graphique_benchmark_brut()
    except Exception:  # fichier absent, mal formé, colonnes manquantes...
        return ""


def _sensibilite(data, form):
    """Compare l'objectif et l'attente critique en faisant varier un levier à la fois."""
    params_base = _params_solveur(form)
    params_base["limite_temps"] = min(form["limite_temps"], 2)
    patients = _df(data, "patients")
    critiques = patients[patients["urgence"].astype(int) == 1] if not patients.empty and "urgence" in patients else patients
    premier = str(critiques.iloc[0]["id"]) if not critiques.empty else None
    scenarios = []
    for axe, valeurs in (("Ambulances", [1, 2, 3]), ("Lits libres (%)", [max(1, form["taux_lits_libres"] * 0.5), form["taux_lits_libres"], min(100, form["taux_lits_libres"] * 2)]),
                         ("Heure d'appel (min)", [0, 30, 60])):
        for valeur in sorted(set(valeurs)):
            p = dict(params_base)
            if axe == "Ambulances":
                p.pop("par_base", None)
                p["nb_ambulances"] = valeur
            elif axe == "Lits libres (%)":
                p["taux_lits_libres"] = valeur / 100
            elif premier:
                p["appels"] = {premier: valeur}
            res = solve(data, p)
            arrets = [a for route in res["solution"].get("routes", []) for a in route["arrets"]]
            crit = [a["attente_min"] for a in arrets if int(a["urgence"]) == 1]
            scenarios.append((axe, valeur, res["objectif"], sum(crit) / len(crit) if crit else None))
    fig = make_subplots(rows=1, cols=3, specs=[[{"secondary_y": True}] * 3],
                        horizontal_spacing=0.14,
                        subplot_titles=("Selon les ambulances", "Selon les lits libres", "Selon l'heure d'appel"))
    for col, axe, titre, unite in ((1, "Ambulances", "Ambulances", "ambulances"), (2, "Lits libres (%)", "Lits libres", "%"), (3, "Heure d'appel (min)", "Heure d'appel", "min")):
        pts = [s for s in scenarios if s[0] == axe]
        fig.add_trace(go.Scatter(x=[s[1] for s in pts], y=[s[2] for s in pts], mode="lines+markers", name="Coût total", showlegend=(col == 1), line=dict(color="#e11d48", width=2.2)), row=1, col=col, secondary_y=False)
        fig.add_trace(go.Scatter(x=[s[1] for s in pts], y=[s[3] for s in pts], mode="lines+markers", name="Attente critique (min)", showlegend=(col == 1), line=dict(color="#0284c7", dash="dot", width=2.2)), row=1, col=col, secondary_y=True)
        fig.update_xaxes(title_text="Appel 1er critique (min)" if col == 3 else unite,
                         dtick=1 if col == 1 else None, row=1, col=col)
        fig.update_yaxes(title_text="Coût" if col == 1 else "", tickformat=".0f", row=1, col=col, secondary_y=False)
        fig.update_yaxes(title_text="Attente crit. (min)" if col == 3 else "", tickformat=".1f", row=1, col=col, secondary_y=True)
    fig.update_layout(
        template="plotly_white",
        height=400,
        margin=dict(l=55, r=55, t=78, b=52),
        legend=dict(orientation="h", y=1.18, x=0.5, xanchor="center"),
    )
    return fig.to_html(full_html=False, include_plotlyjs="cdn")


# ---------------------------------------------------------------------------
# Page
# ---------------------------------------------------------------------------
@bp.route("/", methods=["GET", "POST"])
def page_m3():
    """Affiche la page M3 ; en POST, lit le formulaire et appelle `solve(data, params)`."""
    data = charger_donnees()
    relais_m2 = _charger_relais_m2()
    source_demandee = (
        request.form.get("bases_source")
        if request.method == "POST"
        else request.args.get("source")
    )
    bases_source = "m2" if (source_demandee == "m2" and relais_m2) else "defaut"
    if bases_source == "m2":
        data = {**data, "sites_candidats": pd.DataFrame(relais_m2["bases"])}

    sites = _df(data, "sites_candidats")
    bases = sites[sites["type"] == "base_ambulance"]["id"].tolist()
    nb_patients_disponibles = len(_df(data, "patients"))

    form = dict(PARAMS_DEFAUT)
    form["nb_patients"] = min(form["nb_patients"], max(1, nb_patients_disponibles))
    if bases_source == "m2" and request.method == "GET":
        form["vitesse_kmh"] = _entier(relais_m2.get("vitesse_kmh"), 50, 20, 120)
    communes_liste = [{"id": c["id"], "nom": c["nom"]} for c in _df(data, "communes").to_dict("records")]
    form["urg_commune"] = str(communes_liste[0]["id"]) if communes_liste else ""
    contexte = {"form": form, "bases": bases, "communes_liste": communes_liste, "urgence": None, "resultat": None, "solution": None, "erreur": None,
                "kpis": None, "lignes": [], "cibles": [], "carte_html": "", "gantt_html": "",
                "comparaison": None, "gain": None, "benchmark_html": _graphique_benchmark(), "sensibilite_html": "",
                "max_patients_exact": MAX_PATIENTS_EXACT, "patients_editeur": _patients_editeur(data),
                "patient_editeur_ouvert": False,
                "nb_patients_disponibles": nb_patients_disponibles,
                "nb_patients_avertissement": False,
                "relais_m2": relais_m2,
                "bases_source": bases_source}

    if request.method == "POST":
        try:
            nb_patients_demande = int(float(request.form.get("nb_patients", 15)))
        except (TypeError, ValueError):
            nb_patients_demande = 15
        form.update(_lire_formulaire(request.form, nb_patients_disponibles))
        contexte["nb_patients_avertissement"] = nb_patients_demande > nb_patients_disponibles
        form["bases_ids_vides"] = not bool(form["bases_ids"])
        contexte["patient_editeur_ouvert"] = request.form.get("patient_editeur_ouvert") == "1"
        contexte["patients_editeur"] = _patients_editeur(data, request.form)
        data = _appliquer_urgences_personnalisees(data, request.form, form["nb_patients"])
        action = request.form.get("action", "resoudre")
        try:
            if not form["bases_ids"]:
                contexte["erreur"] = "Sélectionnez au moins une base d'ambulances."
                return render_template("m3_tournees_amb.html", **contexte)
            if action == "urgence" and form["urg_heure"] >= form["duree_max"]:
                contexte["erreur"] = ("L'heure d'appel doit être strictement antérieure à la durée maximale T "
                                       f"({form['duree_max']} min).")
                return render_template("m3_tournees_amb.html", **contexte)
            if action == "urgence":
                sim = simuler_urgence(data, _params_solveur(form), form["urg_commune"], form["urg_gravite"],
                                      form["urg_heure"])
                if sim["erreur"]:
                    contexte["erreur"] = sim["erreur"]
                else:
                    contexte.update(_preparer_resultats(sim["data"], sim["apres"], _extras_carte(sim), sim["appel"], _params_solveur(form)))
                    contexte["urgence"] = _presenter_urgence(sim, data, form)
                return render_template("m3_tournees_amb.html", **contexte)
            if action == "comparer":
                contexte["comparaison"] = _comparaison(data, form)
                return render_template("m3_tournees_amb.html", **contexte)
            if action == "sensibilite":
                contexte["sensibilite_html"] = _sensibilite(data, form)
                return render_template("m3_tournees_amb.html", **contexte)
            params = _params_solveur(form)
            res = solve(data, params)
            contexte.update(_preparer_resultats(data, res, params=params))
            if contexte["kpis"]:
                contexte["gain"] = _gain_vs_glouton(res, solve_glouton(data, params), params)
        except Exception as exc:  # affichage lisible plutôt qu'une page d'erreur
            contexte["erreur"] = f"Erreur pendant la résolution : {exc}"

    return render_template("m3_tournees_amb.html", **contexte)
