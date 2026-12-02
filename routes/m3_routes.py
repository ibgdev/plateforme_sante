"""Routes Flask — Module M3 : Tournées d'ambulances."""

from pathlib import Path

import folium
import pandas as pd
import plotly.graph_objects as go
from flask import Blueprint, render_template, request
from plotly.subplots import make_subplots

from modules.m3_donnees import charger_donnees
from modules.m3_tournees_amb import solve

bp = Blueprint("m3", __name__, url_prefix="/m3")

PARAMS_DEFAUT = {"par_base": 1, "duree_max": 480, "nb_patients": 15,
                 "bases_ids": [], "vitesse_kmh": 50, "limite_temps": 5}  # bases_ids vide = toutes les bases
TEMPS_SERVICE = 10  # minutes de prise en charge sur place (identique à solve())
MAX_PATIENTS_EXACT = 14   # au-delà, Gurobi devient trop lent pour une page web
LIMITE_EXACT = 20         # secondes max laissées à Gurobi sur la page
FICHIER_BENCHMARK = Path(__file__).resolve().parent.parent / "docs" / "m3_benchmark.csv"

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


def _lire_formulaire(form):
    return {
        "par_base": _entier(form.get("par_base"), 1, 1, 3),
        "duree_max": _entier(form.get("duree_max"), 480, 60, 720),
        "nb_patients": _entier(form.get("nb_patients"), 15, 1, 40),
        "bases_ids": form.getlist("bases_ids"),
        "vitesse_kmh": _entier(form.get("vitesse_kmh"), 50, 20, 120),
        "limite_temps": _entier(form.get("limite_temps"), 5, 1, 30),
    }


# ---------------------------------------------------------------------------
# Carte (Folium) — coordonnées en km : repère simple, sans fond de carte réel
# ---------------------------------------------------------------------------
def _carte(data, solution):
    communes = _df(data, "communes")
    hopitaux = _df(data, "hopitaux")
    bases = solution["bases"]
    coord_base = {str(b["id"]): (b["x"], b["y"]) for b in bases}

    xs = list(communes["x"]) + list(hopitaux["x"]) + [b["x"] for b in bases]
    ys = list(communes["y"]) + list(hopitaux["y"]) + [b["y"] for b in bases]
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

    # Hôpitaux
    for _, h in hopitaux.iterrows():
        folium.Marker([float(h["y"]), float(h["x"])],
                      icon=folium.Icon(color="darkblue", icon="plus", prefix="fa"),
                      tooltip=f"{h['nom']} — {int(h['nb_lits'])} lits").add_to(m)

    # Bases d'ambulances
    for b in bases:
        folium.Marker([b["y"], b["x"]], icon=folium.Icon(color="green", icon="ambulance", prefix="fa"),
                      tooltip=f"Base d'ambulances {b['id']}").add_to(m)

    # Routes
    for i, r in enumerate(solution["routes"]):
        col = COULEURS_AMB[i % len(COULEURS_AMB)]
        bx, by = coord_base[str(r["base_id"])]
        trace = [(by, bx)] + [(a["y"], a["x"]) for a in r["arrets"]] + [(by, bx)]
        folium.PolyLine(trace, color=col, weight=4, opacity=0.85,
                        tooltip=f"Ambulance {r['ambulance']} (base {r['base_id']}) — {r['duree_min']} min, "
                                f"{r['distance_km']} km").add_to(m)
        for ordre, a in enumerate(r["arrets"], start=1):
            u = _urg(a["urgence"])
            html = (f'<div style="background:{COULEURS_URG.get(u, "#888")};border:3px solid {col};color:#fff;'
                    f'font:700 11px sans-serif;width:26px;height:26px;border-radius:50%;display:flex;'
                    f'align-items:center;justify-content:center;">{a["patient_id"]}</div>')
            folium.Marker([a["y"], a["x"]], icon=folium.DivIcon(html=html, icon_size=(26, 26), icon_anchor=(13, 13)),
                          tooltip=f"Patient {a['patient_id']} · {LIBELLES_URG.get(u, '')} · arrêt n°{ordre} de "
                                  f"l'ambulance {r['ambulance']} · arrivée {a['arrivee_min']} min").add_to(m)

    m.fit_bounds([[ymin, xmin], [ymax, xmax]])

    legende = ('<div style="position:fixed;bottom:18px;left:18px;z-index:9999;background:#fff;padding:10px 14px;'
               'border-radius:8px;box-shadow:0 1px 6px rgba(0,0,0,.25);font:13px sans-serif;">'
               '<b>Gravité</b><br>'
               + "".join(f'<span style="color:{COULEURS_URG[k]};">●</span> {LIBELLES_URG[k]}<br>' for k in (1, 2, 3))
               + '<span style="color:#8a98a3;">●</span> Commune (taille = population)<br>'
               '<small>Numéro dans le cercle = n° du patient</small></div>')
    m.get_root().html.add_child(folium.Element(legende))
    return m._repr_html_()


