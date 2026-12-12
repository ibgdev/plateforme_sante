"""Routes Flask — M7 : affectation dynamique des patients aux lits & Plan Hospitalier Temps Réel."""

import copy
import csv
import json
from datetime import datetime, timedelta
from io import StringIO
from json import JSONDecodeError
from pathlib import Path

from flask import Blueprint, Response, jsonify, render_template, request

from modules.m7_lits import solve

bp = Blueprint("m7", __name__, url_prefix="/m7")

# Dictionnaire centralisé des libellés de services médicaux accentués (uniforme sur les 7 vues M7)
SERVICE_LABELS: dict[str, str] = {
    "cardiologie": "Cardiologie",
    "pneumologie": "Pneumologie",
    "reanimation": "Réanimation",
    "réanimation": "Réanimation",
    "urgences": "Urgences",
    "chirurgie": "Chirurgie",
    "infectiologie": "Infectiologie",
    "pediatrie": "Pédiatrie",
    "pédiatrie": "Pédiatrie",
    "medecine": "Médecine",
    "médecine": "Médecine",
    "medecine interne": "Médecine interne",
    "médecine interne": "Médecine interne",
    "gynecologie": "Gynécologie",
    "gynécologie": "Gynécologie",
    "obstetrique": "Obstétrique",
    "obstétrique": "Obstétrique",
    "maternite": "Maternité",
    "maternité": "Maternité",
    "neurologie": "Neurologie",
    "oncologie": "Oncologie",
    "traumatologie": "Traumatologie",
    "orthopedie": "Orthopédie",
    "orthopédie": "Orthopédie",
    "geriatrie": "Gériatrie",
    "gériatrie": "Gériatrie",
    "psychiatrie": "Psychiatrie",
    "nephrologie": "Néphrologie",
    "néphrologie": "Néphrologie",
    "hematologie": "Hématologie",
    "hématologie": "Hématologie",
}


def format_service_label(service: str | None) -> str:
    """Retourne le libellé français correctement accentué d'un service médical."""
    raw = str(service or "").strip()
    if not raw:
        return ""
    return SERVICE_LABELS.get(raw.lower(), raw.capitalize())


@bp.app_template_filter("m7_service")
def _jinja_m7_service_filter(service: str | None) -> str:
    return format_service_label(service)


@bp.app_context_processor
def _inject_m7_service_labels() -> dict:
    return {"m7_service_labels": SERVICE_LABELS}

# Fichier de sauvegarde persistant ("Saved Data") de l'état réel de l'hôpital pour M7
from routes.storage import is_serverless, writable_path

SAVED_HOSPITAL_PATH = writable_path(Path(__file__).resolve().parent.parent / "modules" / "m7_hopital_saved.json")

DEFAULT_SAVED_HOSPITAL = {'nom_etablissement': 'Centre Hospitalier Régional',
 'derniere_mise_a_jour': '2026-12-11 08:00:00',
 'is_demo_data': False,
 'blocs': [{'id': 'BLOC-A',
            'nom': 'Bloc A — Pôle Coeur & Poumons',
            'couleur': '#0284c7',
            'services': ['cardiologie', 'pneumologie'],
            'description': 'Unité de soins continus cardiologiques et pneumologie avec chambres '
                           "d'isolement."},
           {'id': 'BLOC-B',
            'nom': 'Bloc B — Soins Critiques & Urgences',
            'couleur': '#dc2626',
            'services': ['reanimation', 'urgences'],
            'description': "Réanimation polyvalente et déchocage d'urgence vitale (respirateurs & "
                           'moniteurs).'},
           {'id': 'BLOC-C',
            'nom': 'Bloc C — Chirurgie & Maladies Infectieuses',
            'couleur': '#7c3aed',
            'services': ['chirurgie', 'infectiologie'],
            'description': 'Hospitalisation post-opératoire et secteur confiné à pression '
                           'négative.'},
           {'id': 'BLOC-D',
            'nom': 'Bloc D — Pédiatrie & Soins Spécialisés',
            'couleur': '#0d9488',
            'services': ['pediatrie'],
            'description': 'Unité pédiatrique dédiée avec surveillance continue et chambre '
                           'mère-enfant.'}],
 'lits': [{'id': 'L-CAR-01',
           'hospital_id': 'CHR-Nord',
           'bloc': 'Bloc A — Pôle Coeur & Poumons',
           'service': 'cardiologie',
           'room_id': 'CH-A101',
           'isolation': False,
           'equipment': ['monitor'],
           'care_level': 2,
           'available': True,
           'occupied': True,
           'occupant_id': 'PAT-001',
           'occupant_nom': 'Martin',
           'occupant_prenom': 'Claire',
           'occupant_age': 64,
           'occupant_name': 'Claire Martin (PAT-001)',
           'occupied_gender': 'F',
           'occupied_isolation': False,
           'admission_date': '11/12/2026',
           'admission_date_iso': '2026-12-11',
           'stay_duration': 5,
           'expected_discharge_date': '16/12/2026',
           'expected_discharge_iso': '2026-12-16',
           'unavailable_days': '',
           'cleaning_days': 0,
           'assignment_cost': 8},
          {'id': 'L-CAR-02',
           'hospital_id': 'CHR-Nord',
           'bloc': 'Bloc A — Pôle Coeur & Poumons',
           'service': 'cardiologie',
           'room_id': 'CH-A101',
           'isolation': False,
           'equipment': ['monitor'],
           'care_level': 2,
           'available': True,
           'occupied': False,
           'occupant_id': '',
           'occupant_nom': '',
           'occupant_prenom': '',
           'occupant_age': None,
           'occupant_name': '',
           'occupied_gender': '',
           'occupied_isolation': False,
           'admission_date': '',
           'admission_date_iso': '',
           'stay_duration': None,
           'expected_discharge_date': '',
           'expected_discharge_iso': '',
           'unavailable_days': '',
           'cleaning_days': 0,
           'assignment_cost': 8},
          {'id': 'L-CAR-03',
           'hospital_id': 'CHR-Nord',
           'bloc': 'Bloc A — Pôle Coeur & Poumons',
           'service': 'cardiologie',
           'room_id': 'CH-A102',
           'isolation': True,
           'equipment': ['monitor', 'oxygen'],
           'care_level': 3,
           'available': False,
           'occupied': False,
           'occupant_id': '',
           'occupant_nom': '',
           'occupant_prenom': '',
           'occupant_age': None,
           'occupant_name': 'En maintenance',
           'occupied_gender': '',
           'occupied_isolation': False,
           'admission_date': '',
           'admission_date_iso': '',
           'stay_duration': None,
           'expected_discharge_date': '',
           'expected_discharge_iso': '',
           'unavailable_days': '',
           'cleaning_days': 1,
           'assignment_cost': 10},
          {'id': 'L-CAR-04',
           'hospital_id': 'CHR-Nord',
           'bloc': 'Bloc A — Pôle Coeur & Poumons',
           'service': 'cardiologie',
           'room_id': 'CH-A103',
           'isolation': False,
           'equipment': ['monitor'],
           'care_level': 2,
           'available': True,
           'occupied': False,
           'occupant_id': '',
           'occupant_nom': '',
           'occupant_prenom': '',
           'occupant_age': None,
           'occupant_name': '',
           'occupied_gender': '',
           'occupied_isolation': False,
           'admission_date': '',
           'admission_date_iso': '',
           'stay_duration': None,
           'expected_discharge_date': '',
           'expected_discharge_iso': '',
           'unavailable_days': '',
           'cleaning_days': 0,
           'assignment_cost': 9},
          {'id': 'L-PNE-01',
           'hospital_id': 'CHR-Nord',
           'bloc': 'Bloc A — Pôle Coeur & Poumons',
           'service': 'pneumologie',
           'room_id': 'CH-A201',
           'isolation': True,
           'equipment': ['monitor', 'oxygen', 'respirator'],
           'care_level': 3,
           'available': True,
           'occupied': False,
           'occupant_id': '',
           'occupant_nom': '',
           'occupant_prenom': '',
           'occupant_age': None,
           'occupant_name': '',
           'occupied_gender': '',
           'occupied_isolation': False,
           'admission_date': '',
           'admission_date_iso': '',
           'stay_duration': None,
           'expected_discharge_date': '',
           'expected_discharge_iso': '',
           'unavailable_days': '',
           'cleaning_days': 1,
           'assignment_cost': 9},
          {'id': 'L-PNE-02',
           'hospital_id': 'CHR-Nord',
           'bloc': 'Bloc A — Pôle Coeur & Poumons',
           'service': 'pneumologie',
           'room_id': 'CH-A202',
           'isolation': False,
           'equipment': ['oxygen'],
           'care_level': 2,
           'available': True,
           'occupied': True,
           'occupant_id': 'PAT-002',
           'occupant_nom': 'Bernard',
           'occupant_prenom': 'Philippe',
           'occupant_age': 58,
           'occupant_name': 'Philippe Bernard (PAT-002)',
           'occupied_gender': 'M',
           'occupied_isolation': False,
           'admission_date': '11/12/2026',
           'admission_date_iso': '2026-12-11',
           'stay_duration': 4,
           'expected_discharge_date': '15/12/2026',
           'expected_discharge_iso': '2026-12-15',
           'unavailable_days': '',
           'cleaning_days': 0,
           'assignment_cost': 7},
          {'id': 'L-PNE-03',
           'hospital_id': 'CHR-Nord',
           'bloc': 'Bloc A — Pôle Coeur & Poumons',
           'service': 'pneumologie',
           'room_id': 'CH-A203',
           'isolation': True,
           'equipment': ['monitor', 'oxygen'],
           'care_level': 2,
           'available': True,
           'occupied': False,
           'occupant_id': '',
           'occupant_nom': '',
           'occupant_prenom': '',
           'occupant_age': None,
           'occupant_name': '',
           'occupied_gender': '',
           'occupied_isolation': False,
           'admission_date': '',
           'admission_date_iso': '',
           'stay_duration': None,
           'expected_discharge_date': '',
           'expected_discharge_iso': '',
           'unavailable_days': '',
           'cleaning_days': 1,
           'assignment_cost': 8},
          {'id': 'L-REA-01',
           'hospital_id': 'CHR-Nord',
           'bloc': 'Bloc B — Soins Critiques & Urgences',
           'service': 'reanimation',
           'room_id': 'BOX-R1',
           'isolation': True,
           'equipment': ['monitor', 'respirator', 'oxygen'],
           'care_level': 3,
           'available': True,
           'occupied': True,
           'occupant_id': 'PAT-003',
           'occupant_nom': 'Benali',
           'occupant_prenom': 'Karim',
           'occupant_age': 71,
           'occupant_name': 'Karim Benali (PAT-003)',
           'occupied_gender': 'M',
           'occupied_isolation': False,
           'admission_date': '11/12/2026',
           'admission_date_iso': '2026-12-11',
           'stay_duration': 7,
           'expected_discharge_date': '18/12/2026',
           'expected_discharge_iso': '2026-12-18',
           'unavailable_days': '',
           'cleaning_days': 1,
           'assignment_cost': 18},
          {'id': 'L-REA-02',
           'hospital_id': 'CHR-Nord',
           'bloc': 'Bloc B — Soins Critiques & Urgences',
           'service': 'reanimation',
           'room_id': 'BOX-R2',
           'isolation': True,
           'equipment': ['monitor', 'respirator', 'oxygen'],
           'care_level': 3,
           'available': True,
           'occupied': False,
           'occupant_id': '',
           'occupant_nom': '',
           'occupant_prenom': '',
           'occupant_age': None,
           'occupant_name': '',
           'occupied_gender': '',
           'occupied_isolation': False,
           'admission_date': '',
           'admission_date_iso': '',
           'stay_duration': None,
           'expected_discharge_date': '',
           'expected_discharge_iso': '',
           'unavailable_days': '',
           'cleaning_days': 1,
           'assignment_cost': 16},
          {'id': 'L-REA-03',
           'hospital_id': 'CHR-Nord',
           'bloc': 'Bloc B — Soins Critiques & Urgences',
           'service': 'reanimation',
           'room_id': 'BOX-R3',
           'isolation': False,
           'equipment': ['monitor', 'respirator', 'oxygen'],
           'care_level': 3,
           'available': True,
           'occupied': False,
           'occupant_id': '',
           'occupant_nom': '',
           'occupant_prenom': '',
           'occupant_age': None,
           'occupant_name': '',
           'occupied_gender': '',
           'occupied_isolation': False,
           'admission_date': '',
           'admission_date_iso': '',
           'stay_duration': None,
           'expected_discharge_date': '',
           'expected_discharge_iso': '',
           'unavailable_days': '',
           'cleaning_days': 0,
           'assignment_cost': 15},
          {'id': 'L-URG-01',
           'hospital_id': 'CHR-Nord',
           'bloc': 'Bloc B — Soins Critiques & Urgences',
           'service': 'urgences',
           'room_id': 'UHCD-01',
           'isolation': False,
           'equipment': ['monitor', 'oxygen'],
           'care_level': 2,
           'available': True,
           'occupied': False,
           'occupant_id': '',
           'occupant_nom': '',
           'occupant_prenom': '',
           'occupant_age': None,
           'occupant_name': '',
           'occupied_gender': '',
           'occupied_isolation': False,
           'admission_date': '',
           'admission_date_iso': '',
           'stay_duration': None,
           'expected_discharge_date': '',
           'expected_discharge_iso': '',
           'unavailable_days': '',
           'cleaning_days': 0,
           'assignment_cost': 6},
          {'id': 'L-URG-02',
           'hospital_id': 'CHR-Nord',
           'bloc': 'Bloc B — Soins Critiques & Urgences',
           'service': 'urgences',
           'room_id': 'UHCD-02',
           'isolation': True,
           'equipment': ['monitor', 'oxygen'],
           'care_level': 3,
           'available': True,
           'occupied': False,
           'occupant_id': '',
           'occupant_nom': '',
           'occupant_prenom': '',
           'occupant_age': None,
           'occupant_name': '',
           'occupied_gender': '',
           'occupied_isolation': False,
           'admission_date': '',
           'admission_date_iso': '',
           'stay_duration': None,
           'expected_discharge_date': '',
           'expected_discharge_iso': '',
           'unavailable_days': '',
           'cleaning_days': 1,
           'assignment_cost': 7},
          {'id': 'L-CHI-01',
           'hospital_id': 'CHR-Nord',
           'bloc': 'Bloc C — Chirurgie & Maladies Infectieuses',
           'service': 'chirurgie',
           'room_id': 'CH-C301',
           'isolation': False,
           'equipment': ['monitor', 'oxygen'],
           'care_level': 2,
           'available': False,
           'occupied': False,
           'occupant_id': '',
           'occupant_nom': '',
           'occupant_prenom': '',
           'occupant_age': None,
           'occupant_name': 'En maintenance',
           'occupied_gender': '',
           'occupied_isolation': False,
           'admission_date': '',
           'admission_date_iso': '',
           'stay_duration': None,
           'expected_discharge_date': '',
           'expected_discharge_iso': '',
           'unavailable_days': '',
           'cleaning_days': 0,
           'assignment_cost': 8},
          {'id': 'L-CHI-02',
           'hospital_id': 'CHR-Nord',
           'bloc': 'Bloc C — Chirurgie & Maladies Infectieuses',
           'service': 'chirurgie',
           'room_id': 'CH-C301',
           'isolation': False,
           'equipment': ['oxygen'],
           'care_level': 2,
           'available': True,
           'occupied': True,
           'occupant_id': 'PAT-004',
           'occupant_nom': 'Dubois',
           'occupant_prenom': 'Marc',
           'occupant_age': 49,
           'occupant_name': 'Marc Dubois (PAT-004)',
           'occupied_gender': 'M',
           'occupied_isolation': False,
           'admission_date': '11/12/2026',
           'admission_date_iso': '2026-12-11',
           'stay_duration': 3,
           'expected_discharge_date': '14/12/2026',
           'expected_discharge_iso': '2026-12-14',
           'unavailable_days': '',
           'cleaning_days': 0,
           'assignment_cost': 7},
          {'id': 'L-INF-01',
           'hospital_id': 'CHR-Nord',
           'bloc': 'Bloc C — Chirurgie & Maladies Infectieuses',
           'service': 'infectiologie',
           'room_id': 'ISO-C401',
           'isolation': True,
           'equipment': ['monitor', 'oxygen'],
           'care_level': 3,
           'available': True,
           'occupied': True,
           'occupant_id': 'URG-01',
           'occupant_nom': 'Petit',
           'occupant_prenom': 'Sophie',
           'occupant_age': 37,
           'occupant_name': 'Sophie Petit (URG-01)',
           'occupied_gender': 'F',
           'occupied_isolation': True,
           'admission_date': '11/12/2026',
           'admission_date_iso': '2026-12-11',
           'stay_duration': 5,
           'expected_discharge_date': '16/12/2026',
           'expected_discharge_iso': '2026-12-16',
           'unavailable_days': '',
           'cleaning_days': 1,
           'assignment_cost': 11},
          {'id': 'L-INF-02',
           'hospital_id': 'CHR-Nord',
           'bloc': 'Bloc C — Chirurgie & Maladies Infectieuses',
           'service': 'infectiologie',
           'room_id': 'ISO-C402',
           'isolation': True,
           'equipment': ['monitor', 'oxygen', 'respirator'],
           'care_level': 3,
           'available': True,
           'occupied': False,
           'occupant_id': '',
           'occupant_nom': '',
           'occupant_prenom': '',
           'occupant_age': None,
           'occupant_name': '',
           'occupied_gender': '',
           'occupied_isolation': False,
           'admission_date': '',
           'admission_date_iso': '',
           'stay_duration': None,
           'expected_discharge_date': '',
           'expected_discharge_iso': '',
           'unavailable_days': '',
           'cleaning_days': 1,
           'assignment_cost': 12},
          {'id': 'L-PED-01',
           'hospital_id': 'CHR-Nord',
           'bloc': 'Bloc D — Pédiatrie & Soins Spécialisés',
           'service': 'pediatrie',
           'room_id': 'PED-D101',
           'isolation': True,
           'equipment': ['monitor', 'oxygen'],
           'care_level': 2,
           'available': True,
           'occupied': True,
           'occupant_id': 'PAT-005',
           'occupant_nom': 'Moreau',
           'occupant_prenom': 'Léo',
           'occupant_age': 7,
           'occupant_name': 'Léo Moreau (PAT-005)',
           'occupied_gender': 'M',
           'occupied_isolation': False,
           'admission_date': '11/12/2026',
           'admission_date_iso': '2026-12-11',
           'stay_duration': 3,
           'expected_discharge_date': '14/12/2026',
           'expected_discharge_iso': '2026-12-14',
           'unavailable_days': '',
           'cleaning_days': 1,
           'assignment_cost': 8},
          {'id': 'L-PED-02',
           'hospital_id': 'CHR-Nord',
           'bloc': 'Bloc D — Pédiatrie & Soins Spécialisés',
           'service': 'pediatrie',
           'room_id': 'PED-D102',
           'isolation': False,
           'equipment': ['monitor'],
           'care_level': 2,
           'available': True,
           'occupied': False,
           'occupant_id': '',
           'occupant_nom': '',
           'occupant_prenom': '',
           'occupant_age': None,
           'occupant_name': '',
           'occupied_gender': '',
           'occupied_isolation': False,
           'admission_date': '',
           'admission_date_iso': '',
           'stay_duration': None,
           'expected_discharge_date': '',
           'expected_discharge_iso': '',
           'unavailable_days': '',
           'cleaning_days': 0,
           'assignment_cost': 7},
          {'id': 'L-PED-03',
           'hospital_id': 'CHR-Nord',
           'bloc': 'Bloc D — Pédiatrie & Soins Spécialisés',
           'service': 'pediatrie',
           'room_id': 'PED-D102',
           'isolation': False,
           'equipment': ['oxygen'],
           'care_level': 1,
           'available': True,
           'occupied': False,
           'occupant_id': '',
           'occupant_nom': '',
           'occupant_prenom': '',
           'occupant_age': None,
           'occupant_name': '',
           'occupied_gender': '',
           'occupied_isolation': False,
           'admission_date': '',
           'admission_date_iso': '',
           'stay_duration': None,
           'expected_discharge_date': '',
           'expected_discharge_iso': '',
           'unavailable_days': '',
           'cleaning_days': 0,
           'assignment_cost': 6}],
 'patients_attente_urgences': [],
 'historique_urgences': [{'horodatage': '11/12/2026 09:15',
                          'patient_id': 'URG-01',
                          'nom': 'Sophie Petit',
                          'nom_famille': 'Petit',
                          'prenom': 'Sophie',
                          'age': 37,
                          'sexe': 'F',
                          'sexe_label': 'Femme',
                          'service': 'infectiologie',
                          'urgence': 9,
                          'lit_id': 'L-INF-01',
                          'bloc': 'Bloc C — Chirurgie & Maladies Infectieuses',
                          'chambre': 'ISO-C401',
                          'date_entree': '11/12/2026',
                          'duree_jours': 5,
                          'date_sortie_estimee': '16/12/2026'},
                         {'horodatage': '11/12/2026 08:40',
                          'patient_id': 'PAT-003',
                          'nom': 'Karim Benali',
                          'nom_famille': 'Benali',
                          'prenom': 'Karim',
                          'age': 71,
                          'sexe': 'M',
                          'sexe_label': 'Homme',
                          'service': 'reanimation',
                          'urgence': 10,
                          'lit_id': 'L-REA-01',
                          'bloc': 'Bloc B — Soins Critiques & Urgences',
                          'chambre': 'BOX-R1',
                          'date_entree': '11/12/2026',
                          'duree_jours': 7,
                          'date_sortie_estimee': '18/12/2026'}],
 'patients_sortis': [],
 'reservations_lits': [{'id': 'RES-01',
                        'patient_id': 'PRG-01',
                        'nom_famille': 'El Fassi',
                        'prenom': 'Salma',
                        'nom': 'Salma El Fassi',
                        'age': 42,
                        'sexe': 'F',
                        'service': 'cardiologie',
                        'bloc': 'Bloc A — Pôle Coeur & Poumons',
                        'chambre': 'CH-A103',
                        'lit_id': 'L-CAR-04',
                        'isolement': False,
                        'niveau_soins': 2,
                        'equipements': ['monitor'],
                        'date_debut': '08/12/2026',
                        'date_debut_iso': '2026-12-08',
                        'duree_jours': 4,
                        'date_fin': '12/12/2026',
                        'date_fin_iso': '2026-12-12',
                        'jours_nettoyage': 0,
                        'date_fin_nettoyage_iso': '2026-12-12',
                        'horodatage': '03/12/2026 22:00'},
                       {'id': 'RES-02',
                        'patient_id': 'PRG-02',
                        'nom_famille': 'Berrada',
                        'prenom': 'Mehdi',
                        'nom': 'Mehdi Berrada',
                        'age': 56,
                        'sexe': 'M',
                        'service': 'pneumologie',
                        'bloc': 'Bloc A — Pôle Coeur & Poumons',
                        'chambre': 'CH-A201',
                        'lit_id': 'L-PNE-01',
                        'isolement': True,
                        'niveau_soins': 3,
                        'equipements': ['monitor', 'oxygen'],
                        'date_debut': '10/12/2026',
                        'date_debut_iso': '2026-12-10',
                        'duree_jours': 5,
                        'date_fin': '15/12/2026',
                        'date_fin_iso': '2026-12-15',
                        'jours_nettoyage': 1,
                        'date_fin_nettoyage_iso': '2026-12-16',
                        'horodatage': '03/12/2026 22:05'},
                       {'id': 'RES-03',
                        'patient_id': 'PRG-03',
                        'nom_famille': 'Kabbaj',
                        'prenom': 'Imane',
                        'nom': 'Imane Kabbaj',
                        'age': 35,
                        'sexe': 'F',
                        'service': 'infectiologie',
                        'bloc': 'Bloc C — Chirurgie & Maladies Infectieuses',
                        'chambre': 'ISO-C402',
                        'lit_id': 'L-INF-02',
                        'isolement': True,
                        'niveau_soins': 3,
                        'equipements': ['monitor', 'oxygen'],
                        'date_debut': '18/12/2026',
                        'date_debut_iso': '2026-12-18',
                        'duree_jours': 4,
                        'date_fin': '22/12/2026',
                        'date_fin_iso': '2026-12-22',
                        'jours_nettoyage': 1,
                        'date_fin_nettoyage_iso': '2026-12-23',
                        'horodatage': '03/12/2026 22:08'}]}

