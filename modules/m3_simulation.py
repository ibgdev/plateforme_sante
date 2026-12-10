"""M3 — Simulation animée de la carte : les ambulances parcourent leurs tournées dans le temps.

Le panneau placé sur la carte permet de masquer une ambulance (avec ses traits, ses flèches et ses patients) et de
lancer la simulation : seules les ambulances restées visibles se déplacent, à l'heure du plan (trajet vers le patient,
soins sur place, transport vers l'hôpital, dépose, retour à la base). Les patients pris en charge s'estompent ; en
re-planification, la nouvelle urgence n'apparaît qu'à l'heure de son appel.

Tout se passe dans la page de la carte (JavaScript) : aucun aller-retour avec le serveur.
"""

import json

# ---------------------------------------------------------------------------
# Données : trajectoire de chaque ambulance sous forme de points clés (temps, y, x, mode, référence)
# ---------------------------------------------------------------------------
def construire_trajets(solution, couleurs, extras=None):
    """Une trajectoire par ambulance utilisée.

    couleurs : {numéro d'ambulance: couleur}. Points clés : [t (min), y, x, mode, référence], où `mode` décrit ce que
    fait l'ambulance entre le point précédent et celui-ci : approche, soins, transport, depose, retour, attente.
    En re-planification, une ambulance qui rentrait à sa base est détournée depuis sa position estimée à l'appel.
    """
    s, s_h = solution["service"], solution["temps_hopital"]
    bases = {str(b["id"]): b for b in solution["bases"]}
    etats = (extras or {}).get("positions", {})
    trajets = []
    for r in solution["routes"]:
        base = bases[str(r["base_id"])]
        pts = [[0, float(base["y"]), float(base["x"]), "attente", ""]]
        depart_prec, fige_prec, hop_prec = 0, False, (base["y"], base["x"])
        for a in r["arrets"]:
            e = etats.get(r["ambulance"])
            if fige_prec and not a.get("fige") and e is not None and e["libre"] > depart_prec:
                mode_position = ("retour" if abs(e["x"] - hop_prec[1]) > 1e-9
                                 or abs(e["y"] - hop_prec[0]) > 1e-9 else "attente")
                pts.append([float(e["libre"]), float(e["y"]), float(e["x"]), mode_position, ""])
                hop_prec = (float(e["y"]), float(e["x"]))
                depart_prec = max(depart_prec, float(e["libre"]))
            if not a.get("fige") and float(a.get("appel", 0)) > depart_prec:
                # L'ambulance reste à sa position jusqu'à l'appel avant de partir vers ce patient.
                pts.append([float(a["appel"]), float(hop_prec[0]), float(hop_prec[1]), "attente", str(a["patient_id"])])
            pts += [
                [a["arrivee_min"], float(a["y"]), float(a["x"]), "approche", str(a["patient_id"])],
                [a["arrivee_min"] + s, float(a["y"]), float(a["x"]), "soins", str(a["patient_id"])],
                [a["arrivee_hopital_min"], float(a["hopital_y"]), float(a["hopital_x"]), "transport", str(a["hopital_id"])],
                [a["arrivee_hopital_min"] + s_h, float(a["hopital_y"]), float(a["hopital_x"]), "depose", str(a["hopital_id"])],
            ]
            depart_prec = a["arrivee_hopital_min"] + s_h
            fige_prec = bool(a.get("fige"))
            hop_prec = (a["hopital_y"], a["hopital_x"])
        pts.append([r["duree_min"], float(base["y"]), float(base["x"]), "retour", ""])
        for i in range(1, len(pts)):                       # les temps ne reculent jamais
            pts[i][0] = max(pts[i][0], pts[i - 1][0])
        trajets.append({"k": r["ambulance"], "couleur": couleurs.get(r["ambulance"], "#444"),
                        "base": base["id"], "duree": r["duree_min"], "points": pts})
    return trajets


