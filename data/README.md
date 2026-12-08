# Données communes (`data/`)

Un seul jeu de données commun est généré par `generate_data.py` avec une graine fixe (`random.seed(42)`).
**Règle d'équipe** : ne pas modifier les schémas ou les fichiers CSV communs sans prévenir toute l'équipe.

## Fichiers attendus

| Fichier | Colonnes attendues | Modules utilisateurs |
|---|---|---|
| `communes.csv` | `id`, `nom`, `x`, `y`, `population` | M1, M2, M3, M4 |
| `sites_candidats.csv` | `id`, `x`, `y`, `cout_fixe`, `type` (`clinique`, `base_ambulance`) | M1, M2 |
| `hopitaux.csv` | `id`, `nom`, `x`, `y`, `nb_lits`, `nb_salles_operation` | M3, M5, M7 |
| `patients.csv` | `id`, `commune`, `service_requis`, `urgence`, `duree_soin`, `fenetre_debut`, `fenetre_fin`, `sexe`, `isolement` | M3, M4, M7 |
| `personnel.csv` | `id`, `role`, `contrat`, `indisponibilites` | M5, M6 |
| `operations.csv` | `id`, `duree`, `chirurgien`, `priorite` | M5 |
| `medicaments.csv` | `id`, `nom`, `demande` | M8 |
| `fournisseurs.csv` | `id`, `nom`, `medicament_id`, `prix`, `capacite` | M8 |

> **Distances** : non stockées aléatoirement — calculées à partir des coordonnées `(x, y)` dans `loader.py` (`temps_trajet = distance / vitesse_moyenne`).

## Données détaillées nécessaires au M7 dynamique

Le nombre de lits dans `hopitaux.csv` ne suffit pas pour planifier les admissions : chaque lit doit être décrit individuellement, avec au minimum `id`, `service`, `available`, `care_level`, `isolation` et `equipment`. Pour le modèle multi-jours, les patients utilisent `arrival_day`, `stay_duration`, `urgency` et `max_wait`. Les champs supplémentaires `hospital_id`, `room_id`, `occupied`, `occupied_days`, `available_days`, `assignment_cost` et `cleaning_days` permettent de représenter les chambres, l'occupation et les fermetures.

La page M7 permet soit de saisir ces données dans les tableaux, soit d'importer un JSON contenant `patients` et `lits`, soit un CSV combiné avec une colonne `type` (`patient` ou `lit`). En JSON, les capacités optionnelles sont `capacite_chambres`, `capacite_soins` (service → jour → heures) et `capacite_equipements` (type d'équipement → jour → quantité).

Le solveur maximise lexicographiquement la priorité d'admission (minimise les urgences laissées en attente), puis réduit l'attente pondérée par l'urgence, puis minimise les coûts. Il calcule l'occupation effective, les lits bloqués par isolement et les lits libres par service et par jour. Les chambres de capacité multiple ne mélangent pas les patients `M` et `F`; un isolement bloque les autres lits disponibles de la chambre. Chaque patient en attente reçoit un motif opérationnel.

Les résultats affichent également une comparaison avec la méthode hongroise SciPy calculée sur une référence statique au jour 1. Cette référence n'applique pas les durées de séjour, fenêtres d'attente, règles de partage de chambre/isolement ni quotas journaliers de soins et d'équipements; ces différences sont indiquées à l'écran.

Les données d'un lit ne doivent pas déclarer simultanément une occupation et une fermeture. Les règles médicales (service, niveau de soins, isolement, équipements et sexe lorsque défini) restent strictes. La compatibilité JSON peut restreindre une affectation, mais ne peut pas outrepasser ces règles.

## Règles de cohérence (Section 3.1 de la fiche projet)
- Distances calculées à partir des coordonnées ; temps de trajet dérivé d'une vitesse moyenne réaliste.
- Populations réalistes (communes de quelques milliers d'habitants, villes de dizaines de milliers).
- Durées réalistes (opération : 30 min à 4 h ; soin à domicile : 15 à 45 min ; journée : 7 à 8 h).
- Capacité totale suffisante pour garantir l'existence d'une solution réalisable sur le jeu par défaut.
