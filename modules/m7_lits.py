"""M7 — Affectation dynamique des patients aux lits hospitaliers."""

from math import isfinite
from time import perf_counter


def _as_bool(value, field_name: str) -> bool:
    """Convertit les booléens importés depuis JSON ou CSV."""
    if isinstance(value, bool):
        return value
    if value in (1, "1", "oui", "yes", "true", "True"):
        return True
    if value in (0, "0", "non", "no", "false", "False", "", None):
        return False
    raise ValueError(f"Valeur booléenne invalide pour « {field_name} » : {value!r}.")


def _number(value, field_name: str, *, minimum: float = 0) -> float:
    """Valide un nombre fini positif ou nul."""
    if isinstance(value, bool):
        raise ValueError(f"Valeur numérique invalide pour « {field_name} ».")
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"Valeur numérique invalide pour « {field_name} ».") from exc
    if not isfinite(number) or number < minimum:
        raise ValueError(
            f"« {field_name} » doit être un nombre fini supérieur ou égal à {minimum}."
        )
    return number


def _equipment_set(value) -> set[str]:
    """Normalise les équipements fournis en liste ou en chaîne séparée par virgules."""
    if value in (None, ""):
        return set()
    if isinstance(value, str):
        return {item.strip() for item in value.split(",") if item.strip()}
    if isinstance(value, (list, tuple, set)):
        return {str(item).strip() for item in value if str(item).strip()}
    raise ValueError("Les équipements doivent être une liste ou une chaîne.")


def _normalize_gender(value) -> str:
    """Normalise le genre du patient ou du lit."""
    raw = str(value or "mixte").strip().upper()
    if raw in {"", "*", "MIXTE", "TOUS", "ANY"}:
        return "MIXTE"
    if raw in {"F", "FEMME", "FEMALE"}:
        return "F"
    if raw in {"M", "H", "HOMME", "MALE"}:
        return "M"
    return raw