EMPTY_HOSPITAL_STATE = {
    "nom_etablissement": "",
    "blocs": [],
    "lits": [],
    "patients_attente_urgences": [],
    "historique_urgences": [],
    "patients_sortis": [],
    "reservations_lits": [],
}


def load_saved_hospital() -> dict:
    """Charge les données sauvegardées de l'hôpital (ou démarre vierge sans données fictives en production)."""
    if SAVED_HOSPITAL_PATH.exists():
        try:
            content = json.loads(SAVED_HOSPITAL_PATH.read_text(encoding="utf-8"))
            if isinstance(content, dict) and isinstance(content.get("lits"), list):
                content.setdefault("nom_etablissement", "")
                content.setdefault("blocs", [])
                content.setdefault("patients_attente_urgences", [])
                content.setdefault("historique_urgences", [])
                content.setdefault("patients_sortis", [])
                content.setdefault("reservations_lits", [])
                return content
        except (JSONDecodeError, OSError):
            pass
    if is_serverless():
        fresh = copy.deepcopy(DEFAULT_SAVED_HOSPITAL)
        fresh["is_demo_data"] = True
    else:
        fresh = copy.deepcopy(EMPTY_HOSPITAL_STATE)
    save_hospital_state(fresh)
    return fresh


def save_hospital_state(state: dict) -> None:
    """Sauvegarde sur disque l'état courant des blocs et lits de l'hôpital."""
    state["derniere_mise_a_jour"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    SAVED_HOSPITAL_PATH.write_text(
        json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8"
    )


def summarize_saved_hospital(state: dict) -> dict:
    """Construit la synthèse par bloc, service et chambre pour la visualisation Saved Data."""
    beds = state.get("lits", [])
    total = len(beds)
    occupied = sum(1 for b in beds if b.get("occupied"))
    closed = sum(1 for b in beds if not b.get("available") and not b.get("occupied"))
    free = max(0, total - occupied - closed)

    blocks_summary = []
    for bloc in state.get("blocs", []):
        bloc_name = bloc["nom"]
        b_beds = [
            b
            for b in beds
            if b.get("bloc") == bloc_name or b.get("service") in bloc.get("services", [])
        ]
        b_tot = len(b_beds)
        b_occ = sum(1 for b in b_beds if b.get("occupied"))
        b_closed = sum(1 for b in b_beds if not b.get("available") and not b.get("occupied"))
        b_free = max(0, b_tot - b_occ - b_closed)
        # Regrouper par service puis par chambre
        services_map = {}
        for b in b_beds:
            srv = b["service"]
            rm = b.get("room_id", b["id"])
            services_map.setdefault(srv, {}).setdefault(rm, []).append(b)

        blocks_summary.append(
            {
                "id": bloc["id"],
                "nom": bloc_name,
                "couleur": bloc.get("couleur", "#0284c7"),
                "description": bloc.get("description", ""),
                "total": b_tot,
                "libres": b_free,
                "occupes": b_occ,
                "fermes": b_closed,
                "taux_pct": round(100 * b_occ / (b_tot - b_closed)) if (b_tot - b_closed) > 0 else 0,
                "services": services_map,
            }
        )

    return {
        "total": total,
        "libres": free,
        "occupes": occupied,
        "fermes": closed,
        "taux_global_pct": round(100 * occupied / (total - closed)) if (total - closed) > 0 else 0,
        "blocs": blocks_summary,
    }


SCENARIO_PRESETS = {
    "normal": {
        "key": "normal",
        "title": "1. Journée normale",
        "badge": "Routine",
        "description": "3 patients, 3 lits compatibles en Cardiologie et Pneumologie sur 5 jours.",
        "horizon": 5,
        "non_mixite_chambres": True,
        "fermetures_lits": {},
        "data": {
            "patients": [
                {
                    "id": "P001",
                    "service": "cardiologie",
                    "urgency": 5,
                    "gender": "F",
                    "isolation_required": False,
                    "stay_duration": 3,
                    "arrival_day": 1,
                    "max_wait": 2,
                    "care_level": 2,
                    "daily_care_hours": 2,
                    "required_equipment": [],
                },
                {
                    "id": "P002",
                    "service": "cardiologie",
                    "urgency": 2,
                    "gender": "M",
                    "isolation_required": False,
                    "stay_duration": 2,
                    "arrival_day": 1,
                    "max_wait": 1,
                    "care_level": 1,
                    "daily_care_hours": 1,
                    "required_equipment": [],
                },
                {
                    "id": "P003",
                    "service": "pneumologie",
                    "urgency": 4,
                    "gender": "F",
                    "isolation_required": True,
                    "stay_duration": 2,
                    "arrival_day": 2,
                    "max_wait": 1,
                    "care_level": 3,
                    "daily_care_hours": 3,
                    "required_equipment": ["monitor"],
                },
            ],
            "lits": [
                {
                    "id": "L001",
                    "hospital_id": "H001",
                    "service": "cardiologie",
                    "room_id": "R001",
                    "isolation": False,
                    "equipment": [],
                    "care_level": 2,
                    "available": True,
                    "occupied": False,
                    "unavailable_days": "",
                    "cleaning_days": 0,
                    "assignment_cost": 10,
                },
                {
                    "id": "L002",
                    "hospital_id": "H001",
                    "service": "cardiologie",
                    "room_id": "R002",
                    "isolation": False,
                    "equipment": [],
                    "care_level": 2,
                    "available": True,
                    "occupied": False,
                    "unavailable_days": "",
                    "cleaning_days": 0,
                    "assignment_cost": 8,
                },
                {
                    "id": "L003",
                    "hospital_id": "H002",
                    "service": "pneumologie",
                    "room_id": "R003",
                    "isolation": True,
                    "equipment": ["monitor"],
                    "care_level": 3,
                    "available": True,
                    "occupied": False,
                    "unavailable_days": "",
                    "cleaning_days": 0,
                    "assignment_cost": 7,
                },
            ],
            "capacite_chambres": {"R001": 1, "R002": 1, "R003": 1},
            "capacite_soins": {
                "cardiologie": {"1": 8, "2": 8, "3": 8, "4": 8, "5": 8},
                "pneumologie": {"1": 6, "2": 6, "3": 6, "4": 6, "5": 6},
            },
            "capacite_equipements": {},
        },
    },
    "saturation": {
        "key": "saturation",
        "title": "2. Afflux d'urgences (Plan Blanc)",
        "badge": "Crise / Saturation",
        "description": "5 patients en Cardiologie (dont 3 urgences vitales) pour seulement 2 lits : arbitrage automatique par gravité.",
        "horizon": 5,
        "non_mixite_chambres": True,
        "fermetures_lits": {},
        "data": {
            "patients": [
                {
                    "id": "URG-01",
                    "service": "cardiologie",
                    "urgency": 10,
                    "gender": "M",
                    "isolation_required": False,
                    "stay_duration": 2,
                    "arrival_day": 1,
                    "max_wait": 0,
                    "care_level": 3,
                    "daily_care_hours": 4,
                    "required_equipment": ["monitor", "respirator"],
                },
                {
                    "id": "URG-02",
                    "service": "cardiologie",
                    "urgency": 9,
                    "gender": "F",
                    "isolation_required": False,
                    "stay_duration": 2,
                    "arrival_day": 1,
                    "max_wait": 1,
                    "care_level": 2,
                    "daily_care_hours": 3,
                    "required_equipment": ["monitor"],
                },
                {
                    "id": "URG-03",
                    "service": "cardiologie",
                    "urgency": 8,
                    "gender": "M",
                    "isolation_required": False,
                    "stay_duration": 2,
                    "arrival_day": 2,
                    "max_wait": 1,
                    "care_level": 2,
                    "daily_care_hours": 3,
                    "required_equipment": ["monitor"],
                },
                {
                    "id": "PROG-04",
                    "service": "cardiologie",
                    "urgency": 2,
                    "gender": "F",
                    "isolation_required": False,
                    "stay_duration": 2,
                    "arrival_day": 1,
                    "max_wait": 3,
                    "care_level": 1,
                    "daily_care_hours": 1,
                    "required_equipment": [],
                },
                {
                    "id": "PROG-05",
                    "service": "cardiologie",
                    "urgency": 1,
                    "gender": "M",
                    "isolation_required": False,
                    "stay_duration": 3,
                    "arrival_day": 1,
                    "max_wait": 1,
                    "care_level": 2,
                    "daily_care_hours": 2,
                    "required_equipment": ["monitor"],
                },
            ],
            "lits": [
                {
                    "id": "L001",
                    "hospital_id": "H001",
                    "service": "cardiologie",
                    "room_id": "R001",
                    "isolation": False,
                    "equipment": ["monitor", "respirator"],
                    "care_level": 3,
                    "available": True,
                    "occupied": False,
                    "unavailable_days": "",
                    "cleaning_days": 0,
                    "assignment_cost": 12,
                },
                {
                    "id": "L002",
                    "hospital_id": "H001",
                    "service": "cardiologie",
                    "room_id": "R002",
                    "isolation": False,
                    "equipment": ["monitor"],
                    "care_level": 2,
                    "available": True,
                    "occupied": False,
                    "unavailable_days": "",
                    "cleaning_days": 0,
                    "assignment_cost": 8,
                },
            ],
            "capacite_chambres": {"R001": 1, "R002": 1},
            "capacite_soins": {
                "cardiologie": {"1": 10, "2": 10, "3": 10, "4": 10, "5": 10},
            },
            "capacite_equipements": {
                "respirator": {"1": 1, "2": 1, "3": 1, "4": 1, "5": 1},
            },
        },
    },
    "isolement": {
        "key": "isolement",
        "title": "3. Isolement & Maintenance de lit",
        "badge": "Infectiologie",
        "description": "Chambre double privatisée par un patient contagieux + lit L-INF3 fermé pour maintenance les jours 1 et 2.",
        "horizon": 5,
        "non_mixite_chambres": True,
        "fermetures_lits": {"L-INF3": [1, 2]},
        "data": {
            "patients": [
                {
                    "id": "ISO-01",
                    "service": "infectiologie",
                    "urgency": 9,
                    "gender": "F",
                    "isolation_required": True,
                    "stay_duration": 2,
                    "arrival_day": 1,
                    "max_wait": 0,
                    "care_level": 3,
                    "daily_care_hours": 4,
                    "required_equipment": ["monitor"],
                },
                {
                    "id": "PAT-02",
                    "service": "infectiologie",
                    "urgency": 5,
                    "gender": "F",
                    "isolation_required": False,
                    "stay_duration": 2,
                    "arrival_day": 1,
                    "max_wait": 2,
                    "care_level": 2,
                    "daily_care_hours": 2,
                    "required_equipment": [],
                },
                {
                    "id": "PAT-03",
                    "service": "infectiologie",
                    "urgency": 4,
                    "gender": "F",
                    "isolation_required": False,
                    "stay_duration": 2,
                    "arrival_day": 2,
                    "max_wait": 2,
                    "care_level": 2,
                    "daily_care_hours": 2,
                    "required_equipment": [],
                },
            ],
            "lits": [
                {
                    "id": "L-INF1",
                    "hospital_id": "H001",
                    "service": "infectiologie",
                    "room_id": "CH-DOUBLE-1",
                    "isolation": True,
                    "equipment": ["monitor"],
                    "care_level": 3,
                    "available": True,
                    "occupied": False,
                    "unavailable_days": "",
                    "cleaning_days": 1,
                    "assignment_cost": 10,
                },
                {
                    "id": "L-INF2",
                    "hospital_id": "H001",
                    "service": "infectiologie",
                    "room_id": "CH-DOUBLE-1",
                    "isolation": False,
                    "equipment": ["monitor"],
                    "care_level": 2,
                    "available": True,
                    "occupied": False,
                    "unavailable_days": "",
                    "cleaning_days": 0,
                    "assignment_cost": 8,
                },
                {
                    "id": "L-INF3",
                    "hospital_id": "H001",
                    "service": "infectiologie",
                    "room_id": "CH-ISO-2",
                    "isolation": True,
                    "equipment": ["monitor"],
                    "care_level": 3,
                    "available": True,
                    "occupied": False,
                    "unavailable_days": "1,2",
                    "cleaning_days": 0,
                    "assignment_cost": 12,
                },
            ],
            "capacite_chambres": {"CH-DOUBLE-1": 2, "CH-ISO-2": 1},
            "capacite_soins": {
                "infectiologie": {"1": 10, "2": 10, "3": 10, "4": 10, "5": 10},
            },
            "capacite_equipements": {},
        },
    },
    "penurie": {
        "key": "penurie",
        "title": "4. Pénurie personnel & respirateurs",
        "badge": "Réanimation",
        "description": "3 lits libres en Réanimation, mais seulement 10h d'infirmiers/jour et 1 respirateur disponible aux jours 1-2.",
        "horizon": 4,
        "non_mixite_chambres": True,
        "fermetures_lits": {},
        "data": {
            "patients": [
                {
                    "id": "REA-01",
                    "service": "reanimation",
                    "urgency": 9,
                    "gender": "M",
                    "isolation_required": False,
                    "stay_duration": 2,
                    "arrival_day": 1,
                    "max_wait": 1,
                    "care_level": 3,
                    "daily_care_hours": 6,
                    "required_equipment": ["respirator", "monitor"],
                },
                {
                    "id": "REA-02",
                    "service": "reanimation",
                    "urgency": 7,
                    "gender": "F",
                    "isolation_required": False,
                    "stay_duration": 2,
                    "arrival_day": 1,
                    "max_wait": 2,
                    "care_level": 3,
                    "daily_care_hours": 5,
                    "required_equipment": ["respirator", "monitor"],
                },
                {
                    "id": "REA-03",
                    "service": "reanimation",
                    "urgency": 6,
                    "gender": "M",
                    "isolation_required": False,
                    "stay_duration": 2,
                    "arrival_day": 1,
                    "max_wait": 2,
                    "care_level": 2,
                    "daily_care_hours": 4,
                    "required_equipment": ["monitor"],
                },
            ],
            "lits": [
                {
                    "id": "L-REA1",
                    "hospital_id": "H001",
                    "service": "reanimation",
                    "room_id": "R-REA1",
                    "isolation": True,
                    "equipment": ["respirator", "monitor"],
                    "care_level": 3,
                    "available": True,
                    "occupied": False,
                    "unavailable_days": "",
                    "cleaning_days": 0,
                    "assignment_cost": 20,
                },
                {
                    "id": "L-REA2",
                    "hospital_id": "H001",
                    "service": "reanimation",
                    "room_id": "R-REA2",
                    "isolation": True,
                    "equipment": ["respirator", "monitor"],
                    "care_level": 3,
                    "available": True,
                    "occupied": False,
                    "unavailable_days": "",
                    "cleaning_days": 0,
                    "assignment_cost": 18,
                },
                {
                    "id": "L-REA3",
                    "hospital_id": "H001",
                    "service": "reanimation",
                    "room_id": "R-REA3",
                    "isolation": False,
                    "equipment": ["respirator", "monitor"],
                    "care_level": 3,
                    "available": True,
                    "occupied": False,
                    "unavailable_days": "",
                    "cleaning_days": 0,
                    "assignment_cost": 15,
                },
            ],
            "capacite_chambres": {"R-REA1": 1, "R-REA2": 1, "R-REA3": 1},
            "capacite_soins": {
                "reanimation": {"1": 10, "2": 10, "3": 14, "4": 14},
            },
            "capacite_equipements": {
                "respirator": {"1": 1, "2": 1, "3": 2, "4": 2},
            },
        },
    },
    "hongrois": {
        "key": "hongrois",
        "title": "5. Comparaison Méthode Hongroise (1 jour)",
        "badge": "Benchmark SciPy",
        "description": "Affectation statique sur 1 jour en Chirurgie permettant de comparer directement Gurobi (PLNE) et l'algorithme Hongrois (SciPy).",
        "horizon": 1,
        "non_mixite_chambres": True,
        "fermetures_lits": {},
        "data": {
            "patients": [
                {
                    "id": "CHIR-01",
                    "service": "chirurgie",
                    "urgency": 8,
                    "gender": "F",
                    "isolation_required": False,
                    "stay_duration": 1,
                    "arrival_day": 1,
                    "max_wait": 0,
                    "care_level": 2,
                    "daily_care_hours": 3,
                    "required_equipment": ["monitor"],
                },
                {
                    "id": "CHIR-02",
                    "service": "chirurgie",
                    "urgency": 6,
                    "gender": "M",
                    "isolation_required": False,
                    "stay_duration": 1,
                    "arrival_day": 1,
                    "max_wait": 0,
                    "care_level": 1,
                    "daily_care_hours": 2,
                    "required_equipment": [],
                },
                {
                    "id": "CHIR-03",
                    "service": "chirurgie",
                    "urgency": 3,
                    "gender": "F",
                    "isolation_required": False,
                    "stay_duration": 1,
                    "arrival_day": 1,
                    "max_wait": 0,
                    "care_level": 1,
                    "daily_care_hours": 2,
                    "required_equipment": [],
                },
            ],
            "lits": [
                {
                    "id": "L-CH1",
                    "hospital_id": "H001",
                    "service": "chirurgie",
                    "room_id": "R-CH1",
                    "isolation": False,
                    "equipment": ["monitor"],
                    "care_level": 2,
                    "available": True,
                    "occupied": False,
                    "unavailable_days": "",
                    "cleaning_days": 0,
                    "assignment_cost": 12,
                },
                {
                    "id": "L-CH2",
                    "hospital_id": "H001",
                    "service": "chirurgie",
                    "room_id": "R-CH2",
                    "isolation": False,
                    "equipment": [],
                    "care_level": 2,
                    "available": True,
                    "occupied": False,
                    "unavailable_days": "",
                    "cleaning_days": 0,
                    "assignment_cost": 5,
                },
            ],
            "capacite_chambres": {"R-CH1": 1, "R-CH2": 1},
            "capacite_soins": {},
            "capacite_equipements": {},
        },
    },
}

EXAMPLE_DATA = SCENARIO_PRESETS["normal"]["data"]

PATIENT_COLUMNS = (
    "id",
    "service",
    "urgency",
    "gender",
    "isolation",
    "stay",
    "arrival",
    "wait",
    "care_level",
    "care_hours",
    "equipment",
)
BED_COLUMNS = (
    "id",
    "hospital_id",
    "service",
    "room_id",
    "isolation",
    "equipment",
    "care_level",
    "available",
    "occupied",
    "unavailable_days",
    "cost",
)


def _parse_bool(value: str, field: str) -> bool:
    """Convertit une valeur CSV ou formulaire en booléen."""
    normalized = str(value or "").strip().lower()
    if normalized in {"true", "1", "oui", "yes"}:
        return True
    if normalized in {"false", "0", "non", "no", ""}:
        return False
    raise ValueError(f"Valeur invalide pour « {field} » : indiquez oui ou non.")


def _parse_list(value, field: str) -> list:
    """Convertit une liste JSON ou une chaîne séparée par virgules."""
    if isinstance(value, list):
        return value
    if value in (None, ""):
        return []
    if not isinstance(value, str):
        raise ValueError(f"« {field} » doit être une liste.")
    if value.lstrip().startswith("["):
        parsed = json.loads(value)
        if not isinstance(parsed, list):
            raise ValueError(f"« {field} » doit être une liste JSON.")
        return parsed
    return [item.strip() for item in value.split(",") if item.strip()]


def _extend_daily_quotas_to_horizon(quotas: dict, horizon: int) -> dict:
    """Étend automatiquement les quotas journaliers (M6/équipements) si l'utilisateur choisit un grand horizon."""
    if not isinstance(quotas, dict):
        return {}
    extended = {}
    for key, by_day in quotas.items():
        if not isinstance(by_day, dict) or not by_day:
            continue
        day_map = {str(k): v for k, v in by_day.items()}
        last_known = list(by_day.values())[-1]
        for d in range(1, horizon + 1):
            if str(d) not in day_map:
                day_map[str(d)] = last_known
        extended[key] = day_map
    return extended


def _read_simple_rows(prefix: str, columns: tuple, allow_empty: bool = False) -> list[dict]:
    """Lit les colonnes répétées des tableaux du formulaire manuel."""
    values = {column: request.form.getlist(f"{prefix}_{column}") for column in columns}
    lengths = {len(column_values) for column_values in values.values()}
    if len(lengths) > 1:
        raise ValueError("Le formulaire contient des lignes incomplètes.")
    rows = []
    for row in zip(*(values[column] for column in columns)):
        if not any(value.strip() for value in row):
            continue
        item = {column: value.strip() for column, value in zip(columns, row)}
        rows.append(item)
    if not rows and not allow_empty:
        label = "Patients" if prefix == "patient" else "Lits"
        raise ValueError(f"Ajoutez au moins une ligne dans le tableau « {label} ».")
    return rows


def _validate_general_planning_inputs(
    raw_horizon: str | int | None,
    patients: list,
    beds: list,
    use_saved_beds: bool = False,
) -> int:
    """Valide simultanément horizon_jours >= 1, >= 1 lit et >= 1 patient afin d'afficher toutes les erreurs ensemble."""
    errors: list[str] = []
    horizon: int | None = None
    try:
        horizon = int(str(raw_horizon).strip())
        if horizon < 1:
            errors.append("L'horizon de planification (horizon_jours) doit être supérieur ou égal à 1 jour.")
    except (TypeError, ValueError):
        errors.append("L'horizon de planification (horizon_jours) doit être un entier supérieur ou égal à 1.")

    if not beds:
        if use_saved_beds:
            errors.append(
                "Aucun lit n'est configuré dans l'hôpital. Veuillez d'abord configurer votre hôpital sur la page « Visualiser l'Hôpital »."
            )
        else:
            errors.append("Au moins un lit est requis pour lancer la planification.")

    if not patients:
        errors.append("Au moins un patient est requis pour lancer la planification.")

    if errors:
        raise ValueError(" · ".join(errors))
    return int(horizon)  # type: ignore[arg-type]


def _simple_form_data() -> tuple[dict, dict, list, list]:
    """Construit les données depuis le tableau Patients et les lits (de l'hôpital ou du formulaire)."""
    raw_patients = _read_simple_rows("patient", PATIENT_COLUMNS, allow_empty=True)
    patient_noms = request.form.getlist("patient_nom")
    patient_prenoms = request.form.getlist("patient_prenom")
    patient_ages = request.form.getlist("patient_age")
    preferred_beds = request.form.getlist("patient_preferred_bed")
    raw_horizon = request.form.get("horizon_jours", "7")

    patients = []
    for idx, row in enumerate(raw_patients):
        if not row["id"] or not row["service"]:
            raise ValueError("Chaque patient doit avoir un identifiant et un service.")
        pref_bed = (
            preferred_beds[idx].strip()
            if idx < len(preferred_beds) and preferred_beds[idx].strip()
            else ""
        )
        p_nom_fam = patient_noms[idx].strip() if idx < len(patient_noms) else ""
        p_prenom = patient_prenoms[idx].strip() if idx < len(patient_prenoms) else ""
        p_full_name = f"{p_prenom} {p_nom_fam}".strip() if (p_nom_fam or p_prenom) else row["id"]
        p_age = _parse_patient_age(patient_ages[idx] if idx < len(patient_ages) else None)
        patients.append(
            {
                **row,
                "nom": p_full_name,
                "nom_famille": p_nom_fam or p_full_name,
                "prenom": p_prenom,
                "age": p_age,
                "urgency": float(row["urgency"] or 1),
                "gender": row["gender"] or "mixte",
                "isolation_required": _parse_bool(row["isolation"], "isolement patient"),
                "stay_duration": int(row["stay"] or 1),
                "arrival_day": int(row["arrival"] or 1),
                "max_wait": int(row["wait"] or 0),
                "care_level": float(row["care_level"] or 0),
                "daily_care_hours": float(row["care_hours"] or 0),
                "required_equipment": _parse_list(
                    row["equipment"], "équipements requis"
                ),
                "preferred_bed": pref_bed,
            }
        )

    use_saved_beds = _parse_bool(request.form.get("use_saved_hospital_beds", "false"), "lits hôpital")
    raw_beds = [] if use_saved_beds else _read_simple_rows("bed", BED_COLUMNS, allow_empty=True)
    beds = []
    closures = _parse_closures(request.form.get("fermetures_lits", ""))
    auto_room_caps: dict[str, int] = {}

    if use_saved_beds:
        saved_h = load_saved_hospital()
        saved_lits = copy.deepcopy(saved_h.get("lits", []))
        for b in saved_lits:
            r_id = b.get("room_id", b["id"])
            auto_room_caps[r_id] = auto_room_caps.get(r_id, 0) + 1
            if b.get("occupied") and b.get("occupied_gender") in ("F", "M"):
                for mate in saved_lits:
                    if mate.get("room_id") == r_id and not mate.get("occupied"):
                        mate["allowed_gender"] = b["occupied_gender"]
            beds.append(
                {
                    **b,
                    "occupied_days": [],
                    "cleaning_days": int(b.get("cleaning_days") or 0),
                    "assignment_cost": float(b.get("assignment_cost") or 0),
                }
            )
    else:
        cleaning_list = request.form.getlist("bed_cleaning_days")
        for idx, row in enumerate(raw_beds):
            if not row["id"] or not row["service"]:
                raise ValueError("Chaque lit doit avoir un identifiant et un service.")
            clean_val = (
                int(cleaning_list[idx].strip() or 0)
                if idx < len(cleaning_list) and cleaning_list[idx].strip()
                else 0
            )
            beds.append(
                {
                    **row,
                    "isolation": _parse_bool(row["isolation"], "isolement lit"),
                    "equipment": _parse_list(row["equipment"], "équipements du lit"),
                    "care_level": float(row["care_level"] or 0),
                    "available": _parse_bool(row["available"], "disponibilité du lit"),
                    "occupied": _parse_bool(row["occupied"], "occupation du lit"),
                    "occupied_days": [],
                    "assignment_cost": float(row["cost"] or 0),
                    "cleaning_days": clean_val,
                }
            )
        for raw_bed in raw_beds:
            bed_id = raw_bed["id"]
            days = [
                int(day)
                for day in _parse_list(
                    raw_bed["unavailable_days"], "jours indisponibles"
                )
            ]
            if days:
                closures.setdefault(bed_id, [])
                closures[bed_id] = sorted(set(closures[bed_id] + days))

    horizon = _validate_general_planning_inputs(
        raw_horizon, patients, beds, use_saved_beds=use_saved_beds
    )

    data = {"patients": patients, "lits": beds}
    room_capacity_text = request.form.get("capacite_chambres", "").strip()
    care_capacity_text = request.form.get("capacite_soins", "").strip()
    equipment_capacity_text = request.form.get(
        "capacite_equipements", ""
    ).strip()
    if room_capacity_text:
        data["capacite_chambres"] = json.loads(room_capacity_text)
    elif auto_room_caps:
        data["capacite_chambres"] = auto_room_caps
    if care_capacity_text:
        data["capacite_soins"] = _extend_daily_quotas_to_horizon(
            json.loads(care_capacity_text), horizon
        )
    if equipment_capacity_text:
        data["capacite_equipements"] = _extend_daily_quotas_to_horizon(
            json.loads(equipment_capacity_text), horizon
        )
    non_mixite = _parse_bool(
        request.form.get("non_mixite_chambres", "true"),
        "non-mixité des chambres",
    )
    params = {
        "horizon_jours": horizon,
        "fermetures_lits": closures,
        "non_mixite_chambres": non_mixite,
    }
    return data, params, patients, beds


def _recover_form_state_on_error() -> tuple[list, list, str, str, str, str, bool]:
    """Récupère les lignes déjà saisies par l'utilisateur pour ne jamais perdre son travail en cas d'erreur."""
    p_cols = {c: request.form.getlist(f"patient_{c}") for c in PATIENT_COLUMNS}
    b_cols = {c: request.form.getlist(f"bed_{c}") for c in BED_COLUMNS}
    clean_cols = request.form.getlist("bed_cleaning_days")
    pref_cols = request.form.getlist("patient_preferred_bed")

    recovered_patients = []
    if p_cols["id"]:
        for idx, row in enumerate(zip(*(p_cols[c] for c in PATIENT_COLUMNS))):
            if not any(v.strip() for v in row):
                continue
            item = dict(zip(PATIENT_COLUMNS, row))
            recovered_patients.append(
                {
                    "id": item["id"],
                    "service": item["service"],
                    "urgency": item["urgency"] or 1,
                    "gender": item["gender"] or "mixte",
                    "isolation_required": item["isolation"].lower() in {"true", "1", "oui"},
                    "stay_duration": item["stay"] or 1,
                    "arrival_day": item["arrival"] or 1,
                    "max_wait": item["wait"] or 0,
                    "care_level": item["care_level"] or 0,
                    "daily_care_hours": item["care_hours"] or 0,
                    "required_equipment": [x.strip() for x in item["equipment"].split(",") if x.strip()],
                    "preferred_bed": pref_cols[idx] if idx < len(pref_cols) else "",
                }
            )

    recovered_beds = []
    if b_cols["id"]:
        for idx, row in enumerate(zip(*(b_cols[c] for c in BED_COLUMNS))):
            if not any(v.strip() for v in row):
                continue
            item = dict(zip(BED_COLUMNS, row))
            clean_val = clean_cols[idx] if idx < len(clean_cols) else "0"
            recovered_beds.append(
                {
                    "id": item["id"],
                    "hospital_id": item["hospital_id"],
                    "service": item["service"],
                    "room_id": item["room_id"],
                    "isolation": item["isolation"].lower() in {"true", "1", "oui"},
                    "equipment": [x.strip() for x in item["equipment"].split(",") if x.strip()],
                    "care_level": item["care_level"] or 0,
                    "available": item["available"].lower() not in {"false", "0", "non"},
                    "occupied": item["occupied"].lower() in {"true", "1", "oui"},
                    "unavailable_days": item["unavailable_days"],
                    "cleaning_days": clean_val or 0,
                    "assignment_cost": item["cost"] or 0,
                }
            )

    if not recovered_patients:
        recovered_patients = copy.deepcopy(EXAMPLE_DATA["patients"])
    if not recovered_beds:
        recovered_beds = copy.deepcopy(EXAMPLE_DATA["lits"])

    cap_chambres = request.form.get("capacite_chambres") or json.dumps(EXAMPLE_DATA["capacite_chambres"], ensure_ascii=False)
    cap_soins = request.form.get("capacite_soins") or json.dumps(EXAMPLE_DATA["capacite_soins"], ensure_ascii=False, indent=2)
    cap_eq = request.form.get("capacite_equipements") or json.dumps(EXAMPLE_DATA.get("capacite_equipements", {}), ensure_ascii=False, indent=2)
    fermetures = request.form.get("fermetures_lits", "")
    non_mixite = request.form.get("non_mixite_chambres", "false").lower() in {"true", "1", "oui"}
    return recovered_patients, recovered_beds, cap_chambres, cap_soins, cap_eq, fermetures, non_mixite


def _parse_closures(value: str) -> dict:
    """Lit les fermetures temporaires sous forme JSON {lit: [jours]}."""
    if not value.strip():
        return {}
    closures = json.loads(value)
    if not isinstance(closures, dict) or not all(
        isinstance(days, list) for days in closures.values()
    ):
        raise ValueError("Fermetures : utilisez un objet JSON de la forme {\"L001\": [2, 3]}.")
    return closures


def _csv_data(content: str) -> dict:
    """Lit le CSV combiné : type=patient ou type=lit, une ligne par entité."""
    try:
        dialect = csv.Sniffer().sniff(content[:2048], delimiters=",;")
    except csv.Error:
        dialect = csv.excel
    reader = csv.DictReader(StringIO(content), dialect=dialect)
    if not reader.fieldnames or "type" not in reader.fieldnames:
        raise ValueError("Le CSV doit contenir une colonne « type » (patient ou lit).")
    patients, beds, costs = [], [], {}
    for line, row in enumerate(reader, start=2):
        row_type = (row.get("type") or "").strip().lower()
        item = {key: (value or "").strip() for key, value in row.items() if key != "type"}
        try:
            if row_type == "patient":
                item["id"] = item.get("id") or item.get("patient_id", "")
                item["service"] = item.get("service") or item.get("service_requis", "")
                item["urgency"] = item.get("urgency", item.get("urgence", "1")) or "1"
                item["gender"] = item.get("gender", item.get("sexe", "mixte")) or "mixte"
                item["isolation_required"] = _parse_bool(
                    item.get("isolation_required", item.get("isolement", "")),
                    "isolement patient",
                )
                item["stay_duration"] = int(
                    item.get("stay_duration", item.get("duree_sejour", "1")) or 1
                )
                item["arrival_day"] = int(
                    item.get("arrival_day", item.get("jour_arrivee", "1")) or 1
                )
                item["max_wait"] = int(item.get("max_wait", "0") or 0)
                item["care_level"] = float(
                    item.get("care_level", item.get("niveau_soins", "0")) or 0
                )
                item["daily_care_hours"] = float(
                    item.get("daily_care_hours", "0") or 0
                )
                item["required_equipment"] = _parse_list(
                    item.get("required_equipment", ""), "équipements requis"
                )
                cost_text = item.get("couts_affectation", "").strip()
                if cost_text:
                    patient_costs = json.loads(cost_text)
                    if not isinstance(patient_costs, dict):
                        raise ValueError("couts_affectation doit être un objet JSON.")
                    costs[item["id"]] = patient_costs
                patients.append(item)
            elif row_type == "lit":
                item["id"] = item.get("id") or item.get("bed_id", "")
                item["service"] = item.get("service", "")
                item["isolation"] = _parse_bool(
                    item.get("isolation", item.get("isolement", "")), "isolement lit"
                )
                item["equipment"] = _parse_list(
                    item.get("equipment", ""), "équipements du lit"
                )
                item["available"] = _parse_bool(
                    item.get("available", "true"), "disponibilité du lit"
                )
                item["occupied"] = _parse_bool(
                    item.get("occupied", "false"), "occupation du lit"
                )
                item["care_level"] = float(item.get("care_level", "0") or 0)
                item["assignment_cost"] = float(
                    item.get("assignment_cost", "0") or 0
                )
                item["occupied_days"] = _parse_list(
                    item.get("occupied_days", ""), "jours occupés"
                )
                item["available_days"] = _parse_list(
                    item.get("available_days", ""), "jours disponibles"
                ) or None
                item["cleaning_days"] = int(item.get("cleaning_days", "0") or 0)
                beds.append(item)
            else:
                raise ValueError("le type doit être « patient » ou « lit ».")
        except (ValueError, JSONDecodeError) as exc:
            raise ValueError(f"Erreur à la ligne {line} du CSV : {exc}") from exc
    if not patients or not beds:
        raise ValueError("Le CSV doit contenir au moins un patient et un lit.")
    return {
        "patients": patients,
        "lits": beds,
        "couts_affectation": costs,
    }


def _validate_json_data(data) -> dict:
    """Vérifie la structure de base d'un fichier JSON importé."""
    if not isinstance(data, dict):
        raise ValueError("Le fichier JSON doit contenir un objet.")
    if "lits" not in data and "beds" in data:
        data["lits"] = data["beds"]
    if not isinstance(data.get("patients"), list) or not isinstance(data.get("lits"), list):
        raise ValueError("Le JSON doit contenir les listes « patients » et « lits ».")
    if not data["patients"] or not data["lits"]:
        raise ValueError("Le JSON doit contenir au moins un patient et un lit.")
    return data


def _render_m7_dashboard_page(
    *,
    error: str | None = None,
    flash_success: str | None = None,
):
    """Rend la Page 1 (/m7/) : Tableau de bord synthétique (KPIs, Occupation par service, Comparatif, Alertes)."""
    saved_hospital = load_saved_hospital()
    saved_summary = summarize_saved_hospital(saved_hospital)
    current_date_str = datetime.now().strftime("%d %b %Y · %H:%M")
    return render_template(
        "m7_lits.html",
        saved_hospital=saved_hospital,
        saved_summary=saved_summary,
        saved_hospital_json=json.dumps(saved_hospital, ensure_ascii=False),
        current_date_str=current_date_str,
        error=error,
        flash_success=flash_success,
    )


def _render_m7_hospital_page(
    *,
    error: str | None = None,
    flash_success: str | None = None,
    active_editor_tab: str | None = None,
    reopen_modal: bool | None = None,
):
    """Rend la Page Plan (/m7/hopital-plan) : Visualisation interactive de l'hôpital & Saisie/Import (Blocs, Chambres, Lits)."""
    saved_hospital = load_saved_hospital()
    saved_summary = summarize_saved_hospital(saved_hospital)
    current_date_str = datetime.now().strftime("%d %b %Y · %H:%M")
    all_services = sorted(
        {
            *(b.get("service", "") for b in saved_hospital.get("lits", []) if b.get("service")),
            *(s for bl in saved_hospital.get("blocs", []) for s in bl.get("services", [])),
            "cardiologie",
            "pneumologie",
            "reanimation",
            "urgences",
            "chirurgie",
            "infectiologie",
            "pediatrie",
        }
    )
    req_tab = request.args.get("tab", "").strip().lower()
    valid_tabs = {"saisie", "import", "lits", "blocs", "attente"}
    resolved_tab = active_editor_tab if active_editor_tab in valid_tabs else (req_tab if req_tab in valid_tabs else "saisie")
    if reopen_modal is None:
        reopen_modal = bool(
            error
            or flash_success
            or request.args.get("config") == "1"
            or req_tab in valid_tabs
        )
    return render_template(
        "m7_hopital_plan.html",
        saved_hospital=saved_hospital,
        saved_summary=saved_summary,
        saved_hospital_json=json.dumps(saved_hospital, ensure_ascii=False),
        all_services=all_services,
        current_date_str=current_date_str,
        today_iso=datetime.now().strftime("%Y-%m-%d"),
        error=error,
        flash_success=flash_success,
        active_editor_tab=resolved_tab,
        reopen_modal=reopen_modal,
    )


def _render_m7_affectation_page(
    *,
    patients: list,
    beds: list,
    data_obj: dict,
    capacities_text: str,
    staff_text: str,
    equipment_text: str,
    horizon: int | str,
    fermetures_text: str,
    non_mixite: bool,
    current_preset: str,
    error: str | None = None,
    flash_success: str | None = None,
    active_tab: str = "manual",
    active_choice: str = "urgence",
):
    """Rend la Page 2 (/m7/affectation) : Choix entre Affectation Urgente et Planification Multi-Jours."""
    saved_hospital = load_saved_hospital()
    saved_summary = summarize_saved_hospital(saved_hospital)
    current_date_str = datetime.now().strftime("%d %b %Y · %H:%M")
    all_services = sorted(
        {
            *(b.get("service", "") for b in saved_hospital.get("lits", []) if b.get("service")),
            *(s for bl in saved_hospital.get("blocs", []) for s in bl.get("services", [])),
            "cardiologie",
            "pneumologie",
            "reanimation",
            "urgences",
            "chirurgie",
            "infectiologie",
            "pediatrie",
        }
    )
    prefill_patient = None
    req_pid = (request.args.get("patient_id") or "").strip()
    if req_pid:
        prefill_patient = next(
            (p for p in saved_hospital.get("patients_attente_urgences", []) if str(p.get("id", "")) == req_pid),
            None,
        )
    reservations = saved_hospital.get("reservations_lits", [])
    next_prg_id = f"PRG-{len(reservations) + 1:02d}"
    return render_template(
        "m7_affectation.html",
        patients=patients,
        beds=beds,
        data_json=json.dumps(data_obj, ensure_ascii=False, indent=2),
        capacities_text=capacities_text,
        staff_text=staff_text,
        equipment_text=equipment_text,
        horizon=horizon,
        fermetures_text=fermetures_text,
        non_mixite=non_mixite,
        presets=SCENARIO_PRESETS,
        presets_json=json.dumps(SCENARIO_PRESETS, ensure_ascii=False),
        current_preset=current_preset,
        saved_hospital=saved_hospital,
        saved_summary=saved_summary,
        saved_hospital_json=json.dumps(saved_hospital, ensure_ascii=False),
        reservations=reservations,
        next_prg_id=next_prg_id,
        all_services=all_services,
        current_date_str=current_date_str,
        today_iso=datetime.now().strftime("%Y-%m-%d"),
        prefill_patient=prefill_patient,
        error=error or request.args.get("err"),
        flash_success=flash_success or request.args.get("msg"),
        active_tab=active_tab,
        active_choice=active_choice,
    )


@bp.route("/", methods=["GET", "POST"])
def page_m7():
    """Page 1 : Tableau de bord synthétique (KPIs, Alertes, Occupation et Comparatif par service)."""
    if request.method == "POST" and request.form.get("action") == "edit":
        return page_affectation_m7()
    if request.method == "POST":
        return resultats_m7()
    return _render_m7_dashboard_page()


@bp.route("/hopital-plan", methods=["GET"])
def page_hopital_plan_m7():
    """Page dédiée : Plan interactif de l'hôpital (Smart Bed Finder, Blocs, Chambres, Lits) et Configuration."""
    return _render_m7_hospital_page()


@bp.route("/affectation", methods=["GET", "POST"])
def page_affectation_m7():
    """Page 2 : Affectation des patients (Choix 1 : Affectation Urgente | Choix 2 : Planification)."""
    if request.method == "POST" and request.form.get("action") == "edit":
        payload_str = request.form.get("scenario_state_json", "")
        if payload_str:
            try:
                state = json.loads(payload_str)
                data = state.get("data", EXAMPLE_DATA)
                horizon = state.get("horizon", 5)
                fermetures_str = (
                    json.dumps(state.get("fermetures_lits", {}), ensure_ascii=False)
                    if state.get("fermetures_lits")
                    else ""
                )
                return _render_m7_affectation_page(
                    patients=data.get("patients", EXAMPLE_DATA["patients"]),
                    beds=data.get("lits", EXAMPLE_DATA["lits"]),
                    data_obj=data,
                    capacities_text=json.dumps(data.get("capacite_chambres", {}), ensure_ascii=False),
                    staff_text=json.dumps(data.get("capacite_soins", {}), ensure_ascii=False, indent=2),
                    equipment_text=json.dumps(
                        data.get("capacite_equipements", {}), ensure_ascii=False, indent=2
                    ),
                    horizon=horizon,
                    fermetures_text=fermetures_str,
                    non_mixite=state.get("non_mixite_chambres", True),
                    current_preset=state.get("preset", "custom"),
                    active_choice="planification",
                )
            except (JSONDecodeError, TypeError):
                pass

    choix = request.args.get("choix", "urgence")
    if choix not in ("urgence", "planification", "programmee"):
        choix = "urgence"

    # Par défaut, aucun lit pré-chargé : l'utilisateur ajoute ses lits ou charge ceux de son hôpital
    beds_for_planner: list[dict] = []
    cap_chambres: dict[str, int] = {}

    # Démarrer avec 1 ligne patient vierge (pas de données pré-remplies)
    initial_patients = [
        {
            "id": "PAT-01",
            "nom_famille": "",
            "prenom": "",
            "age": "",
            "service": "",
            "urgency": 5,
            "gender": "F",
            "isolation_required": False,
            "stay_duration": 2,
            "arrival_day": 1,
            "max_wait": 1,
            "care_level": 2,
            "daily_care_hours": 0,
            "required_equipment": [],
        }
    ]

    return _render_m7_affectation_page(
        patients=initial_patients,
        beds=beds_for_planner,
        data_obj={"patients": initial_patients, "lits": beds_for_planner},
        capacities_text=json.dumps(cap_chambres, ensure_ascii=False),
        staff_text="{}",
        equipment_text="{}",
        horizon=7,
        fermetures_text="",
        non_mixite=True,
        current_preset="hopital",
        active_choice=choix,
    )


@bp.route("/hopital/lit-etat", methods=["POST"])
def modifier_etat_lit_sauvegarde():
    """Change en 1 clic l'état d'un lit dans les données sauvegardées de l'hôpital (Libérer / Maintenance / Réouvrir)."""
    state = load_saved_hospital()
    bed_id = (request.form.get("bed_id") or "").strip()
    new_status = (request.form.get("new_status") or "").strip()

    target = next((b for b in state["lits"] if b["id"] == bed_id), None)
    if target is None:
        return jsonify({"ok": False, "error": f"Lit {bed_id} introuvable."}), 404

    if new_status == "free":
        target["available"] = True
        target["occupied"] = False
        target["occupant_name"] = ""
        target["occupant_nom"] = ""
        target["occupant_prenom"] = ""
        target["occupant_age"] = None
        target["occupant_id"] = ""
        target["occupied_gender"] = ""
        target["occupied_isolation"] = False
        target["unavailable_days"] = ""
        target["admission_date"] = ""
        target["admission_date_iso"] = ""
        target["stay_duration"] = None
        target["expected_discharge_date"] = ""
        target["expected_discharge_iso"] = ""
    elif new_status == "maintenance":
        target["available"] = False
        target["occupied"] = False
        target["occupant_name"] = "En maintenance"
        target["occupant_nom"] = ""
        target["occupant_prenom"] = ""
        target["occupant_age"] = None
        target["occupant_id"] = ""
        target["occupied_gender"] = ""
        target["occupied_isolation"] = False
        target["admission_date"] = ""
        target["admission_date_iso"] = ""
        target["stay_duration"] = None
        target["expected_discharge_date"] = ""
        target["expected_discharge_iso"] = ""
    elif new_status == "occupied":
        target["available"] = True
        target["occupied"] = True
        target["occupant_name"] = request.form.get("occupant_name", "Patient hospitalisé").strip() or "Patient hospitalisé"
        if not target.get("admission_date"):
            now_dt = datetime.now()
            target["admission_date"] = now_dt.strftime("%d/%m/%Y")
            target["admission_date_iso"] = now_dt.strftime("%Y-%m-%d")

    save_hospital_state(state)
    if request.headers.get("X-Requested-With") == "XMLHttpRequest":
        return jsonify({"ok": True, "state": state, "summary": summarize_saved_hospital(state)})

    return _render_m7_hospital_page(
        flash_success=f"État du lit {bed_id} mis à jour et sauvegardé dans l'hôpital."
    )


@bp.route("/hopital/reinitialiser", methods=["POST"])
def reinitialiser_hopital_sauvegarde():
    """Charge l'infrastructure hospitalière de démonstration par défaut."""
    if SAVED_HOSPITAL_PATH.exists():
        SAVED_HOSPITAL_PATH.unlink(missing_ok=True)
    fresh = copy.deepcopy(DEFAULT_SAVED_HOSPITAL)
    fresh["is_demo_data"] = True
    save_hospital_state(fresh)
    return _render_m7_hospital_page(
        flash_success="Les données de démonstration de l'hôpital ont été chargées.",
        reopen_modal=False,
    )


@bp.route("/hopital/vider", methods=["POST"])
def vider_hopital_sauvegarde():
    """Réinitialise l'hôpital à vide (0 bloc, 0 lit) afin que l'utilisateur configure son établissement."""
    empty_state = copy.deepcopy(EMPTY_HOSPITAL_STATE)
    save_hospital_state(empty_state)
    return _render_m7_hospital_page(
        flash_success="Les données de l'hôpital ont été effacées. Saisissez votre établissement étape par étape ou importez un fichier JSON / CSV.",
        active_editor_tab="saisie",
        reopen_modal=True,
    )


def _parse_hospital_bed_status(raw_status: str | None, raw_avail=None, raw_occ=None) -> tuple[bool, bool]:
    """Convertit un statut texte ('libre', 'occupe', 'maintenance') ou des booléens en (available, occupied)."""
    if raw_status is not None and str(raw_status).strip() != "":
        st = str(raw_status).strip().lower()
        if st in ("maintenance", "indisponible", "ferme", "fermé", "closed", "unavailable", "hs"):
            return False, False
        if st in ("occupe", "occupé", "occupied", "occ", "patient"):
            return True, True
        if st in ("libre", "free", "disponible", "available", "dispo"):
            return True, False
    avail = True if raw_avail is None or str(raw_avail).strip() == "" else _parse_bool(raw_avail, "available")
    occ = False if raw_occ is None or str(raw_occ).strip() == "" else _parse_bool(raw_occ, "occupied")
    if not avail:
        occ = False
    return avail, occ


def _split_multi_items(raw_val) -> list[str]:
    """Découpe une liste ou chaîne séparée par '|', ';' ou ',' en éléments propres."""
    if raw_val is None:
        return []
    if isinstance(raw_val, list):
        return [str(x).strip() for x in raw_val if str(x).strip()]
    txt = str(raw_val).strip()
    if not txt:
        return []
    for sep in ("|", ";"):
        txt = txt.replace(sep, ",")
    return [p.strip() for p in txt.split(",") if p.strip()]


def _ensure_blocks_cover_beds(blocs: list[dict], lits: list[dict]) -> list[dict]:
    """Garantit que chaque bloc ou service référencé par un lit possède bien un bloc correspondant."""
    palette = ["#0d9488", "#0284c7", "#7c3aed", "#dc2626", "#d97706", "#059669"]
    result_blocs = [copy.deepcopy(b) for b in blocs]
    by_name = {b["nom"].lower(): b for b in result_blocs if b.get("nom")}
    by_id = {b["id"].upper(): b for b in result_blocs if b.get("id")}

    for bed in lits:
        srv = str(bed.get("service") or "medecine").strip().lower()
        raw_bloc = str(bed.get("bloc") or "").strip()

        matched = None
        if raw_bloc:
            matched = by_id.get(raw_bloc.upper()) or by_name.get(raw_bloc.lower())
        if matched is None:
            matched = next((b for b in result_blocs if srv in b.get("services", [])), None)

        if matched is not None:
            bed["bloc"] = matched["nom"]
            if srv not in matched.setdefault("services", []):
                matched["services"].append(srv)
        else:
            idx = len(result_blocs) + 1
            while f"BLOC-{idx}" in by_id:
                idx += 1
            new_id = f"BLOC-{idx}"
            new_nom = raw_bloc if raw_bloc else f"Bloc {srv.capitalize()}"
            new_bloc = {
                "id": new_id,
                "nom": new_nom,
                "couleur": palette[(idx - 1) % len(palette)],
                "services": [srv],
                "description": f"Unité hospitalière de {srv}.",
            }
            result_blocs.append(new_bloc)
            by_id[new_id] = new_bloc
            by_name[new_nom.lower()] = new_bloc
            bed["bloc"] = new_nom

    return result_blocs


def _normalize_imported_bed(raw: dict, idx: int, default_hosp: str = "HOP-01") -> dict:
    """Normalise un dictionnaire de lit issu d'un import JSON/CSV ou d'une saisie manuelle."""
    if not isinstance(raw, dict):
        raise ValueError(f"Le lit #{idx} doit être un objet valide.")
    service = str(raw.get("service") or raw.get("departement") or "").strip().lower()
    if not service:
        raise ValueError(f"Lit #{idx} : le champ « service » est obligatoire (ex: cardiologie).")

    bed_id = str(raw.get("id") or raw.get("lit_id") or f"L-{service[:3].upper()}-{idx:02d}").strip().upper()
    room_id = str(raw.get("room_id") or raw.get("chambre") or f"CH-{idx:03d}").strip().upper()
    bloc_label = str(raw.get("bloc") or raw.get("block") or "").strip()
    hosp_id = str(raw.get("hospital_id") or raw.get("hopital_id") or default_hosp).strip() or default_hosp

    care_raw = raw.get("care_level", raw.get("niveau_soins", 2))
    care_level = max(1, min(3, int(float(care_raw if str(care_raw).strip() != "" else 2))))
    iso_raw = raw.get("isolation", raw.get("isolement", False))
    isolation = _parse_bool(iso_raw, "isolement") if str(iso_raw).strip() != "" else False
    equip = _split_multi_items(raw.get("equipment", raw.get("equipements", [])))

    avail, occ = _parse_hospital_bed_status(
        raw.get("statut", raw.get("status")),
        raw.get("available", raw.get("disponible")),
        raw.get("occupied", raw.get("occupe")),
    )
    occupant = str(raw.get("occupant_name") or raw.get("occupant") or raw.get("patient") or "").strip()
    if occ and not occupant:
        occupant = "Patient hospitalisé"
    elif not avail and not occupant:
        occupant = "En maintenance"
    elif avail and not occ:
        occupant = ""

    occ_gender = str(raw.get("occupied_gender") or raw.get("sexe_occupant") or "").strip().upper()
    if occ_gender not in ("F", "M"):
        occ_gender = ""

    occ_id = str(raw.get("occupant_id") or "").strip() if occ else ""
    occ_nom = str(raw.get("occupant_nom") or "").strip() if occ else ""
    occ_prenom = str(raw.get("occupant_prenom") or "").strip() if occ else ""
    occ_age = _parse_patient_age(raw.get("occupant_age")) if occ else None

    adm_date_fr = str(raw.get("admission_date") or "").strip() if occ else ""
    adm_date_iso = str(raw.get("admission_date_iso") or "").strip() if occ else ""
    exp_out_fr = str(raw.get("expected_discharge_date") or "").strip() if occ else ""
    exp_out_iso = str(raw.get("expected_discharge_iso") or "").strip() if occ else ""
    stay_raw = raw.get("stay_duration")
    stay_dur = None
    if occ and stay_raw not in (None, ""):
        try:
            stay_dur = max(1, int(float(stay_raw)))
        except (ValueError, TypeError):
            stay_dur = None
    if occ and (adm_date_iso or adm_date_fr) and (not adm_date_fr or not adm_date_iso or (stay_dur and not exp_out_fr)):
        d_fr, d_iso, d_stay, d_out, d_out_iso = _parse_admission_and_discharge_dates(
            adm_date_iso or None,
            str(stay_dur) if stay_dur else None,
        )
        adm_date_fr = adm_date_fr or d_fr
        adm_date_iso = adm_date_iso or d_iso
        if stay_dur:
            exp_out_fr = exp_out_fr or d_out
            exp_out_iso = exp_out_iso or d_out_iso

    clean_raw = raw.get("cleaning_days", raw.get("nettoyage", 1 if isolation else 0))
    cleaning_days = max(0, int(float(clean_raw if str(clean_raw).strip() != "" else (1 if isolation else 0))))
    if not isolation:
        cleaning_days = 0
    cost_raw = raw.get("assignment_cost", raw.get("cout", 10))
    assignment_cost = max(0.0, float(cost_raw if str(cost_raw).strip() != "" else 10))

    return {
        "id": bed_id,
        "hospital_id": hosp_id,
        "bloc": bloc_label,
        "service": service,
        "room_id": room_id,
        "isolation": isolation,
        "equipment": equip,
        "care_level": care_level,
        "available": avail,
        "occupied": occ,
        "occupant_id": occ_id,
        "occupant_nom": occ_nom,
        "occupant_prenom": occ_prenom,
        "occupant_age": occ_age,
        "occupant_name": occupant,
        "occupied_gender": occ_gender,
        "occupied_isolation": bool(raw.get("occupied_isolation", isolation and occ)) if occ else False,
        "admission_date": adm_date_fr,
        "admission_date_iso": adm_date_iso,
        "stay_duration": stay_dur,
        "expected_discharge_date": exp_out_fr,
        "expected_discharge_iso": exp_out_iso,
        "unavailable_days": str(raw.get("unavailable_days") or ""),
        "cleaning_days": cleaning_days,
        "assignment_cost": assignment_cost,
    }


def _parse_hospital_json_upload(payload, fallback_name: str = "Établissement Hospitalier") -> dict:
    """Valide et convertit un fichier JSON d'hôpital en structure complète {nom_etablissement, blocs, lits}."""
    if isinstance(payload, list):
        raw_beds = payload
        raw_blocs = []
        hosp_name = fallback_name
    elif isinstance(payload, dict):
        hosp_name = str(
            payload.get("nom_etablissement")
            or payload.get("hopital")
            or payload.get("name")
            or fallback_name
        ).strip() or fallback_name
        raw_blocs = payload.get("blocs", payload.get("blocks", []))
        raw_beds = payload.get("lits", payload.get("beds", []))
    else:
        raise ValueError("Le fichier JSON doit contenir un objet {nom_etablissement, blocs, lits} ou une liste de lits.")

    if not isinstance(raw_beds, list) or not isinstance(raw_blocs, list):
        raise ValueError("Les clés « blocs » et « lits » du JSON doivent être des listes.")
    if not raw_beds and not raw_blocs:
        raise ValueError("Le fichier JSON ne contient ni lits ni blocs.")

    palette = ["#0d9488", "#0284c7", "#7c3aed", "#dc2626", "#d97706"]
    blocs = []
    seen_bloc_ids = set()
    for i, b in enumerate(raw_blocs, start=1):
        if not isinstance(b, dict):
            raise ValueError(f"Bloc #{i} invalide dans le JSON.")
        b_id = str(b.get("id") or f"BLOC-{i}").strip().upper()
        if b_id in seen_bloc_ids:
            raise ValueError(f"Identifiant de bloc en doublon dans le JSON : {b_id}.")
        seen_bloc_ids.add(b_id)
        b_nom = str(b.get("nom") or b.get("name") or b_id).strip()
        b_srvs = [s.lower() for s in _split_multi_items(b.get("services", []))]
        blocs.append(
            {
                "id": b_id,
                "nom": b_nom,
                "couleur": str(b.get("couleur") or b.get("color") or palette[(i - 1) % len(palette)]).strip(),
                "services": b_srvs,
                "description": str(b.get("description") or f"Pôle hospitalier ({b_nom}).").strip(),
            }
        )

    lits = []
    seen_bed_ids = set()
    for i, raw_bed in enumerate(raw_beds, start=1):
        norm = _normalize_imported_bed(raw_bed, i)
        if norm["id"] in seen_bed_ids:
            raise ValueError(f"Identifiant de lit en doublon dans le JSON : {norm['id']}.")
        seen_bed_ids.add(norm["id"])
        lits.append(norm)

    blocs = _ensure_blocks_cover_beds(blocs, lits)
    extra_waiting = payload.get("patients_attente_urgences", []) if isinstance(payload, dict) else []
    extra_history = payload.get("historique_urgences", []) if isinstance(payload, dict) else []
    extra_discharged = payload.get("patients_sortis", []) if isinstance(payload, dict) else []
    extra_reservations = payload.get("reservations_lits", []) if isinstance(payload, dict) else []
    return {
        "nom_etablissement": hosp_name,
        "is_demo_data": False,
        "blocs": blocs,
        "lits": lits,
        "patients_attente_urgences": extra_waiting if isinstance(extra_waiting, list) else [],
        "historique_urgences": extra_history if isinstance(extra_history, list) else [],
        "patients_sortis": extra_discharged if isinstance(extra_discharged, list) else [],
        "reservations_lits": extra_reservations if isinstance(extra_reservations, list) else [],
    }


def _parse_hospital_csv_upload(text: str, fallback_name: str = "Établissement Hospitalier") -> dict:
    """Valide et convertit un fichier CSV d'hôpital (séparateur ',' ou ';') en structure complète."""
    cleaned = "\n".join(line for line in text.splitlines() if line.strip() and not line.strip().startswith("#"))
    if not cleaned.strip():
        raise ValueError("Le fichier CSV est vide.")

    first_line = cleaned.splitlines()[0]
    delimiter = ";" if first_line.count(";") > first_line.count(",") else ","
    reader = csv.DictReader(StringIO(cleaned), delimiter=delimiter)
    if not reader.fieldnames:
        raise ValueError("En-tête CSV manquant.")

    hosp_name = fallback_name
    blocs = []
    lits = []
    seen_bloc_ids = set()
    seen_bed_ids = set()
    palette = ["#0d9488", "#0284c7", "#7c3aed", "#dc2626", "#d97706"]

    for row_idx, raw_row in enumerate(reader, start=2):
        row = {
            str(k).strip().lower(): (str(v).strip() if v is not None else "")
            for k, v in raw_row.items()
            if k is not None
        }
        if not any(row.values()):
            continue

        row_type = (row.get("type") or "lit").lower()
        if row_type in ("hopital", "hôpital", "etablissement", "établissement", "hospital"):
            hosp_name = row.get("nom") or row.get("nom_etablissement") or row.get("id") or hosp_name
            continue

        if row_type in ("bloc", "block"):
            b_idx = len(blocs) + 1
            b_id = (row.get("id") or row.get("bloc_id") or f"BLOC-{b_idx}").upper()
            if b_id in seen_bloc_ids:
                raise ValueError(f"Ligne {row_idx} : identifiant de bloc en doublon ({b_id}).")
            seen_bloc_ids.add(b_id)
            b_nom = row.get("nom") or row.get("bloc") or b_id
            b_srvs = [s.lower() for s in _split_multi_items(row.get("service") or row.get("services"))]
            blocs.append(
                {
                    "id": b_id,
                    "nom": b_nom,
                    "couleur": row.get("couleur") or row.get("color") or palette[(b_idx - 1) % len(palette)],
                    "services": b_srvs,
                    "description": row.get("description") or f"Pôle hospitalier ({b_nom}).",
                }
            )
            continue

        if row_type in ("lit", "bed", ""):
            norm = _normalize_imported_bed(row, len(lits) + 1)
            if norm["id"] in seen_bed_ids:
                raise ValueError(f"Ligne {row_idx} : identifiant de lit en doublon ({norm['id']}).")
            seen_bed_ids.add(norm["id"])
            lits.append(norm)
            continue

        raise ValueError(
            f"Ligne {row_idx} : type « {row_type} » inconnu (valeurs attendues : 'bloc', 'lit' ou 'hopital')."
        )

    if not lits and not blocs:
        raise ValueError("Aucune ligne de lit ou de bloc valide n'a été trouvée dans le CSV.")

    blocs = _ensure_blocks_cover_beds(blocs, lits)
    return {
        "nom_etablissement": hosp_name,
        "is_demo_data": False,
        "blocs": blocs,
        "lits": lits,
        "patients_attente_urgences": [],
        "historique_urgences": [],
        "patients_sortis": [],
    }


@bp.route("/hopital/saisie-manuelle", methods=["POST"])
def saisie_manuelle_hopital():
    """Crée ou met à jour l'hôpital complet à partir du formulaire multi-lignes de saisie manuelle."""
    state = load_saved_hospital()
    hosp_name = (request.form.get("manual_hospital_name") or "").strip() or state.get(
        "nom_etablissement", "Mon Établissement Hospitalier"
    )
    hosp_code = (request.form.get("manual_hospital_code") or "HOP-01").strip() or "HOP-01"
    save_mode = (request.form.get("manual_save_mode") or "replace").strip().lower()

    bloc_ids = request.form.getlist("m_bloc_id")
    bloc_noms = request.form.getlist("m_bloc_nom")
    bloc_srvs = request.form.getlist("m_bloc_services")
    bloc_cols = request.form.getlist("m_bloc_couleur")
    bloc_descs = request.form.getlist("m_bloc_desc")

    bed_ids = request.form.getlist("m_bed_id")
    bed_blocs = request.form.getlist("m_bed_bloc")
    bed_srvs = request.form.getlist("m_bed_service")
    bed_srv_blocs = request.form.getlist("m_bed_service_bloc")
    bed_rooms = request.form.getlist("m_bed_room")
    bed_cares = request.form.getlist("m_bed_care")
    bed_isos = request.form.getlist("m_bed_iso")
    bed_eqs = request.form.getlist("m_bed_eq")
    bed_statuses = request.form.getlist("m_bed_status")
    bed_occupants = request.form.getlist("m_bed_occupant")
    bed_costs = request.form.getlist("m_bed_cost")

    try:
        new_blocs = []
        seen_bloc_ids = set()
        for i in range(len(bloc_noms)):
            b_nom = (bloc_noms[i] if i < len(bloc_noms) else "").strip()
            b_id_raw = (bloc_ids[i] if i < len(bloc_ids) else "").strip().upper()
            b_srv_raw = (bloc_srvs[i] if i < len(bloc_srvs) else "").strip()
            if not b_nom and not b_id_raw and not b_srv_raw:
                continue
            b_id = b_id_raw or f"BLOC-{len(new_blocs) + 1}"
            if b_id in seen_bloc_ids:
                raise ValueError(f"Code de bloc en doublon dans la saisie : {b_id}.")
            seen_bloc_ids.add(b_id)
            new_blocs.append(
                {
                    "id": b_id,
                    "nom": b_nom or b_id,
                    "couleur": (bloc_cols[i] if i < len(bloc_cols) and bloc_cols[i] else "#0d9488").strip(),
                    "services": [s.lower() for s in _split_multi_items(b_srv_raw)],
                    "description": (bloc_descs[i] if i < len(bloc_descs) else "").strip(),
                }
            )

        new_beds = []
        seen_bed_ids = set()
        row_count = max(len(bed_srvs), len(bed_srv_blocs), len(bed_ids), len(bed_rooms))
        for i in range(row_count):
            combined = (bed_srv_blocs[i] if i < len(bed_srv_blocs) else "").strip()
            if combined and "||" in combined:
                srv_part, bloc_part = combined.split("||", 1)
                srv = srv_part.strip().lower()
                bloc_val = bloc_part.strip()
            else:
                srv = (bed_srvs[i] if i < len(bed_srvs) else combined).strip().lower()
                bloc_val = (bed_blocs[i] if i < len(bed_blocs) else "").strip()

            b_id_raw = (bed_ids[i] if i < len(bed_ids) else "").strip()
            rm_raw = (bed_rooms[i] if i < len(bed_rooms) else "").strip()
            if not srv and not b_id_raw and not rm_raw:
                continue
            raw_bed = {
                "id": b_id_raw,
                "hospital_id": hosp_code,
                "bloc": bloc_val,
                "service": srv,
                "room_id": rm_raw,
                "care_level": bed_cares[i] if i < len(bed_cares) else 2,
                "isolation": bed_isos[i] if i < len(bed_isos) else "false",
                "equipment": bed_eqs[i] if i < len(bed_eqs) else "",
                "statut": bed_statuses[i] if i < len(bed_statuses) else "libre",
                "occupant_name": bed_occupants[i] if i < len(bed_occupants) else "",
                "assignment_cost": bed_costs[i] if i < len(bed_costs) else 10,
            }
            norm = _normalize_imported_bed(raw_bed, len(new_beds) + 1, default_hosp=hosp_code)
            if norm["id"] in seen_bed_ids:
                raise ValueError(f"Identifiant de lit en doublon dans la saisie : {norm['id']}.")
            seen_bed_ids.add(norm["id"])
            new_beds.append(norm)

        if not new_beds and not new_blocs:
            raise ValueError("Veuillez renseigner au moins un lit ou un bloc hospitalier dans le formulaire.")

        if save_mode == "merge":
            merged_blocs = list(state.get("blocs", []))
            existing_b_ids = {b["id"].upper() for b in merged_blocs}
            for nb in new_blocs:
                if nb["id"].upper() not in existing_b_ids:
                    merged_blocs.append(nb)
                    existing_b_ids.add(nb["id"].upper())

            merged_beds = list(state.get("lits", []))
            by_bed_id = {b["id"]: idx for idx, b in enumerate(merged_beds)}
            for nb in new_beds:
                if nb["id"] in by_bed_id:
                    merged_beds[by_bed_id[nb["id"]]] = nb
                else:
                    merged_beds.append(nb)
            final_blocs = _ensure_blocks_cover_beds(merged_blocs, merged_beds)
            final_beds = merged_beds
            queue = state.get("patients_attente_urgences", [])
            hist = state.get("historique_urgences", [])
        else:
            final_blocs = _ensure_blocks_cover_beds(new_blocs, new_beds)
            final_beds = new_beds
            queue = []
            hist = []

        updated_state = {
            "nom_etablissement": hosp_name,
            "is_demo_data": False,
            "blocs": final_blocs,
            "lits": final_beds,
            "patients_attente_urgences": queue,
            "historique_urgences": hist,
        }
        save_hospital_state(updated_state)
        return _render_m7_hospital_page(
            flash_success=(
                f"Hôpital « {hosp_name} » enregistré manuellement avec succès : "
                f"{len(final_blocs)} bloc(s) et {len(final_beds)} lit(s) configurés."
            ),
            reopen_modal=False,
        )
    except (ValueError, TypeError) as exc:
        return _render_m7_hospital_page(
            error=f"Erreur dans la saisie manuelle de l'hôpital : {exc}",
            active_editor_tab="saisie",
            reopen_modal=True,
        )


@bp.route("/hopital/importer", methods=["POST"])
def importer_hopital_fichier():
    """Importe l'infrastructure complète de l'hôpital depuis un fichier JSON ou CSV fourni par l'utilisateur."""
    state = load_saved_hospital()
    upload = request.files.get("hospital_file")
    import_mode = (request.form.get("import_mode") or "replace").strip().lower()
    custom_name = (request.form.get("import_hospital_name") or "").strip()

    try:
        if upload is None or not upload.filename:
            raise ValueError("Veuillez sélectionner un fichier .json ou .csv à importer.")
        raw_text = upload.read().decode("utf-8-sig")
        ext = upload.filename.rsplit(".", 1)[-1].lower() if "." in upload.filename else ""
        fallback_name = custom_name or state.get("nom_etablissement", "Établissement Hospitalier")

        if ext == "json":
            parsed = _parse_hospital_json_upload(json.loads(raw_text), fallback_name=fallback_name)
        elif ext == "csv":
            parsed = _parse_hospital_csv_upload(raw_text, fallback_name=fallback_name)
        else:
            raise ValueError("Format non supporté : veuillez choisir un fichier .json ou .csv.")

        if custom_name:
            parsed["nom_etablissement"] = custom_name

        if import_mode == "merge":
            merged_blocs = list(state.get("blocs", []))
            existing_b_ids = {b["id"].upper() for b in merged_blocs}
            for nb in parsed["blocs"]:
                if nb["id"].upper() not in existing_b_ids:
                    merged_blocs.append(nb)
                    existing_b_ids.add(nb["id"].upper())

            merged_beds = list(state.get("lits", []))
            by_bed_id = {b["id"]: idx for idx, b in enumerate(merged_beds)}
            for nb in parsed["lits"]:
                if nb["id"] in by_bed_id:
                    merged_beds[by_bed_id[nb["id"]]] = nb
                else:
                    merged_beds.append(nb)

            final_state = {
                "nom_etablissement": parsed["nom_etablissement"],
                "is_demo_data": False,
                "blocs": _ensure_blocks_cover_beds(merged_blocs, merged_beds),
                "lits": merged_beds,
                "patients_attente_urgences": state.get("patients_attente_urgences", []) + parsed.get("patients_attente_urgences", []),
                "historique_urgences": parsed.get("historique_urgences", []) + state.get("historique_urgences", []),
                "patients_sortis": parsed.get("patients_sortis", []) + state.get("patients_sortis", []),
                "reservations_lits": parsed.get("reservations_lits", []) + state.get("reservations_lits", []),
            }
        else:
            final_state = {
                "nom_etablissement": parsed["nom_etablissement"],
                "is_demo_data": False,
                "blocs": parsed["blocs"],
                "lits": parsed["lits"],
                "patients_attente_urgences": parsed.get("patients_attente_urgences", []),
                "historique_urgences": parsed.get("historique_urgences", []),
                "patients_sortis": parsed.get("patients_sortis", []),
                "reservations_lits": parsed.get("reservations_lits", []),
            }

        save_hospital_state(final_state)
        return _render_m7_hospital_page(
            flash_success=(
                f"Fichier « {upload.filename} » importé avec succès : "
                f"{len(final_state['blocs'])} bloc(s) et {len(final_state['lits'])} lit(s) actifs dans « {final_state['nom_etablissement']} »."
            ),
            reopen_modal=False,
        )
    except (JSONDecodeError, UnicodeDecodeError, csv.Error, ValueError, TypeError) as exc:
        return _render_m7_hospital_page(
            error=f"Échec de l'import du fichier hôpital : {exc}",
            active_editor_tab="import",
            reopen_modal=True,
        )


@bp.route("/hopital/modele.csv")
def telecharger_modele_hopital_csv():
    """Télécharge un modèle CSV commenté pour l'import de l'infrastructure hospitalière."""
    lines = [
        "type,id,nom,bloc,service,chambre,niveau_soins,isolement,equipements,statut,occupant,cout,couleur,description",
        "hopital,HOP-01,Centre Hospitalier Universitaire,,,,,,,,,,,",
        "bloc,BLOC-A,Bloc A — Cardiologie & Pneumologie,,cardiologie|pneumologie,,,,,,,,#0284c7,Unité médicale coeur-poumons",
        "bloc,BLOC-B,Bloc B — Réanimation & Urgences,,reanimation|urgences,,,,,,,,#dc2626,Soins critiques et déchocage",
        "lit,L-CAR-01,,Bloc A — Cardiologie & Pneumologie,cardiologie,CH-101,2,false,monitor|oxygen,libre,,8,,",
        "lit,L-CAR-02,,Bloc A — Cardiologie & Pneumologie,cardiologie,CH-102,3,true,monitor|oxygen,occupe,Mme Alami,10,,",
        "lit,L-REA-01,,Bloc B — Réanimation & Urgences,reanimation,BOX-R1,3,true,monitor|respirator|oxygen,libre,,16,,",
        "lit,L-URG-01,,Bloc B — Réanimation & Urgences,urgences,UHCD-01,2,false,monitor,maintenance,,6,,",
    ]
    return Response(
        "\n".join(lines) + "\n",
        mimetype="text/csv; charset=utf-8",
        headers={"Content-Disposition": "attachment; filename=modele_hopital.csv"},
    )


@bp.route("/hopital/modele.json")
def telecharger_modele_hopital_json():
    """Télécharge un modèle JSON prêt à adapter pour l'import de l'infrastructure hospitalière."""
    sample = {
        "nom_etablissement": "Centre Hospitalier Universitaire",
        "blocs": [
            {
                "id": "BLOC-A",
                "nom": "Bloc A — Cardiologie & Pneumologie",
                "couleur": "#0284c7",
                "services": ["cardiologie", "pneumologie"],
                "description": "Unité médicale coeur-poumons",
            },
            {
                "id": "BLOC-B",
                "nom": "Bloc B — Réanimation & Urgences",
                "couleur": "#dc2626",
                "services": ["reanimation", "urgences"],
                "description": "Soins critiques et déchocage",
            },
        ],
        "lits": [
            {
                "id": "L-CAR-01",
                "hospital_id": "HOP-01",
                "bloc": "Bloc A — Cardiologie & Pneumologie",
                "service": "cardiologie",
                "room_id": "CH-101",
                "care_level": 2,
                "isolation": False,
                "equipment": ["monitor", "oxygen"],
                "statut": "libre",
                "occupant_name": "",
                "cleaning_days": 0,
                "assignment_cost": 8,
            },
            {
                "id": "L-REA-01",
                "hospital_id": "HOP-01",
                "bloc": "Bloc B — Réanimation & Urgences",
                "service": "reanimation",
                "room_id": "BOX-R1",
                "care_level": 3,
                "isolation": True,
                "equipment": ["monitor", "respirator", "oxygen"],
                "statut": "libre",
                "occupant_name": "",
                "cleaning_days": 1,
                "assignment_cost": 16,
            },
        ],
    }
    return Response(
        json.dumps(sample, ensure_ascii=False, indent=2) + "\n",
        mimetype="application/json; charset=utf-8",
        headers={"Content-Disposition": "attachment; filename=modele_hopital.json"},
    )


@bp.route("/hopital/exporter.json")
def exporter_hopital_actuel_json():
    """Exporte l'état complet actuel de l'hôpital au format JSON réimportable."""
    state = load_saved_hospital()
    export_payload = {
        "nom_etablissement": state.get("nom_etablissement", "Établissement Hospitalier"),
        "blocs": state.get("blocs", []),
        "lits": state.get("lits", []),
    }
    return Response(
        json.dumps(export_payload, ensure_ascii=False, indent=2) + "\n",
        mimetype="application/json; charset=utf-8",
        headers={"Content-Disposition": "attachment; filename=hopital_actuel.json"},
    )


@bp.route("/hopital/parametres", methods=["POST"])
def modifier_parametres_hopital():
    """Renomme l'établissement hospitalier sur la Page 1."""
    state = load_saved_hospital()
    nom = (request.form.get("nom_etablissement") or "").strip()
    if nom:
        state["nom_etablissement"] = nom
        save_hospital_state(state)
    return _render_m7_hospital_page(
        flash_success="Informations de l'établissement mises à jour."
    )


@bp.route("/hopital/ajouter-bloc", methods=["POST"])
def ajouter_bloc_sauvegarde():
    """Ajoute un nouveau Bloc hospitalier (avec création optionnelle de lits initiaux)."""
    state = load_saved_hospital()
    bloc_id_raw = (request.form.get("bloc_id") or "").strip().upper()
    bloc_nom = (request.form.get("bloc_nom") or "").strip()
    couleur = (request.form.get("bloc_couleur") or "#0d9488").strip()
    description = (request.form.get("bloc_description") or "").strip()
    services = [
        s.strip().lower()
        for s in (request.form.get("bloc_services") or "").split(",")
        if s.strip()
    ]
    nb_lits_init = max(0, min(20, int(request.form.get("bloc_nb_lits_init") or 0)))

    if not bloc_nom:
        return _render_m7_hospital_page(error="Veuillez indiquer le nom du nouveau bloc.")
    if not services:
        return _render_m7_hospital_page(
            error="Indiquez au moins un service médical pour ce bloc (ex: neurologie)."
        )

    existing_ids = {b["id"] for b in state.get("blocs", [])}
    if not bloc_id_raw:
        idx = len(existing_ids) + 1
        while f"BLOC-{idx}" in existing_ids:
            idx += 1
        bloc_id_raw = f"BLOC-{idx}"
    elif bloc_id_raw in existing_ids:
        return _render_m7_hospital_page(
            error=f"Un bloc avec l'identifiant {bloc_id_raw} existe déjà."
        )

    new_bloc = {
        "id": bloc_id_raw,
        "nom": bloc_nom,
        "couleur": couleur,
        "services": services,
        "description": description or f"Pôle hospitalier regroupant {', '.join(services)}.",
    }
    state.setdefault("blocs", []).append(new_bloc)

    # Création optionnelle de lits initiaux pour visualiser immédiatement le bloc sur la carte
    primary_srv = services[0]
    prefix = primary_srv[:3].upper()
    existing_bed_ids = {b["id"] for b in state.get("lits", [])}
    created_beds = []
    for k in range(1, nb_lits_init + 1):
        seq = k
        while f"L-{prefix}-{seq:02d}" in existing_bed_ids:
            seq += 1
        b_id = f"L-{prefix}-{seq:02d}"
        existing_bed_ids.add(b_id)
        created_beds.append(b_id)
        state.setdefault("lits", []).append(
            {
                "id": b_id,
                "hospital_id": "CHR-Nord",
                "bloc": bloc_nom,
                "service": primary_srv,
                "room_id": f"CH-{bloc_id_raw[-1]}{k:02d}",
                "isolation": k == 1,
                "equipment": ["monitor", "oxygen"] if k == 1 else ["monitor"],
                "care_level": 2,
                "available": True,
                "occupied": False,
                "occupant_name": "",
                "occupied_gender": "",
                "occupied_isolation": False,
                "unavailable_days": "",
                "cleaning_days": 0,
                "assignment_cost": 9,
            }
        )

    save_hospital_state(state)
    extra = f" avec {len(created_beds)} lit(s) créé(s) ({', '.join(created_beds)})" if created_beds else ""
    return _render_m7_hospital_page(
        flash_success=f"Bloc « {bloc_nom} » ajouté avec succès{extra}."
    )


@bp.route("/hopital/supprimer-bloc", methods=["POST"])
def supprimer_bloc_sauvegarde():
    """Supprime un bloc hospitalier et ses lits rattachés."""
    state = load_saved_hospital()
    bloc_id = (request.form.get("bloc_id") or "").strip()
    bloc_obj = next((b for b in state.get("blocs", []) if b["id"] == bloc_id), None)
    if not bloc_obj:
        return _render_m7_hospital_page(error=f"Bloc {bloc_id} introuvable.", active_editor_tab="blocs")

    bloc_name = bloc_obj["nom"]
    state["blocs"] = [b for b in state["blocs"] if b["id"] != bloc_id]
    state["lits"] = [b for b in state.get("lits", []) if b.get("bloc") != bloc_name]
    state["is_demo_data"] = False
    save_hospital_state(state)
    return _render_m7_hospital_page(
        flash_success=f"Le bloc « {bloc_name} » et ses lits associés ont été retirés.",
        active_editor_tab="blocs",
    )


def _build_plotly_charts(result: dict, horizon: int) -> dict:
    """Génère des graphiques interactifs Plotly (HTML intégrable) à partir de la solution M7."""
    charts = {"occupation_html": "", "repartition_html": "", "benchmark_html": ""}
    sol = result.get("solution") or {}
    if not sol:
        return charts

    try:
        import plotly.graph_objects as go
    except ImportError:
        return charts

    # 1. Graphique en barres groupées : Taux d'occupation (%) par service et par jour
    occ_rates = sol.get("taux_occupation") or {}
    if occ_rates:
        services = sorted({k.split("|")[0] for k in occ_rates})
        days = list(range(1, horizon + 1))
        fig_occ = go.Figure()
        palette = ["#0284c7", "#7c3aed", "#dc2626", "#059669", "#d97706", "#0891b2"]
        for idx, srv in enumerate(services):
            y_vals = [round(occ_rates.get(f"{srv}|{d}", 0.0) * 100, 1) for d in days]
            fig_occ.add_trace(
                go.Bar(
                    name=srv.capitalize(),
                    x=[f"Jour {d}" for d in days],
                    y=y_vals,
                    marker_color=palette[idx % len(palette)],
                    text=[f"{v:.0f}%" for v in y_vals],
                    textposition="outside",
                )
            )
        fig_occ.update_layout(
            title="Taux d'occupation effectif par service (%)",
            barmode="group",
            yaxis=dict(title="Occupation (%)", range=[0, 118]),
            margin=dict(l=40, r=20, t=48, b=36),
            height=300,
            paper_bgcolor="rgba(0,0,0,0)",
            plot_bgcolor="#f8fafc",
            legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1),
        )
        charts["occupation_html"] = fig_occ.to_html(
            full_html=False, include_plotlyjs="cdn", config={"displayModeBar": False}
        )

    # 2. Diagramme Donut : Répartition des statuts des lits sur l'horizon
    planning = sol.get("planning_lits") or []
    if planning:
        counts = {
            "Patient admis": 0,
            "Isolement": 0,
            "Déjà occupé": 0,
            "Bloqué (Isolement)": 0,
            "Nettoyage": 0,
            "Libre": 0,
            "Fermé / Maint.": 0,
        }
        state_map = {
            "occupied": "Patient admis",
            "isolated": "Isolement",
            "initial_occupied": "Déjà occupé",
            "blocked_iso": "Bloqué (Isolement)",
            "cleaning": "Nettoyage",
            "free": "Libre",
            "closed": "Fermé / Maint.",
        }
        for row in planning:
            for cell in row.get("jours", []):
                lbl = state_map.get(cell.get("etat"), "Libre")
                counts[lbl] += 1
        labels = [k for k, v in counts.items() if v > 0]
        values = [v for v in counts.values() if v > 0]
        color_map = {
            "Patient admis": "#2563eb",
            "Isolement": "#a21caf",
            "Déjà occupé": "#4f46e5",
            "Bloqué (Isolement)": "#e11d48",
            "Nettoyage": "#eab308",
            "Libre": "#16a34a",
            "Fermé / Maint.": "#94a3b8",
        }
        fig_pie = go.Figure(
            data=[
                go.Pie(
                    labels=labels,
                    values=values,
                    hole=0.45,
                    marker_colors=[color_map[l] for l in labels],
                    textinfo="label+percent",
                )
            ]
        )
        fig_pie.update_layout(
            title="Répartition des journées-lits sur l'horizon",
            margin=dict(l=20, r=20, t=48, b=24),
            height=300,
            paper_bgcolor="rgba(0,0,0,0)",
            showlegend=False,
        )
        charts["repartition_html"] = fig_pie.to_html(
            full_html=False, include_plotlyjs=False, config={"displayModeBar": False}
        )

    # 3. Graphique comparatif : SciPy (Hongrois statique J1) vs Gurobi (PLNE dynamique)
    scipy_cmp = sol.get("comparaison_scipy")
    if scipy_cmp:
        fig_cmp = go.Figure(
            data=[
                go.Bar(
                    name="Patients admis",
                    x=["Méthode Hongroise (SciPy 1j)", f"Gurobi PLNE ({horizon}j)"],
                    y=[len(scipy_cmp.get("affectations", {})), sol.get("patients_affectes", 0)],
                    marker_color="#0e7490",
                    text=[len(scipy_cmp.get("affectations", {})), sol.get("patients_affectes", 0)],
                    textposition="outside",
                ),
                go.Bar(
                    name="Patients en attente",
                    x=["Méthode Hongroise (SciPy 1j)", f"Gurobi PLNE ({horizon}j)"],
                    y=[len(scipy_cmp.get("liste_attente", [])), len(sol.get("liste_attente", []))],
                    marker_color="#ea580c",
                    text=[len(scipy_cmp.get("liste_attente", [])), len(sol.get("liste_attente", []))],
                    textposition="outside",
                ),
            ]
        )
        fig_cmp.update_layout(
            title="Comparaison : Algorithme Hongrois vs PLNE Gurobi",
            barmode="group",
            yaxis=dict(title="Nombre de patients"),
            margin=dict(l=40, r=20, t=48, b=36),
            height=290,
            paper_bgcolor="rgba(0,0,0,0)",
            plot_bgcolor="#f8fafc",
            legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1),
        )
        charts["benchmark_html"] = fig_cmp.to_html(
            full_html=False, include_plotlyjs=False, config={"displayModeBar": False}
        )

    return charts