# ---------------------------------------------------------------------------
# Planning (Plotly) — un « Gantt » par ambulance
# ---------------------------------------------------------------------------
def _nom_amb(r):
    return f"Ambulance {r['ambulance']} · base {r['base_id']}"


def _gantt(solution):
    routes = solution["routes"]
    fig = go.Figure()

    # Durée totale de chaque tournée (fond gris)
    fig.add_trace(go.Bar(y=[_nom_amb(r) for r in routes], x=[r["duree_min"] for r in routes],
                         base=[0] * len(routes), orientation="h", marker=dict(color="rgba(150,150,150,0.22)"),
                         hoverinfo="skip", showlegend=False))

    # Prise en charge de chaque patient, colorée par gravité
    for u in (1, 2, 3):
        y, x, base, texte = [], [], [], []
        for r in routes:
            for a in r["arrets"]:
                if _urg(a["urgence"]) == u:
                    y.append(_nom_amb(r))
                    x.append(TEMPS_SERVICE)
                    base.append(a["arrivee_min"])
                    texte.append(f"#{a['patient_id']}")
        if y:
            fig.add_trace(go.Bar(y=y, x=x, base=base, orientation="h", name=LIBELLES_URG[u],
                                 marker=dict(color=COULEURS_URG[u]), text=texte, textposition="inside",
                                 hovertemplate="Patient %{text}<br>Arrivée : %{base} min<extra></extra>"))

    fig.update_layout(barmode="overlay", template="plotly_white", height=90 * len(routes) + 140,
                      xaxis_title="Temps écoulé depuis l'alerte (min)", yaxis=dict(autorange="reversed"),
                      legend=dict(orientation="h", y=1.15), margin=dict(l=10, r=10, t=40, b=40))
    return fig.to_html(full_html=False, include_plotlyjs="cdn")


# ---------------------------------------------------------------------------
# Résultats
# ---------------------------------------------------------------------------
def _preparer_resultats(data, res):
    solution = res["solution"]
    routes = solution.get("routes", [])
    erreur = solution.get("erreur") if res["statut"] == "infaisable" else None
    if erreur or not routes:
        return {"resultat": res, "solution": solution, "erreur": erreur, "kpis": None,
                "lignes": [], "carte_html": "", "gantt_html": ""}

    arrets = [a for r in routes for a in r["arrets"]]
    critiques = [a["arrivee_min"] for a in arrets if _urg(a["urgence"]) == 1]
    kpis = {
        "statut": LIBELLES_STATUT.get(res["statut"], res["statut"]),
        "temps_total": solution["temps_total_min"],
        "servis": len(arrets),
        "total": len(arrets) + len(solution["non_servis"]),
        "ambulances_utilisees": len(routes),
        "ambulances_total": solution["nb_ambulances"],
        "attente_critique": round(sum(critiques) / len(critiques), 1) if critiques else None,
        "attente_max": max(a["arrivee_min"] for a in arrets),
        "temps_calcul": res["temps"],
    }
    lignes = [{"couleur": COULEURS_AMB[i % len(COULEURS_AMB)], **r} for i, r in enumerate(routes)]
    return {"resultat": res, "solution": solution, "erreur": None, "kpis": kpis, "lignes": lignes,
            "carte_html": _carte(data, solution), "gantt_html": _gantt(solution)}


