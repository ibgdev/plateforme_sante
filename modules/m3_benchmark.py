"""M3 — Banc d'essai : OR-Tools (heuristique) contre Gurobi (exact) sur des instances de taille croissante.

Usage depuis le dossier plateforme_sante :
    python -m modules.m3_benchmark

Le tableau obtenu (et le fichier docs/m3_benchmark.csv) sert directement à la section « comparaison »
du rapport. La même fonction `benchmark` pourra ensuite alimenter la page web.
"""

from pathlib import Path

import pandas as pd

from modules.m3_donnees import charger_donnees
from modules.m3_exact import solve_exact
from modules.m3_glouton import solve_glouton
from modules.m3_tournees_amb import solve as solve_ortools


def benchmark(data, tailles=(4, 6, 8, 10, 12, 14), params=None, limite_ortools=3, limite_exact=30):
    """Une ligne par taille d'instance (nombre de patients).

    OR-Tools utilise toute la limite de temps qu'on lui donne (c'est une recherche locale) : son
    temps affiché est donc la limite choisie, pas le temps nécessaire pour trouver sa meilleure solution.
    """
    params = dict(params or {"nb_ambulances": 3})
    lignes = []
    for n in tailles:
        p = {**params, "nb_patients": n}
        h = solve_ortools(data, {**p, "limite_temps": limite_ortools})
        e = solve_exact(data, {**p, "limite_temps": limite_exact})
        g = solve_glouton(data, p)
        ligne = {"patients": n,
                 "Glouton coût": g["objectif"], "Glouton temps (s)": g["temps"], "Écart glouton (%)": None,
                 "OR-Tools coût": h["objectif"], "OR-Tools temps (s)": h["temps"],
                 "Gurobi statut": e["statut"], "Gurobi coût": None, "Gurobi temps (s)": e["temps"],
                 "Écart OR-Tools (%)": None, "Écart Gurobi (%)": None}
        if e["statut"] in ("optimal", "faisable"):
            ligne["Gurobi coût"] = e["objectif"]
            ligne["Écart Gurobi (%)"] = e["solution"]["exact"]["ecart_pct"]
            if e["objectif"] > 0:
                ligne["Écart OR-Tools (%)"] = round(100 * (h["objectif"] - e["objectif"]) / e["objectif"], 2)
        else:
            ligne["Gurobi statut"] = e["solution"].get("erreur", "échec")[:40]
        meilleur = min(c for c in (h["objectif"], ligne["Gurobi coût"]) if c is not None)
        if meilleur > 0:   # écart du glouton par rapport à la meilleure solution connue
            ligne["Écart glouton (%)"] = round(100 * (g["objectif"] - meilleur) / meilleur, 2)
        lignes.append(ligne)
        print(f"  {n} patients : terminé")
    return pd.DataFrame(lignes)


if __name__ == "__main__":
    print("Banc d'essai M3 (peut durer quelques minutes)...")
    tableau = benchmark(charger_donnees())
    print(tableau.to_string(index=False))
    sortie = Path("docs") / "m3_benchmark.csv"
    sortie.parent.mkdir(exist_ok=True)
    tableau.to_csv(sortie, index=False)
    print(f"\nTableau enregistré dans {sortie}")