# ---------------------------------------------------------------------------
# JavaScript : partie pure (testable seule) puis partie interface (Leaflet + panneau)
# ---------------------------------------------------------------------------
JS_PUR = r"""
function etatA(points, t) {
  var n = points.length;
  if (t <= points[0][0]) { return {y: points[0][1], x: points[0][2], mode: "attente", ref: "", fini: false}; }
  if (t >= points[n - 1][0]) { return {y: points[n - 1][1], x: points[n - 1][2], mode: "fini", ref: "", fini: true}; }
  var i = 1;
  while (i < n && points[i][0] < t) { i++; }
  var a = points[i - 1], b = points[i], d = b[0] - a[0];
  var f = d > 0 ? (t - a[0]) / d : 1;
  return {y: a[1] + f * (b[1] - a[1]), x: a[2] + f * (b[2] - a[2]), mode: b[3], ref: b[4], fini: false};
}
function libelle(mode, ref) {
  if (mode === "attente" && ref) { return "en attente de l'appel du patient " + ref; }
  if (mode === "attente") { return "en attente"; }
  if (mode === "approche") { return "vers le patient " + ref; }
  if (mode === "soins") { return "soins, patient " + ref; }
  if (mode === "transport") { return "vers l'hôpital " + ref; }
  if (mode === "depose") { return "dépose, hôpital " + ref; }
  if (mode === "retour") { return "retour à la base"; }
  if (mode === "fini") { return "tournée terminée"; }
  return "à la base";
}
"""

