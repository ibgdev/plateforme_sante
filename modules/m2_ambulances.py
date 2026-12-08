"""Module M2 — Emplacement des ambulances.

Type    : Localisation (Couverture maximale, PLNE)
Outils  : gurobipy, Folium
Données : communes.csv, sites_candidats.csv, temps de trajet
Branche : m2_ambulances
"""

import math
import time

import gurobipy as gp
from gurobipy import GRB


# =====================================================================
# Outils
# =====================================================================

def temps_trajet(point_a, point_b, vitesse):
    """Temps en minutes entre deux points (x, y)."""
    xa, ya = point_a
    xb, yb = point_b
    distance = math.sqrt((xa - xb) ** 2 + (ya - yb) ** 2)
    return distance / vitesse


def preparer_donnees(data):
    """Transforme les tableaux pandas du projet en dictionnaires pour le modèle."""
    df_communes = data["communes"]
    df_sites = data["sites_candidats"]

    communes = {}
    for _, ligne in df_communes.iterrows():
        communes[ligne["nom"]] = (ligne["x"], ligne["y"], ligne["population"])

    df_bases = df_sites[df_sites["type"] == "base_ambulance"]

    bases = {}
    for _, ligne in df_bases.iterrows():
        bases[ligne["id"]] = (ligne["x"], ligne["y"])

    return communes, bases


def retirer_bases_en_panne(bases, params):
    """Étape 2 : enlève les bases en panne de la liste des bases candidates."""
    bases_en_panne = params.get("bases_en_panne", [])   # [] = aucune panne par défaut
    bases_actives = {}
    for j, position in bases.items():
        if j not in bases_en_panne:
            bases_actives[j] = position
    return bases_actives


def appliquer_hausse_demande(communes, params):
    """Scénario de demande : augmente la demande h_i de certaines communes.

    params["hausse_demande"] = {nom_commune: pourcentage}, par exemple {"Kerkennah": 400}
    veut dire +400 %, donc la demande de Kerkennah est multipliée par 5.
    Une hausse de -100 % donne une demande nulle ; en dessous, la demande serait négative.
    """
    hausses = params.get("hausse_demande", {})   # {} = pas de hausse par défaut
    nouvelles_communes = {}
    for nom, (x, y, population) in communes.items():
        pourcentage = hausses.get(nom, 0)
        if pourcentage < -100:
            raise ValueError(f"La hausse de {nom} doit être au moins -100 % "
                             "(une demande ne peut pas être négative).")
        nouvelles_communes[nom] = (x, y, population * (1 + pourcentage / 100))
    return nouvelles_communes


# =====================================================================
# Méthode exacte : couverture maximale avec Gurobi
# =====================================================================

def solve(data: dict, params: dict) -> dict:
    """Résout le problème de couverture maximale pour les bases d'ambulances.

    Paramètres attendus dans `params` :
        - nb_ambulances (int) : nombre K de bases à activer.
        - rayon_minutes (float) : rayon de couverture R en minutes.
        - vitesse (float, optionnel) : vitesse moyenne en km/min (1.0 par défaut).
        - bases_en_panne (list, optionnel) : id des bases qui ne peuvent pas être ouvertes.
        - hausse_demande (dict, optionnel) : {nom_commune: % de hausse de la demande}.
    """
    # --- Lire les entrées ---
    communes, bases = preparer_donnees(data)   # communes {nom: (x, y, pop)}, bases {id: (x, y)}
    bases = retirer_bases_en_panne(bases, params)   # une base en panne ne peut pas être ouverte
    communes = appliquer_hausse_demande(communes, params)   # scénario de demande (été, épidémie…)
    population = {i: c[2] for i, c in communes.items()}
    R = params["rayon_minutes"]
    K = params["nb_ambulances"]
    vitesse = params.get("vitesse", 1.0)   # 1.0 par défaut si non fourni

    debut = time.time()   # on démarre le chronomètre

    # --- Calculer N_i : les bases qui couvrent chaque commune ---
    couverture = {}
    for i, (xi, yi, _) in communes.items():
        couverture[i] = []
        for j, (xj, yj) in bases.items():
            t = temps_trajet((xi, yi), (xj, yj), vitesse)
            if t <= R:
                couverture[i].append(j)

    # --- Construire le modèle ---
    m = gp.Model("couverture_maximale")
    m.Params.OutputFlag = 0    # cache les lignes techniques de Gurobi
    m.Params.MIPGap = 0        # on veut l'optimum exact (aucun écart toléré)

    # ===== 1. LES VARIABLES =====
    y = m.addVars(bases, vtype=GRB.BINARY, name="y")      # y_j
    z = m.addVars(communes, vtype=GRB.BINARY, name="z")   # z_i

    # ===== 2. L'OBJECTIF =====
    m.setObjective(gp.quicksum(population[i] * z[i] for i in population), GRB.MAXIMIZE)

    # ===== 3. LES CONTRAINTES =====
    for i in communes:
        m.addConstr(z[i] <= gp.quicksum(y[j] for j in couverture[i]), name=f"couv_{i}")
    m.addConstr(gp.quicksum(y[j] for j in bases) <= K, name="nb_ambulances")

    # ===== 4. RÉSOUDRE (1re passe : couverture maximale) =====
    m.optimize()
    if m.Status != GRB.OPTIMAL:
        temps = time.time() - debut
        return {"statut": "infaisable", "objectif": 0.0, "solution": {}, "temps": round(temps, 3)}
    couverture_max = m.ObjVal

    # ===== 5. 2e PASSE : le moins de bases possible =====
    # À couverture maximale égale, on utilise le moins d'ambulances possible.
    m.addConstr(gp.quicksum(population[i] * z[i] for i in population) >= couverture_max - 1e-6,
                name="garder_couverture_max")
    m.setObjective(gp.quicksum(y[j] for j in bases), GRB.MINIMIZE)
    m.optimize()

    temps = time.time() - debut   # on arrête le chronomètre

    # --- Préparer le résultat ---
    bases_ouvertes = []
    for j in bases:
        if y[j].X > 0.5:
            bases_ouvertes.append(j)
    # Une commune est couverte si au moins une de ses bases N_i est ouverte
    communes_couvertes = []
    for i in communes:
        if any(j in bases_ouvertes for j in couverture[i]):
            communes_couvertes.append(i)

    return {
        "statut": "optimal",
        "objectif": round(couverture_max, 2) + 0.0,   # l'objectif reste la population couverte
        "solution": {
            "bases_ouvertes": bases_ouvertes,
            "communes_couvertes": communes_couvertes,
        },
        "temps": round(temps, 3),
    }


