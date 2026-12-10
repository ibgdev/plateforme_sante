"""Routes Flask du module M6 : planning du personnel."""

import csv
import copy
import errno
import hashlib
import json
import math
import os
import re
import time
from pathlib import Path
from contextlib import contextmanager
from datetime import datetime, timezone
from uuid import uuid4

from flask import Blueprint, redirect, render_template, request, url_for

from modules.m6_personnel import COUTS_PAR_DEFAUT, HEURES_PAR_DEFAUT, SERVICES, solve

if os.name == "nt":
    import msvcrt
else:
    import fcntl

bp = Blueprint("m6", __name__, url_prefix="/m6")
LIBELLES_SERVICES = {"matin": "Matin", "soir": "Soir", "nuit": "Nuit"}
JOURS = ("Lundi", "Mardi", "Mercredi", "Jeudi", "Vendredi", "Samedi", "Dimanche")
PERSONNEL_CSV = Path(__file__).resolve().parents[1] / "data" / "personnel_m6.csv"
COLONNES_PERSONNEL = ("id", "nom", "prenom", "contrat", "max_jours_semaine", "max_heures_semaine")
EXCHANGE_STORE = PERSONNEL_CSV.with_name("m6_exchange_store.json")


def _libelle_personnel(personne):
    """Libellé visuel du personnel ; l'identifiant reste la clé technique."""
    identifiant = str(personne.get("id", "")).strip()
    nom_complet = " ".join(str(personne.get(cle, "")).strip() for cle in ("prenom", "nom")).strip().title()
    return f"{identifiant} – {nom_complet}" if nom_complet else identifiant


def _libelliser_ids(message, personnel):
    """Remplace les IDs affichés dans une erreur par leur libellé lisible."""
    for personne in sorted(personnel, key=lambda p: len(str(p.get("id", ""))), reverse=True):
        identifiant = str(personne.get("id", ""))
        if identifiant:
            message = re.sub(rf"(?<![\w]){re.escape(identifiant)}(?![\w])",
                             _libelle_personnel(personne), message)
    return message


def _charger_personnel():
    """Lit le registre commun sans créer d'enregistrements fictifs."""
    if not PERSONNEL_CSV.exists():
        raise FileNotFoundError("Le fichier data/personnel_m6.csv est absent.")
    with PERSONNEL_CSV.open(encoding="utf-8-sig", newline="") as fichier:
        sample = fichier.read(4096)
        fichier.seek(0)
        try:
            dialecte = csv.Sniffer().sniff(sample, delimiters=",;\t") if sample else csv.excel
        except csv.Error:
            dialecte = csv.excel
        lecteur = csv.DictReader(fichier, dialect=dialecte)
        champs = [champ.strip().casefold() for champ in (lecteur.fieldnames or []) if champ]
        if not set(COLONNES_PERSONNEL).issubset(champs):
            raise ValueError("Le registre CSV doit contenir id, nom, prenom, contrat, max_jours_semaine et max_heures_semaine.")
        lignes = list(lecteur)
    resultat = []
    for ligne in lignes:
        ligne = {str(k).strip().casefold(): (v or "").strip() for k, v in ligne.items() if k}
        identifiant = ligne.get("id", "")
        if not identifiant:
            raise ValueError("Chaque infirmier du registre doit avoir un identifiant.")
        try:
            max_jours = int(ligne["max_jours_semaine"])
            max_heures = float(ligne["max_heures_semaine"])
        except (TypeError, ValueError) as exc:
            raise ValueError(f"Les limites hebdomadaires de {identifiant} sont invalides.") from exc
        if not ligne.get("nom") or not ligne.get("prenom") or not ligne.get("contrat"):
            raise ValueError(f"Le nom, le prénom et le contrat de {identifiant} sont obligatoires.")
        if not 0 <= max_jours <= 5 or not math.isfinite(max_heures) or max_heures < 0:
            raise ValueError(f"Les limites hebdomadaires de {identifiant} sont hors plage.")
        resultat.append({
            "id": identifiant,
            "nom": ligne.get("nom", ""),
            "prenom": ligne.get("prenom", ""),
            "contrat": ligne["contrat"],
            "indisponibilites": [],
            "max_jours_semaine": max_jours,
            "max_heures_semaine": max_heures,
        })
    ids = [personne["id"] for personne in resultat]
    if len(ids) != len(set(ids)):
        raise ValueError("Le registre contient des identifiants en double.")
    return resultat