def _prepare_data(data: dict, params: dict) -> tuple:
    """Normalise les données et génère les dates d'admission possibles."""
    patients = data.get("patients", [])
    beds = data.get("lits", data.get("beds", []))
    if not isinstance(patients, list) or not isinstance(beds, list):
        raise ValueError("« patients » et « lits » doivent être des listes.")
    if not all(isinstance(item, dict) for item in patients + beds):
        raise ValueError("Chaque patient et chaque lit doit être un objet.")

    normalized_patients = []
    for patient in patients:
        if not patient.get("id"):
            raise ValueError("Chaque patient doit avoir un identifiant.")
        normalized = dict(patient)
        normalized["id"] = str(patient["id"]).strip()
        normalized["nom"] = str(patient.get("name", patient.get("nom", normalized["id"]))).strip()
        normalized["service_requis"] = str(
            patient.get("service_requis", patient.get("service", ""))
        ).strip()
        if not normalized["service_requis"]:
            raise ValueError(f"Service requis manquant pour le patient {normalized['id']}.")
        normalized["arrivee"] = int(
            _number(patient.get("arrival_day", patient.get("jour_arrivee", 1)), "jour_arrivee")
        )
        normalized["sejour"] = int(
            _number(patient.get("stay_duration", patient.get("duree_sejour", 1)), "duree_sejour", minimum=1)
        )
        normalized["attente_max"] = int(
            _number(patient.get("max_wait", patient.get("attente_max", 0)), "attente_max")
        )
        normalized["urgence"] = _number(
            patient.get("urgency", patient.get("urgence", 1)), "urgence", minimum=0.000001
        )
        normalized["niveau_soins"] = _number(
            patient.get("care_level", patient.get("niveau_soins", 0)), "niveau_soins"
        )
        normalized["heures_soins"] = _number(
            patient.get("daily_care_hours", patient.get("heures_soins_jour", 0)),
            "heures_soins_jour",
        )
        normalized["isolement_requis"] = _as_bool(
            patient.get("isolation_required", patient.get("isolement", False)),
            "isolement patient",
        )
        normalized["equipements_requis"] = _equipment_set(
            patient.get("required_equipment", patient.get("equipements_requis", []))
        )
        normalized["sexe_norm"] = _normalize_gender(
            patient.get("gender", patient.get("sexe", "mixte"))
        )
        normalized["lit_impose"] = str(
            patient.get("preferred_bed", patient.get("lit_impose", "")) or ""
        ).strip()
        normalized_patients.append(normalized)

    normalized_beds = []
    for bed in beds:
        if not bed.get("id"):
            raise ValueError("Chaque lit doit avoir un identifiant.")
        normalized = dict(bed)
        normalized["id"] = str(bed["id"]).strip()
        normalized["service"] = str(bed.get("service", "")).strip()
        if not normalized["service"]:
            raise ValueError(f"Service manquant pour le lit {normalized['id']}.")
        care_level = bed.get("care_level", bed.get("niveau_soins"))
        normalized["niveau_soins"] = (
            _number(care_level, "niveau_soins lit") if care_level is not None else 10**9
        )
        normalized["isolement_autorise"] = _as_bool(
            bed.get("isolation", bed.get("isolement", False)), "isolement lit"
        )
        normalized["equipements"] = _equipment_set(
            bed.get("equipment", bed.get("equipements", []))
        )
        normalized["disponible"] = _as_bool(
            bed.get("available", True), "disponibilite lit"
        )
        normalized["occupe"] = _as_bool(bed.get("occupied", False), "occupation initiale")
        normalized["jours_occupes"] = {
            int(_number(day, "jour d'occupation", minimum=1))
            for day in (bed.get("occupied_days") or [])
        }
        normalized["jours_disponibles"] = (
            {
                int(_number(day, "jour disponible", minimum=1))
                for day in (bed.get("available_days") or [])
            }
            if bed.get("available_days") is not None
            else None
        )
        normalized["cout"] = _number(
            bed.get("assignment_cost", 0), "coût lit"
        )
        normalized["nettoyage"] = int(
            _number(bed.get("cleaning_days", 0), "jours de nettoyage")
        )
        normalized["chambre"] = str(bed.get("room_id", bed["id"])).strip() or normalized["id"]
        normalized["hopital"] = str(bed.get("hospital_id", bed.get("hopital_id", "H001"))).strip() or "H001"
        normalized["bloc"] = str(bed.get("bloc", bed.get("wing", ""))).strip()
        normalized["patient_actuel"] = str(bed.get("occupant_name", bed.get("patient_actuel", ""))).strip()
        normalized["sexe_norm"] = _normalize_gender(
            bed.get("allowed_gender", bed.get("sexe", "mixte"))
        )
        normalized_beds.append(normalized)

    patient_ids = [patient["id"] for patient in normalized_patients]
    bed_ids = [bed["id"] for bed in normalized_beds]
    if len(patient_ids) != len(set(patient_ids)):
        raise ValueError("Les identifiants des patients doivent être uniques.")
    if len(bed_ids) != len(set(bed_ids)):
        raise ValueError("Les identifiants des lits doivent être uniques.")

    horizon = int(
        _number(
            params.get("horizon_jours", params.get("horizon", 1)),
            "horizon_jours",
            minimum=1,
        )
    )
    closures = params.get("fermetures_lits", {})
    if not isinstance(closures, dict):
        raise ValueError("« fermetures_lits » doit associer chaque lit à une liste de jours.")
    unavailable_beds = {str(bed_id) for bed_id in params.get("lits_indisponibles", [])}
    unknown_beds = unavailable_beds - set(bed_ids)
    unknown_closures = set(map(str, closures)) - set(bed_ids)
    if unknown_beds or unknown_closures:
        unknown = unknown_beds | unknown_closures
        raise ValueError(
            f"Lits indisponibles inconnus : {sorted(unknown)}."
        )
    closure_days = {
        str(bed_id): {int(day) for day in days}
        for bed_id, days in closures.items()
    }
    for bed in normalized_beds:
        if bed["occupe"] and not bed["disponible"]:
            raise ValueError(
                f"Le lit {bed['id']} est déclaré occupé et indisponible."
            )
        if bed["jours_occupes"] & closure_days.get(bed["id"], set()):
            raise ValueError(
                f"Le lit {bed['id']} est déclaré occupé et fermé aux mêmes dates."
            )
        if bed["occupe"] and (
            bed["id"] in unavailable_beds
            or any(day <= horizon for day in closure_days.get(bed["id"], set()))
        ):
            raise ValueError(
                f"Le lit {bed['id']} ne peut pas être occupé et fermé simultanément."
            )

    admission_days = {}
    for patient in normalized_patients:
        earliest = max(1, patient["arrivee"])
        latest = min(
            horizon,
            patient["arrivee"] + patient["attente_max"],
        )
        admission_days[patient["id"]] = list(range(earliest, latest + 1))

    return (
        normalized_patients,
        normalized_beds,
        horizon,
        admission_days,
        unavailable_beds,
        closure_days,
        data.get("couts_affectation", {}),
    )


def _compatible(patient: dict, bed: dict, costs: dict) -> tuple[bool, float]:
    """Retourne la compatibilité médicale et le coût de la paire."""
    compatibility_matrix = costs.get("__compatibilites__", {})
    declared = compatibility_matrix.get(patient["id"], {}).get(bed["id"])
    compatible = patient["service_requis"].lower() == bed["service"].lower()
    compatible = compatible and patient["niveau_soins"] <= bed["niveau_soins"]
    compatible = compatible and (
        not patient["isolement_requis"] or bed["isolement_autorise"]
    )
    compatible = compatible and patient["equipements_requis"].issubset(
        bed["equipements"]
    )
    patient_gender = patient["sexe_norm"]
    bed_gender = bed["sexe_norm"]
    compatible = compatible and (
        bed_gender == "MIXTE"
        or patient_gender == "MIXTE"
        or patient_gender == bed_gender
    )
    if declared is not None:
        compatible = compatible and _as_bool(declared, "compatibilite")

    patient_costs = costs.get(patient["id"], {})
    cost = patient_costs.get(bed["id"], bed["cout"])
    return compatible, _number(cost, "coût d'affectation")