@bp.route("/hopital/ajouter-lit", methods=["POST"])
def ajouter_lit_sauvegarde():
    """Ajoute rapidement un nouveau lit dans un bloc de l'hôpital sauvegardé (Saved Data)."""
    state = load_saved_hospital()
    bloc_id = (request.form.get("new_bed_bloc") or "").strip()
    service_raw = (request.form.get("new_bed_service") or "").strip().lower()
    bloc_obj = next((b for b in state.get("blocs", []) if b["id"] == bloc_id), None)
    if bloc_obj is None and state.get("blocs"):
        bloc_obj = state["blocs"][0]
    if bloc_obj is None:
        auto_srv = service_raw or "cardiologie"
        bloc_obj = {
            "id": bloc_id or "BLOC-1",
            "nom": f"Bloc {auto_srv.capitalize()}",
            "couleur": "#0d9488",
            "services": [auto_srv],
            "description": f"Unité de {auto_srv}.",
        }
        state.setdefault("blocs", []).append(bloc_obj)
    service = service_raw or (bloc_obj["services"][0] if bloc_obj.get("services") else "cardiologie")
    bed_id = (request.form.get("new_bed_id") or "").strip().upper()
    if not bed_id:
        bed_id = f"L-{service[:3].upper()}-{len(state['lits']) + 1:02d}"
    room_id = (request.form.get("new_bed_room") or "").strip().upper() or f"CH-{len(state['lits']) + 1:03d}"
    care_level = int(request.form.get("new_bed_care_level") or 2)
    isolation = _parse_bool(request.form.get("new_bed_isolation", "false"), "isolement")
    equip = _parse_list(request.form.get("new_bed_equipment", ""), "équipements")
    assignment_cost = float(request.form.get("new_bed_cost") or 10)
    initial_status = (request.form.get("new_bed_status") or "free").strip()

    if any(b["id"] == bed_id for b in state["lits"]):
        return _render_m7_hospital_page(
            error=f"Un lit avec l'identifiant {bed_id} existe déjà dans l'hôpital sauvegardé.",
            active_editor_tab="lits",
        )

    state["lits"].append(
        {
            "id": bed_id,
            "hospital_id": (request.form.get("new_bed_hospital") or "CHR-Nord").strip() or "CHR-Nord",
            "bloc": bloc_obj["nom"],
            "service": service,
            "room_id": room_id,
            "isolation": isolation,
            "equipment": equip,
            "care_level": care_level,
            "available": initial_status != "maintenance",
            "occupied": initial_status == "occupied",
            "occupant_name": "Patient présent" if initial_status == "occupied" else ("En maintenance" if initial_status == "maintenance" else ""),
            "occupied_gender": "",
            "occupied_isolation": False,
            "unavailable_days": "",
            "cleaning_days": int(request.form.get("new_bed_cleaning") or (1 if isolation else 0)),
            "assignment_cost": assignment_cost,
        }
    )
    if service not in bloc_obj.get("services", []):
        bloc_obj.setdefault("services", []).append(service)
    state["is_demo_data"] = False

    save_hospital_state(state)
    return _render_m7_hospital_page(
        flash_success=f"Nouveau lit {bed_id} ajouté dans {bloc_obj['nom']} (Service {service.capitalize()}, Chambre {room_id}).",
        active_editor_tab="lits",
    )