JS_UI = r"""
function initSimulation() {
  var D = __DATA__;
  var carte = window[D.carte];
  if (!carte) {
    for (var cle in window) { try { if (window[cle] instanceof L.Map) { carte = window[cle]; break; } } catch (e) {} }
  }
  var panneau = document.getElementById("sim-panneau");
  if (!carte || !panneau) { return; }
  L.DomEvent.disableClickPropagation(panneau);
  L.DomEvent.disableScrollPropagation(panneau);

  var visibles = {}, marqueurs = {}, horloge = 0, enCours = false, dernier = 0;
  var bGo = document.getElementById("sim-go"), bPause = document.getElementById("sim-pause");
  var bReset = document.getElementById("sim-reset"), curseur = document.getElementById("sim-vitesse");
  var curseurTemps = document.getElementById("sim-temps");
  var affVitesse = document.getElementById("sim-vit-val"), affHorloge = document.getElementById("sim-horloge");

  function groupe(a) { return window[a.groupe]; }
  function vitesse() { return parseFloat(curseur.value); }
  function finVisible() {
    var fin = 0;
    D.ambulances.forEach(function (a) { if (visibles[a.k] && a.duree > fin) { fin = a.duree; } });
    return fin;
  }
  function majBoutons() { bGo.disabled = enCours; bPause.disabled = !enCours; }

  // Patients pris en charge (ils s'estompent) et apparitions (nouvelle urgence)
  var pickups = [];
  D.ambulances.forEach(function (a) {
    a.points.forEach(function (p) { if (p[3] === "soins" && D.patients[p[4]]) { pickups.push({t: p[0], nom: D.patients[p[4]]}); } });
  });
  function restaurer() {
    pickups.forEach(function (p) { var m = window[p.nom]; if (m && m.setOpacity) { m.setOpacity(1); } });
    D.apparitions.forEach(function (ap) {
      var o = window[ap.nom]; if (!o) { return; }
      if (o.setOpacity) { o.setOpacity(1); }
      if (o.setStyle) { o.setStyle({opacity: 1}); }
    });
  }

  // Une case à cocher par ambulance
  var liste = document.getElementById("sim-liste");
  D.ambulances.forEach(function (a) {
    visibles[a.k] = true;
    var ligne = document.createElement("label");
    ligne.className = "sim-ligne";
    ligne.innerHTML = '<input type="checkbox" checked> <span class="sim-pastille" style="background:' + a.couleur +
                      '"></span> Ambulance ' + a.k + ' <small>(base ' + a.base + ')</small>';
    ligne.querySelector("input").addEventListener("change", function (e) { basculer(a, e.target.checked); });
    liste.appendChild(ligne);
  });
  if (curseurTemps) { curseurTemps.max = Math.max.apply(Math, [1].concat(D.ambulances.map(function (a) { return a.duree; }))); }

  function creerMarqueur(a) {
    if (marqueurs[a.k]) { return; }
    var icone = L.divIcon({className: "sim-amb", iconSize: [34, 34], iconAnchor: [17, 17],
      html: '<div class="sim-bulle" style="border-color:' + a.couleur + '">&#128657;</div><div class="sim-etiquette"></div>'});
    var p0 = a.points[0];
    marqueurs[a.k] = L.marker([p0[1], p0[2]], {icon: icone, zIndexOffset: 1000, interactive: false}).addTo(carte);
  }
  function retirerMarqueur(a) {
    if (marqueurs[a.k]) { carte.removeLayer(marqueurs[a.k]); delete marqueurs[a.k]; }
  }

  function basculer(a, visible) {
    visibles[a.k] = visible;
    var g = groupe(a);
    if (g) { if (visible) { carte.addLayer(g); } else { carte.removeLayer(g); } }
    if (!visible) { retirerMarqueur(a); }
    else if (enCours || horloge > 0) { creerMarqueur(a); rendre(horloge); }
  }

  function rendre(t) {
    D.ambulances.forEach(function (a) {
      var m = marqueurs[a.k];
      if (!m || !visibles[a.k]) { return; }
      var e = etatA(a.points, t);
      m.setLatLng([e.y, e.x]);
      var el = m.getElement();
      var et = el ? el.querySelector(".sim-etiquette") : null;
      if (et) { et.textContent = "A" + a.k + " · " + libelle(e.mode, e.ref); }
    });
    pickups.forEach(function (p) { var m = window[p.nom]; if (m && m.setOpacity) { m.setOpacity(t >= p.t ? 0.25 : 1); } });
    D.apparitions.forEach(function (ap) {
      var o = window[ap.nom]; if (!o) { return; }
      var op = t >= ap.t ? 1 : 0;
      if (o.setOpacity) { o.setOpacity(op); }
      if (o.setStyle) { o.setStyle({opacity: op}); }
    });
    affHorloge.textContent = "t = " + Math.round(t) + " min";
    if (curseurTemps && !enCours) { curseurTemps.value = Math.round(t); }
  }

  function boucle(ts) {
    if (!enCours) { return; }
    var dt = Math.min((ts - dernier) / 1000, 0.1);
    dernier = ts;
    horloge += dt * vitesse();
    var fin = finVisible();
    if (horloge >= fin) {
      if (document.getElementById("sim-boucle").checked) { horloge = 0; }
      else { horloge = fin; enCours = false; majBoutons(); }
    }
    rendre(horloge);
    if (enCours) { requestAnimationFrame(boucle); }
  }

  bGo.addEventListener("click", function () {
    if (horloge >= finVisible()) { horloge = 0; }
    D.ambulances.forEach(function (a) { if (visibles[a.k]) { creerMarqueur(a); } });
    enCours = true; dernier = performance.now(); majBoutons();
    rendre(horloge);
    requestAnimationFrame(boucle);
  });
  bPause.addEventListener("click", function () { enCours = false; majBoutons(); });
  if (curseurTemps) { curseurTemps.addEventListener("input", function () {
    enCours = false; horloge = parseFloat(curseurTemps.value) || 0;
    D.ambulances.forEach(function (a) { if (visibles[a.k]) { creerMarqueur(a); } });
    rendre(horloge); majBoutons();
  }); }
  bReset.addEventListener("click", function () {
    enCours = false; horloge = 0;
    D.ambulances.forEach(retirerMarqueur);
    restaurer();
    affHorloge.textContent = "t = 0 min";
    majBoutons();
  });
  curseur.addEventListener("input", function () { affVitesse.textContent = curseur.value; });
  majBoutons();
}
window.addEventListener("load", initSimulation);
"""