def _explain_waiting_patients(
    waiting_list: list[str],
    patients: list[dict],
    beds: list[dict],
    cost_data: dict,
    admission_days: dict,
    unavailable_beds: set[str],
    closure_days: dict,
    assignments: dict,
    admission_for_patient: dict,
    staff_capacity: dict,
    equipment_capacity: dict,
) -> dict[str, str]:
    """Construit une explication claire en langage hospitalier pour chaque patient en attente."""
    explanations = {}
    patient_by_id = {p["id"]: p for p in patients}
    for pid in waiting_list:
        patient = patient_by_id[pid]
        if patient.get("lit_impose"):
            target_bed = next((b for b in beds if b["id"] == patient["lit_impose"]), None)
            if target_bed is not None:
                is_comp, _ = _compatible(patient, target_bed, cost_data)
                if not is_comp:
                    explanations[pid] = (
                        f"Le lit choisi manuellement ({target_bed['id']} — {target_bed['service']}) "
                        f"n'est pas médicalement compatible avec le patient {pid} (service, niveau de soins, isolement ou équipement)."
                    )
                else:
                    explanations[pid] = (
                        f"Le lit choisi manuellement ({target_bed['id']}) est déjà occupé, fermé ou réservé "
                        f"sur la fenêtre [J{patient['arrivee']}, J{patient['arrivee'] + patient['attente_max']}]."
                    )
                continue
        service_beds = [
            b for b in beds if b["service"].lower() == patient["service_requis"].lower()
        ]
        if not service_beds:
            explanations[pid] = (
                f"Aucun lit du service {patient['service_requis']} disponible sur la fenêtre "
                f"[{patient['arrivee']}, {patient['arrivee'] + patient['attente_max']}]"
            )
            continue

        care_beds = [b for b in service_beds if patient["niveau_soins"] <= b["niveau_soins"]]
        if not care_beds:
            explanations[pid] = (
                f"Niveau de soins ou équipement insuffisant (niveau {int(patient['niveau_soins'])} requis)"
            )
            continue

        iso_beds = [
            b for b in care_beds if not patient["isolement_requis"] or b["isolement_autorise"]
        ]
        if not iso_beds:
            explanations[pid] = (
                f"Isolement médical obligatoire requis, mais aucun lit compatible de « {patient['service_requis']} » "
                f"n'est autorisé pour l'isolement."
            )
            continue

        equip_beds = [
            b for b in iso_beds if patient["equipements_requis"].issubset(b["equipements"])
        ]
        if not equip_beds:
            missing = ", ".join(sorted(patient["equipements_requis"]))
            explanations[pid] = (
                f"Niveau de soins ou équipement ({missing}) insuffisant"
            )
            continue

        med_compatible_beds = [
            b for b in equip_beds if _compatible(patient, b, cost_data)[0]
        ]
        if not med_compatible_beds:
            explanations[pid] = (
                "Incompatibilité de genre ou restriction spécifique déclarée avec les lits du service."
            )
            continue

        if not admission_days.get(pid):
            explanations[pid] = (
                f"Jour d'arrivée (J{patient['arrivee']}) hors de l'horizon de planification."
            )
            continue

        open_beds = []
        for b in med_compatible_beds:
            for adm_day in admission_days[pid]:
                occ_range = range(adm_day, adm_day + patient["sejour"] + b["nettoyage"])
                if not any(
                    b["id"] in unavailable_beds
                    or (b["jours_disponibles"] is not None and d not in b["jours_disponibles"])
                    or d in b["jours_occupes"]
                    or b["occupe"]
                    or not b["disponible"]
                    or d in closure_days.get(b["id"], set())
                    for d in occ_range
                ):
                    open_beds.append((b, adm_day))

        if not open_beds:
            explanations[pid] = (
                f"Aucun lit du service {patient['service_requis']} disponible sur la fenêtre "
                f"[J{admission_days[pid][0]}, J{admission_days[pid][-1]}] "
                f"({', '.join(b['id'] for b in med_compatible_beds)} fermés ou occupés)."
            )
            continue

        # Check if staff or shared equipment capacity blocked admission
        service_staff = staff_capacity.get(patient["service_requis"], {})
        if service_staff and patient["heures_soins"] > 0:
            tight_days = []
            for d in admission_days[pid]:
                cap = float(service_staff.get(str(d), service_staff.get(d, 10**9)))
                used = sum(
                    patient_by_id[other_id]["heures_soins"]
                    for other_id, assigned_bed in assignments.items()
                    if patient_by_id[other_id]["service_requis"].lower() == patient["service_requis"].lower()
                    and admission_for_patient[other_id] <= d < admission_for_patient[other_id] + patient_by_id[other_id]["sejour"]
                )
                if used + patient["heures_soins"] > cap:
                    tight_days.append(f"J{d} ({used:.0f}h/{cap:.0f}h)")
            if len(tight_days) == len(admission_days[pid]):
                explanations[pid] = (
                    f"Quota d'heures de soins infirmiers dépassé dans le service « {patient['service_requis']} » "
                    f"(besoin de {patient['heures_soins']:g}h/j ; disponible dépassé sur {', '.join(tight_days)})."
                )
                continue

        if equipment_capacity and patient["equipements_requis"]:
            blocked_eq = []
            for eq in patient["equipements_requis"]:
                if eq in equipment_capacity:
                    for d in admission_days[pid]:
                        cap = float(equipment_capacity[eq].get(str(d), equipment_capacity[eq].get(d, 10**9)))
                        used = sum(
                            1
                            for other_id in assignments
                            if eq in patient_by_id[other_id]["equipements_requis"]
                            and admission_for_patient[other_id] <= d < admission_for_patient[other_id] + patient_by_id[other_id]["sejour"]
                        )
                        if used + 1 > cap:
                            blocked_eq.append(f"{eq} à J{d}")
            if blocked_eq:
                explanations[pid] = (
                    f"Quota d'équipements partagés saturé ({', '.join(blocked_eq)}) "
                    f"attribué à des patients plus prioritaires."
                )
                continue

        explanations[pid] = (
            f"Capacité saturée sur la fenêtre [J{admission_days[pid][0]}, J{admission_days[pid][-1]}] : "
            f"les lits compatibles ({', '.join(b['id'] for b in med_compatible_beds)}) "
            f"ont été attribués à des patients plus prioritaires ou bloqués par isolement."
        )
    return explanations


