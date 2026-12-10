# Santé RO — Plateforme d'aide à la décision pour un système de santé régional

![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white)
![Flask](https://img.shields.io/badge/Flask-3.x-000000?logo=flask&logoColor=white)
![Gurobi](https://img.shields.io/badge/Solveur-Gurobi%20PLNE-EE3524)
![OR-Tools](https://img.shields.io/badge/Solveur-Google%20OR--Tools-4285F4)
![Visualisation](https://img.shields.io/badge/Viz-Plotly%20%26%20Folium-3F4F75)
![Modules](https://img.shields.io/badge/Modules%20RO-8%20op%C3%A9rationnels-0D9488)
![Tests](https://img.shields.io/badge/Tests%20pytest-310%20tests-16A34A)

Application web **Flask** développée en Python dans le cadre du projet de **Recherche Opérationnelle (RO)**.  
**Santé RO** réunit **8 modules d'optimisation** complémentaires au sein d'une plateforme unifiée permettant de localiser, acheminer, planifier, affecter et budgéter les ressources d'un système de santé régional — de la prévention à l'hospitalisation.

---

## Sommaire

- [Parcours de soin & points forts](#parcours-de-soin--points-forts)
- [Vue d'ensemble des 8 modules](#vue-densemble-des-8-modules)
- [Détail fonctionnel des modules](#détail-fonctionnel-des-modules)
- [Architecture du projet](#architecture-du-projet)
- [Installation et lancement](#installation-et-lancement)
- [Tests et validation](#tests-et-validation)
- [Contrat d'interface commun (`solve`)](#contrat-dinterface-commun-solve)
- [Stack technique](#stack-technique)
- [Équipe et règles de contribution Git](#équipe-et-règles-de-contribution-git)

---

## Parcours de soin & points forts

La plateforme couvre les **4 étapes du parcours de soin régional** :

| Étape               | Enjeu décisionnel                                                                 | Modules associés       |
| ------------------- | --------------------------------------------------------------------------------- | ---------------------- |
| **1. Prévenir**     | Implanter cliniques et centres de vaccination pour rapprocher l'offre de soins    | **M1**                 |
| **2. Intervenir**   | Positionner les bases d'ambulances et optimiser les tournées d'urgence            | **M2**, **M3**         |
| **3. Soigner**      | Planifier les visites à domicile, les blocs opératoires et les équipes soignantes | **M4**, **M5**, **M6** |
| **4. Hospitaliser** | Affecter dynamiquement les patients aux lits et piloter le budget médicaments     | **M7**, **M8**         |

**Atouts transverses de la plateforme :**

- **Interface unifiée (`Santé RO`)** : page d'accueil interactive, identité visuelle dédiée par module (palette, logo et favicon SVG), mode clair / sombre persistant (`data-theme`).
- **Résolution exacte & comparaisons** : modèles PL / PLNE (**Gurobi**), programmation par contraintes & routage (**OR-Tools CP-SAT / Routing**), méthode hongroise (**SciPy**) et heuristiques métier de référence.
- **Interactivité & aide à la décision** : saisie manuelle ou import CSV/JSON, cartes géographiques **Folium** (dont simulation animée), diagrammes **Plotly**, analyse de sensibilité, gestion d'urgences dynamiques et passerelle **M2 → M3**.
- **Socle partagé & testé** : jeu de données commun dans `data/`, contrat Python uniforme `solve(data, params)` et **310 tests automatisés** (`pytest`).

---

## Vue d'ensemble des 8 modules

| #      | Module                              | Problème RO                                      | Solveurs & outils                                       | Route | Tests |
| ------ | ----------------------------------- | ------------------------------------------------ | ------------------------------------------------------- | ----- | ----: |
| **M1** | Cliniques et centres de vaccination | Localisation _p_-médian multicritère             | Gurobi (PLNE), Folium, Plotly                           | `/m1` |    43 |
| **M2** | Emplacement des ambulances          | Couverture maximale (MCLP)                       | Gurobi (PLNE), Glouton, Folium                          | `/m2` |    29 |
| **M3** | Tournées d'ambulances               | Routage VRP d'urgences multi-bases               | OR-Tools, Gurobi (PLNE), Glouton, Folium, Plotly        | `/m3` |    26 |
| **M4** | Tournées d'infirmiers à domicile    | Routage ouvert avec fenêtres de temps (CVRPTW)   | Gurobi (PLNE)                                           | `/m4` |     3 |
| **M5** | Planning des blocs opératoires      | Ordonnancement salle × créneau                   | Gurobi (PLNE), OR-Tools CP-SAT, Heuristique, Plotly     | `/m5` |    16 |
| **M6** | Planning du personnel               | _Nurse Rostering_ sous contraintes               | OR-Tools CP-SAT                                         | `/m6` |    28 |
| **M7** | Affectation des patients aux lits   | Affectation dynamique multi-jours                | Gurobi (PLNE lexicographique), SciPy (Hongrois), Plotly | `/m7` |    29 |
| **M8** | Budget et achats de médicaments     | Attribution de lots d'appel d'offres (PL / PLNE) | Gurobi (PLNE, duals, sensibilité, IIS)                  | `/m8` |   131 |

> _+ 5 tests dédiés au thème unifié et à la cohérence d'interface (`tests/test_theme_unifie.py`), soit **310 tests** au total._

---

## Détail fonctionnel des modules

### M1 — Cliniques et centres de vaccination (`/m1`)

- **Modèle** : _p_-médian multicritère pondéré combinant distance pondérée normalisée (Haversine ou euclidienne) et coût fixe d'ouverture, avec options budget max, rayon max, capacité max et facteur de détour.
- **Interface** : assistant en 4 étapes, gestion CRUD et import CSV des communes/sites, comparaison AJAX de scénarios, carte interactive OpenStreetMap (Folium), graphiques de répartition (Plotly) et export CSV.

### M2 — Emplacement des ambulances (`/m2`)

- **Modèle** : localisation par couverture maximale (PLNE Gurobi) comparée à une heuristique gloutonne pour quantifier le gain d'optimisation.
- **Interface** : simulation de pannes de bases, variation de la demande, courbe de couverture en fonction du nombre de bases, carte Folium et **export des bases retenues vers M3** (`data/m2_to_m3_bases.json`).

### M3 — Tournées d'ambulances (`/m3`)

- **Modèle** : VRP d'urgences multi-bases avec prise en charge patient et dépôt à l'hôpital sous capacité en lits ; confrontation **OR-Tools** (heuristique), **Gurobi** (PLNE exact) et règle **gloutonne** manuelle.
- **Interface** : réutilisation des bases issues de M2, **replanification dynamique** à l'arrivée d'une urgence, **simulation animée** des tournées sur carte Folium, graphiques Plotly et banc d'essai de performance (`python -m modules.m3_benchmark`).

### M4 — Tournées d'infirmiers à domicile (`/m4`)

- **Modèle** : tournées ouvertes avec fenêtres de temps (PLNE Gurobi) minimisant le temps de trajet total depuis le cabinet sous contraintes de créneaux patients et d'amplitude maximale de travail.
- **Interface** : saisie du cabinet, de la vitesse et des patients, calcul des horaires au plus tôt, temps d'attente, amplitude par infirmier et détection d'infaisabilité (documentation mathématique détaillée dans [`M4.md`](M4.md)).

### M5 — Planning des blocs opératoires (`/m5`)

- **Modèle** : ordonnancement salle × créneau résolu exactement par **Gurobi (PLNE)**, vérifié par **OR-Tools CP-SAT** et comparé à une heuristique gloutonne Priorité/LPT ; 2 fonctions objectifs (_Fin de journée + heures sup_ et _Priorités pondérées + heures sup_).
- **Interface** : configuration guidée en 3 étapes, gestion centralisée des chirurgiens et indisponibilités, scénario saturé, **ré-optimisation dynamique multi-urgences** (`URG-01`, `URG-02`…), diagnostic chiffré d'infaisabilité, 3 vues **Gantt Plotly** instantanées, historique comparatif, import/export CSV & JSON et impression PDF.

### M6 — Planning du personnel (`/m6`)

- **Modèle** : _Nurse Rostering_ par programmation par contraintes (**OR-Tools CP-SAT**) affectant les équipes sur les services matin, soir et nuit.
- **Interface** : couverture des besoins quotidiens, respect des repos après nuit et des limites contractuelles, pénalisation des préférences, et module intégré de **gestion des absences et d'échanges de gardes** (`data/m6_exchange_store.json`).

### M7 — Affectation des patients aux lits (`/m7`)

- **Modèle** : PLNE **Gurobi lexicographique** multi-jours (priorité d'admission → réduction de l'attente pondérée → minimisation des coûts) comparé à la **méthode hongroise (SciPy)** sur une référence statique jour 1.
- **Interface** : plan interactif de l'hôpital (blocs, chambres, lits), calendrier mensuel, admissions programmées et urgences, règles médicales strictes (service, niveau de soins, isolement bloquant la chambre, non-mixité, équipements), simulation de crise, motifs d'attente opérationnels et import/export CSV & JSON.

### M8 — Budget et achats de médicaments (`/m8`)

- **Modèle** : PL / PLNE **Gurobi** d'attribution de lots d'appel d'offres intégrant prix dégressifs par tranches, conditionnements, fréquences de livraison, remises multi-lots/groupées, fiabilité fournisseurs (coût espéré de rupture), classification VEN, variables duales, analyse de sensibilité et IIS.
- **Interface** : bascule automatique coût minimal / couverture maximale en situation de crise ou de budget contraint, scénarios de démonstration (_normal, épidémie, rupture, prix nets, budget_), synthèse visuelle par onglets et import CSV.

---

## Architecture du projet

```text
plateforme_sante/
├── app.py                              # Fabrique Flask (`create_app`), accueil `/` et enregistrement des blueprints
├── run.py                              # Point d'entrée serveur (`python run.py`)
├── requirements.txt                    # Dépendances Python communes
├── README.md                           # Documentation principale du projet
├── M4.md                               # Modèle mathématique et démonstration du module M4
├── AGENTS.md                           # Règles de travail et gouvernance Git du dépôt
├── data/                               # Données partagées & persistance locale
│   ├── generate_data.py                # Générateur du jeu de données commun (`random.seed(42)`)
│   ├── loader.py                       # Chargement centralisé des CSV (`load_data()`)
│   ├── README.md                       # Schéma détaillé des données communes
│   ├── communes.csv                    # Communes (coordonnées, population)
│   ├── sites_candidats.csv             # Sites candidats (cliniques, bases d'ambulances)
│   ├── distances_m1_m4.csv             # Matrice de distances pré-calculée
│   ├── hopitaux.csv                    # Hôpitaux (capacités lits et blocs)
│   ├── operations.csv                  # Interventions chirurgicales par défaut (M5)
│   ├── personnel_m5.csv                # Chirurgiens et indisponibilités (M5)
│   ├── personnel_m6.csv                # Effectif infirmier et contrats (M6)
│   ├── m2_to_m3_bases.json             # Passerelle des bases retenues de M2 vers M3
│   └── m6_exchange_store.json          # Persistance des absences et échanges (M6)
├── modules/                            # Modèles mathématiques & solveurs (`solve(data, params)`)
│   ├── m1_cliniques.py                 # M1 : p-médian multicritère (Gurobi)
│   ├── m2_ambulances.py                # M2 : couverture maximale (Gurobi + glouton)
│   ├── m3_tournees_amb.py              # M3 : point d'entrée VRP urgences (OR-Tools)
│   ├── m3_exact.py                     # M3 : solveur PLNE exact (Gurobi)
│   ├── m3_glouton.py                   # M3 : heuristique gloutonne de référence
│   ├── m3_replanification.py           # M3 : insertion dynamique d'urgences
│   ├── m3_simulation.py                # M3 : simulation cartographique animée (Folium)
│   ├── m3_benchmark.py                 # M3 : banc d'essai OR-Tools vs Gurobi
│   ├── m3_commun.py & m3_donnees.py    # M3 : préparation d'instances et données de secours
│   ├── m4_infirmiers.py                # M4 : CVRPTW ouvert (Gurobi)
│   ├── m5_blocs.py                     # M5 : ordonnancement blocs (Gurobi + CP-SAT + heuristique)
│   ├── m6_personnel.py                 # M6 : Nurse Rostering (OR-Tools CP-SAT)
│   ├── m7_lits.py                      # M7 : affectation dynamique lits (Gurobi + SciPy)
│   └── m8_budget.py                    # M8 : appels d'offres médicaments (Gurobi PL/PLNE)
├── routes/                             # Blueprints Flask isolés (1 fichier par module)
│   ├── __init__.py                     # Enregistrement automatique des 8 blueprints (/m1 .. /m8)
│   └── m1_routes.py .. m8_routes.py
├── templates/                          # Gabarits Jinja2
│   ├── base.html                       # Navigation unifiée, mode clair/sombre, assets communs
│   ├── index.html                      # Page d'accueil Santé RO
│   ├── m1_cliniques.html .. m8_budget.html
│   └── m7_*.html                       # Vues dédiées M7 (plan hôpital, calendrier, patients, urgences, résultats)
├── static/                             # Feuilles de style, scripts JS, logos & favicons SVG
│   ├── css/                            # `style.css`, `theme.css`, `theme_modules.css`, `home.css`, styles modules
│   ├── js/                             # `main.js`, `theme.js`, `home.js`, scripts modules + `vendor/gsap`
│   └── img/                            # Logos et favicons SVG dédiés par module (`m1`..`m8` + `home`)
├── tests/                              # Suite de tests unitaires et d'intégration (310 tests)
│   ├── test_m1_cliniques.py .. test_m8_budget.py
│   ├── test_m3_*.py                    # Tests dédiés M3 (exact, glouton, replanification, simulation)
│   └── test_theme_unifie.py            # Validation du thème global et des libellés
└── docs/                               # Rapports de modules et résultats de benchmarks
    ├── m3_benchmark.csv
    └── rapport/
```

---

## Installation et lancement

### 1. Prérequis

- **Python 3.10 ou supérieur**
- **Licence Gurobi** valide (licence académique gratuite disponible sur [gurobi.com](https://www.gurobi.com/academia/academic-program-and-licenses/) pour les modules utilisant `gurobipy`)

### 2. Cloner le dépôt et installer les dépendances

```bash
git clone https://github.com/ibgdev/plateforme_sante.git
cd plateforme_sante

# Créer l'environnement virtuel
python -m venv .venv
```

Activer l'environnement virtuel puis installer les paquets :

```bash
# Linux / macOS
source .venv/bin/activate
pip install -r requirements.txt
```

```powershell
# Windows (PowerShell)
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

### 3. Lancer l'application web

```bash
python run.py
```

Ouvrir ensuite **`http://127.0.0.1:5000`** dans votre navigateur.

> **Variables d'environnement optionnelles** (`run.py`) : `FLASK_HOST` (défaut `127.0.0.1`), `FLASK_PORT` (défaut `5000`), `FLASK_DEBUG` (`1` par défaut, `0` pour désactiver le mode debug).

---

## Tests et validation

Exécuter l'ensemble de la suite de tests (`310 tests`) :

```bash
pytest tests/
```

Exécuter les tests d'un module spécifique ou du thème unifié :

```bash
pytest tests/test_m5_blocs.py
pytest tests/test_theme_unifie.py
```

---

## Contrat d'interface commun (`solve`)

Chaque module dans `modules/` expose la fonction standard :

```python
def solve(data: dict, params: dict) -> dict:
    return {
        "statut": "optimal",   # "optimal", "faisable", "infaisable"
        "objectif": 1234.5,    # valeur de la fonction objectif (float)
        "solution": {...},     # résultats structurés pour l'affichage
        "temps": 0.42,         # temps de calcul en secondes (float)
    }
```

- **Données communes** : chargées via `from data.loader import load_data` (voir le schéma complet dans [`data/README.md`](data/README.md)).
- **Visualisations intégrées à Flask** :
  - Cartes **Folium** : `carte._repr_html_()` rendu via `{{ carte_html | safe }}`.
  - Graphiques **Plotly** : `fig.to_html(full_html=False)` ou payload JSON rendu côté client via `Plotly.react()`.

---

## Stack technique

| Couche                 | Technologies                                                               |
| ---------------------- | -------------------------------------------------------------------------- |
| **Backend web**        | Python 3.10+, Flask 3 (Blueprints modulaires), Jinja2                      |
| **Solveurs RO**        | Gurobi (`gurobipy`), Google OR-Tools (CP-SAT & Routing), SciPy             |
| **Données**            | Pandas, NumPy, fichiers CSV & JSON partagés (`data/`)                      |
| **Visualisation & UI** | Plotly, Folium (OpenStreetMap), CSS modulaire clair/sombre, GSAP (accueil) |
| **Qualité & tests**    | `pytest` (310 tests unitaires, fonctionnels et d'interface)                |

---

## Équipe et règles de contribution Git

### Organisation des branches et modules

| Module                       | Branche Git       | Fichiers dédiés au module                                                                                        | Contributeur principal       |
| ---------------------------- | ----------------- | ---------------------------------------------------------------------------------------------------------------- | ---------------------------- |
| **M1** — Cliniques           | `m1_cliniques`    | `modules/m1_cliniques.py`, `routes/m1_routes.py`, `templates/m1_cliniques.html`, `tests/test_m1_cliniques.py`    | Eya Abbes                    |
| **M2** — Ambulances          | `m2_ambulances`   | `modules/m2_ambulances.py`, `routes/m2_routes.py`, `templates/m2_ambulances.html`, `tests/test_m2_ambulances.py` | Fatma Jallouli               |
| **M3** — Tournées            | `m3_tournees_amb` | `modules/m3_*.py`, `routes/m3_routes.py`, `templates/m3_tournees_amb.html`, `tests/test_m3_*.py`                 | Wassim Tabib                 |
| **M4** — Infirmiers          | `m4_infirmiers`   | `modules/m4_infirmiers.py`, `routes/m4_routes.py`, `templates/m4_infirmiers.html`, `tests/test_m4_infirmiers.py` | Ayatallah Benzarti           |
| **M5** — Blocs opératoires   | `m5_blocs`        | `modules/m5_blocs.py`, `routes/m5_routes.py`, `templates/m5_blocs.html`, `tests/test_m5_blocs.py`                | Baha Eddine Manai            |
| **M6** — Personnel           | `m6_personnel`    | `modules/m6_personnel.py`, `routes/m6_routes.py`, `templates/m6_personnel.html`, `tests/test_m6_personnel.py`    | Eya Abbes                    |
| **M7** — Lits & Socle global | `m7_lits`         | `modules/m7_lits.py`, `routes/m7_routes.py`, `templates/m7_*.html`, `tests/test_m7_lits.py`                      | Ibrahim Ghorbali (`@ibgdev`) |
| **M8** — Budget & Achats     | `m8_budget`       | `modules/m8_budget.py`, `routes/m8_routes.py`, `templates/m8_budget.html`, `tests/test_m8_budget.py`             | Selim Lassoued               |

### Règles de collaboration

1. **Une branche par responsabilité** (`m1_cliniques` à `m8_budget`, ou une branche dédiée type `docs/update-readme` pour les changements transverses). Ne jamais pousser directement sur `main`.
2. **Intégration par Pull Request** avec relecture obligatoire (les fichiers communs protégés requièrent l'approbation du propriétaire défini dans `.github/CODEOWNERS`).
3. **Validation systématique** : exécuter `pytest tests/test_<module>.py` pour un module, ou `pytest tests/` pour toute modification commune.
4. **Conventions du dépôt** : code, noms descriptifs, commentaires et messages de commit en français (voir [`AGENTS.md`](AGENTS.md)).