def _enregistrer_personnel(formulaire):
    """Ajoute ou modifie un infirmier dans le registre CSV de M6."""
    action = formulaire.get("personnel_action", "ajouter")
    identifiant = formulaire.get("id", "").strip()
    nom = formulaire.get("nom", "").strip()
    prenom = formulaire.get("prenom", "").strip()
    contrat = formulaire.get("contrat", "").strip()
    try:
        max_jours = int(formulaire.get("max_jours_semaine", ""))
        max_heures = float(formulaire.get("max_heures_semaine", ""))
    except (TypeError, ValueError) as exc:
        raise ValueError("Saisissez des limites hebdomadaires valides.") from exc
    if not all((identifiant, nom, prenom, contrat)):
        raise ValueError("Tous les champs sont obligatoires.")
    if not 0 <= max_jours <= 5:
        raise ValueError("Le maximum est de cinq jours par semaine.")
    if not math.isfinite(max_heures) or max_heures < 0:
        raise ValueError("Le maximum d’heures doit être un nombre positif ou nul.")

    try:
        personnel = _charger_personnel()
    except FileNotFoundError:
        personnel = []
    index = next((i for i, personne in enumerate(personnel) if personne["id"] == identifiant), None)
    if action == "modifier":
        original_id = formulaire.get("original_id", "").strip()
        index = next((i for i, personne in enumerate(personnel) if personne["id"] == original_id), None)
        if index is None:
            raise ValueError("Cet infirmier n’existe plus dans le registre. Actualisez la page.")
        if identifiant != original_id and any(p["id"] == identifiant for p in personnel):
            raise ValueError("Cet identifiant est déjà utilisé par un autre infirmier.")
        if identifiant != original_id:
            raise ValueError("L’identifiant technique ne peut pas être modifié.")
        personnel[index] = {"id": original_id, "nom": nom, "prenom": prenom,
                            "contrat": contrat, "max_jours_semaine": max_jours,
                            "max_heures_semaine": max_heures, "indisponibilites": []}
        message = "modifie"
    elif action == "ajouter":
        if index is not None:
            raise ValueError("Cet identifiant existe déjà. Choisissez un identifiant unique.")
        personnel.append({"id": identifiant, "nom": nom, "prenom": prenom,
                          "contrat": contrat, "max_jours_semaine": max_jours,
                          "max_heures_semaine": max_heures, "indisponibilites": []})
        message = "ajoute"
    else:
        raise ValueError("Action de gestion du personnel inconnue.")

    temporaire = PERSONNEL_CSV.with_name(PERSONNEL_CSV.name + ".tmp")
    try:
        with temporaire.open("w", encoding="utf-8", newline="") as fichier:
            writer = csv.DictWriter(fichier, fieldnames=COLONNES_PERSONNEL, extrasaction="ignore")
            writer.writeheader()
            writer.writerows(personnel)
            fichier.flush()
            os.fsync(fichier.fileno())
        os.replace(temporaire, PERSONNEL_CSV)
    finally:
        if temporaire.exists():
            temporaire.unlink()
    return message