@bp.route("/hopital/modifier-lit", methods=["POST"])
def modifier_lit_sauvegarde():
    """Modifie les caractéristiques complètes d'un lit existant de l'hôpital (Chambre, Service, Soins, Équipements, Isolement, Coût)."""
    state = load_saved_hospital()
    bed_id = (request.form.get("bed_id") or "").strip()
    target = next((b for b in state.get("lits", []) if b["id"] == bed_id), None)
    if target is None:
        if request.headers.get("X-Requested-With") == "XMLHttpRequest":
            return jsonify({"ok": False, "error": f"Lit {bed_id} introuvable."}), 404
        return _render_m7_hospital_page(error=f"Lit {bed_id} introuvable.")

    if request.form.get("room_id"):
        target["room_id"] = request.form.get("room_id").strip().upper()
    if request.form.get("service"):
        target["service"] = request.form.get("service").strip().lower()
    if request.form.get("bloc_id"):
        b_obj = next((b for b in state.get("blocs", []) if b["id"] == request.form.get("bloc_id").strip()), None)
        if b_obj:
            target["bloc"] = b_obj["nom"]
            if target["service"] not in b_obj.get("services", []):
                b_obj.setdefault("services", []).append(target["service"])
    if request.form.get("care_level") is not None and request.form.get("care_level") != "":
        target["care_level"] = int(float(request.form.get("care_level")))
    if request.form.get("isolation") is not None:
        target["isolation"] = _parse_bool(request.form.get("isolation"), "isolement")
    if "equipment" in request.form:
        target["equipment"] = _parse_list(request.form.get("equipment", ""), "équipements")
    if request.form.get("assignment_cost") is not None and request.form.get("assignment_cost") != "":
        target["assignment_cost"] = float(request.form.get("assignment_cost"))
    if request.form.get("cleaning_days") is not None and request.form.get("cleaning_days") != "":
        target["cleaning_days"] = int(request.form.get("cleaning_days"))

    save_hospital_state(state)
    if request.headers.get("X-Requested-With") == "XMLHttpRequest":
        return jsonify({"ok": True, "state": state, "summary": summarize_saved_hospital(state)})
    return _render_m7_hospital_page(
        flash_success=f"Lit {bed_id} mis à jour avec succès."
    )


