"""Données de secours pour M3.

Tant que `data/loader.py` (load_data) n'est pas implémenté par l'équipe, M3 utilise ce jeu de
démonstration qui respecte exactement le schéma de `data/README.md`.
Dès que le jeu commun existe, `charger_donnees()` l'utilise automatiquement : rien à changer.

Conventions (à valider avec l'équipe) : x, y en km ; urgence 1 = critique, 2 = urgent, 3 = normal.
"""

import random

import pandas as pd


def generer_donnees_demo(graine: int = 42, nb_patients: int = 25) -> dict:
    rng = random.Random(graine)

    noms = ["Port-Neuf", "Val-Clair", "Mont-Rive", "Source-Haute", "Pont-du-Lac", "Bois-Joli",
            "Grand-Champ", "Les Oliviers", "Haute-Plaine", "Rocheblanche", "Clairefontaine",
            "Saint-Aubin", "Vieux-Moulin", "Beau-Rivage", "Terre-Rouge"]
    communes = []
    for i, nom in enumerate(noms, start=1):
        taille = rng.choice(["petite", "petite", "moyenne", "ville"])
        pop = {"petite": rng.randint(3_000, 9_000),
               "moyenne": rng.randint(10_000, 30_000),
               "ville": rng.randint(40_000, 90_000)}[taille]
        communes.append({"id": i, "nom": nom,
                         "x": round(rng.uniform(0, 80), 1), "y": round(rng.uniform(0, 80), 1),
                         "population": pop})

    sites = [{"id": i, "x": round(rng.uniform(10, 70), 1), "y": round(rng.uniform(10, 70), 1),
              "cout_fixe": rng.randint(80, 150) * 1000, "type": "base_ambulance"}
             for i in range(1, 4)]

    hopitaux = [{"id": i, "nom": f"Hôpital {i}", "x": round(rng.uniform(5, 75), 1),
                 "y": round(rng.uniform(5, 75), 1), "nb_lits": rng.randint(120, 400),
                 "nb_salles_operation": rng.randint(3, 10)} for i in range(1, 4)]

    patients = []
    for i in range(1, nb_patients + 1):
        urgence = rng.choices([1, 2, 3], weights=[2, 4, 4])[0]
        patients.append({"id": i, "commune": rng.choice(communes)["id"],
                         "service_requis": rng.choice(["urgences", "cardiologie", "traumatologie"]),
                         "urgence": urgence, "duree_soin": rng.randint(15, 45),
                         "fenetre_debut": 0, "fenetre_fin": 480,
                         "sexe": rng.choice(["F", "M"]), "isolement": int(rng.random() < 0.1)})

    return {"communes": pd.DataFrame(communes), "sites_candidats": pd.DataFrame(sites),
            "hopitaux": pd.DataFrame(hopitaux), "patients": pd.DataFrame(patients)}


CLES_REQUISES = ("communes", "sites_candidats", "hopitaux", "patients")


def charger_donnees() -> dict:
    """Jeu commun si complet et disponible, sinon jeu de démonstration."""
    try:
        from data.loader import load_data
        donnees = load_data()
    except (NotImplementedError, FileNotFoundError, ImportError):
        return generer_donnees_demo()

    if not isinstance(donnees, dict) or any(
        cle not in donnees or len(donnees[cle]) == 0 for cle in CLES_REQUISES
    ):
        return generer_donnees_demo()
    return donnees