@contextmanager
def _verrou_echanges():
    """Verrou inter-processus pour transactions de planning et d'échanges."""
    EXCHANGE_STORE.parent.mkdir(parents=True, exist_ok=True)
    chemin_verrou = EXCHANGE_STORE.with_suffix(EXCHANGE_STORE.suffix + ".lock")
    with chemin_verrou.open("a+b") as verrou:
        if os.name == "nt":
            verrou.seek(0, os.SEEK_END)
            if verrou.tell() == 0:
                verrou.write(b"\0")
                verrou.flush()
            verrou.seek(0)
            while True:
                try:
                    msvcrt.locking(verrou.fileno(), msvcrt.LK_NBLCK, 1)
                    break
                except OSError as exc:
                    if exc.errno not in {errno.EACCES, errno.EAGAIN, errno.EDEADLK}:
                        raise
                    time.sleep(0.05)
        else:
            fcntl.flock(verrou.fileno(), fcntl.LOCK_EX)
        try:
            yield
        finally:
            if os.name == "nt":
                verrou.seek(0)
                msvcrt.locking(verrou.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(verrou.fileno(), fcntl.LOCK_UN)


def _lire_echanges():
    if not EXCHANGE_STORE.exists():
        return {"active_plan": None, "requests": [], "absences": []}
    with EXCHANGE_STORE.open(encoding="utf-8") as fichier:
        contenu = json.load(fichier)
    if not isinstance(contenu, dict) or not isinstance(contenu.get("requests", []), list):
        raise ValueError("Le stockage des échanges M6 est invalide.")
    contenu.setdefault("active_plan", None)
    contenu.setdefault("requests", [])
    contenu.setdefault("absences", [])
    return contenu


def _ecrire_echanges(contenu):
    temporaire = EXCHANGE_STORE.with_name(EXCHANGE_STORE.name + ".tmp")
    try:
        with temporaire.open("w", encoding="utf-8", newline="") as fichier:
            json.dump(contenu, fichier, ensure_ascii=False, separators=(",", ":"))
            fichier.flush()
            os.fsync(fichier.fileno())
        os.replace(temporaire, EXCHANGE_STORE)
    finally:
        if temporaire.exists():
            temporaire.unlink()


def _evenement(demande, statut, message=None):
    demande.setdefault("events", []).append({
        "status": statut,
        "at": datetime.now(timezone.utc).isoformat(),
        "message": message,
    })


def _perimer_demandes(contenu, ancien_plan_id, sauf_id=None):
    for demande in contenu["requests"]:
        if (demande.get("plan_id") == ancien_plan_id and demande.get("id") != sauf_id
                and demande.get("status") == "pending"):
            demande["status"] = "rejected_system"
            demande["message"] = "Le planning a changé depuis la création de cette demande."
            _evenement(demande, "rejected_system", demande["message"])


def _sauvegarder_planning(contexte, resultat):
    """Persiste atomiquement le planning actif et périme ses demandes en attente."""
    plan_id = uuid4().hex
    empreinte = hashlib.sha256(json.dumps(
        {"context": contexte, "result": resultat}, sort_keys=True, ensure_ascii=False
    ).encode("utf-8")).hexdigest()
    with _verrou_echanges():
        contenu = _lire_echanges()
        ancien = contenu.get("active_plan") or {}
        if ancien.get("id"):
            _perimer_demandes(contenu, ancien["id"])
            _perimer_absences(contenu, ancien["id"])
        contenu["active_plan"] = {
            "id": plan_id, "fingerprint": empreinte,
            "created_at": datetime.now(timezone.utc).isoformat(),
            "context": contexte, "result": resultat,
            "original_result": copy.deepcopy(resultat),
        }
        _ecrire_echanges(contenu)
    return plan_id


def _affectation_reelle(plan, infirmier, jour, service):
    ligne = next((item for item in plan["result"]["solution"]["planning"]
                  if item["infirmier"] == infirmier), None)
    return bool(ligne and isinstance(jour, int) and 0 <= jour < len(ligne["jours"])
                and ligne["jours"][jour] == service and service in SERVICES)


def _cle_absence(infirmier, jour, service):
    return f"{infirmier}|{jour}|{service}"


def _perimer_absences(contenu, ancien_plan_id, sauf_id=None):
    for absence in contenu.get("absences", []):
        if (absence.get("plan_id") == ancien_plan_id and absence.get("id") != sauf_id
                and absence.get("status") in {"declared", "pending", "no_candidate"}):
            absence["status"] = "cancelled"
            absence["message"] = "Le planning a chang\u00e9 ; red\u00e9clarez cette absence sur le planning actif."
            _evenement(absence, "cancelled", absence["message"])


def _declarer_absence(contenu, formulaire):
    plan = contenu.get("active_plan")
    if not plan or formulaire.get("plan_id") != plan["id"]:
        raise ValueError("Le planning a chang\u00e9. Actualisez la page avant de d\u00e9clarer une absence.")
    infirmier = formulaire.get("infirmier", "").strip()
    try:
        jour = int(formulaire.get("jour", ""))
    except (TypeError, ValueError) as exc:
        raise ValueError("Le jour de l'absence est invalide.") from exc
    service = formulaire.get("service", "")
    if not _affectation_reelle(plan, infirmier, jour, service):
        raise ValueError("Cette affectation n'existe plus dans le planning actif.")
    cle = _cle_absence(infirmier, jour, service)
    for existante in contenu.get("absences", []):
        if (existante.get("plan_id") == plan["id"] and existante.get("status") != "cancelled"
                and _cle_absence(existante["infirmier"], existante["jour"], existante["service"]) == cle):
            raise ValueError("Cette affectation poss\u00e8de d\u00e9j\u00e0 une d\u00e9claration d'absence.")
    personne = next(p for p in plan["context"]["infirmiers"] if p["id"] == infirmier)
    absence = {
        "id": uuid4().hex, "plan_id": plan["id"],
        "created_at": datetime.now(timezone.utc).isoformat(),
        "infirmier": infirmier, "infirmier_name": _libelle_personnel(personne),
        "jour": jour, "service": service,
        "duree": plan["context"].get("heures_services", {}).get(service, 0),
        "reason": formulaire.get("motif", "").strip(), "status": "declared",
        "candidates": [], "message": None,
    }
    _evenement(absence, "declared", "Absence d\u00e9clar\u00e9e ; le planning n'a pas \u00e9t\u00e9 modifi\u00e9.")
    contenu.setdefault("absences", []).append(absence)
    return absence


def _diagnostic_remplacement(plan, absence, candidat):
    """Teste une proposition en fixant tout le planning dans le solveur M6."""
    contexte = copy.deepcopy(plan["context"])
    solution = plan["result"]["solution"]
    infirmier_absent = absence["infirmier"]
    jour, service = absence["jour"], absence["service"]
    identifiant = candidat["id"]
    personne = next(p for p in contexte["infirmiers"] if p["id"] == identifiant)
    ligne = {row["infirmier"]: row["jours"] for row in solution["planning"]}
    horaires = contexte.get("heures_services", {})
    duree = float(horaires.get(service, 0))
    charges = solution.get("heures_par_infirmier", {})
    nuits = solution.get("nuits_par_infirmier", {})
    heures_actuelles = float(charges.get(identifiant, 0))
    nuits_actuelles = int(nuits.get(identifiant, 0))

    def incompatible(raison, indisponible=False):
        return {"status": "unavailable" if indisponible else "incompatible", "reason": raison,
                "hours": heures_actuelles, "nights": nuits_actuelles,
                "contract": personne.get("contrat", ""), "objective": None}

    if identifiant == infirmier_absent:
        return incompatible("L'infirmier absent ne peut pas se remplacer lui-m\u00eame.")
    indisponible = set()
    for entry in personne.get("indisponibilites", []) or []:
        if isinstance(entry, dict):
            if entry.get("jour") == jour and entry.get("service") in (None, service):
                indisponible.add((jour, entry.get("service")))
        elif entry == jour:
            indisponible.add((jour, None))
    if indisponible:
        return incompatible("Est indisponible pour ce jour ou ce service.", indisponible=True)
    if ligne[identifiant][jour] is not None:
        return incompatible(f"Poss\u00e8de d\u00e9j\u00e0 une affectation le jour J{jour + 1}.")

    semaine_debut = (jour // 7) * 7
    semaine_fin = min(semaine_debut + 7, len(ligne[identifiant]))
    jours_travailles = sum(ligne[identifiant][d] is not None for d in range(semaine_debut, semaine_fin))
    heures_semaine_cent = sum(round(float(horaires.get(ligne[identifiant][d], 0)) * 100)
                              for d in range(semaine_debut, semaine_fin) if ligne[identifiant][d])
    limites_contrat = (contexte.get("contrats", {}) or {}).get(personne.get("contrat"), {}) or {}
    max_jours = personne.get("max_jours_semaine", limites_contrat.get(
        "max_jours_semaine", contexte.get("max_jours_semaine", 5)))
    max_heures = float(personne.get("max_heures_semaine", limites_contrat.get(
        "max_heures_semaine", contexte.get("max_heures_semaine", 40))))
    if jours_travailles + 1 > max_jours:
        return incompatible("D\u00e9passe le maximum de jours de travail hebdomadaire.")
    if heures_semaine_cent + round(duree * 100) > round(max_heures * 100):
        return incompatible("D\u00e9passe le maximum d'heures contractuelles cette semaine.")
    if jour > 0 and ligne[identifiant][jour - 1] == "nuit":
        return incompatible("Le repos obligatoire apr\u00e8s une nuit emp\u00eache cette affectation.")
    if service == "nuit" and jour + 1 < len(ligne[identifiant]) and ligne[identifiant][jour + 1] is not None:
        return incompatible("Le poste de nuit imposerait un repos le lendemain.")

    fixes = []
    for row in solution["planning"]:
        for day, shift in enumerate(row["jours"]):
            if row["infirmier"] == infirmier_absent and day == jour:
                shift = None
            if row["infirmier"] == identifiant and day == jour:
                shift = service
            fixes.append({"infirmier": row["infirmier"], "jour": day, "service": shift})
    contexte["affectations_fixes"] = fixes
    try:
        verification = solve({}, contexte)
    except (ValueError, RuntimeError) as exc:
        return incompatible(f"V\u00e9rification impossible : {exc}")
    if not verification.get("solution"):
        return incompatible("Une autre contrainte obligatoire du planning rend ce remplacement impossible.")
    preference_penalite = 0.0
    for preference in contexte.get("preferences", []) or []:
        if (preference.get("infirmier") == identifiant and preference.get("jour") == jour
                and preference.get("service") == service):
            if bool(preference.get("souhaite", True)) is False:
                preference_penalite += float(preference.get("penalite", contexte.get("penalite_preferences", 10)))
    return {"status": "compatible", "reason": "Toutes les contraintes obligatoires sont respect\u00e9es.",
            "hours": heures_actuelles, "nights": nuits_actuelles,
            "contract": personne.get("contrat", ""), "objective": verification.get("objectif", 0),
            "preference_penalty": preference_penalite,
            "rank": (heures_actuelles + duree, nuits_actuelles + int(service == "nuit"),
                     preference_penalite, float(verification.get("objectif", 0)), identifiant)}


def _rechercher_remplacants(contenu, absence):
    plan = contenu.get("active_plan")
    if not plan or plan.get("id") != absence.get("plan_id"):
        raise ValueError("Le planning a chang\u00e9 depuis la d\u00e9claration. Red\u00e9clarez l'absence.")
    candidats = []
    for personne in plan["context"].get("infirmiers", []):
        diagnostic = _diagnostic_remplacement(plan, absence, personne)
        candidats.append({"id": personne["id"], "name": _libelle_personnel(personne), **diagnostic})
    compatibles = sorted((c for c in candidats if c["status"] == "compatible"), key=lambda c: c["rank"])
    incompatibles = [c for c in candidats if c["status"] != "compatible"]
    absence["candidates"] = [{k: v for k, v in c.items() if k != "rank"} for c in compatibles + incompatibles]
    absence["status"] = "pending" if compatibles else "no_candidate"
    absence["message"] = None if compatibles else "Aucun rempla\u00e7ant compatible n'a \u00e9t\u00e9 trouv\u00e9 ; le service reste en sous-effectif."
    _evenement(absence, absence["status"], absence["message"] or f"{len(compatibles)} rempla\u00e7ant(s) compatible(s) trouv\u00e9(s).")
    return absence["candidates"]


def _confirmer_remplacement(contenu, formulaire):
    plan = contenu.get("active_plan")
    absence = next((a for a in contenu.get("absences", []) if a.get("id") == formulaire.get("absence_id")), None)
    if not absence or absence.get("status") != "pending":
        raise ValueError("Cette absence n'est plus en attente d'un remplacement.")
    if not plan or plan.get("id") != absence.get("plan_id") or formulaire.get("plan_id") != plan.get("id"):
        raise ValueError("Le planning a chang\u00e9 ; aucun remplacement n'a \u00e9t\u00e9 appliqu\u00e9.")
    identifiant = formulaire.get("candidat_id", "")
    candidat = next((c for c in absence.get("candidates", [])
                     if c.get("id") == identifiant and c.get("status") == "compatible"), None)
    personne = next((p for p in plan["context"].get("infirmiers", []) if p["id"] == identifiant), None)
    if not candidat or not personne:
        raise ValueError("Choisissez un rempla\u00e7ant marqu\u00e9 compatible.")
    diagnostic = _diagnostic_remplacement(plan, absence, personne)
    if diagnostic["status"] != "compatible":
        raise ValueError(diagnostic["reason"])
    contexte = copy.deepcopy(plan["context"])
    fixes = []
    solution = plan["result"]["solution"]
    for row in solution["planning"]:
        for day, shift in enumerate(row["jours"]):
            if row["infirmier"] == absence["infirmier"] and day == absence["jour"]:
                shift = None
            if row["infirmier"] == identifiant and day == absence["jour"]:
                shift = absence["service"]
            fixes.append({"infirmier": row["infirmier"], "jour": day, "service": shift})
    contexte["affectations_fixes"] = fixes
    resultat = solve({}, contexte)
    if not resultat.get("solution"):
        raise ValueError("La v\u00e9rification finale du solveur a refus\u00e9 le remplacement. Le planning reste inchang\u00e9.")
    ancien_id = plan["id"]
    plan["id"] = uuid4().hex
    plan["created_at"] = datetime.now(timezone.utc).isoformat()
    plan["result"] = resultat
    plan["fingerprint"] = hashlib.sha256(json.dumps(
        {"context": contexte, "result": resultat}, sort_keys=True, ensure_ascii=False
    ).encode("utf-8")).hexdigest()
    plan["context"] = {k: v for k, v in contexte.items() if k != "affectations_fixes"}
    absence.update(status="confirmed", replacement_id=identifiant,
                   replacement_name=_libelle_personnel(personne), confirmed_plan_id=plan["id"],
                   message="Remplacement confirm\u00e9 apr\u00e8s validation compl\u00e8te par OR-Tools.")
    absence["resulting_hours"] = resultat["solution"]["heures_par_infirmier"].get(identifiant, 0)
    absence["resulting_nights"] = resultat["solution"]["nuits_par_infirmier"].get(identifiant, 0)
    _evenement(absence, "confirmed", absence["message"])
    _perimer_demandes(contenu, ancien_id)
    _perimer_absences(contenu, ancien_id, sauf_id=absence["id"])
    return plan


def _annuler_absence(contenu, formulaire):
    absence = next((a for a in contenu.get("absences", []) if a.get("id") == formulaire.get("absence_id")), None)
    if not absence or absence.get("status") not in {"declared", "pending", "no_candidate"}:
        raise ValueError("Cette absence ne peut plus \u00eatre annul\u00e9e ; un remplacement confirm\u00e9 n'est pas annulable ici.")
    absence["status"] = "cancelled"
    absence["message"] = "La d\u00e9claration d'absence a \u00e9t\u00e9 annul\u00e9e ; le planning n'a pas chang\u00e9."
    _evenement(absence, "cancelled", absence["message"])
    return absence


def _lire_poste(formulaire, cle):
    try:
        jour_texte, service = formulaire.get(cle, "").split("|", 1)
        jour = int(jour_texte)
    except (TypeError, ValueError) as exc:
        raise ValueError("Sélectionnez une affectation réelle du planning.") from exc
    if jour < 0 or service not in SERVICES:
        raise ValueError("L’affectation sélectionnée est invalide.")
    return jour, service


def _creer_demande_echange(contenu, formulaire):
    plan = contenu.get("active_plan")
    if not plan or formulaire.get("plan_id") != plan["id"]:
        raise ValueError("Le planning a changé. Actualisez la page avant de créer une demande.")
    demandeur = formulaire.get("demandeur", "")
    destinataire = formulaire.get("destinataire", "")
    jour_a, service_a = _lire_poste(formulaire, "poste_demandeur")
    jour_b, service_b = _lire_poste(formulaire, "poste_destinataire")
    if not demandeur or not destinataire or demandeur == destinataire:
        raise ValueError("Choisissez deux infirmiers différents participant à ce planning.")
    if not _affectation_reelle(plan, demandeur, jour_a, service_a):
        raise ValueError("Le poste initial n’est plus affecté au demandeur dans le planning actif.")
    if not _affectation_reelle(plan, destinataire, jour_b, service_b):
        raise ValueError("Le poste proposé n’est plus affecté au destinataire dans le planning actif.")
    if (demandeur, jour_a, service_a) == (destinataire, jour_b, service_b):
        raise ValueError("Les deux affectations doivent être distinctes pour créer un échange.")
    cle_echange = {f"{demandeur}|{jour_a}|{service_a}", f"{destinataire}|{jour_b}|{service_b}"}
    for precedente in contenu["requests"]:
        if precedente.get("plan_id") != plan["id"] or precedente.get("status") != "pending":
            continue
        ancienne = precedente["offer"]
        cle_precedente = {f"{ancienne['requester']}|{ancienne['requester_shift']['day']}|{ancienne['requester_shift']['service']}",
                          f"{ancienne['recipient']}|{ancienne['recipient_shift']['day']}|{ancienne['recipient_shift']['service']}"}
        if cle_echange & cle_precedente:
            raise ValueError("Une des affectations appartient déjà à une demande d’échange en attente.")
    noms = {p["id"]: _libelle_personnel(p) for p in plan["context"].get("infirmiers", [])}
    demande = {
        "id": uuid4().hex,
        "plan_id": plan["id"],
        "created_at": datetime.now(timezone.utc).isoformat(),
        "status": "pending",
        "offer": {
            "requester": demandeur,
            "recipient": destinataire,
            "requester_name": noms.get(demandeur, demandeur),
            "recipient_name": noms.get(destinataire, destinataire),
            "requester_shift": {"day": jour_a, "service": service_a},
            "recipient_shift": {"day": jour_b, "service": service_b},
            "reason": formulaire.get("motif", "").strip(),
            "comment": formulaire.get("commentaire", "").strip(),
        },
        "events": [], "message": None,
    }
    _evenement(demande, "pending", "Demande créée par l’infirmier demandeur.")
    contenu["requests"].append(demande)
    return demande


def _traiter_demande_echange(demandeur_action, formulaire):
    """Traite une réponse et valide tout l'échange par le solveur M6."""
    with _verrou_echanges():
        contenu = _lire_echanges()
        plan = contenu.get("active_plan")
        demande = next((item for item in contenu["requests"] if item["id"] == formulaire.get("request_id")), None)
        if not demande:
            raise ValueError("Cette demande d’échange n’existe plus.")
        if demande["status"] != "pending":
            raise ValueError("Cette demande a déjà été traitée ou n’est plus en attente.")
        acteur = formulaire.get("actor_id", "")
        offer = demande["offer"]
        expected_actor = offer["recipient"] if demandeur_action in {"accept", "decline"} else offer["requester"]
        if acteur != expected_actor:
            raise ValueError("Cette action n’est pas autorisée pour cet infirmier.")
        if demandeur_action == "decline":
            demande["status"] = "declined"
            demande["message"] = "Le destinataire a refusé la demande."
            _evenement(demande, "declined", demande["message"])
            _ecrire_echanges(contenu)
            return "declined"
        if demandeur_action == "cancel":
            demande["status"] = "cancelled"
            demande["message"] = "Le demandeur a annulé la demande."
            _evenement(demande, "cancelled", demande["message"])
            _ecrire_echanges(contenu)
            return "cancelled"
        if demandeur_action != "accept":
            raise ValueError("Action d’échange inconnue.")
        if not plan or demande.get("plan_id") != plan.get("id"):
            demande["status"] = "rejected_system"
            demande["message"] = "Le planning a changé depuis la demande ; l’échange est devenu obsolète."
            _evenement(demande, "rejected_system", demande["message"])
            _ecrire_echanges(contenu)
            return "rejected_system"
        _evenement(demande, "accepted", "Le destinataire a accepté ; validation des contraintes en cours.")
        solution = plan["result"]["solution"]
        jours_a, jours_b = offer["requester_shift"]["day"], offer["recipient_shift"]["day"]
        svc_a, svc_b = offer["requester_shift"]["service"], offer["recipient_shift"]["service"]
        if (not _affectation_reelle(plan, offer["requester"], jours_a, svc_a)
                or not _affectation_reelle(plan, offer["recipient"], jours_b, svc_b)):
            demande["status"] = "rejected_system"
            demande["message"] = "Une des affectations a changé depuis la demande."
            _evenement(demande, "rejected_system", demande["message"])
            _ecrire_echanges(contenu)
            return "rejected_system"
        planning = copy.deepcopy(solution["planning"])
        lignes = {ligne["infirmier"]: ligne for ligne in planning}
        if jours_a != jours_b and (
            lignes[offer["requester"]]["jours"][jours_b] is not None
            or lignes[offer["recipient"]]["jours"][jours_a] is not None
        ):
            demande["status"] = "rejected_system"
            demande["message"] = "Échange impossible : un infirmier aurait deux affectations le même jour. Aucune affectation n’a été modifiée."
            _evenement(demande, "rejected_system", demande["message"])
            _ecrire_echanges(contenu)
            return "rejected_system"
        if jours_a == jours_b:
            lignes[offer["requester"]]["jours"][jours_a] = svc_b
            lignes[offer["recipient"]]["jours"][jours_b] = svc_a
        else:
            lignes[offer["requester"]]["jours"][jours_a] = None
            lignes[offer["requester"]]["jours"][jours_b] = svc_b
            lignes[offer["recipient"]]["jours"][jours_b] = None
            lignes[offer["recipient"]]["jours"][jours_a] = svc_a
        fixes = [{"infirmier": ligne["infirmier"], "jour": jour, "service": service}
                 for ligne in planning for jour, service in enumerate(ligne["jours"])]
        try:
            resultat_valide = solve({}, {
                **plan["context"], "affectations_fixes": fixes,
            })
        except RuntimeError as exc:
            demande["status"] = "rejected_system"
            demande["message"] = f"La validation n’a pas pu conclure dans le délai imparti ({exc}). Aucune affectation n’a été modifiée."
            _evenement(demande, "rejected_system", demande["message"])
            _ecrire_echanges(contenu)
            return "rejected_system"
        except ValueError as exc:
            resultat_valide = {"statut": "infaisable", "detail": str(exc)}
        if resultat_valide.get("statut") not in {"optimal", "faisable"}:
            demande["status"] = "rejected_system"
            demande["message"] = "Échange impossible : le planning échangé enfreint au moins une contrainte (maximum de jours ou d’heures, indisponibilités, repos obligatoire après une nuit ou besoins minimums). Aucune affectation n’a été modifiée."
            _evenement(demande, "rejected_system", demande["message"])
            _ecrire_echanges(contenu)
            return "rejected_system"
        ancien_plan_id = plan["id"]
        plan["id"] = uuid4().hex
        plan["created_at"] = datetime.now(timezone.utc).isoformat()
        plan["result"] = resultat_valide
        plan["fingerprint"] = hashlib.sha256(json.dumps(
            {"context": plan["context"], "result": resultat_valide}, sort_keys=True, ensure_ascii=False
        ).encode("utf-8")).hexdigest()
        demande["status"] = "validated"
        demande["applied_at"] = plan["created_at"]
        demande["resulting_assignments"] = {
            offer["requester"]: {"day": jours_b, "service": svc_b},
            offer["recipient"]: {"day": jours_a, "service": svc_a},
        }
        demande["message"] = "Échange accepté : toutes les contraintes du planning sont respectées."
        _evenement(demande, "validated", demande["message"])
        _perimer_demandes(contenu, ancien_plan_id, sauf_id=demande["id"])
        _ecrire_echanges(contenu)
        return "validated"


def _charger_etat_echanges():
    # Les écritures sont atomiques via os.replace ; une lecture n'observe donc
    # jamais un JSON partiellement écrit et n'a pas besoin de créer le verrou.
    return _lire_echanges()


def _valeur_nombre(formulaire, cle, defaut, entier=False):
    valeur = formulaire.get(cle, str(defaut))
    try:
        return int(valeur) if entier else float(valeur)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"Le champ « {cle} » doit contenir une valeur numérique.") from exc


def _personnel_formulaire(formulaire, registre):
    par_id = {personne["id"]: personne for personne in registre}
    ids = formulaire.getlist("infirmier_id[]")
    indisponibilites = formulaire.getlist("indisponibilites[]")
    nombre = len(ids)
    if not nombre or len(indisponibilites) != nombre:
        raise ValueError("Sélectionnez au moins un infirmier du registre.")
    personnel = []
    for i, identifiant in enumerate(ids):
        identifiant = identifiant.strip()
        if identifiant not in par_id:
            raise ValueError("Un infirmier sélectionné n’existe plus dans le registre du personnel.")
        try:
            jours = [int(j.strip()) for j in indisponibilites[i].split(",") if j.strip()]
        except ValueError as exc:
            raise ValueError(f"Vérifiez les indisponibilités de {identifiant}.") from exc
        personne = dict(par_id[identifiant])
        personne["indisponibilites"] = jours
        personnel.append(personne)
    if len({p["id"] for p in personnel}) != len(personnel):
        raise ValueError("Un infirmier ne peut être sélectionné qu’une fois.")
    return personnel


def _etat_initial(registre):
    return {
        "nb_jours": 7, "couts_services": dict(COUTS_PAR_DEFAUT),
        "heures_services": dict(HEURES_PAR_DEFAUT),
        "besoins_min": {s: [2 if s != "nuit" else 1] * 28 for s in SERVICES},
        "infirmiers": [], "penalite_preferences": 10, "preferences_json": "[]",
        "limite_temps": 30, "registre": registre,
    }


@bp.route("/", methods=["GET", "POST"])
def page_m6():
    registre_message = None
    try:
        registre = _charger_personnel()
        if not registre:
            registre_message = "Le registre ne contient encore aucun infirmier. Ajoutez un enregistrement avec le bouton de cette étape."
    except FileNotFoundError:
        registre = []
        registre_message = "data/personnel_m6.csv est absent. Vous pouvez créer le registre en ajoutant votre premier infirmier ici."
    except (OSError, UnicodeError, csv.Error, ValueError) as exc:
        registre = []
        registre_message = f"Le registre du personnel n’a pas pu être lu : {exc}"
    etat = _etat_initial(registre)
    etat["registre_message"] = registre_message
    resultat = erreur = None
    erreur_personnel = None
    erreur_echange = None
    erreur_absence = None
    formulaire_personnel = {}
    ouvrir_dialogue = False
    if request.method == "POST" and request.form.get("action") == "enregistrer_personnel":
        formulaire_personnel = request.form.to_dict()
        ouvrir_dialogue = True
        try:
            operation = _enregistrer_personnel(request.form)
            return redirect(url_for("m6.page_m6", personnel=operation))
        except (OSError, UnicodeError, csv.Error, ValueError) as exc:
            erreur_personnel = str(exc)
    elif request.method == "POST" and request.form.get("action", "").startswith("absence_"):
        formulaire_absence = request.form.to_dict()
        try:
            with _verrou_echanges():
                contenu = _lire_echanges()
                action_absence = formulaire_absence.get("action")
                if action_absence == "absence_declare":
                    affectation = formulaire_absence.get("affectation", "")
                    if affectation:
                        try:
                            infirmier, jour, service = affectation.rsplit("|", 2)
                        except ValueError as exc:
                            raise ValueError("Choisissez une affectation du planning.") from exc
                        formulaire_absence.update(infirmier=infirmier, jour=jour, service=service)
                    absence = _declarer_absence(contenu, formulaire_absence)
                elif action_absence == "absence_search":
                    absence = next((a for a in contenu.get("absences", [])
                                    if a.get("id") == formulaire_absence.get("absence_id")), None)
                    if not absence or absence.get("status") not in {"declared", "pending", "no_candidate"}:
                        raise ValueError("Cette déclaration d'absence n'est plus modifiable.")
                    _rechercher_remplacants(contenu, absence)
                elif action_absence == "absence_confirm":
                    plan = _confirmer_remplacement(contenu, formulaire_absence)
                    absence = next(a for a in contenu["absences"]
                                   if a.get("id") == formulaire_absence.get("absence_id"))
                elif action_absence == "absence_cancel":
                    absence = _annuler_absence(contenu, formulaire_absence)
                else:
                    raise ValueError("Action de gestion des absences inconnue.")
                _ecrire_echanges(contenu)
            return redirect(url_for("m6.page_m6", absence=absence["id"]))
        except (OSError, UnicodeError, csv.Error, ValueError, RuntimeError) as exc:
            erreur_absence = str(exc)
    elif request.method == "POST" and request.form.get("action", "").startswith("exchange_"):
        try:
            action_echange = request.form.get("action")
            if action_echange == "exchange_create":
                with _verrou_echanges():
                    contenu = _lire_echanges()
                    _creer_demande_echange(contenu, request.form)
                    _ecrire_echanges(contenu)
                statut_echange = "created"
            else:
                action = action_echange.removeprefix("exchange_")
                statut_echange = _traiter_demande_echange(action, request.form)
            return redirect(url_for("m6.page_m6", echange=statut_echange))
        except (OSError, UnicodeError, csv.Error, ValueError) as exc:
            erreur_echange = str(exc)
    elif request.method == "POST":
        try:
            nb_jours = _valeur_nombre(request.form, "nb_jours", 7, entier=True)
            if nb_jours not in (7, 28):
                raise ValueError("Choisissez une période de 7 ou 28 jours.")
            personnel = _personnel_formulaire(request.form, registre)
            besoins = {s: [_valeur_nombre(request.form, f"besoin_{s}_{j}", 0, entier=True)
                           for j in range(nb_jours)] for s in SERVICES}
            couts = {s: _valeur_nombre(request.form, f"cout_{s}", COUTS_PAR_DEFAUT[s]) for s in SERVICES}
            heures = {s: _valeur_nombre(request.form, f"heures_{s}", HEURES_PAR_DEFAUT[s]) for s in SERVICES}
            penalite = _valeur_nombre(request.form, "penalite_preferences", 10)
            limite_temps = _valeur_nombre(request.form, "limite_temps", 30)
            prefs_texte = request.form.get("preferences_json", "[]")
            try:
                preferences = json.loads(prefs_texte or "[]")
            except json.JSONDecodeError as exc:
                raise ValueError("Une préférence est invalide. Vérifiez les champs saisis.") from exc
            etat.update(nb_jours=nb_jours, infirmiers=personnel, besoins_min=besoins,
                        couts_services=couts, heures_services=heures,
                        penalite_preferences=penalite, preferences_json=prefs_texte,
                        limite_temps=limite_temps)
            params = {"nb_jours": nb_jours, "nb_infirmiers": len(personnel), "infirmiers": personnel,
                      "besoins_min": besoins, "couts_services": couts, "heures_services": heures,
                      "penalite_preferences": penalite, "preferences": preferences,
                      "limite_temps": limite_temps, "max_jours_semaine": 5, "max_heures_semaine": 40}
            resultat = solve({}, params)
            if resultat.get("solution"):
                _sauvegarder_planning(params, resultat)
        except (ValueError, RuntimeError) as exc:
            erreur = str(exc)
            try:
                etat["nb_jours"] = int(request.form.get("nb_jours", 7))
            except ValueError:
                pass
            etat["preferences_json"] = request.form.get("preferences_json", "[]")
            etat["infirmiers"] = []
            for identifiant, absences in zip(
                request.form.getlist("infirmier_id[]"),
                request.form.getlist("indisponibilites[]")):
                source = next((p for p in registre if p["id"] == identifiant), {})
                etat["infirmiers"].append({**source, "id": identifiant,
                    "indisponibilites_texte": absences})
            for s in SERVICES:
                etat["couts_services"][s] = request.form.get(f"cout_{s}", COUTS_PAR_DEFAUT[s])
                etat["heures_services"][s] = request.form.get(f"heures_{s}", HEURES_PAR_DEFAUT[s])
                etat["besoins_min"][s] = [request.form.get(f"besoin_{s}_{j}", "0") for j in range(28)]
    echanges = _charger_etat_echanges()
    plan_actif = echanges.get("active_plan")
    afficher_resultat = bool(
        resultat is not None
        or request.args.get("echange")
        or request.args.get("absence")
        or erreur_echange
        or erreur_absence
    )
    if resultat is None and plan_actif:
        resultat = plan_actif["result"]
    contexte_actif = plan_actif.get("context", {}) if plan_actif else {}
    if request.method == "GET" and afficher_resultat and contexte_actif:
        if contexte_actif.get("infirmiers"):
            etat["infirmiers"] = contexte_actif["infirmiers"]
        if contexte_actif.get("nb_jours"):
            etat["nb_jours"] = contexte_actif["nb_jours"]
        if contexte_actif.get("preferences") is not None:
            etat["preferences_json"] = json.dumps(contexte_actif["preferences"], ensure_ascii=False)
    resultat_actif = plan_actif.get("result") if plan_actif else None
    absences = echanges.get("absences", [])
    absence_active = next((a for a in absences if a.get("id") == request.args.get("absence")), None)
    libelles_absences = {
        "declared": "Absence d\u00e9clar\u00e9e", "pending": "En attente de remplacement",
        "confirmed": "Remplacement confirm\u00e9", "no_candidate": "Aucun rempla\u00e7ant disponible",
        "cancelled": "Annul\u00e9e",
    }
    succes_absence = (libelles_absences.get(absence_active.get("status")) if absence_active else None)
    donnees_echange = None
    if resultat and resultat.get("solution") and resultat_actif and resultat_actif.get("solution"):
        donnees_echange = {
            "plan_id": plan_actif["id"],
            "nb_jours": contexte_actif.get("nb_jours", len(resultat_actif["solution"].get("jours", []))),
            "planning": resultat_actif["solution"]["planning"],
            "heures_services": contexte_actif.get("heures_services", {}),
            "pending_shifts": [
                f"{person}|{shift['day']}|{shift['service']}"
                for demande in echanges.get("requests", [])
                if demande.get("plan_id") == plan_actif["id"] and demande.get("status") == "pending"
                for person, shift in ((demande["offer"]["requester"], demande["offer"]["requester_shift"]),
                                     (demande["offer"]["recipient"], demande["offer"]["recipient_shift"]))
            ],
            "personnel": [{"id": p["id"], "nom": p.get("nom", ""), "prenom": p.get("prenom", ""),
                           "label": _libelle_personnel(p)}
                          for p in contexte_actif.get("infirmiers", [])],
        }
    exchange_people = {p["id"]: _libelle_personnel(p) for p in contexte_actif.get("infirmiers", [])}
    for demande in echanges.get("requests", []):
        offre = demande.get("offer", {})
        for role in ("requester", "recipient"):
            identifiant = offre.get(role)
            ancien_nom = offre.get(f"{role}_name", identifiant)
            if identifiant and identifiant not in exchange_people:
                prefixe = f"{identifiant} – "
                exchange_people[identifiant] = (
                    ancien_nom if ancien_nom and ancien_nom.startswith(prefixe)
                    else f"{prefixe}{ancien_nom}" if ancien_nom and ancien_nom != identifiant
                    else identifiant
                )
    personnel_labels = {p["id"]: _libelle_personnel(p) for p in contexte_actif.get("infirmiers", [])}
    absence_people = dict(personnel_labels)
    for absence in absences:
        if absence.get("infirmier"):
            absence_people.setdefault(absence["infirmier"], absence.get("infirmier_name", absence["infirmier"]))
        if absence.get("replacement_id"):
            absence_people.setdefault(absence["replacement_id"], absence.get("replacement_name", absence["replacement_id"]))
    messages_personnel = {"ajoute": "L’infirmier a été ajouté au registre.",
                          "modifie": "Les informations de l’infirmier ont été mises à jour."}
    messages_echange = {
        "created": "Demande envoyée au destinataire.",
        "validated": "Échange accepté et validé par toutes les contraintes.",
        "declined": "Demande refusée.", "cancelled": "Demande annulée.",
        "rejected_system": "Échange rejeté par le contrôle automatique. Consultez la demande pour le motif.",
    }
    erreurs_personnel = contexte_actif.get("infirmiers", []) or registre
    erreur = _libelliser_ids(erreur, erreurs_personnel) if erreur else None
    erreur_personnel = _libelliser_ids(erreur_personnel, registre) if erreur_personnel else None
    erreur_echange = _libelliser_ids(erreur_echange, contexte_actif.get("infirmiers", [])) if erreur_echange else None
    return render_template("m6_personnel.html", etat=etat, resultat=resultat,
                           afficher_resultat=afficher_resultat, erreur=erreur,
                           erreur_personnel=erreur_personnel, formulaire_personnel=formulaire_personnel,
                           ouvrir_dialogue=ouvrir_dialogue,
                           succes_personnel=messages_personnel.get(request.args.get("personnel")),
                           erreur_echange=erreur_echange,
                           succes_echange=messages_echange.get(request.args.get("echange")),
                           erreur_absence=erreur_absence, succes_absence=succes_absence,
                           absences=absences, absence_active=absence_active,
                           libelles_absences=libelles_absences, absence_people=absence_people,
                           echanges=echanges.get("requests", []), plan_actif=plan_actif,
                           donnees_echange=donnees_echange, exchange_people=exchange_people,
                           personnel_labels=personnel_labels,
                           services=SERVICES, libelles_services=LIBELLES_SERVICES, jours=JOURS), 200, {
                               "Content-Type": "text/html; charset=utf-8"
                           }