@bp.route("/hopital/supprimer-lit", methods=["POST"])
def supprimer_lit_sauvegarde():
    """Supprime un lit de l'infrastructure hospitalière sauvegardée."""
    state = load_saved_hospital()
    bed_id = (request.form.get("bed_id") or "").strip()

    before_len = len(state.get("lits", []))
    state["lits"] = [b for b in state.get("lits", []) if b["id"] != bed_id]
    if len(state["lits"]) == before_len:
        if request.headers.get("X-Requested-With") == "XMLHttpRequest":
            return jsonify({"ok": False, "error": f"Lit {bed_id} introuvable."}), 404
        return _render_m7_hospital_page(error=f"Lit {bed_id} introuvable.", active_editor_tab="lits")

    state["is_demo_data"] = False
    save_hospital_state(state)
    if request.headers.get("X-Requested-With") == "XMLHttpRequest":
        return jsonify({"ok": True, "state": state, "summary": summarize_saved_hospital(state)})
    return _render_m7_hospital_page(
        flash_success=f"Le lit {bed_id} a été supprimé de l'hôpital.",
        active_editor_tab="lits",
    )


@bp.route("/hopital/retirer-attente", methods=["POST"])
def retirer_patient_attente_sauvegarde():
    """Retire un patient de la liste d'attente de l'hôpital (ou vide toute la liste si patient_id='*')."""
    state = load_saved_hospital()
    pid = (request.form.get("patient_id") or "").strip()
    if pid == "*":
        state["patients_attente_urgences"] = []
        msg = "La liste d'attente de l'hôpital a été vidée."
    else:
        state["patients_attente_urgences"] = [
            p for p in state.get("patients_attente_urgences", []) if p.get("id") != pid
        ]
        msg = f"Le patient {pid} a été retiré de la liste d'attente."
    save_hospital_state(state)
    return _render_m7_hospital_page(flash_success=msg)