def solve(data: dict, params: dict) -> dict:
    """Résout l'affectation dynamique des patients sur un horizon multi-jours."""
    started_at = perf_counter()
    (
        patients,
        beds,
        horizon,
        admission_days,
        unavailable_beds,
        closure_days,
        assignment_costs,
    ) = _prepare_data(data, params)
    compatibilities = data.get("compatibilites", {})
    if not isinstance(compatibilities, dict):
        raise ValueError("« compatibilites » doit être un objet JSON.")
    cost_data = dict(assignment_costs)
    cost_data["__compatibilites__"] = compatibilities

    patient_ids = [patient["id"] for patient in patients]
    bed_ids = [bed["id"] for bed in beds]
    patient_by_id = {patient["id"]: patient for patient in patients}
    bed_by_id = {bed["id"]: bed for bed in beds}
    allowed = []
    pair_costs = {}
    for patient in patients:
        pinned_bed = patient.get("lit_impose", "")
        if pinned_bed and pinned_bed not in bed_by_id:
            raise ValueError(
                f"Lit imposé inconnu « {pinned_bed} » pour le patient {patient['id']}."
            )
        for bed in beds:
            if pinned_bed and bed["id"] != pinned_bed:
                continue
            is_compatible, cost = _compatible(patient, bed, cost_data)
            if not is_compatible:
                continue
            for admission_day in admission_days[patient["id"]]:
                occupied_days = range(
                    admission_day,
                    admission_day + patient["sejour"] + bed["nettoyage"],
                )
                if any(
                    bed["id"] in unavailable_beds
                    or (bed["jours_disponibles"] is not None and day not in bed["jours_disponibles"])
                    or day in bed["jours_occupes"]
                    or bed["occupe"]
                    or not bed["disponible"]
                    or day in closure_days.get(bed["id"], set())
                    for day in occupied_days
                ):
                    continue
                allowed.append((patient["id"], bed["id"], admission_day))
                pair_costs[patient["id"], bed["id"], admission_day] = cost

    import gurobipy as gp
    from gurobipy import GRB

    with gp.Model("M7_affectation_dynamique") as model:
        model.Params.OutputFlag = 0
        x = model.addVars(allowed, vtype=GRB.BINARY, name="affectation")
        waiting = model.addVars(patient_ids, vtype=GRB.BINARY, name="attente")

        for patient_id in patient_ids:
            model.addConstr(
                gp.quicksum(
                    x[patient_id, bed_id, day]
                    for p_id, bed_id, day in allowed
                    if p_id == patient_id
                )
                + waiting[patient_id]
                == 1,
                name=f"affectation_ou_attente_{patient_id}",
            )

        for bed_id in bed_ids:
            bed = bed_by_id[bed_id]
            for day in range(1, horizon + 1):
                initial_occupancy = int(
                    bed["occupe"] or day in bed["jours_occupes"]
                )
                day_available = (
                    bed["disponible"]
                    and bed_id not in unavailable_beds
                    and day not in closure_days.get(bed_id, set())
                    and (
                        bed["jours_disponibles"] is None
                        or day in bed["jours_disponibles"]
                    )
                )
                capacity = int(day_available)
                model.addConstr(
                    initial_occupancy
                    + gp.quicksum(
                        x[patient_id, candidate_bed, admission_day]
                        for patient_id, candidate_bed, admission_day in allowed
                        if candidate_bed == bed_id
                        and admission_day <= day
                        < admission_day
                        + patient_by_id[patient_id]["sejour"]
                        + bed["nettoyage"]
                    )
                    <= capacity,
                    name=f"capacite_lit_{bed_id}_{day}",
                )

        room_capacity = data.get("capacite_chambres", {})
        room_ids = {bed["chambre"] for bed in beds}
        room_isolation = model.addVars(
            [(room_id, day) for room_id in room_ids for day in range(1, horizon + 1)],
            vtype=GRB.BINARY,
            name="chambre_isolement",
        )
        # C10: Non-mixité Homme/Femme en chambre partagée (activée par défaut)
        enforce_room_gender = _as_bool(
            params.get("non_mixite_chambres", data.get("non_mixite_chambres", True)),
            "non_mixite_chambres",
        )
        room_gender = None
        if enforce_room_gender:
            room_gender = model.addVars(
                [
                    (room_id, g, day)
                    for room_id in room_ids
                    for g in ("F", "M")
                    for day in range(1, horizon + 1)
                ],
                vtype=GRB.BINARY,
                name="chambre_sexe",
            )

        for room_id in room_ids:
            room_beds = [bed for bed in beds if bed["chambre"] == room_id]
            capacity = int(
                _number(
                    room_capacity.get(room_id, len(room_beds)),
                    f"capacite chambre {room_id}",
                    minimum=1,
                )
            )
            for day in range(1, horizon + 1):
                initial_occupancy = sum(
                    int(
                        bed["occupe"]
                        or day in bed["jours_occupes"]
                    )
                    for bed in room_beds
                )
                initial_isolation = any(
                    (bed["occupe"] or day in bed["jours_occupes"])
                    and _as_bool(bed.get("occupied_isolation", False), "isolement occupé")
                    for bed in room_beds
                )
                if initial_isolation:
                    model.addConstr(
                        room_isolation[room_id, day] == 1,
                        name=f"isolement_initial_{room_id}_{day}",
                    )
                model.addConstr(
                    initial_occupancy
                    + gp.quicksum(
                        x[patient_id, bed_id, admission_day]
                        for patient_id, bed_id, admission_day in allowed
                        if bed_by_id[bed_id]["chambre"] == room_id
                        and admission_day <= day
                        < admission_day
                        + patient_by_id[patient_id]["sejour"]
                        + bed_by_id[bed_id]["nettoyage"]
                    )
                    <= capacity
                    - (capacity - 1) * room_isolation[room_id, day],
                    name=f"capacite_chambre_{room_id}_{day}",
                )
                for patient_id, bed_id, admission_day in allowed:
                    if (
                        bed_by_id[bed_id]["chambre"] == room_id
                        and patient_by_id[patient_id]["isolement_requis"]
                        and admission_day <= day
                        < admission_day
                        + patient_by_id[patient_id]["sejour"]
                        + bed_by_id[bed_id]["nettoyage"]
                    ):
                        model.addConstr(
                            room_isolation[room_id, day]
                            >= x[patient_id, bed_id, admission_day],
                            name=f"chambre_isolement_{room_id}_{day}_{patient_id}",
                        )
                if enforce_room_gender and len(room_beds) > 1:
                    model.addConstr(
                        room_gender[room_id, "F", day] + room_gender[room_id, "M", day] <= 1,
                        name=f"non_mixite_chambre_{room_id}_{day}",
                    )
                    for patient_id, bed_id, admission_day in allowed:
                        p_gender = patient_by_id[patient_id]["sexe_norm"]
                        if (
                            p_gender in ("F", "M")
                            and bed_by_id[bed_id]["chambre"] == room_id
                            and admission_day <= day
                            < admission_day + patient_by_id[patient_id]["sejour"]
                        ):
                            model.addConstr(
                                x[patient_id, bed_id, admission_day]
                                <= room_gender[room_id, p_gender, day],
                                name=f"sexe_chambre_{room_id}_{day}_{patient_id}_{bed_id}_{admission_day}",
                            )

        staff_capacity = params.get(
            "capacite_soins", data.get("capacite_soins", {})
        )
        for service, by_day in staff_capacity.items():
            for day_key, capacity_value in by_day.items():
                day = int(day_key)
                if not 1 <= day <= horizon:
                    continue
                capacity = _number(
                    capacity_value,
                    f"capacite soins {service} jour {day}",
                )
                model.addConstr(
                    gp.quicksum(
                        patient_by_id[patient_id]["heures_soins"] * x[
                            patient_id, bed_id, admission_day
                        ]
                        for patient_id, bed_id, admission_day in allowed
                        if bed_by_id[bed_id]["service"].lower() == service.lower()
                        and admission_day <= day
                        < admission_day
                        + patient_by_id[patient_id]["sejour"]
                    )
                    <= capacity,
                    name=f"capacite_soins_{service}_{day}",
                )

        equipment_capacity = params.get(
            "capacite_equipements", data.get("capacite_equipements", {})
        )
        for equipment, by_day in equipment_capacity.items():
            for day_key, capacity_value in by_day.items():
                day = int(day_key)
                if not 1 <= day <= horizon:
                    continue
                model.addConstr(
                    gp.quicksum(
                        x[patient_id, bed_id, admission_day]
                        for patient_id, bed_id, admission_day in allowed
                        if equipment in patient_by_id[patient_id]["equipements_requis"]
                        and admission_day <= day
                        < admission_day + patient_by_id[patient_id]["sejour"]
                    )
                    <= _number(
                        capacity_value,
                        f"capacité équipement {equipment} jour {day}",
                    ),
                    name=f"capacite_equipement_{equipment}_{day}",
                )

        occupancy = gp.quicksum(
            patient["urgence"] * waiting[patient["id"]]
            for patient in patients
        )
        delay = gp.quicksum(
            patient_by_id[patient_id]["urgence"]
            * (day - patient_by_id[patient_id]["arrivee"])
            * x[patient_id, bed_id, day]
            for patient_id, bed_id, day in allowed
        )
        assignment_cost = gp.quicksum(
            pair_costs[patient_id, bed_id, day] * x[patient_id, bed_id, day]
            for patient_id, bed_id, day in allowed
        )

        objective_values = []
        for priority, objective, objective_name in (
            (3, occupancy, "non_admission_ponderee"),
            (2, delay, "attente_ponderee_urgence"),
            (1, assignment_cost, "cout_affectation"),
        ):
            model.setObjective(objective, GRB.MINIMIZE)
            model.optimize()
            if model.Status != GRB.OPTIMAL:
                break
            optimum = objective.getValue()
            objective_values.append(optimum)
            if priority > 1:
                model.addConstr(
                    objective <= optimum + 1e-6,
                    name=f"fixer_{objective_name}",
                )

        if model.Status != GRB.OPTIMAL:
            return {
                "statut": "infaisable",
                "objectif": None,
                "solution": {
                    "affectations": {},
                    "liste_attente": patient_ids,
                    "explications_attente": {
                        pid: "Le problème global est mathématiquement infaisable (vérifiez la cohérence des lits initialement occupés)."
                        for pid in patient_ids
                    },
                    "taux_occupation": {},
                    "cout_total": None,
                    "patients_hospitalises_service_jour": {},
                },
                "temps": perf_counter() - started_at,
            }

        assignments = {}
        admission_for_patient = {}
        for patient_id, bed_id, day in allowed:
            if x[patient_id, bed_id, day].X > 0.5:
                assignments[patient_id] = bed_id
                admission_for_patient[patient_id] = day

        waiting_list = [
            patient_id for patient_id in patient_ids if waiting[patient_id].X > 0.5
        ]
        isolated_rooms_by_day = {
            (r_id, d): (room_isolation[r_id, d].X > 0.5)
            for r_id in room_ids
            for d in range(1, horizon + 1)
        }

        occupancy_by_service_day = {}
        hospitalized_by_service_day = {}
        free_beds_by_service_day = {}
        blocked_isolation_by_service_day = {}
        occupancy_rates = {}
        services_sorted = sorted({bed["service"] for bed in beds})
        for day in range(1, horizon + 1):
            for service in services_sorted:
                active_beds = [
                    bed
                    for bed in beds
                    if bed["service"] == service
                    and bed["disponible"]
                    and bed["id"] not in unavailable_beds
                    and day not in closure_days.get(bed["id"], set())
                    and (
                        bed["jours_disponibles"] is None
                        or day in bed["jours_disponibles"]
                    )
                ]
                occupied_beds_set = set()
                for bed in active_beds:
                    is_occ = (
                        bed["occupe"]
                        or day in bed["jours_occupes"]
                        or any(
                            assigned_bed == bed["id"]
                            and admission_day <= day
                            < admission_day
                            + patient_by_id[patient_id]["sejour"]
                            + bed["nettoyage"]
                            for patient_id, assigned_bed in assignments.items()
                            for admission_day in [admission_for_patient[patient_id]]
                        )
                    )
                    if is_occ:
                        occupied_beds_set.add(bed["id"])

                occupied_count = len(occupied_beds_set)
                blocked_by_iso = sum(
                    1
                    for bed in active_beds
                    if bed["id"] not in occupied_beds_set
                    and isolated_rooms_by_day.get((bed["chambre"], day), False)
                )
                effective_occupied = min(len(active_beds), occupied_count + blocked_by_iso)
                hospitalized_count = sum(
                    int(
                        bed["occupe"]
                        or day in bed["jours_occupes"]
                        or any(
                            assigned_bed == bed["id"]
                            and admission_day <= day
                            < admission_day
                            + patient_by_id[patient_id]["sejour"]
                            for patient_id, assigned_bed in assignments.items()
                            for admission_day in [admission_for_patient[patient_id]]
                        )
                    )
                    for bed in active_beds
                )
                key = f"{service}|{day}"
                occupancy_by_service_day[key] = effective_occupied
                hospitalized_by_service_day[key] = hospitalized_count
                blocked_isolation_by_service_day[key] = blocked_by_iso
                free_beds_by_service_day[key] = max(
                    0, len(active_beds) - effective_occupied
                )
                occupancy_rates[key] = (
                    effective_occupied / len(active_beds) if active_beds else 0.0
                )

        # Calendrier détaillé lit par lit et jour par jour pour l'affichage visuel (Gantt / Grille)
        planning_lits = []
        for bed in beds:
            b_id = bed["id"]
            days_cells = []
            for day in range(1, horizon + 1):
                is_closed = (
                    not bed["disponible"]
                    or b_id in unavailable_beds
                    or day in closure_days.get(b_id, set())
                    or (bed["jours_disponibles"] is not None and day not in bed["jours_disponibles"])
                )
                assigned_pid = None
                cell_state = "free"
                cell_label = "Libre"
                cell_detail = f"Lit {b_id} disponible"

                for pid, assigned_bed in assignments.items():
                    if assigned_bed != b_id:
                        continue
                    adm = admission_for_patient[pid]
                    stay = patient_by_id[pid]["sejour"]
                    clean = bed["nettoyage"]
                    if adm <= day < adm + stay:
                        assigned_pid = pid
                        p_obj = patient_by_id[pid]
                        cell_state = "isolated" if p_obj["isolement_requis"] else "occupied"
                        cell_label = pid
                        cell_detail = (
                            f"Patient {pid} (Urgence {p_obj['urgence']:g}, "
                            f"Séjour J{adm}→J{adm + stay - 1}"
                            + (", Isolement" if p_obj["isolement_requis"] else "")
                            + ")"
                        )
                        break
                    elif adm + stay <= day < adm + stay + clean:
                        cell_state = "cleaning"
                        cell_label = "Nettoyage"
                        cell_detail = f"Désinfection/nettoyage après sortie de {pid}"
                        break

                if cell_state == "free":
                    if bed["occupe"] or day in bed["jours_occupes"]:
                        cell_state = "initial_occupied"
                        occ_label = bed.get("patient_actuel") or "Occupé (init.)"
                        cell_label = occ_label
                        cell_detail = (
                            f"Occupé par {occ_label} (patient déjà hospitalisé)"
                            if bed.get("patient_actuel")
                            else "Patient déjà hospitalisé avant le début du planning"
                        )
                    elif is_closed:
                        cell_state = "closed"
                        cell_label = "Fermé / Maint."
                        cell_detail = "Lit indisponible ou en maintenance"
                    elif isolated_rooms_by_day.get((bed["chambre"], day), False):
                        cell_state = "blocked_iso"
                        cell_label = "Bloqué (Isol.)"
                        cell_detail = f"Chambre {bed['chambre']} privatisée par un patient en isolement"

                days_cells.append(
                    {
                        "jour": day,
                        "etat": cell_state,
                        "label": cell_label,
                        "patient_id": assigned_pid,
                        "detail": cell_detail,
                    }
                )
            planning_lits.append(
                {
                    "lit_id": b_id,
                    "hopital": bed["hopital"],
                    "bloc": bed.get("bloc", ""),
                    "service": bed["service"],
                    "chambre": bed["chambre"],
                    "isolement": bed["isolement_autorise"],
                    "niveau_soins": bed["niveau_soins"],
                    "equipements": sorted(bed["equipements"]),
                    "cout": bed["cout"],
                    "patient_actuel": bed.get("patient_actuel", ""),
                    "jours": days_cells,
                }
            )

        details_admissions = []
        for pid, b_id in assignments.items():
            p_obj = patient_by_id[pid]
            b_obj = bed_by_id[b_id]
            adm = admission_for_patient[pid]
            wait = adm - p_obj["arrivee"]
            details_admissions.append(
                {
                    "patient_id": pid,
                    "nom": p_obj.get("nom", pid),
                    "service": p_obj["service_requis"],
                    "urgence": p_obj["urgence"],
                    "sexe": p_obj["sexe_norm"],
                    "isolement": p_obj["isolement_requis"],
                    "lit_id": b_id,
                    "lit_impose": bool(p_obj.get("lit_impose")),
                    "bloc": b_obj.get("bloc", ""),
                    "chambre": b_obj["chambre"],
                    "hopital": b_obj["hopital"],
                    "jour_arrivee": p_obj["arrivee"],
                    "jour_admission": adm,
                    "jour_sortie": adm + p_obj["sejour"] - 1,
                    "duree_sejour": p_obj["sejour"],
                    "jours_attente": wait,
                    "cout": pair_costs[pid, b_id, adm],
                }
            )

        explications_attente = _explain_waiting_patients(
            waiting_list,
            patients,
            beds,
            cost_data,
            admission_days,
            unavailable_beds,
            closure_days,
            assignments,
            admission_for_patient,
            staff_capacity,
            equipment_capacity,
        )
        details_attente = [
            {
                "patient_id": pid,
                "nom": patient_by_id[pid].get("nom", pid),
                "service": patient_by_id[pid]["service_requis"],
                "urgence": patient_by_id[pid]["urgence"],
                "jour_arrivee": patient_by_id[pid]["arrivee"],
                "duree_sejour": patient_by_id[pid]["sejour"],
                "attente_max": patient_by_id[pid]["attente_max"],
                "isolement": patient_by_id[pid]["isolement_requis"],
                "equipements": sorted(patient_by_id[pid]["equipements_requis"]),
                "raison": explications_attente.get(pid, "Capacité saturée sur la période demandée."),
            }
            for pid in waiting_list
        ]

        wait_days = {
            patient_id: admission_for_patient[patient_id]
            - patient_by_id[patient_id]["arrivee"]
            for patient_id in admission_for_patient
        }
        total_cost = float(assignment_cost.getValue())
        hospitalized_by_service = {
            service: hospitalized_by_service_day.get(
                f"{service}|{horizon}", 0
            )
            for service in services_sorted
        }
        cumul_journees_service = {
            service: sum(
                hospitalized_by_service_day.get(f"{service}|{d}", 0)
                for d in range(1, horizon + 1)
            )
            for service in services_sorted
        }

        comparison = _hungarian_day1_snapshot(
            patients,
            beds,
            cost_data,
            unavailable_beds,
            closure_days,
        )
        return {
            "statut": "optimal",
            "objectif": total_cost,
            "solution": {
                "affectations": assignments,
                "dates_admission": admission_for_patient,
                "jours_attente": wait_days,
                "liste_attente": waiting_list,
                "motifs_attente": explications_attente,
                "explications_attente": explications_attente,
                "details_admissions": details_admissions,
                "details_attente": details_attente,
                "planning_lits": planning_lits,
                "taux_occupation": occupancy_rates,
                "occupation_par_service_jour": occupancy_by_service_day,
                "lits_libres_par_service_jour": free_beds_by_service_day,
                "lits_bloques_isolement_par_service_jour": blocked_isolation_by_service_day,
                "patients_hospitalises_par_service": hospitalized_by_service,
                "patients_hospitalises_service_jour": hospitalized_by_service_day,
                "journees_hospitalisation_par_service": cumul_journees_service,
                "patients_affectes": len(assignments),
                "cout_total": total_cost,
                "valeurs_objectifs": {
                    "non_admission_ponderee": objective_values[0],
                    "attente_ponderee_urgence": objective_values[1],
                    "cout_affectation": objective_values[2],
                },
                "comparaison_scipy": comparison,
                "comparaison_scipy_j1": comparison,
                "kpi": {
                    "attente_moyenne_jours": (
                        sum(wait_days.values()) / len(wait_days) if wait_days else 0.0
                    ),
                    "attente_max_jours": max(wait_days.values(), default=0),
                    "patients_non_affectes": len(waiting_list),
                    "taux_admission_pct": (
                        round(100.0 * len(assignments) / len(patients), 1)
                        if patients
                        else 100.0
                    ),
                },
            },
            "temps": perf_counter() - started_at,
        }