# ---------------------------------------------------------------------------
# Comparaison OR-Tools (heuristique) / Gurobi (exact)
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
    params = {"par_base": form["par_base"], "bases_ids": form["bases_ids"] or None,
              "duree_max": form["duree_max"], "nb_patients": nb,
              "vitesse_kmh": form["vitesse_kmh"], "limite_temps": form["limite_temps"],
              "temps_service": TEMPS_SERVICE}
    c = comparer(data, params)
    return {"erreur": None, "nb_patients": nb, "plafonne": form["nb_patients"] > MAX_PATIENTS_EXACT,
            "heuristique": _resume(c["heuristique"]), "exact": _resume(c["exact"]),
            "ecart_pct": c["ecart_cout_pct"]}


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
                                 name="Optimalité non prouvée (limite de temps)",
                                 marker=dict(color="#d62728", size=12, symbol="diamond")), row=1, col=1)
    fig.update_yaxes(type="log", row=1, col=1)
    fig.add_trace(go.Bar(x=df["patients"], y=df["OR-Tools coût"], name="OR-Tools", marker_color="#f58231"), row=1, col=2)
    fig.add_trace(go.Bar(x=df["patients"], y=df["Gurobi coût"], name="Gurobi", marker_color="#1a5f7a"), row=1, col=2)
    fig.update_xaxes(title_text="Nombre de patients")
    fig.update_layout(barmode="group", template="plotly_white", height=380,
                      legend=dict(orientation="h", y=-0.25), margin=dict(l=10, r=10, t=50, b=40))
    return fig.to_html(full_html=False, include_plotlyjs="cdn")


def _graphique_benchmark():
    try:
        return _graphique_benchmark_brut()
    except Exception:  # fichier absent, mal formé, colonnes manquantes...
        return ""


# ---------------------------------------------------------------------------
# Page
# ---------------------------------------------------------------------------
@bp.route("/", methods=["GET", "POST"])
def page_m3():
    """Affiche la page M3 ; en POST, lit le formulaire et appelle `solve(data, params)`."""
    data = charger_donnees()
    sites = _df(data, "sites_candidats")
    bases = sites[sites["type"] == "base_ambulance"]["id"].tolist()

    form = dict(PARAMS_DEFAUT)
    contexte = {"form": form, "bases": bases, "resultat": None, "solution": None, "erreur": None,
                "kpis": None, "lignes": [], "carte_html": "", "gantt_html": "",
                "comparaison": None, "benchmark_html": _graphique_benchmark(),
                "max_patients_exact": MAX_PATIENTS_EXACT}

    if request.method == "POST":
        form.update(_lire_formulaire(request.form))
        action = request.form.get("action", "resoudre")
        try:
            if action == "comparer":
                contexte["comparaison"] = _comparaison(data, form)
                return render_template("m3_tournees_amb.html", **contexte)
            params = {
                "par_base": form["par_base"], "bases_ids": form["bases_ids"] or None,
                "duree_max": form["duree_max"], "nb_patients": form["nb_patients"],
                "vitesse_kmh": form["vitesse_kmh"], "limite_temps": form["limite_temps"],
                "temps_service": TEMPS_SERVICE,
            }
            res = solve(data, params)
            contexte.update(_preparer_resultats(data, res))
        except Exception as exc:  # affichage lisible plutôt qu'une page d'erreur
            contexte["erreur"] = f"Erreur pendant la résolution : {exc}"

    return render_template("m3_tournees_amb.html", **contexte)