@bp.route("/simuler-crise", methods=["POST"])
def simuler_crise_what_if():
    """Simule en direct (What-If) un événement de crise sur la solution courante et compare Avant / Après."""
    state_raw = request.form.get("scenario_state_json", "")
    crisis_type = (request.form.get("crisis_type") or "").strip()
    if not state_raw:
        from flask import redirect, url_for

        return redirect(url_for("m7.page_m7"))

    state = json.loads(state_raw)
    data_before = copy.deepcopy(state["data"])
    horizon = int(state.get("horizon", 5))
    fermetures_before = copy.deepcopy(state.get("fermetures_lits", {}))
    non_mixite = bool(state.get("non_mixite_chambres", True))

    params_before = {
        "horizon_jours": horizon,
        "fermetures_lits": fermetures_before,
        "capacite_soins": data_before.get("capacite_soins", {}),
        "capacite_equipements": data_before.get("capacite_equipements", {}),
        "non_mixite_chambres": non_mixite,
    }
    res_before = solve(data_before, params_before)

    data_after = copy.deepcopy(data_before)
    fermetures_after = copy.deepcopy(fermetures_before)
    crisis_label = ""

    if crisis_type == "urgence_vitale":
        target_srv = (
            request.form.get("crisis_service")
            or (data_after["lits"][0]["service"] if data_after["lits"] else "cardiologie")
        ).strip()
        existing_ids = {p["id"] for p in data_after["patients"]}
        idx = 1
        while f"CRISE-URG-{idx:02d}" in existing_ids:
            idx += 1
        new_pid = f"CRISE-URG-{idx:02d}"
        data_after["patients"].append(
            {
                "id": new_pid,
                "nom": f"Urgence Vitale #{idx}",
                "service": target_srv,
                "urgency": 10,
                "gender": "mixte",
                "isolation_required": False,
                "stay_duration": min(2, horizon),
                "arrival_day": 1,
                "max_wait": 0,
                "care_level": 2,
                "daily_care_hours": 3,
                "required_equipment": [],
            }
        )
        crisis_label = f"Injection d'une urgence vitale immédiate ({new_pid}, priorité 10, service {target_srv.capitalize()}) au Jour 1"
    elif crisis_type == "panne_lit":
        bed_id = (request.form.get("crisis_bed_id") or "").strip()
        if not bed_id:
            open_bed = next((b for b in data_after["lits"] if b.get("available", True) and not b.get("occupied", False)), None)
            bed_id = open_bed["id"] if open_bed else data_after["lits"][0]["id"]
        closed_days = list(range(1, min(2, horizon) + 1))
        fermetures_after[bed_id] = sorted(set(fermetures_after.get(bed_id, []) + closed_days))
        crisis_label = f"Panne / Maintenance imprévue du lit {bed_id} sur les jours {', '.join(f'J{d}' for d in closed_days)}"
    elif crisis_type == "penurie_soins":
        # Réduction de 40 % des heures de soins infirmiers (scénario grève / absence M6)
        caps = data_after.get("capacite_soins") or {}
        if not caps:
            services = sorted({b["service"] for b in data_after["lits"]})
            caps = {s: {str(d): 4 for d in range(1, horizon + 1)} for s in services}
        else:
            for s, by_day in caps.items():
                for d_k, val in by_day.items():
                    by_day[d_k] = max(1, round(float(val) * 0.6, 1))
        data_after["capacite_soins"] = caps
        crisis_label = "Pénurie de personnel infirmier (-40 % d'heures de soins disponibles)"
    else:
        crisis_label = "Réoptimisation du scénario"

    params_after = {
        "horizon_jours": horizon,
        "fermetures_lits": fermetures_after,
        "capacite_soins": data_after.get("capacite_soins", {}),
        "capacite_equipements": data_after.get("capacite_equipements", {}),
        "non_mixite_chambres": non_mixite,
    }
    res_after = solve(data_after, params_after)

    what_if_report = {
        "libelle": crisis_label,
        "admis_avant": res_before["solution"]["patients_affectes"] if res_before["statut"] == "optimal" else 0,
        "admis_apres": res_after["solution"]["patients_affectes"] if res_after["statut"] == "optimal" else 0,
        "attente_avant": len(res_before["solution"]["liste_attente"]),
        "attente_apres": len(res_after["solution"]["liste_attente"]),
        "attente_moy_avant": res_before["solution"].get("kpi", {}).get("attente_moyenne_jours", 0.0),
        "attente_moy_apres": res_after["solution"].get("kpi", {}).get("attente_moyenne_jours", 0.0),
        "cout_avant": res_before["objectif"] or 0.0,
        "cout_apres": res_after["objectif"] or 0.0,
    }

    new_state = {
        "data": data_after,
        "horizon": horizon,
        "fermetures_lits": fermetures_after,
        "non_mixite_chambres": non_mixite,
        "preset": "custom",
    }
    charts = _build_plotly_charts(res_after, horizon)
    available_services = sorted({b["service"] for b in data_after["lits"]})
    available_bed_ids = [b["id"] for b in data_after["lits"] if b.get("available", True) and not b.get("occupied", False)]
    date_debut_iso, calendar_days = _build_planning_calendar_days(horizon, state.get("date_debut"))

    return render_template(
        "m7_resultats.html",
        result=res_after,
        mode="what_if",
        saved_confirmation=None,
        what_if_report=what_if_report,
        charts=charts,
        available_services=available_services,
        available_bed_ids=available_bed_ids,
        horizon=horizon,
        date_debut_iso=date_debut_iso,
        calendar_days=calendar_days,
        calendar_days_json=json.dumps(calendar_days, ensure_ascii=False),
        nb_patients=len(data_after["patients"]),
        nb_lits=len(data_after["lits"]),
        scenario_state_json=json.dumps(new_state, ensure_ascii=False),
        result_json=json.dumps(res_after, ensure_ascii=False, indent=2),
    )


def _parse_admission_and_discharge_dates(raw_entry_date: str | None, raw_stay: str | None) -> tuple[str, str, int | None, str, str]:
    """Calcule la date d'entrée (JJ/MM/AAAA et ISO), la durée optionnelle et la date de sortie estimée (JJ/MM/AAAA et ISO)."""
    entry_dt = datetime.now()
    if raw_entry_date and str(raw_entry_date).strip():
        try:
            entry_dt = datetime.strptime(str(raw_entry_date).strip(), "%Y-%m-%d")
        except ValueError:
            pass
    date_entree_fr = entry_dt.strftime("%d/%m/%Y")
    date_entree_iso = entry_dt.strftime("%Y-%m-%d")

    duree_jours: int | None = None
    if raw_stay is not None and str(raw_stay).strip() != "":
        try:
            parsed_days = int(float(str(raw_stay).strip()))
            if parsed_days >= 1:
                duree_jours = parsed_days
        except ValueError:
            duree_jours = None

    if duree_jours:
        out_dt = entry_dt + timedelta(days=duree_jours)
        date_sortie_fr = out_dt.strftime("%d/%m/%Y")
        date_sortie_iso = out_dt.strftime("%Y-%m-%d")
    else:
        date_sortie_fr = ""
        date_sortie_iso = ""
    return date_entree_fr, date_entree_iso, duree_jours, date_sortie_fr, date_sortie_iso


def _parse_patient_age(raw_age: str | int | None) -> int | None:
    if raw_age is None or str(raw_age).strip() == "":
        return None
    try:
        val = int(float(str(raw_age).strip()))
        return val if 0 <= val <= 120 else None
    except ValueError:
        return None


def _gender_label(code: str | None) -> str:
    c = str(code or "").strip().upper()
    if c == "F":
        return "Femme"
    if c == "M":
        return "Homme"
    return "Non précisé"


def _build_hospital_patients_registry(state: dict) -> list[dict]:
    """Construit la liste unifiée des patients (Affectés, En attente, Sortis) pour /m7/patients."""
    records: list[dict] = []

    # 1. Patients actuellement affectés dans un lit occupé
    for b in state.get("lits", []):
        if not b.get("occupied"):
            continue
        nom = str(b.get("occupant_nom") or "").strip()
        prenom = str(b.get("occupant_prenom") or "").strip()
        full_name = f"{prenom} {nom}".strip() if (nom or prenom) else str(b.get("occupant_name") or "Patient hospitalisé").strip()
        if not nom and full_name:
            nom = full_name
        pid = str(b.get("occupant_id") or "").strip() or f"LIT-{b['id']}"
        gender_code = str(b.get("occupied_gender") or "").strip().upper()
        records.append(
            {
                "id": pid,
                "nom": nom,
                "prenom": prenom,
                "nom_complet": full_name,
                "age": b.get("occupant_age"),
                "sexe": gender_code,
                "sexe_label": _gender_label(gender_code),
                "service": b.get("service", ""),
                "bloc": b.get("bloc", ""),
                "chambre": b.get("room_id", ""),
                "lit_id": b.get("id", ""),
                "date_entree": b.get("admission_date") or "",
                "date_entree_iso": b.get("admission_date_iso") or "",
                "duree_jours": b.get("stay_duration"),
                "date_sortie": b.get("expected_discharge_date") or "",
                "date_sortie_iso": b.get("expected_discharge_iso") or "",
                "etat": "affecte",
                "etat_label": "Affecté",
                "motif_attente": "",
            }
        )

    # 2. Patients en liste d'attente
    for wp in state.get("patients_attente_urgences", []):
        nom = str(wp.get("nom_famille") or wp.get("nom") or "").strip()
        prenom = str(wp.get("prenom") or "").strip()
        full_name = f"{prenom} {nom}".strip() if prenom and nom and not nom.lower().startswith(prenom.lower()) else (nom or prenom or str(wp.get("id", "")))
        gender_code = str(wp.get("gender") or wp.get("sexe") or "").strip().upper()
        records.append(
            {
                "id": str(wp.get("id") or ""),
                "nom": nom or full_name,
                "prenom": prenom,
                "nom_complet": full_name,
                "age": wp.get("age"),
                "sexe": gender_code,
                "sexe_label": _gender_label(gender_code),
                "service": wp.get("service", ""),
                "bloc": "",
                "chambre": "",
                "lit_id": "",
                "date_entree": wp.get("admission_date") or "",
                "date_entree_iso": wp.get("admission_date_iso") or "",
                "duree_jours": wp.get("stay_duration"),
                "date_sortie": wp.get("expected_discharge_date") or "",
                "date_sortie_iso": wp.get("expected_discharge_iso") or "",
                "etat": "en_attente",
                "etat_label": "En attente",
                "motif_attente": wp.get("motif_attente") or "",
            }
        )

    # 3. Patients planifiés (affectations programmées)
    for rp in state.get("reservations_lits", []):
        nom = str(rp.get("nom_famille") or rp.get("nom") or "").strip()
        prenom = str(rp.get("prenom") or "").strip()
        full_name = str(rp.get("nom") or f"{prenom} {nom}".strip() or rp.get("patient_id", "")).strip()
        gender_code = str(rp.get("sexe") or "").strip().upper()
        records.append(
            {
                "id": str(rp.get("patient_id") or rp.get("id") or ""),
                "res_id": str(rp.get("id") or ""),
                "nom": nom or full_name,
                "prenom": prenom,
                "nom_complet": full_name,
                "age": rp.get("age"),
                "sexe": gender_code,
                "sexe_label": _gender_label(gender_code),
                "service": rp.get("service", ""),
                "bloc": rp.get("bloc", ""),
                "chambre": rp.get("chambre", ""),
                "lit_id": rp.get("lit_id", ""),
                "date_entree": rp.get("date_debut") or "",
                "date_entree_iso": rp.get("date_debut_iso") or "",
                "duree_jours": rp.get("duree_jours"),
                "date_sortie": rp.get("date_fin") or "",
                "date_sortie_iso": rp.get("date_fin_iso") or "",
                "etat": "planifie",
                "etat_label": "Planifié",
                "motif_attente": "",
            }
        )

    # 4. Patients sortis
    for dp in state.get("patients_sortis", []):
        nom = str(dp.get("nom") or "").strip()
        prenom = str(dp.get("prenom") or "").strip()
        full_name = str(dp.get("nom_complet") or f"{prenom} {nom}".strip() or dp.get("id", "")).strip()
        gender_code = str(dp.get("sexe") or "").strip().upper()
        records.append(
            {
                "id": str(dp.get("id") or ""),
                "nom": nom or full_name,
                "prenom": prenom,
                "nom_complet": full_name,
                "age": dp.get("age"),
                "sexe": gender_code,
                "sexe_label": _gender_label(gender_code),
                "service": dp.get("service", ""),
                "bloc": dp.get("bloc", ""),
                "chambre": dp.get("chambre", ""),
                "lit_id": dp.get("lit_id", ""),
                "date_entree": dp.get("date_entree") or "",
                "date_entree_iso": dp.get("date_entree_iso") or "",
                "duree_jours": dp.get("duree_jours"),
                "date_sortie": dp.get("date_sortie") or "",
                "date_sortie_iso": dp.get("date_sortie_iso") or "",
                "etat": "sorti",
                "etat_label": "Sorti",
                "motif_attente": "",
            }
        )

    return records


@bp.route("/patients", methods=["GET"])
def page_patients_m7():
    """Page dédiée : Liste complète des patients (Affectés, En attente, Sortis) avec filtres, tri et actions."""
    state = load_saved_hospital()
    patients_list = _build_hospital_patients_registry(state)
    counts = {
        "total": len(patients_list),
        "affectes": sum(1 for p in patients_list if p["etat"] == "affecte"),
        "planifies": sum(1 for p in patients_list if p["etat"] == "planifie"),
        "en_attente": sum(1 for p in patients_list if p["etat"] == "en_attente"),
        "sortis": sum(1 for p in patients_list if p["etat"] == "sorti"),
    }
    return render_template(
        "m7_patients.html",
        saved_hospital=state,
        patients_list=patients_list,
        patients_json=json.dumps(patients_list, ensure_ascii=False),
        counts=counts,
        flash_success=request.args.get("msg"),
        error=request.args.get("err"),
    )


@bp.route("/patients/sortie", methods=["POST"])
def sortie_patient_m7():
    """Enregistre la sortie d'un patient hospitalisé, libère son lit et conserve sa date de sortie."""
    from flask import redirect, url_for

    state = load_saved_hospital()
    bed_id = (request.form.get("bed_id") or "").strip()
    target = next((b for b in state.get("lits", []) if b["id"] == bed_id and b.get("occupied")), None)
    if target is None:
        return redirect(url_for("m7.page_patients_m7", err=f"Aucun patient actif trouvé sur le lit {bed_id}."))

    now_dt = datetime.now()
    sortie_fr = now_dt.strftime("%d/%m/%Y")
    sortie_iso = now_dt.strftime("%Y-%m-%d")

    nom = str(target.get("occupant_nom") or "").strip()
    prenom = str(target.get("occupant_prenom") or "").strip()
    full_name = f"{prenom} {nom}".strip() if (nom or prenom) else str(target.get("occupant_name") or "Patient").strip()

    state.setdefault("patients_sortis", []).insert(
        0,
        {
            "id": str(target.get("occupant_id") or f"SORT-{bed_id}"),
            "nom": nom or full_name,
            "prenom": prenom,
            "nom_complet": full_name,
            "age": target.get("occupant_age"),
            "sexe": str(target.get("occupied_gender") or "").upper(),
            "service": target.get("service", ""),
            "bloc": target.get("bloc", ""),
            "chambre": target.get("room_id", ""),
            "lit_id": bed_id,
            "date_entree": target.get("admission_date") or "",
            "date_entree_iso": target.get("admission_date_iso") or "",
            "duree_jours": target.get("stay_duration"),
            "date_sortie": sortie_fr,
            "date_sortie_iso": sortie_iso,
        },
    )

    target["available"] = True
    target["occupied"] = False
    target["occupant_name"] = ""
    target["occupant_nom"] = ""
    target["occupant_prenom"] = ""
    target["occupant_age"] = None
    target["occupant_id"] = ""
    target["occupied_gender"] = ""
    target["occupied_isolation"] = False
    target["unavailable_days"] = ""
    target["admission_date"] = ""
    target["admission_date_iso"] = ""
    target["stay_duration"] = None
    target["expected_discharge_date"] = ""
    target["expected_discharge_iso"] = ""

    save_hospital_state(state)
    return redirect(
        url_for(
            "m7.page_patients_m7",
            msg=f"Sortie enregistrée pour {full_name} le {sortie_fr} — le lit {bed_id} est désormais disponible.",
        )
    )