def _hungarian_day1_snapshot(
    patients: list,
    beds: list,
    cost_data: dict,
    unavailable_beds: set[str],
    closure_days: dict,
) -> dict | None:
    """Compare au solveur hongrois sur une instance statique de référence au Jour 1."""
    if not patients or not beds:
        return None
    started_at = perf_counter()
    from scipy.optimize import linear_sum_assignment

    static_costs = {}
    for p in patients:
        if p["arrivee"] > 1:
            continue
        for b in beds:
            if (
                not b["disponible"]
                or b["occupe"]
                or b["id"] in unavailable_beds
                or 1 in b["jours_occupes"]
                or 1 in closure_days.get(b["id"], set())
                or (b["jours_disponibles"] is not None and 1 not in b["jours_disponibles"])
            ):
                continue
            comp, cost = _compatible(p, b, cost_data)
            if comp:
                static_costs[p["id"], b["id"]] = cost

    patient_ids = [p["id"] for p in patients]
    bed_ids = [b["id"] for b in beds]
    maximum_cost = max(static_costs.values(), default=0.0)
    penalty_scale = (maximum_cost + 1) * (len(patient_ids) + len(bed_ids) + 1)
    waiting_penalties = {
        p["id"]: p["urgence"] * penalty_scale for p in patients
    }
    forbidden_penalty = max(waiting_penalties.values(), default=0) * (
        len(patient_ids) + 1
    ) + penalty_scale
    cost_matrix = [
        [
            static_costs.get((pid, bid), forbidden_penalty)
            for bid in bed_ids
        ]
        + [waiting_penalties[pid]] * len(patient_ids)
        for pid in patient_ids
    ]
    rows, columns = linear_sum_assignment(cost_matrix)
    assignments = {
        patient_ids[row]: bed_ids[column]
        for row, column in zip(rows, columns)
        if column < len(bed_ids)
        and (patient_ids[row], bed_ids[column]) in static_costs
    }
    return {
        "libelle": "Méthode Hongroise (statique 1j)",
        "methode": "scipy.optimize.linear_sum_assignment",
        "affectations": assignments,
        "patients_admis": len(assignments),
        "liste_attente": [pid for pid in patient_ids if pid not in assignments],
        "objectif": float(
            sum(static_costs[pid, bid] for pid, bid in assignments.items())
        ),
        "temps": perf_counter() - started_at,
        "contraintes_prises_en_compte": [
            "Service médical requis",
            "Niveau de soins",
            "Isolement du lit",
            "Équipements du lit",
            "Disponibilité au Jour 1",
        ],
    }