PANNEAU_HTML = """
<style>
  #sim-panneau { position: absolute; top: 10px; right: 10px; z-index: 9999; background: #fff; padding: 10px 14px;
                 border-radius: 8px; box-shadow: 0 1px 6px rgba(0,0,0,.3); font: 13px sans-serif; min-width: 210px; }
  #sim-panneau b { display: block; margin-bottom: 4px; }
  .sim-ligne { display: block; margin: 2px 0; cursor: pointer; }
  .sim-pastille { display: inline-block; width: 11px; height: 11px; border-radius: 50%; vertical-align: middle; }
  #sim-panneau button { margin: 6px 4px 0 0; padding: 4px 10px; border: 1px solid #1a5f7a; background: #fff; color: #1a5f7a;
                        border-radius: 6px; cursor: pointer; font-weight: 700; }
  #sim-panneau button#sim-go { background: #1a5f7a; color: #fff; }
  #sim-panneau button:disabled { opacity: .45; cursor: default; }
  #sim-horloge { margin-top: 6px; font-weight: 700; color: #1a5f7a; }
  .sim-amb { background: transparent; border: 0; }
  .sim-bulle { width: 30px; height: 30px; border-radius: 50%; background: #fff; border: 3px solid #444; font-size: 17px;
               line-height: 26px; text-align: center; box-shadow: 0 1px 4px rgba(0,0,0,.4); }
  .sim-etiquette { position: absolute; left: 36px; top: 6px; white-space: nowrap; background: rgba(255,255,255,.92);
                   padding: 1px 6px; border-radius: 4px; font: 11px sans-serif; box-shadow: 0 1px 3px rgba(0,0,0,.3); }
</style>
<div id="sim-panneau">
  <b>Simulation</b>
  <div id="sim-liste"></div>
  <div style="margin-top:6px;">Vitesse : <input type="range" id="sim-vitesse" min="1" max="40" value="10" style="width:90px;vertical-align:middle;">
    <span id="sim-vit-val">10</span> min/s</div>
  <label for="sim-temps">Temps : <input type="range" id="sim-temps" min="0" max="480" value="0" style="width:110px;vertical-align:middle;"></label>
  <label><input type="checkbox" id="sim-boucle"> Répéter en boucle</label><br>
  <button id="sim-go">&#9654; Simuler</button><button id="sim-pause">&#10073;&#10073;</button><button id="sim-reset">&#8635;</button>
  <div id="sim-horloge">t = 0 min</div>
</div>
"""


def script_simulation(donnees):
    """Code JavaScript complet (partie pure + interface) avec les données de la carte."""
    texte = json.dumps(donnees, ensure_ascii=False, default=lambda o: o.item() if hasattr(o, "item") else str(o))
    return JS_PUR + JS_UI.replace("__DATA__", texte)


def donnees_simulation(solution, couleurs, groupes, noms_patients, extras=None, nom_carte=""):
    """Données transmises au JavaScript. `groupes` : {ambulance: nom JS du groupe} ; `noms_patients` : {id: nom JS}."""
    trajets = construire_trajets(solution, couleurs, extras)
    apparitions = []
    if extras and extras.get("urgence"):
        u = extras["urgence"]
        for nom in (noms_patients.get(str(u["id"])), extras.get("anneau")):
            if nom:
                apparitions.append({"nom": nom, "t": extras["appel"]})
    for t in trajets:
        t["groupe"] = groupes[t["k"]]
    return {"carte": nom_carte, "ambulances": trajets, "patients": noms_patients, "apparitions": apparitions}


def injecter_simulation(m, solution, couleurs, groupes, noms_patients, extras=None):
    """Ajoute le panneau et le script à une carte Folium. `groupes` : {ambulance: FeatureGroup Folium}."""
    import folium
    donnees = donnees_simulation(solution, couleurs, {k: g.get_name() for k, g in groupes.items()},
                                 noms_patients, extras, m.get_name())
    m.get_root().html.add_child(folium.Element(PANNEAU_HTML))
    m.get_root().script.add_child(folium.Element(script_simulation(donnees)))