@bp.route("/urgence", methods=["POST"])
def affecter_urgence_maintenant():
    """Affecte immédiatement en urgence un patient (ou le met en attente) avec synchronisation automatique de l'hôpital."""
    state = load_saved_hospital()
    saved_beds = copy.deepcopy(state.get("lits", []))

    patient_id = (request.form.get("urg_id") or "").strip() or f"URG-{len(state.get('historique_urgences', [])) + 1:02d}"
    nom_famille = (request.form.get("urg_nom") or "").strip()
    prenom = (request.form.get("urg_prenom") or "").strip()
    patient_name = f"{prenom} {nom_famille}".strip() if (nom_famille or prenom) else patient_id
    if not nom_famille:
        nom_famille = patient_name
    age = _parse_patient_age(request.form.get("urg_age"))
    service = (request.form.get("urg_service") or "cardiologie").strip()
    urgency = float(request.form.get("urg_urgency") or 10)
    gender = (request.form.get("urg_gender") or "mixte").strip()
    gender_code = gender.upper() if gender.upper() in ("F", "M") else ""
    isolation = _parse_bool(request.form.get("urg_isolation", "false"), "isolement")
    care_level = float(request.form.get("urg_care_level") or 2)
    date_entree_fr, date_entree_iso, duree_jours, date_sortie_fr, date_sortie_iso = _parse_admission_and_discharge_dates(
        request.form.get("urg_entry_date"),
        request.form.get("urg_stay"),
    )
    solver_stay = duree_jours if duree_jours else 1
    preferred_bed = (request.form.get("urg_preferred_bed") or "").strip()
    equipments = _parse_list(request.form.get("urg_equipment", ""), "équipements")
    urg_action = (request.form.get("urg_action") or "assign").strip().lower()

    if not saved_beds:
        if urg_action == "wait":
            waiting_entry = {
                "id": patient_id,
                "nom": patient_name,
                "nom_famille": nom_famille,
                "prenom": prenom,
                "age": age,
                "service": service,
                "urgency": urgency,
                "gender": gender,
                "isolation_required": isolation,
                "stay_duration": duree_jours,
                "admission_date": date_entree_fr,
                "admission_date_iso": date_entree_iso,
                "expected_discharge_date": date_sortie_fr,
                "expected_discharge_iso": date_sortie_iso,
                "arrival_day": 1,
                "max_wait": 0,
                "care_level": care_level,
                "daily_care_hours": 3,
                "required_equipment": equipments,
                "motif_attente": "Aucun lit disponible dans l'hôpital.",
                "horodatage": datetime.now().strftime("%d/%m/%Y %H:%M"),
                "origine": "Urgence immédiate",
            }
            queue = [p for p in state.get("patients_attente_urgences", []) if p.get("id") != patient_id]
            queue.insert(0, waiting_entry)
            state["patients_attente_urgences"] = queue
            save_hospital_state(state)
            return render_template(
                "m7_urgence_confirmation.html",
                assigned=False,
                hospital_name=state.get("nom_etablissement", ""),
                details={
                    "patient_id": patient_id,
                    "nom": nom_famille,
                    "prenom": prenom,
                    "nom_complet": patient_name,
                    "age": age,
                    "sexe": gender_code,
                    "sexe_label": _gender_label(gender_code),
                    "service": service,
                    "bloc": "",
                    "chambre": "",
                    "lit_id": "",
                    "isolement": isolation,
                    "date_entree": date_entree_fr,
                    "duree_jours": duree_jours,
                    "date_sortie_estimee": date_sortie_fr,
                    "motif_attente": waiting_entry["motif_attente"],
                },
            )
        preset = SCENARIO_PRESETS["normal"]
        return _render_m7_affectation_page(
            patients=preset["data"]["patients"],
            beds=preset["data"]["lits"],
            data_obj=preset["data"],
            capacities_text=json.dumps(preset["data"].get("capacite_chambres", {}), ensure_ascii=False),
            staff_text=json.dumps(preset["data"].get("capacite_soins", {}), ensure_ascii=False, indent=2),
            equipment_text=json.dumps(preset["data"].get("capacite_equipements", {}), ensure_ascii=False, indent=2),
            horizon=preset["horizon"],
            fermetures_text="",
            non_mixite=True,
            current_preset="normal",
            error="Aucun lit n'est configuré dans l'hôpital. Veuillez d'abord saisir manuellement ou importer les données de votre hôpital sur la page « Visualiser l'Hôpital ».",
            active_choice="urgence",
        )

    emergency_patient = {
        "id": patient_id,
        "nom": patient_name,
        "nom_famille": nom_famille,
        "prenom": prenom,
        "age": age,
        "service": service,
        "urgency": urgency,
        "gender": gender,
        "isolation_required": isolation,
        "stay_duration": solver_stay,
        "arrival_day": 1,
        "max_wait": 0,
        "care_level": care_level,
        "daily_care_hours": 3,
        "required_equipment": equipments,
        "preferred_bed": preferred_bed,
    }

    room_caps = {}
    reservations = state.get("reservations_lits", [])
    req_start_urg = _parse_iso_date(date_entree_iso)
    for b in saved_beds:
        r_id = b.get("room_id", b["id"])
        room_caps[r_id] = room_caps.get(r_id, 0) + 1
        if b.get("occupied") and b.get("occupied_gender") in ("F", "M"):
            for mate in saved_beds:
                if mate.get("room_id") == r_id and not mate.get("occupied"):
                    mate["allowed_gender"] = b["occupied_gender"]
        if req_start_urg is not None and reservations and b.get("available", True) and not b.get("occupied"):
            ok_period, _, _ = _evaluate_bed_for_period(
                bed=b,
                req_start=req_start_urg,
                req_duration=solver_stay,
                all_beds=saved_beds,
                reservations=reservations,
                service=service,
                care_level=int(care_level),
                isolation_required=isolation,
                required_equipment=equipments,
                gender=gender_code,
            )
            if not ok_period:
                b["available"] = False

    data = {
        "patients": [emergency_patient],
        "lits": saved_beds,
        "capacite_chambres": room_caps,
    }
    params = {
        "horizon_jours": solver_stay,
        "fermetures_lits": {},
        "non_mixite_chambres": True,
    }

    result = solve(data, params)
    assigned_bed_id = None if urg_action == "wait" else result["solution"]["affectations"].get(patient_id)

    assigned_bloc = ""
    assigned_room = ""
    motif_attente = ""

    if assigned_bed_id:
        state["patients_attente_urgences"] = [
            p for p in state.get("patients_attente_urgences", []) if p.get("id") != patient_id
        ]
        for b in state["lits"]:
            if b["id"] == assigned_bed_id:
                b["occupied"] = True
                b["available"] = True
                b["occupant_id"] = patient_id
                b["occupant_nom"] = nom_famille
                b["occupant_prenom"] = prenom
                b["occupant_age"] = age
                b["occupant_name"] = f"{patient_name} ({patient_id})"
                b["occupied_gender"] = gender_code
                b["occupied_isolation"] = isolation
                b["admission_date"] = date_entree_fr
                b["admission_date_iso"] = date_entree_iso
                b["stay_duration"] = duree_jours
                b["expected_discharge_date"] = date_sortie_fr
                b["expected_discharge_iso"] = date_sortie_iso
                assigned_bloc = b.get("bloc", "")
                assigned_room = b.get("room_id", b["id"])
                state.setdefault("historique_urgences", []).insert(
                    0,
                    {
                        "horodatage": datetime.now().strftime("%d/%m/%Y %H:%M"),
                        "patient_id": patient_id,
                        "nom": patient_name,
                        "nom_famille": nom_famille,
                        "prenom": prenom,
                        "age": age,
                        "sexe": gender_code,
                        "sexe_label": _gender_label(gender_code),
                        "service": service,
                        "urgence": int(urgency),
                        "lit_id": assigned_bed_id,
                        "bloc": assigned_bloc,
                        "chambre": assigned_room,
                        "date_entree": date_entree_fr,
                        "duree_jours": duree_jours,
                        "date_sortie_estimee": date_sortie_fr,
                    },
                )
                break
        save_hospital_state(state)
    else:
        motif_attente = (
            result.get("solution", {}).get("motifs_attente", {}).get(patient_id)
            or "Aucun lit compatible disponible immédiatement."
        )
        waiting_entry = {
            **emergency_patient,
            "stay_duration": duree_jours,
            "admission_date": date_entree_fr,
            "admission_date_iso": date_entree_iso,
            "expected_discharge_date": date_sortie_fr,
            "expected_discharge_iso": date_sortie_iso,
            "motif_attente": motif_attente,
            "horodatage": datetime.now().strftime("%d/%m/%Y %H:%M"),
            "origine": "Urgence immédiate",
        }
        queue = [
            p for p in state.get("patients_attente_urgences", []) if p.get("id") != patient_id
        ]
        queue.insert(0, waiting_entry)
        state["patients_attente_urgences"] = queue
        save_hospital_state(state)

    return render_template(
        "m7_urgence_confirmation.html",
        assigned=bool(assigned_bed_id),
        hospital_name=state.get("nom_etablissement", ""),
        details={
            "patient_id": patient_id,
            "nom": nom_famille,
            "prenom": prenom,
            "nom_complet": patient_name,
            "age": age,
            "sexe": gender_code,
            "sexe_label": _gender_label(gender_code),
            "service": service,
            "bloc": assigned_bloc,
            "chambre": assigned_room,
            "lit_id": assigned_bed_id or "",
            "isolement": isolation,
            "date_entree": date_entree_fr,
            "duree_jours": duree_jours,
            "date_sortie_estimee": date_sortie_fr,
            "motif_attente": motif_attente,
        },
    )


@bp.route("/api/hospital-state", methods=["GET"])
def api_hospital_state():
    """Retourne l'état synchronisé réel de l'hôpital sauvegardé et sa synthèse par service."""
    state = load_saved_hospital()
    if "patients_attente_urgences" not in state:
        state["patients_attente_urgences"] = copy.deepcopy(
            DEFAULT_SAVED_HOSPITAL["patients_attente_urgences"]
        )
    return jsonify(
        {
            "ok": True,
            "state": state,
            "summary": summarize_saved_hospital(state),
        }
    )


@bp.route("/api/optimize", methods=["POST"])
def api_optimize_live():
    """Exécute le moteur Gurobi M7 sur l'hôpital sauvegardé (ou un payload JSON) et renvoie le comparatif Avant/Après."""
    payload = request.get_json(silent=True) or {}
    state = load_saved_hospital()
    beds = copy.deepcopy(payload.get("lits") or state.get("lits", []))
    patients = copy.deepcopy(
        payload.get("patients")
        if payload.get("patients") is not None
        else state.get("patients_attente_urgences", [])
    )
    horizon = max(1, int(payload.get("horizon_jours", 5)))
    commit_changes = bool(payload.get("commit", False))

    total_beds = len(beds)
    occ_before = sum(1 for b in beds if b.get("occupied"))
    unavail_before = sum(1 for b in beds if not b.get("available") and not b.get("occupied"))
    avail_before = max(0, total_beds - occ_before - unavail_before)
    active_denom = max(1, total_beds - unavail_before)

    if not patients:
        return jsonify(
            {
                "ok": True,
                "empty_queue": True,
                "result": {
                    "statut": "optimal",
                    "objectif": 0.0,
                    "temps": 0.0,
                    "solution": {"affectations": {}, "liste_attente": [], "details_admissions": []},
                },
                "before_after": {
                    "before": {
                        "occupied_beds": occ_before,
                        "available_beds": avail_before,
                        "waiting_patients": 0,
                        "occupancy_rate_pct": round(100.0 * occ_before / active_denom, 1),
                    },
                    "after": {
                        "new_assignments": 0,
                        "day1_assignments": 0,
                        "occupied_beds": occ_before,
                        "available_beds": avail_before,
                        "waiting_patients": 0,
                        "occupancy_rate_pct": round(100.0 * occ_before / active_denom, 1),
                    },
                },
                "state": state,
                "summary": summarize_saved_hospital(state),
            }
        )

    room_caps = {}
    for b in beds:
        r_id = b.get("room_id", b["id"])
        room_caps[r_id] = room_caps.get(r_id, 0) + 1
        if b.get("occupied") and b.get("occupied_gender") in ("F", "M"):
            for mate in beds:
                if mate.get("room_id") == r_id and not mate.get("occupied"):
                    mate["allowed_gender"] = b["occupied_gender"]

    solve_data = {
        "patients": patients,
        "lits": beds,
        "capacite_chambres": payload.get("capacite_chambres") or room_caps,
        "capacite_soins": payload.get("capacite_soins") or {},
        "capacite_equipements": payload.get("capacite_equipements") or {},
    }
    solve_params = {
        "horizon_jours": horizon,
        "fermetures_lits": payload.get("fermetures_lits") or {},
        "non_mixite_chambres": bool(payload.get("non_mixite_chambres", True)),
    }

    result = solve(solve_data, solve_params)
    sol = result.get("solution") or {}
    assignments = sol.get("affectations") or {}
    adm_days = sol.get("dates_admission") or {}
    day1_new = sum(1 for pid, d in adm_days.items() if d == 1)
    occ_after = occ_before + len(assignments)
    avail_after = max(0, avail_before - len(assignments))

    if commit_changes and assignments:
        patient_by_id = {p["id"]: p for p in patients}
        for pid, bid in assignments.items():
            p_obj = patient_by_id.get(pid, {})
            for b in state["lits"]:
                if b["id"] == bid:
                    b["occupied"] = True
                    b["available"] = True
                    b["occupant_name"] = f"{p_obj.get('nom', pid)} ({pid})"
                    g = str(p_obj.get("gender", "")).upper()
                    b["occupied_gender"] = g if g in ("F", "M") else ""
                    b["occupied_isolation"] = bool(p_obj.get("isolation_required", False))
                    d_fr, d_iso, d_stay, d_out, d_out_iso = _parse_admission_and_discharge_dates(
                        p_obj.get("admission_date_iso"),
                        p_obj.get("stay_duration"),
                    )
                    b["occupant_id"] = pid
                    b["occupant_nom"] = p_obj.get("nom_famille") or p_obj.get("nom", pid)
                    b["occupant_prenom"] = p_obj.get("prenom", "")
                    b["occupant_age"] = p_obj.get("age")
                    b["admission_date"] = p_obj.get("admission_date") or d_fr
                    b["admission_date_iso"] = p_obj.get("admission_date_iso") or d_iso
                    b["stay_duration"] = d_stay
                    b["expected_discharge_date"] = p_obj.get("expected_discharge_date") or d_out
                    b["expected_discharge_iso"] = p_obj.get("expected_discharge_iso") or d_out_iso
                    break
        remaining_ids = set(sol.get("liste_attente") or [])
        state["patients_attente_urgences"] = [
            p for p in patients if p["id"] in remaining_ids
        ]
        save_hospital_state(state)

    before_after = {
        "before": {
            "occupied_beds": occ_before,
            "available_beds": avail_before,
            "waiting_patients": len(patients),
            "occupancy_rate_pct": round(100.0 * occ_before / active_denom, 1),
        },
        "after": {
            "new_assignments": len(assignments),
            "day1_assignments": day1_new,
            "occupied_beds": min(total_beds - unavail_before, occ_after),
            "available_beds": avail_after,
            "waiting_patients": len(sol.get("liste_attente") or []),
            "occupancy_rate_pct": round(
                100.0 * min(total_beds - unavail_before, occ_after) / active_denom, 1
            ),
        },
    }

    return jsonify(
        {
            "ok": True,
            "result": result,
            "before_after": before_after,
            "state": state,
            "summary": summarize_saved_hospital(state),
        }
    )


def _build_planning_calendar_days(horizon: int, start_date_iso: str | None = None) -> tuple[str, list[dict]]:
    """Construit la liste des jours calendaires (J1..JN) avec dates réelles pour le calendrier de planification."""
    from datetime import timedelta

    weekdays_fr = ("Lun", "Mar", "Mer", "Jeu", "Ven", "Sam", "Dim")
    base_dt = datetime.now()
    if start_date_iso and str(start_date_iso).strip():
        try:
            base_dt = datetime.strptime(str(start_date_iso).strip(), "%Y-%m-%d")
        except ValueError:
            base_dt = datetime.now()

    h = max(1, int(horizon or 1))
    days = []
    for idx in range(h):
        d_dt = base_dt + timedelta(days=idx)
        days.append(
            {
                "jour": idx + 1,
                "code": f"J{idx + 1}",
                "weekday": weekdays_fr[d_dt.weekday()],
                "date_short": d_dt.strftime("%d/%m"),
                "date_fr": d_dt.strftime("%d/%m/%Y"),
                "date_iso": d_dt.strftime("%Y-%m-%d"),
                "is_weekend": d_dt.weekday() >= 5,
            }
        )
    return base_dt.strftime("%Y-%m-%d"), days


@bp.route("/exemple.csv")
def telecharger_exemple_csv():
    """Fournit un fichier CSV modèle prêt à télécharger pour les utilisateurs."""
    csv_lines = [
        "type,id,service,urgency,gender,isolation_required,stay_duration,arrival_day,max_wait,care_level,daily_care_hours,required_equipment,hospital_id,room_id,isolation,equipment,available,occupied,cleaning_days,assignment_cost",
        "patient,P001,cardiologie,5,F,false,3,1,2,2,2,,,,,,,,,",
        "patient,P002,cardiologie,2,M,false,2,1,1,1,1,,,,,,,,,",
        "patient,P003,pneumologie,4,F,true,2,2,1,3,3,monitor,,,,,,,,",
        "lit,L001,cardiologie,,,,,,,,,,H001,R001,false,,2,true,false,0,10",
        "lit,L002,cardiologie,,,,,,,,,,H001,R002,false,,2,true,false,0,8",
        "lit,L003,pneumologie,,,,,,,,,,H002,R003,true,monitor,3,true,false,0,7",
    ]
    return Response(
        "\n".join(csv_lines) + "\n",
        mimetype="text/csv; charset=utf-8",
        headers={"Content-Disposition": "attachment; filename=modele_planification_lits_patients.csv"},
    )


@bp.route("/exemple.json")
def telecharger_exemple_json():
    """Fournit un fichier JSON modèle prêt à télécharger pour la planification générale."""
    sample = {
        "patients": [
            {
                "id": "PAT-01",
                "nom": "Karim Benali",
                "service": "cardiologie",
                "urgency": 7,
                "gender": "M",
                "isolation_required": False,
                "stay_duration": 3,
                "arrival_day": 1,
                "max_wait": 1,
                "care_level": 2,
                "required_equipment": ["monitor"],
            },
            {
                "id": "PAT-02",
                "nom": "Sara Amrani",
                "service": "cardiologie",
                "urgency": 5,
                "gender": "F",
                "isolation_required": False,
                "stay_duration": 2,
                "arrival_day": 2,
                "max_wait": 2,
                "care_level": 1,
                "required_equipment": [],
            },
            {
                "id": "PAT-03",
                "nom": "Nadia Idrissi",
                "service": "pneumologie",
                "urgency": 8,
                "gender": "F",
                "isolation_required": True,
                "stay_duration": 4,
                "arrival_day": 1,
                "max_wait": 1,
                "care_level": 3,
                "required_equipment": ["monitor", "oxygen"],
            },
        ],
        "lits": [
            {
                "id": "L-01",
                "hospital_id": "H001",
                "service": "cardiologie",
                "room_id": "CH-101",
                "isolation": False,
                "equipment": ["monitor"],
                "care_level": 2,
                "available": True,
                "occupied": False,
                "cleaning_days": 0,
                "assignment_cost": 10,
            },
            {
                "id": "L-02",
                "hospital_id": "H001",
                "service": "cardiologie",
                "room_id": "CH-102",
                "isolation": False,
                "equipment": [],
                "care_level": 2,
                "available": True,
                "occupied": False,
                "cleaning_days": 0,
                "assignment_cost": 8,
            },
            {
                "id": "L-03",
                "hospital_id": "H001",
                "service": "pneumologie",
                "room_id": "CH-201",
                "isolation": True,
                "equipment": ["monitor", "oxygen"],
                "care_level": 3,
                "available": True,
                "occupied": False,
                "cleaning_days": 0,
                "assignment_cost": 12,
            },
        ],
    }
    return Response(
        json.dumps(sample, ensure_ascii=False, indent=2) + "\n",
        mimetype="application/json; charset=utf-8",
        headers={"Content-Disposition": "attachment; filename=modele_planification_lits_patients.json"},
    )


@bp.route("/resultats", methods=["GET", "POST"])
def resultats_m7():
    """Traite une saisie et affiche la solution sur une page dédiée."""
    if request.method == "GET":
        from flask import redirect, url_for

        return redirect(url_for("m7.page_m7"))

    mode = request.form.get("mode", "manual")
    try:
        if mode == "manual":
            data, params, _, _ = _simple_form_data()
        elif mode == "upload":
            upload = request.files.get("data_file")
            if upload is None or not upload.filename:
                raise ValueError("Sélectionnez un fichier CSV ou JSON.")
            content = upload.read().decode("utf-8-sig")
            extension = upload.filename.rsplit(".", 1)[-1].lower()
            if extension == "json":
                data = _validate_json_data(json.loads(content))
            elif extension == "csv":
                data = _csv_data(content)
            else:
                raise ValueError("Formats acceptés : CSV ou JSON.")
            horizon_up = _validate_general_planning_inputs(
                request.form.get("horizon_jours", "7"),
                data.get("patients", []),
                data.get("lits", data.get("beds", [])),
            )
            params = {
                "horizon_jours": horizon_up,
                "fermetures_lits": _parse_closures(
                    request.form.get("fermetures_lits", "")
                ),
                "capacite_soins": _extend_daily_quotas_to_horizon(
                    data.get("capacite_soins", {}), horizon_up
                ),
                "capacite_equipements": _extend_daily_quotas_to_horizon(
                    data.get("capacite_equipements", {}), horizon_up
                ),
            }
        else:
            raise ValueError("Méthode d'entrée inconnue.")

        result = solve(data, params)
        if params.get("fermetures_lits") and result["statut"] == "optimal":
            reference = solve(
                data,
                {
                    "horizon_jours": params["horizon_jours"],
                    "fermetures_lits": {},
                    "capacite_soins": params.get("capacite_soins", data.get("capacite_soins", {})),
                    "capacite_equipements": params.get("capacite_equipements", data.get("capacite_equipements", {})),
                    "non_mixite_chambres": params.get("non_mixite_chambres", True),
                },
            )
            if reference["statut"] == "optimal":
                result["comparaison_scenario"] = {
                    "patients_admis_avant": reference["solution"]["patients_affectes"],
                    "patients_admis_apres": result["solution"]["patients_affectes"],
                    "attente_avant": len(reference["solution"]["liste_attente"]),
                    "attente_apres": len(result["solution"]["liste_attente"]),
                    "cout_avant": reference["objectif"],
                    "cout_apres": result["objectif"],
                }
    except (JSONDecodeError, UnicodeDecodeError, csv.Error, ValueError, TypeError, KeyError) as exc:
        (
            rec_patients,
            rec_beds,
            cap_chambres,
            cap_soins,
            cap_eq,
            fermetures_str,
            non_mixite,
        ) = _recover_form_state_on_error()
        error = f"Impossible de résoudre les données : {exc}"
        return _render_m7_affectation_page(
            patients=rec_patients,
            beds=rec_beds,
            data_obj=EXAMPLE_DATA,
            capacities_text=cap_chambres,
            staff_text=cap_soins,
            equipment_text=cap_eq,
            horizon=request.form.get("horizon_jours", "5"),
            fermetures_text=fermetures_str,
            non_mixite=non_mixite,
            current_preset="custom",
            error=error,
            active_tab=mode,
            active_choice="planification",
        )

    date_debut_iso, calendar_days = _build_planning_calendar_days(
        params["horizon_jours"],
        request.form.get("date_debut_planification"),
    )
    scenario_state = {
        "data": data,
        "horizon": params["horizon_jours"],
        "date_debut": date_debut_iso,
        "fermetures_lits": params.get("fermetures_lits", {}),
        "non_mixite_chambres": params.get("non_mixite_chambres", True),
        "preset": request.form.get("active_preset", "custom"),
    }

    # Si demandé par le formulaire de la Page 2, enregistrer les patients non affectés dans la file d'attente de l'hôpital
    waiting_recorded_notice = None
    sync_waiting = _parse_bool(request.form.get("sync_waiting_hospital", "false"), "sync_waiting")
    waiting_details = result.get("solution", {}).get("details_attente") or []
    if sync_waiting and waiting_details:
        state = load_saved_hospital()
        patient_by_id = {str(p.get("id")): p for p in data.get("patients", [])}
        queue = list(state.get("patients_attente_urgences", []))
        added_count = 0
        for w in waiting_details:
            pid = w["patient_id"]
            src_p = patient_by_id.get(pid, {})
            entry = {
                "id": pid,
                "nom": src_p.get("nom", src_p.get("name", pid)),
                "service": w["service"],
                "urgency": w["urgence"],
                "gender": src_p.get("gender", src_p.get("sexe", "mixte")),
                "isolation_required": w["isolement"],
                "stay_duration": w["duree_sejour"],
                "arrival_day": w["jour_arrivee"],
                "max_wait": w["attente_max"],
                "care_level": src_p.get("care_level", src_p.get("niveau_soins", 2)),
                "daily_care_hours": src_p.get("daily_care_hours", 2),
                "required_equipment": w["equipements"],
                "motif_attente": w["raison"],
                "horodatage": datetime.now().strftime("%d/%m %H:%M"),
                "origine": "Planification",
            }
            queue = [p for p in queue if p.get("id") != pid]
            queue.insert(0, entry)
            added_count += 1
        state["patients_attente_urgences"] = queue
        save_hospital_state(state)
        waiting_recorded_notice = (
            f"{added_count} patient(s) non affecté(s) ont été ajoutés automatiquement à la liste d'attente de l'hôpital (visible en Page 1)."
        )

    charts = _build_plotly_charts(result, params["horizon_jours"])
    available_services = sorted({b["service"] for b in data["lits"]})
    available_bed_ids = [b["id"] for b in data["lits"] if b.get("available", True) and not b.get("occupied", False)]

    return render_template(
        "m7_resultats.html",
        result=result,
        mode=mode,
        saved_confirmation=None,
        waiting_recorded_notice=waiting_recorded_notice,
        what_if_report=None,
        charts=charts,
        available_services=available_services,
        available_bed_ids=available_bed_ids,
        horizon=params["horizon_jours"],
        date_debut_iso=date_debut_iso,
        calendar_days=calendar_days,
        calendar_days_json=json.dumps(calendar_days, ensure_ascii=False),
        nb_patients=len(data["patients"]),
        nb_lits=len(data["lits"]),
        scenario_state_json=json.dumps(scenario_state, ensure_ascii=False),
        result_json=json.dumps(result, ensure_ascii=False, indent=2),
    )