# =====================================================================
# Méthode de comparaison : heuristique gloutonne
# =====================================================================

def glouton(data: dict, params: dict) -> dict:
    """Heuristique gloutonne : ajoute à chaque tour la base qui couvre le plus de nouvelle population."""
    communes, bases = preparer_donnees(data)
    bases = retirer_bases_en_panne(bases, params)
    communes = appliquer_hausse_demande(communes, params)
    population = {i: c[2] for i, c in communes.items()}
    R = params["rayon_minutes"]
    K = params["nb_ambulances"]
    vitesse = params.get("vitesse", 1.0)

    debut = time.time()

    # --- M_j : les communes couvertes par chaque base ---
    couvre = {}
    for j, (xj, yj) in bases.items():
        couvre[j] = []
        for i, (xi, yi, _) in communes.items():
            t = temps_trajet((xi, yi), (xj, yj), vitesse)
            if t <= R:
                couvre[j].append(i)

    # --- On choisit les bases une par une ---
    bases_choisies = []
    deja_couvertes = set()      # un "set" = un ensemble sans doublons

    for _ in range(K):
        meilleure_base = None
        meilleur_gain = 0
        for j in bases:
            if j in bases_choisies:
                continue        # on saute les bases déjà prises
            gain = sum(population[i] for i in couvre[j] if i not in deja_couvertes)
            if gain > meilleur_gain:
                meilleur_gain = gain
                meilleure_base = j
        if meilleure_base is None:
            break               # plus aucune base n'apporte quelqu'un (gain 0) : on n'ouvre pas de base inutile
        bases_choisies.append(meilleure_base)
        deja_couvertes.update(couvre[meilleure_base])

    temps = time.time() - debut
    return {
        "statut": "faisable",   # une heuristique ne garantit pas l'optimum
        "objectif": sum(population[i] for i in deja_couvertes),
        "solution": {"bases_ouvertes": bases_choisies, "communes_couvertes": sorted(deja_couvertes)},
        "temps": round(temps, 3),
    }


# =====================================================================
# Courbe : couverture selon le nombre d'ambulances K
# =====================================================================

def courbe_couverture(data: dict, params: dict, k_max: int) -> list:
    """Taux de couverture (%) de Gurobi et du glouton pour K = 1, 2, ..., k_max."""
    communes, _ = preparer_donnees(data)
    communes = appliquer_hausse_demande(communes, params)
    demande = sum(c[2] for c in communes.values())   # demande totale du scénario

    courbe = []
    for K in range(1, k_max + 1):
        params_K = dict(params, nb_ambulances=K)   # copie des paramètres avec ce K
        exact = solve(data, params_K)
        approx = glouton(data, params_K)
        courbe.append({
            "K": K,
            "taux_gurobi": round(100 * exact["objectif"] / demande, 1) if demande else 0.0,
            "taux_glouton": round(100 * approx["objectif"] / demande, 1) if demande else 0.0,
        })
    return courbe


# =====================================================================
# Détail : base ouverte la plus proche de chaque commune
# =====================================================================

def detail_communes(data: dict, params: dict, bases_ouvertes: list) -> dict:
    """Pour chaque commune : la base ouverte la plus proche et le temps (min) pour y aller.

    Renvoie {nom: {"base": id ou None, "temps": minutes arrondies à 0,1 ou None}}.
    """
    communes, bases = preparer_donnees(data)
    vitesse = params.get("vitesse", 1.0)
    details = {}
    for i, (xi, yi, _) in communes.items():
        meilleure_base, meilleur_temps = None, None   # None = aucune base ouverte
        for j in bases_ouvertes:
            t = temps_trajet((xi, yi), bases[j], vitesse)
            if meilleur_temps is None or t < meilleur_temps:
                meilleure_base, meilleur_temps = j, t
        if meilleur_temps is not None:
            meilleur_temps = round(meilleur_temps, 1)
        details[i] = {"base": meilleure_base, "temps": meilleur_temps}
    return details