# ==============================================================================
# CALENDRIER ANNUEL DE L'HÔPITAL & AFFECTATION PROGRAMMÉE
# ==============================================================================

MONTHS_FR = (
    "Janvier",
    "Février",
    "Mars",
    "Avril",
    "Mai",
    "Juin",
    "Juillet",
    "Août",
    "Septembre",
    "Octobre",
    "Novembre",
    "Décembre",
)


def _bed_cleaning_days(bed: dict) -> int:
    """Retourne le nombre de jours de nettoyage d'un lit (uniquement pour les lits d'isolement, généralement 1)."""
    if not bed.get("isolation"):
        return 0
    raw = bed.get("cleaning_days")
    if raw is None or str(raw).strip() == "":
        return 1
    try:
        return max(0, int(float(raw)))
    except (ValueError, TypeError):
        return 1


def _parse_iso_date(raw: str | None):
    if not raw or not str(raw).strip():
        return None
    try:
        return datetime.strptime(str(raw).strip()[:10], "%Y-%m-%d").date()
    except ValueError:
        return None


def _get_bed_calendar_events(bed: dict, reservations: list[dict]) -> list[dict]:
    """Construit tous les intervalles d'occupation et de nettoyage (isolement) pour un lit donné."""
    from datetime import timedelta

    events: list[dict] = []
    clean_days = _bed_cleaning_days(bed)
    today = datetime.now().date()

    # 1. Hospitalisation active en cours
    if bed.get("occupied"):
        start_d = _parse_iso_date(bed.get("admission_date_iso")) or today
        end_d = _parse_iso_date(bed.get("expected_discharge_iso"))
        if end_d is None:
            stay_len = int(bed.get("stay_duration") or 3)
            end_d = start_d + timedelta(days=max(1, stay_len))
        if end_d <= start_d:
            end_d = start_d + timedelta(days=1)

        nom = str(bed.get("occupant_nom") or "").strip()
        prenom = str(bed.get("occupant_prenom") or "").strip()
        label = f"{prenom} {nom}".strip() if (nom or prenom) else str(bed.get("occupant_name") or "Occupé").strip()
        short_lbl = nom or label
        pid = str(bed.get("occupant_id") or "").strip()
        is_iso = bool(bed.get("occupied_isolation"))
        events.append(
            {
                "kind": "isolated" if is_iso else "active",
                "start": start_d,
                "end": end_d,
                "label": short_lbl,
                "detail": f"{label} ({pid or 'Actif'}) · du {start_d.strftime('%d/%m/%Y')} au {end_d.strftime('%d/%m/%Y')}",
                "gender": str(bed.get("occupied_gender") or "").upper(),
                "isolation": is_iso,
                "res_id": "",
            }
        )
        if clean_days > 0:
            clean_end = end_d + timedelta(days=clean_days)
            events.append(
                {
                    "kind": "cleaning",
                    "start": end_d,
                    "end": clean_end,
                    "label": "Nettoyage",
                    "detail": f"Nettoyage isolement ({clean_days} j) après {label} · {end_d.strftime('%d/%m/%Y')}",
                    "gender": "",
                    "isolation": False,
                    "res_id": "",
                }
            )

    # 2. Affectations programmées (réservations futures / planifiées)
    for res in reservations:
        if res.get("lit_id") != bed["id"]:
            continue
        start_d = _parse_iso_date(res.get("date_debut_iso"))
        if start_d is None:
            continue
        end_d = _parse_iso_date(res.get("date_fin_iso"))
        if end_d is None:
            dur = max(1, int(res.get("duree_jours") or 1))
            end_d = start_d + timedelta(days=dur)
        if end_d <= start_d:
            end_d = start_d + timedelta(days=1)

        label = str(res.get("nom") or res.get("patient_id") or "Programmé").strip()
        short_lbl = str(res.get("nom_famille") or label).strip()
        is_iso = bool(res.get("isolement"))
        events.append(
            {
                "kind": "isolated" if is_iso else "scheduled",
                "start": start_d,
                "end": end_d,
                "label": short_lbl,
                "detail": f"Programmé : {label} ({res.get('patient_id', '')}) · du {start_d.strftime('%d/%m/%Y')} au {end_d.strftime('%d/%m/%Y')}",
                "gender": str(res.get("sexe") or "").upper(),
                "isolation": is_iso,
                "res_id": str(res.get("id") or ""),
            }
        )
        res_clean = int(res.get("jours_nettoyage")) if res.get("jours_nettoyage") is not None else clean_days
        if bed.get("isolation") and res_clean > 0:
            clean_end = end_d + timedelta(days=res_clean)
            events.append(
                {
                    "kind": "cleaning",
                    "start": end_d,
                    "end": clean_end,
                    "label": "Nettoyage",
                    "detail": f"Nettoyage isolement ({res_clean} j) après {label} · {end_d.strftime('%d/%m/%Y')}",
                    "gender": "",
                    "isolation": False,
                    "res_id": str(res.get("id") or ""),
                }
            )

    return events


def _evaluate_bed_for_period(
    bed: dict,
    req_start,
    req_duration: int,
    all_beds: list[dict],
    reservations: list[dict],
    service: str,
    care_level: int,
    isolation_required: bool,
    required_equipment: list[str],
    gender: str,
) -> tuple[bool, str, int]:
    """Vérifie si un lit est cliniquement compatible et disponible sur [req_start, req_start + req_duration + nettoyage)."""
    from datetime import timedelta

    clean_days = _bed_cleaning_days(bed)
    req_end = req_start + timedelta(days=max(1, req_duration))
    req_end_with_clean = req_end + timedelta(days=clean_days)

    if not bed.get("available", True):
        return False, "Lit en maintenance / indisponible", clean_days
    if str(bed.get("service", "")).strip().lower() != service.strip().lower():
        return False, f"Service différent ({bed.get('service', '')})", clean_days
    if isolation_required and not bed.get("isolation", False):
        return False, "Chambre non isolée", clean_days
    if float(bed.get("care_level") or 1) < float(care_level):
        return False, f"Niveau de soins insuffisant (niv. {int(bed.get('care_level') or 1)} < {care_level})", clean_days

    bed_eq = {str(e).strip().lower() for e in (bed.get("equipment") or []) if str(e).strip()}
    missing_eq = [e for e in required_equipment if e.lower() not in bed_eq]
    if missing_eq:
        return False, f"Équipement(s) manquant(s) : {', '.join(missing_eq)}", clean_days

    # Vérifier conflits d'intervalles (séjour + nettoyage) sur ce lit
    events = _get_bed_calendar_events(bed, reservations)
    for ev in events:
        if req_start < ev["end"] and ev["start"] < req_end_with_clean:
            if ev["kind"] == "cleaning":
                return False, f"Jour de nettoyage isolement le {ev['start'].strftime('%d/%m/%Y')}", clean_days
            return (
                False,
                f"Occupé / réservé par {ev['label']} du {ev['start'].strftime('%d/%m/%Y')} au {ev['end'].strftime('%d/%m/%Y')}",
                clean_days,
            )

    # Vérifier la non-mixité et l'isolement dans la même chambre sur [req_start, req_end)
    room_id = bed.get("room_id") or bed["id"]
    for mate in all_beds:
        if mate["id"] == bed["id"] or (mate.get("room_id") or mate["id"]) != room_id:
            continue
        for mev in _get_bed_calendar_events(mate, reservations):
            if mev["kind"] == "cleaning":
                continue
            if req_start < mev["end"] and mev["start"] < req_end:
                if isolation_required or mev["isolation"]:
                    return False, f"Chambre {room_id} partagée avec un séjour incompatible sur cette période", clean_days
                if gender in ("F", "M") and mev["gender"] in ("F", "M") and mev["gender"] != gender:
                    return False, f"Non-mixité chambre {room_id} ({mev['label']} présent du {mev['start'].strftime('%d/%m')} au {mev['end'].strftime('%d/%m')})", clean_days

    return True, "Disponible sur toute la période", clean_days


@bp.route("/calendrier", methods=["GET"])
def page_calendrier_hopital_m7():
    """Page dédiée : Calendrier annuel de l'hôpital (12 mois) affichant l'occupation et le nettoyage de chaque lit."""
    import calendar
    from datetime import date, timedelta

    state = load_saved_hospital()
    now = datetime.now()
    try:
        year = int(request.args.get("annee") or now.year)
        year = max(2020, min(2040, year))
    except ValueError:
        year = now.year
    try:
        month = int(request.args.get("mois") or now.month)
        month = max(1, min(12, month))
    except ValueError:
        month = now.month

    lits = state.get("lits", [])
    reservations = state.get("reservations_lits", [])
    weekdays_fr = ("Lun", "Mar", "Mer", "Jeu", "Ven", "Sam", "Dim")
    today_date = now.date()

    # Pré-calculer les événements de chaque lit une seule fois
    bed_events_map = {b["id"]: _get_bed_calendar_events(b, reservations) for b in lits}

    # Construire le résumé des 12 mois de l'année
    months_nav = []
    for m_idx in range(1, 13):
        _, m_days = calendar.monthrange(year, m_idx)
        m_start = date(year, m_idx, 1)
        m_end = m_start + timedelta(days=m_days)
        stays_count = 0
        for evs in bed_events_map.values():
            for ev in evs:
                if ev["kind"] != "cleaning" and ev["start"] < m_end and ev["end"] > m_start:
                    stays_count += 1
        months_nav.append(
            {
                "num": m_idx,
                "nom": MONTHS_FR[m_idx - 1],
                "short": MONTHS_FR[m_idx - 1][:3],
                "stays_count": stays_count,
                "active": m_idx == month,
            }
        )

    # Jours du mois sélectionné
    _, num_days = calendar.monthrange(year, month)
    month_days = []
    for d_num in range(1, num_days + 1):
        d_obj = date(year, month, d_num)
        month_days.append(
            {
                "day": d_num,
                "date_obj": d_obj,
                "date_iso": d_obj.strftime("%Y-%m-%d"),
                "date_short": d_obj.strftime("%d/%m"),
                "weekday": weekdays_fr[d_obj.weekday()],
                "is_weekend": d_obj.weekday() >= 5,
                "is_today": d_obj == today_date,
            }
        )

    # Matrice Lits × Jours du mois
    calendar_rows = []
    for bed in lits:
        evs = bed_events_map.get(bed["id"], [])
        clean_days = _bed_cleaning_days(bed)
        cells = []
        for dm in month_days:
            d_obj = dm["date_obj"]
            if not bed.get("available", True):
                cells.append(
                    {
                        "state": "closed",
                        "label": "Maint.",
                        "detail": f"Lit {bed['id']} en maintenance",
                        "res_id": "",
                    }
                )
                continue
            matched = None
            for ev in evs:
                if ev["start"] <= d_obj < ev["end"]:
                    matched = ev
                    if ev["kind"] != "cleaning":
                        break
            if matched:
                cells.append(
                    {
                        "state": matched["kind"],
                        "label": matched["label"],
                        "detail": matched["detail"],
                        "res_id": matched.get("res_id", ""),
                    }
                )
            else:
                cells.append(
                    {
                        "state": "free",
                        "label": "Libre",
                        "detail": f"Lit {bed['id']} disponible le {d_obj.strftime('%d/%m/%Y')}",
                        "res_id": "",
                    }
                )
        calendar_rows.append(
            {
                "lit_id": bed["id"],
                "bloc": bed.get("bloc", ""),
                "service": bed.get("service", ""),
                "chambre": bed.get("room_id", bed["id"]),
                "care_level": int(bed.get("care_level") or 1),
                "isolation": bool(bed.get("isolation")),
                "cleaning_days": clean_days,
                "cells": cells,
            }
        )

    services_list = sorted({b.get("service", "") for b in lits if b.get("service")})
    blocs_list = sorted({b.get("bloc", "") for b in lits if b.get("bloc")})

    return render_template(
        "m7_calendrier.html",
        saved_hospital=state,
        year=year,
        month=month,
        month_name=MONTHS_FR[month - 1],
        months_nav=months_nav,
        month_days=month_days,
        calendar_rows=calendar_rows,
        reservations=reservations,
        services_list=services_list,
        blocs_list=blocs_list,
        flash_success=request.args.get("msg"),
        error=request.args.get("err"),
    )


@bp.route("/api/lits-disponibles-periode", methods=["POST"])
def api_lits_disponibles_periode():
    """Vérifie la disponibilité et compatibilité de chaque lit de l'hôpital sur une période [date_debut, date_debut + duree)."""
    from datetime import timedelta

    payload = request.get_json(silent=True) or {}
    state = load_saved_hospital()
    lits = state.get("lits", [])
    reservations = state.get("reservations_lits", [])

    service = str(payload.get("service") or "").strip().lower()
    care_level = int(float(payload.get("care_level") or 1))
    isolation_req = _parse_bool(payload.get("isolation_required", False), "isolement")
    req_eq = _split_multi_items(payload.get("required_equipment", []))
    gender = str(payload.get("gender") or "").strip().upper()
    req_start = _parse_iso_date(payload.get("date_debut"))
    try:
        req_duration = max(1, min(90, int(payload.get("duree_jours") or 1)))
    except (ValueError, TypeError):
        req_duration = 1

    if req_start is None:
        return jsonify({"ok": False, "error": "Veuillez saisir une date d'entrée valide."}), 400
    if not service:
        return jsonify({"ok": False, "error": "Veuillez sélectionner un service médical."}), 400

    req_end = req_start + timedelta(days=req_duration)
    available_beds = []
    unavailable_beds = []

    for bed in lits:
        if str(bed.get("service", "")).strip().lower() != service:
            continue
        ok, reason, clean_days = _evaluate_bed_for_period(
            bed=bed,
            req_start=req_start,
            req_duration=req_duration,
            all_beds=lits,
            reservations=reservations,
            service=service,
            care_level=care_level,
            isolation_required=isolation_req,
            required_equipment=req_eq,
            gender=gender,
        )
        bed_info = {
            "id": bed["id"],
            "bloc": bed.get("bloc", ""),
            "service": bed.get("service", ""),
            "room_id": bed.get("room_id", bed["id"]),
            "care_level": int(bed.get("care_level") or 1),
            "isolation": bool(bed.get("isolation")),
            "cleaning_days": clean_days,
            "equipment": bed.get("equipment") or [],
            "assignment_cost": float(bed.get("assignment_cost") or 10),
            "reason": reason,
            "date_fin_nettoyage": (req_end + timedelta(days=clean_days)).strftime("%d/%m/%Y"),
        }
        if ok:
            available_beds.append(bed_info)
        else:
            unavailable_beds.append(bed_info)

    # Trier les lits disponibles : préférer non-isolement si non requis, puis coût croissant
    available_beds.sort(
        key=lambda b: (
            0 if (bool(b["isolation"]) == isolation_req) else 1,
            b["care_level"] - care_level,
            b["assignment_cost"],
            b["id"],
        )
    )

    return jsonify(
        {
            "ok": True,
            "periode": {
                "date_debut": req_start.strftime("%d/%m/%Y"),
                "date_fin": req_end.strftime("%d/%m/%Y"),
                "duree_jours": req_duration,
            },
            "available": available_beds,
            "unavailable": unavailable_beds,
        }
    )


@bp.route("/affectation-programmee", methods=["GET", "POST"])
def page_affectation_programmee_m7():
    """Page dédiée : Affectation programmée sur une date et une durée choisies."""
    from datetime import timedelta
    from flask import redirect, url_for

    state = load_saved_hospital()
    lits = state.get("lits", [])
    reservations = state.get("reservations_lits", [])

    if request.method == "POST":
        patient_id = (request.form.get("prg_id") or "").strip() or f"PRG-{len(reservations) + 1:02d}"
        nom_famille = (request.form.get("prg_nom") or "").strip()
        prenom = (request.form.get("prg_prenom") or "").strip()
        full_name = f"{prenom} {nom_famille}".strip() or patient_id
        age = _parse_patient_age(request.form.get("prg_age"))
        gender = (request.form.get("prg_gender") or "F").strip().upper()
        service = (request.form.get("prg_service") or "").strip().lower()
        care_level = int(float(request.form.get("prg_care_level") or 2))
        isolation_req = _parse_bool(request.form.get("prg_isolation", "false"), "isolement")
        req_eq = _split_multi_items(request.form.get("prg_equipment", ""))
        chosen_bed_id = (request.form.get("prg_bed_id") or "").strip()
        req_start = _parse_iso_date(request.form.get("prg_start_date"))
        try:
            req_duration = max(1, min(90, int(request.form.get("prg_duration") or 1)))
        except (ValueError, TypeError):
            req_duration = 1

        if req_start is None:
            return redirect(url_for("m7.page_affectation_m7", choix="programmee", err="Date d'entrée invalide."))
        bed = next((b for b in lits if b["id"] == chosen_bed_id), None)
        if bed is None:
            return redirect(url_for("m7.page_affectation_m7", choix="programmee", err="Veuillez sélectionner un lit disponible."))

        ok, reason, clean_days = _evaluate_bed_for_period(
            bed=bed,
            req_start=req_start,
            req_duration=req_duration,
            all_beds=lits,
            reservations=reservations,
            service=service or bed.get("service", ""),
            care_level=care_level,
            isolation_required=isolation_req,
            required_equipment=req_eq,
            gender=gender,
        )
        if not ok:
            return redirect(url_for("m7.page_affectation_m7", choix="programmee", err=f"Lit {chosen_bed_id} non disponible : {reason}"))

        req_end = req_start + timedelta(days=req_duration)
        end_with_clean = req_end + timedelta(days=clean_days)
        res_id = f"RES-{len(reservations) + 1:02d}-{int(datetime.now().timestamp()) % 10000}"

        new_res = {
            "id": res_id,
            "patient_id": patient_id,
            "nom_famille": nom_famille or full_name,
            "prenom": prenom,
            "nom": full_name,
            "age": age,
            "sexe": gender if gender in ("F", "M") else "",
            "service": bed.get("service", service),
            "bloc": bed.get("bloc", ""),
            "chambre": bed.get("room_id", bed["id"]),
            "lit_id": bed["id"],
            "isolement": isolation_req,
            "niveau_soins": care_level,
            "equipements": req_eq,
            "date_debut": req_start.strftime("%d/%m/%Y"),
            "date_debut_iso": req_start.strftime("%Y-%m-%d"),
            "duree_jours": req_duration,
            "date_fin": req_end.strftime("%d/%m/%Y"),
            "date_fin_iso": req_end.strftime("%Y-%m-%d"),
            "jours_nettoyage": clean_days,
            "date_fin_nettoyage_iso": end_with_clean.strftime("%Y-%m-%d"),
            "horodatage": datetime.now().strftime("%d/%m/%Y %H:%M"),
        }
        state.setdefault("reservations_lits", []).insert(0, new_res)
        save_hospital_state(state)

        clean_note = f" (+ {clean_days} j nettoyage isolement)" if clean_days > 0 else ""
        return redirect(
            url_for(
                "m7.page_affectation_m7",
                choix="programmee",
                msg=f"Affectation programmée enregistrée : {full_name} sur le lit {bed['id']} du {new_res['date_debut']} au {new_res['date_fin']}{clean_note}.",
            )
        )

    redirect_kwargs = {"choix": "programmee"}
    if request.args.get("msg"):
        redirect_kwargs["msg"] = request.args.get("msg")
    if request.args.get("err"):
        redirect_kwargs["err"] = request.args.get("err")
    return redirect(url_for("m7.page_affectation_m7", **redirect_kwargs))


@bp.route("/affectation-programmee/annuler", methods=["POST"])
def annuler_affectation_programmee_m7():
    """Annule une affectation programmée et libère la période dans le calendrier de l'hôpital."""
    from flask import redirect, url_for

    state = load_saved_hospital()
    res_id = (request.form.get("res_id") or "").strip()
    next_page = (request.form.get("next") or "programmee").strip()
    before = len(state.get("reservations_lits", []))
    state["reservations_lits"] = [r for r in state.get("reservations_lits", []) if r.get("id") != res_id]
    if len(state["reservations_lits"]) < before:
        save_hospital_state(state)
        msg = "Affectation programmée annulée avec succès."
    else:
        msg = "Affectation introuvable."
    if next_page == "calendrier":
        return redirect(url_for("m7.page_calendrier_hopital_m7", msg=msg))
    if next_page == "patients":
        return redirect(url_for("m7.page_patients_m7", msg=msg))
    return redirect(url_for("m7.page_affectation_m7", choix="programmee", msg=msg))
