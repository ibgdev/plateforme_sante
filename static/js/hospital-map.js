/**
 * M7 — Interactive Hospital Digital Twin & GSAP Motion Controller
 * Consumes real backend data injected by Flask/Jinja2 and Gurobi optimization endpoints.
 */
(function () {
    "use strict";

    const prefersReducedMotion = window.matchMedia &&
        window.matchMedia("(prefers-reduced-motion: reduce)").matches;

    const hasGSAP = () => typeof window.gsap !== "undefined";

    const DEPT_LABELS = {
        cardiologie: { label: "Cardiologie", icon: "fa-solid fa-heart-pulse", station: "Poste Soins Cardio A1" },
        pneumologie: { label: "Pneumologie", icon: "fa-solid fa-lungs", station: "Poste Pneumo A2" },
        reanimation: { label: "Réanimation (ICU)", icon: "fa-solid fa-bolt", station: "Centrale Monitoring Réa" },
        urgences: { label: "Urgences (UHCD)", icon: "fa-solid fa-truck-medical", station: "Accueil & Triage Urgences" },
        chirurgie: { label: "Chirurgie", icon: "fa-solid fa-scissors", station: "Poste Post-Opératoire C1" },
        infectiologie: { label: "Infectiologie", icon: "fa-solid fa-shield-virus", station: "Sas Pression Négative C2" },
        pediatrie: { label: "Pédiatrie", icon: "fa-solid fa-child", station: "Poste Pédiatrique D1" },
        neurologie: { label: "Neurologie", icon: "fa-solid fa-brain", station: "Unité Neuro-Vasculaire" }
    };

    function formatDeptName(key) {
        const clean = String(key || "").toLowerCase().trim();
        return DEPT_LABELS[clean]?.label || (clean.charAt(0).toUpperCase() + clean.slice(1));
    }

    function animateCounter(el, targetVal, suffix = "", decimals = 0) {
        if (!el) return;
        const end = Number(targetVal) || 0;
        if (prefersReducedMotion || !hasGSAP()) {
            el.textContent = end.toFixed(decimals) + suffix;
            return;
        }
        const proxy = { val: Number(el.dataset.currentVal || 0) };
        el.dataset.currentVal = String(end);
        window.gsap.to(proxy, {
            val: end,
            duration: 0.75,
            ease: "power2.out",
            onUpdate() {
                el.textContent = proxy.val.toFixed(decimals) + suffix;
            }
        });
    }

    function initHospitalCommandCenter() {
        const root = document.getElementById("m7-command-center");
        if (!root || !window.M7_BOOT_DATA) return;

        const state = {
            hospital: window.M7_BOOT_DATA.savedHospital || { lits: [], blocs: [] },
            pendingPatients: (window.M7_BOOT_DATA.savedHospital && window.M7_BOOT_DATA.savedHospital.patients_attente_urgences) || [],
            allocationResult: window.M7_BOOT_DATA.initialOptimization || null,
            beforeAfter: window.M7_BOOT_DATA.initialBeforeAfter || null,
            selectedHospitalFilter: "ALL",
            selectedDepartment: null,
            selectedRoom: null,
            selectedBed: null,
            zoomScale: 1,
            heatmapMode: false,
            searchQuery: "",
            finder: {
                department: "ALL",
                careLevel: 0,
                isolationOnly: false,
                availableOnly: true,
                equipments: new Set()
            }
        };

        const els = {
            viewport: document.getElementById("m7-map-viewport"),
            floor: document.getElementById("m7-hospital-floor"),
            topWings: document.getElementById("m7-wings-north"),
            bottomWings: document.getElementById("m7-wings-south"),
            jumpBar: document.getElementById("m7-dept-jumpbar"),
            breadcrumbs: document.getElementById("m7-map-breadcrumbs"),
            drawer: document.getElementById("m7-context-drawer"),
            drawerBackdrop: document.getElementById("m7-drawer-backdrop"),
            drawerKicker: document.getElementById("m7-drawer-kicker"),
            drawerTitle: document.getElementById("m7-drawer-title"),
            drawerBody: document.getElementById("m7-drawer-body"),
            tooltip: document.getElementById("m7-map-tooltip"),
            deptBars: document.getElementById("m7-dept-occupancy-bars"),
            deptTableBody: document.getElementById("m7-dept-comparison-tbody"),
            alertsList: document.getElementById("m7-urgent-alerts-list"),
            notifBadge: document.getElementById("m7-notif-count"),
            finderSummary: document.getElementById("m7-finder-summary"),
            allocationBanner: document.getElementById("m7-allocation-banner"),
            hospitalSelector: document.getElementById("m7-hospital-selector"),
            globalSearch: document.getElementById("m7-global-search")
        };

        // ------------------------------------------------------------------
        // Data Aggregation (100% Data-Driven from Real Backend State)
        // ------------------------------------------------------------------
        function getFilteredBeds() {
            const allBeds = state.hospital.lits || [];
            if (state.selectedHospitalFilter === "ALL") return allBeds;
            return allBeds.filter((b) => (b.hospital_id || "CHR-Nord") === state.selectedHospitalFilter);
        }

        function getBedEffectiveStatus(bed) {
            const alloc = state.allocationResult?.solution?.affectations || {};
            const admDays = state.allocationResult?.solution?.dates_admission || {};
            const details = state.allocationResult?.solution?.details_admissions || [];

            // Check if newly allocated by Gurobi optimization
            const assignedEntry = details.find((d) => d.lit_id === bed.id);
            if (assignedEntry) {
                return {
                    code: "reserved",
                    isNewAllocation: true,
                    label: "Nouvelle affectation (Gurobi)",
                    patientName: assignedEntry.nom || assignedEntry.patient_id,
                    patientId: assignedEntry.patient_id,
                    urgency: assignedEntry.urgence,
                    arrivalDay: assignedEntry.jour_arrivee,
                    admissionDay: assignedEntry.jour_admission,
                    dischargeDay: assignedEntry.jour_sortie,
                    stayDuration: assignedEntry.duree_sejour,
                    isolationActive: Boolean(assignedEntry.isolement)
                };
            }

            // Fallback check in simple affectations map
            for (const [pid, bid] of Object.entries(alloc)) {
                if (bid === bed.id) {
                    const pObj = state.pendingPatients.find((p) => p.id === pid) || {};
                    const adm = admDays[pid] || 1;
                    const stay = Number(pObj.stay_duration || 2);
                    return {
                        code: "reserved",
                        isNewAllocation: true,
                        label: "Réservé / Affecté (Gurobi)",
                        patientName: pObj.nom || pid,
                        patientId: pid,
                        urgency: pObj.urgency || 5,
                        arrivalDay: pObj.arrival_day || 1,
                        admissionDay: adm,
                        dischargeDay: adm + stay - 1,
                        stayDuration: stay,
                        isolationActive: Boolean(pObj.isolation_required)
                    };
                }
            }

            if (!bed.available && !bed.occupied) {
                return {
                    code: "unavailable",
                    isNewAllocation: false,
                    label: "Indisponible / Maintenance",
                    patientName: bed.occupant_name || "Maintenance technique",
                    patientId: null
                };
            }

            if (bed.occupied) {
                const fullName = (bed.occupant_prenom || bed.occupant_nom)
                    ? `${bed.occupant_prenom || ""} ${bed.occupant_nom || ""}`.trim()
                    : (bed.occupant_name || "Patient hospitalisé");
                const gCode = String(bed.occupied_gender || "").toUpperCase();
                const gLabel = gCode === "F" ? "Femme" : (gCode === "M" ? "Homme" : "Non précisé");
                return {
                    code: "occupied",
                    isNewAllocation: false,
                    label: bed.occupied_isolation ? "Occupé (Isolement actif)" : "Occupé",
                    patientName: fullName,
                    patientAge: bed.occupant_age ?? null,
                    patientGenderLabel: gLabel,
                    patientId: bed.occupant_id || "HOSP-ACTUEL",
                    urgency: bed.occupied_isolation ? 9 : 5,
                    arrivalDay: bed.admission_date || "Date d'entrée non renseignée",
                    dischargeDay: bed.expected_discharge_date || "Non précisée",
                    stayDuration: bed.stay_duration || null,
                    isolationActive: Boolean(bed.occupied_isolation)
                };
            }

            // Check if room-mate has active isolation locking this room
            const roomBeds = getFilteredBeds().filter((b) => (b.room_id || b.id) === (bed.room_id || bed.id));
            const roomLockedByIso = roomBeds.some((mate) => mate.id !== bed.id && mate.occupied && mate.occupied_isolation);
            if (roomLockedByIso) {
                return {
                    code: "blocked-iso",
                    isNewAllocation: false,
                    label: "Condamné (Chambre en isolement)",
                    patientName: "Bloqué par isolement voisin",
                    patientId: null
                };
            }

            return {
                code: "available",
                isNewAllocation: false,
                label: "Disponible immédiatement",
                patientName: null,
                patientId: null
            };
        }

        function buildDepartmentsModel() {
            const beds = getFilteredBeds();
            const deptMap = new Map();

            for (const bed of beds) {
                const srvKey = String(bed.service || "general").toLowerCase().trim();
                if (!deptMap.has(srvKey)) {
                    deptMap.set(srvKey, {
                        key: srvKey,
                        name: formatDeptName(srvKey),
                        icon: DEPT_LABELS[srvKey]?.icon || "fa-solid fa-hospital",
                        station: DEPT_LABELS[srvKey]?.station || `Poste Infirmier ${formatDeptName(srvKey)}`,
                        wing: bed.bloc || "Aile Principale",
                        beds: [],
                        roomsMap: new Map()
                    });
                }
                const dept = deptMap.get(srvKey);
                const eff = getBedEffectiveStatus(bed);
                const enrichedBed = { ...bed, effective: eff };
                dept.beds.push(enrichedBed);

                const rId = bed.room_id || bed.id;
                if (!dept.roomsMap.has(rId)) {
                    dept.roomsMap.set(rId, {
                        id: rId,
                        departmentKey: srvKey,
                        departmentName: dept.name,
                        wing: dept.wing,
                        beds: []
                    });
                }
                dept.roomsMap.get(rId).beds.push(enrichedBed);
            }

            const departments = [];
            for (const dept of deptMap.values()) {
                const total = dept.beds.length;
                const unavailable = dept.beds.filter((b) => b.effective.code === "unavailable").length;
                const occupied = dept.beds.filter((b) =>
                    b.effective.code === "occupied" || b.effective.code === "reserved"
                ).length;
                const blockedIso = dept.beds.filter((b) => b.effective.code === "blocked-iso").length;
                const available = dept.beds.filter((b) => b.effective.code === "available").length;
                const exploitable = Math.max(1, total - unavailable);
                const occupancyPct = Math.round(((occupied + blockedIso) / exploitable) * 100);
                const waitingForDept = state.pendingPatients.filter(
                    (p) => String(p.service || p.service_requis || "").toLowerCase() === dept.key
                );

                let heatLevel = "low";
                if (occupancyPct >= 90) heatLevel = "full";
                else if (occupancyPct >= 70) heatLevel = "high";
                else if (occupancyPct >= 40) heatLevel = "medium";

                const rooms = [...dept.roomsMap.values()].map((rm) => {
                    const rmOcc = rm.beds.filter((b) => b.effective.code === "occupied" || b.effective.code === "reserved").length;
                    const rmAvail = rm.beds.filter((b) => b.effective.code === "available").length;
                    const rmIsoCapable = rm.beds.some((b) => Boolean(b.isolation));
                    const rmIsoActive = rm.beds.some((b) => Boolean(b.effective.isolationActive));
                    const eqSet = new Set();
                    rm.beds.forEach((b) => (b.equipment || []).forEach((e) => eqSet.add(e)));
                    return {
                        ...rm,
                        capacity: rm.beds.length,
                        occupied: rmOcc,
                        available: rmAvail,
                        isolationCapable: rmIsoCapable,
                        isolationActive: rmIsoActive,
                        roomType: rmIsoCapable
                            ? (rm.beds.length > 1 ? "Chambre Double Isolement" : "Box Isolement Individuel")
                            : (rm.beds.length > 1 ? `Chambre Partagée (${rm.beds.length} lits)` : "Chambre Individuelle"),
                        equipments: [...eqSet]
                    };
                });

                departments.push({
                    key: dept.key,
                    name: dept.name,
                    icon: dept.icon,
                    station: dept.station,
                    wing: dept.wing,
                    total,
                    occupied,
                    available,
                    unavailable,
                    blockedIso,
                    occupancyPct,
                    heatLevel,
                    waitingPatients: waitingForDept,
                    rooms,
                    beds: dept.beds
                });
            }

            return departments;
        }

        function matchesSmartFinder(bed) {
            const f = state.finder;
            const q = state.searchQuery.toLowerCase().trim();

            if (q) {
                const hay = [
                    bed.id,
                    bed.room_id,
                    bed.service,
                    bed.effective.patientName || "",
                    bed.bloc || ""
                ].join(" ").toLowerCase();
                return hay.includes(q);
            }

            const anyFinderFilter =
                f.department !== "ALL" ||
                f.careLevel > 0 ||
                f.isolationOnly ||
                f.equipments.size > 0;

            if (!anyFinderFilter) return false;

            if (f.department !== "ALL" && String(bed.service).toLowerCase() !== f.department) return false;
            if (f.availableOnly && bed.effective.code !== "available") return false;
            if (Number(bed.care_level || 0) < f.careLevel) return false;
            if (f.isolationOnly && !bed.isolation) return false;

            const bedEq = new Set((bed.equipment || []).map((e) => String(e).toLowerCase()));
            for (const req of f.equipments) {
                if (!bedEq.has(req)) return false;
            }
            return true;
        }

        // ------------------------------------------------------------------
        // Render Architectural Floor Map & Dashboard Panels
        // ------------------------------------------------------------------
        function renderAll(animateEntrance = false) {
            const departments = buildDepartmentsModel();
            renderKPIs(departments);
            renderJumpBar(departments);
            renderArchitecturalMap(departments, animateEntrance);
            renderDepartmentChartsAndComparison(departments);
            renderUrgentAlerts(departments);
            renderBreadcrumbs(departments);
            updateFinderSummary(departments);
            populateHospitalSelector();
        }

        function populateHospitalSelector() {
            if (!els.hospitalSelector || els.hospitalSelector.dataset.initialized === "1") return;
            const hospitals = [...new Set((state.hospital.lits || []).map((b) => b.hospital_id || "CHR-Nord"))];
            els.hospitalSelector.innerHTML = `<option value="ALL">Tous les sites (${hospitals.join(", ")})</option>` +
                hospitals.map((h) => `<option value="${h}">${h}</option>`).join("");
            els.hospitalSelector.dataset.initialized = "1";
        }

        function renderKPIs(departments) {
            const totals = departments.reduce(
                (acc, d) => {
                    acc.total += d.total;
                    acc.occupied += d.occupied;
                    acc.available += d.available;
                    acc.unavailable += d.unavailable;
                    acc.blockedIso += d.blockedIso;
                    return acc;
                },
                { total: 0, occupied: 0, available: 0, unavailable: 0, blockedIso: 0 }
            );
            const exploitable = Math.max(1, totals.total - totals.unavailable);
            const occRate = ((totals.occupied + totals.blockedIso) / exploitable) * 100;

            const waitingCount = state.allocationResult
                ? (state.allocationResult.solution?.liste_attente || []).length
                : state.pendingPatients.length;

            animateCounter(document.getElementById("kpi-total-beds"), totals.total);
            animateCounter(document.getElementById("kpi-occupied-beds"), totals.occupied);
            animateCounter(document.getElementById("kpi-available-beds"), totals.available);
            animateCounter(document.getElementById("kpi-unavailable-beds"), totals.unavailable);
            animateCounter(document.getElementById("kpi-hospitalized-patients"), totals.occupied);
            animateCounter(document.getElementById("kpi-waiting-patients"), waitingCount);
            animateCounter(document.getElementById("kpi-occupancy-rate"), occRate, "%", 1);
        }

        function renderJumpBar(departments) {
            if (!els.jumpBar) return;
            const allActive = !state.selectedDepartment ? "is-active" : "";
            let html = `<button type="button" class="m7-dept-chip ${allActive}" data-jump-dept="">Vue Globale Hôpital (${departments.length} services)</button>`;
            for (const d of departments) {
                const active = state.selectedDepartment === d.key ? "is-active" : "";
                html += `
                    <button type="button" class="m7-dept-chip ${active}" data-jump-dept="${d.key}">
                        <span><i class="${d.icon}" aria-hidden="true"></i> ${d.name}</span>
                        <span class="m7-dept-chip-pct">${d.available}/${d.total} ${d.available > 1 ? "libres" : "libre"} · ${d.occupancyPct}%</span>
                    </button>
                `;
            }
            els.jumpBar.innerHTML = html;
        }

        function buildDepartmentHtml(dept) {
            const isSelected = state.selectedDepartment === dept.key;
            const isDimmed = state.selectedDepartment && state.selectedDepartment !== dept.key;
            const occClass = dept.occupancyPct >= 85 ? "occ-high" : (dept.occupancyPct >= 55 ? "occ-med" : "occ-low");

            const roomsHtml = dept.rooms.map((room) => {
                const roomSelected = state.selectedRoom === room.id ? "is-selected" : "";
                const roomIsoClass = room.isolationCapable ? "room-isolation" : "";

                const bedsHtml = room.beds.map((bed) => {
                    const eff = bed.effective;
                    const finderHit = matchesSmartFinder(bed);
                    const bedSelected = state.selectedBed === bed.id ? "is-selected" : "";
                    const newAllocClass = eff.isNewAllocation ? "is-new-allocation" : "";
                    const isoClass = bed.isolation ? "has-isolation-badge" : "";
                    const finderClass = finderHit ? "is-finder-match" : "";

                    let shortTag = "Libre";
                    if (eff.code === "occupied") shortTag = eff.patientName ? eff.patientName.split(" ")[0] : "Occupé";
                    else if (eff.code === "reserved") shortTag = `${eff.patientId}`;
                    else if (eff.code === "unavailable") shortTag = "Maint.";
                    else if (eff.code === "blocked-iso") shortTag = "Isol.";

                    return `
                        <div class="m7-hospital-bed status-${eff.code} ${isoClass} ${newAllocClass} ${finderClass} ${bedSelected}"
                             data-bed-id="${bed.id}"
                             data-room-id="${room.id}"
                             data-dept-key="${dept.key}"
                             data-tooltip="Lit ${bed.id} (${dept.name}) — ${eff.label}${eff.patientName ? ' · ' + eff.patientName : ''} · Soins niv. ${bed.care_level}">
                            <span class="m7-bed-id-text">${bed.id}</span>
                            <span class="m7-bed-tag">${shortTag}</span>
                        </div>
                    `;
                }).join("");

                return `
                    <div class="m7-hospital-room ${roomIsoClass} ${roomSelected}"
                         data-room-id="${room.id}"
                         data-dept-key="${dept.key}">
                        <div class="m7-room-top">
                            <span>Ch. ${room.id}</span>
                            ${room.isolationCapable ? '<span class="m7-room-iso-icon" title="Zone Isolement">ISO</span>' : `<span>${room.occupied}/${room.capacity}</span>`}
                        </div>
                        <div class="m7-room-beds">
                            ${bedsHtml}
                        </div>
                    </div>
                `;
            }).join("");

            return `
                <article class="m7-hospital-department ${isSelected ? "is-selected" : ""} ${isDimmed ? "is-dimmed" : ""}"
                         data-dept-key="${dept.key}"
                         data-heat="${dept.heatLevel}">
                    <div class="m7-dept-header">
                        <div>
                            <div class="m7-dept-name">
                                <span><i class="${dept.icon}" aria-hidden="true"></i></span>
                                <span>${dept.name}</span>
                            </div>
                            <span class="m7-dept-wing-tag">${dept.wing} · ${dept.station}</span>
                        </div>
                        <span class="m7-dept-occ-badge ${occClass}">${dept.occupancyPct}% occ.</span>
                    </div>
                    <div class="m7-dept-mini-bar">
                        <div class="m7-dept-mini-fill" style="width:${Math.min(100, dept.occupancyPct)}%; background:${dept.occupancyPct >= 85 ? '#e11d48' : (dept.occupancyPct >= 60 ? '#d97706' : '#0d9488')};"></div>
                    </div>
                    <div style="display:flex; justify-content:space-between; font-size:0.73rem; color:#475569; margin-bottom:0.6rem; font-weight:600;">
                        <span><i class="fa-solid fa-check" aria-hidden="true"></i> ${dept.available} libre(s)</span>
                        <span><i class="fa-solid fa-bed" aria-hidden="true"></i> ${dept.occupied} occupé(s)</span>
                        <span><i class="fa-solid fa-screwdriver-wrench" aria-hidden="true"></i> ${dept.unavailable} maint.</span>
                    </div>
                    <div class="m7-dept-rooms">
                        ${roomsHtml}
                    </div>
                </article>
            `;
        }

        function renderArchitecturalMap(departments, animateEntrance = false) {
            if (!els.topWings || !els.bottomWings) return;
            if (departments.length === 0) {
                els.topWings.innerHTML = `
                    <div class="m7-empty-hospital-state">
                        <div style="font-size:2rem; margin-bottom:0.4rem;"><i class="fa-solid fa-hospital" aria-hidden="true"></i></div>
                        <strong style="font-size:1.02rem; color:#0f172a; display:block;">Aucune donnée d'hôpital configurée (0 bloc · 0 lit)</strong>
                        <p style="font-size:0.86rem; color:#475569; max-width:560px; margin:0.35rem auto 0.9rem;">
                            Saisissez manuellement vos blocs, chambres et lits via le formulaire dédié, ou importez directement un fichier <strong>.json</strong> ou <strong>.csv</strong>.
                        </p>
                        <div style="display:inline-flex; gap:0.55rem; flex-wrap:wrap; justify-content:center;">
                            <button type="button" class="m7-btn m7-btn-primary" onclick="document.getElementById('m7-open-hospital-editor')?.click()">
                                <i class="fa-solid fa-pen-to-square" aria-hidden="true"></i> Saisir manuellement l'hôpital
                            </button>
                            <button type="button" class="m7-btn m7-btn-navy" onclick="document.getElementById('m7-open-hospital-import')?.click()">
                                <i class="fa-solid fa-file-import" aria-hidden="true"></i> Importer un fichier JSON / CSV
                            </button>
                        </div>
                    </div>
                `;
                els.bottomWings.innerHTML = "";
                return;
            }
            const midpoint = Math.ceil(departments.length / 2);
            const northDepts = departments.slice(0, midpoint);
            const southDepts = departments.slice(midpoint);

            els.topWings.innerHTML = northDepts.map(buildDepartmentHtml).join("");
            els.bottomWings.innerHTML = southDepts.map(buildDepartmentHtml).join("");

            if (els.floor) {
                els.floor.classList.toggle("heatmap-active", state.heatmapMode);
            }

            if (animateEntrance && !prefersReducedMotion && hasGSAP()) {
                window.gsap.from(".m7-hospital-department", {
                    y: 14,
                    opacity: 0,
                    duration: 0.45,
                    stagger: 0.06,
                    ease: "power2.out",
                    clearProps: "opacity,transform"
                });
            }
        }

        function renderDepartmentChartsAndComparison(departments) {
            if (els.deptBars) {
                if (departments.length === 0) {
                    const cfgUrl = `${window.M7_BOOT_DATA.hopitalPlanUrl || '/m7/hopital-plan'}?config=1`;
                    els.deptBars.innerHTML = `
                        <div style="padding:1.1rem; border:1px dashed #cbd5e1; border-radius:10px; background:#f8fafc; font-size:0.85rem; color:#475569;">
                            Aucun service configuré pour le moment.
                            <a href="${cfgUrl}" style="color:#0d9488; font-weight:700; margin-left:0.35rem;">Saisir ou importer les données de l'hôpital →</a>
                        </div>
                    `;
                } else {
                els.deptBars.innerHTML = departments.map((d) => {
                    const barColor = d.occupancyPct >= 85 ? "#e11d48" : (d.occupancyPct >= 60 ? "#d97706" : "#0d9488");
                    return `
                        <div class="m7-dept-bar-item" data-jump-dept="${d.key}">
                            <div class="m7-dept-bar-head">
                                <strong><i class="${d.icon}" aria-hidden="true"></i> ${d.name}</strong>
                                <span style="color:#475569; font-weight:600;">
                                    ${d.occupied} occ. · <span style="color:#059669;">${d.available} ${d.available > 1 ? "libres" : "libre"}</span> / ${d.total} ${d.total > 1 ? "lits" : "lit"} (${d.occupancyPct}%)
                                </span>
                            </div>
                            <div class="m7-dept-bar-track">
                                <div class="m7-dept-bar-fill" data-target-width="${Math.min(100, d.occupancyPct)}" style="background:${barColor};"></div>
                            </div>
                        </div>
                    `;
                }).join("");

                document.querySelectorAll(".m7-dept-bar-fill").forEach((bar) => {
                    const w = `${bar.dataset.targetWidth || 0}%`;
                    if (prefersReducedMotion || !hasGSAP()) {
                        bar.style.width = w;
                    } else {
                        window.gsap.to(bar, { width: w, duration: 0.65, ease: "power2.out" });
                    }
                });
                }
            }

            if (els.deptTableBody) {
                if (departments.length === 0) {
                    els.deptTableBody.innerHTML = `<tr><td colspan="7" style="text-align:center; color:#64748b; padding:1rem;">Aucun lit enregistré dans l'hôpital.</td></tr>`;
                } else {
                els.deptTableBody.innerHTML = departments.map((d) => {
                    const isoBeds = d.beds.filter((b) => b.isolation).length;
                    const eqCount = d.beds.reduce((s, b) => s + (b.equipment ? b.equipment.length : 0), 0);
                    return `
                        <tr data-jump-dept="${d.key}" style="cursor:pointer;">
                            <td><strong><i class="${d.icon}" aria-hidden="true"></i> ${d.name}</strong></td>
                            <td>${d.total}</td>
                            <td>${d.occupied}</td>
                            <td style="color:#047857; font-weight:700;">${d.available}</td>
                            <td>${d.waitingPatients.length}</td>
                            <td>${isoBeds} iso · ${eqCount} équip.</td>
                            <td><strong>${d.occupancyPct}%</strong></td>
                        </tr>
                    `;
                }).join("");
                }
            }
        }

        function renderUrgentAlerts(departments) {
            if (!els.alertsList) return;
            const alerts = [];

            // 1. Patients en liste d'attente enregistrés depuis la Page 2
            for (const p of state.pendingPatients) {
                const isCrit = Number(p.urgency || 0) >= 8;
                alerts.push({
                    severity: isCrit ? "critical" : "warn",
                    text: `${p.nom || p.id} (Urgence ${p.urgency}/10, ${formatDeptName(p.service)}) en liste d'attente — ${p.motif_attente || "En attente d'un lit compatible."}`
                });
            }

            // 2. Saturated departments & isolation shortages
            for (const d of departments) {
                if (d.occupancyPct >= 80) {
                    alerts.push({
                        severity: d.occupancyPct >= 95 ? "critical" : "warn",
                        text: `${d.name} approche la saturation (${d.occupancyPct}% occupé, ${d.available} lit libre).`
                    });
                }
                const freeIso = d.beds.filter((b) => b.isolation && b.effective.code === "available").length;
                const needIso = d.waitingPatients.some((p) => Boolean(p.isolation_required));
                if (needIso && freeIso === 0) {
                    alerts.push({
                        severity: "critical",
                        text: `Tension lits d'isolement en ${d.name} : patient contagieux en attente.`
                    });
                }
            }

            // 3. Maintenance beds
            const maintBeds = getFilteredBeds().filter((b) => !b.available && !b.occupied);
            if (maintBeds.length > 0) {
                alerts.push({
                    severity: "warn",
                    text: `${maintBeds.length} lit(s) fermé(s) pour maintenance (${maintBeds.map((b) => b.id).join(", ")}).`
                });
            }

            if (els.notifBadge) {
                els.notifBadge.textContent = String(alerts.length);
            }

            if (alerts.length === 0) {
                els.alertsList.innerHTML = `
                    <div class="m7-alert-item ok">
                        <span><i class="fa-solid fa-circle-check" aria-hidden="true"></i></span>
                        <div>Aucune alerte critique. Tous les services disposent d'une marge de sécurité opérationnelle.</div>
                    </div>
                `;
                return;
            }

            els.alertsList.innerHTML = alerts.slice(0, 5).map((a) => `
                <div class="m7-alert-item ${a.severity === "warn" ? "warn" : ""}">
                    <span class="m7-pulse-dot"></span>
                    <div>${a.text}</div>
                </div>
            `).join("");
        }

        function renderBreadcrumbs(departments) {
            if (!els.breadcrumbs) return;
            const parts = [`<button type="button" class="m7-crumb-btn" data-crumb-reset="1"><i class="fa-solid fa-hospital" aria-hidden="true"></i> Vue Globale Hôpital</button>`];
            if (state.selectedDepartment) {
                const d = departments.find((x) => x.key === state.selectedDepartment);
                if (d) {
                    parts.push(`<span>/</span>`);
                    parts.push(`<button type="button" class="m7-crumb-btn ${!state.selectedRoom && !state.selectedBed ? 'm7-crumb-current' : ''}" data-jump-dept="${d.key}"><i class="${d.icon}" aria-hidden="true"></i> ${d.name}</button>`);
                }
            }
            if (state.selectedRoom) {
                parts.push(`<span>/</span>`);
                parts.push(`<span class="${!state.selectedBed ? 'm7-crumb-current' : ''}">Chambre ${state.selectedRoom}</span>`);
            }
            if (state.selectedBed) {
                parts.push(`<span>/</span>`);
                parts.push(`<span class="m7-crumb-current">Lit ${state.selectedBed}</span>`);
            }
            els.breadcrumbs.innerHTML = parts.join("");
        }

        function updateFinderSummary(departments) {
            if (!els.finderSummary) return;
            const allBeds = departments.flatMap((d) => d.beds);
            const hits = allBeds.filter(matchesSmartFinder);
            const active =
                state.searchQuery.trim() !== "" ||
                state.finder.department !== "ALL" ||
                state.finder.careLevel > 0 ||
                state.finder.isolationOnly ||
                state.finder.equipments.size > 0;

            if (!active) {
                const freeCount = allBeds.filter((b) => b.effective.code === "available").length;
                els.finderSummary.innerHTML = `Sélectionnez un critère ci-dessus pour illuminer les lits compatibles sur le plan (<strong>${freeCount}</strong> ${freeCount > 1 ? "lits libres" : "lit libre"} actuellement).`;
            } else if (hits.length > 0) {
                els.finderSummary.innerHTML = `<strong>${hits.length} lit(s) compatible(s)</strong> mis en évidence sur le plan : <strong>${hits.slice(0, 4).map((b) => b.id).join(", ")}${hits.length > 4 ? "…" : ""}</strong>`;
            } else {
                els.finderSummary.innerHTML = `<span style="color:#be123c; font-weight:650;">Aucun lit ne correspond simultanément à tous ces critères.</span>`;
            }
        }

        // ------------------------------------------------------------------
        // GSAP Camera Zoom & Pan on Architectural Floor
        // ------------------------------------------------------------------
        function applyZoomTransform(scale, targetEl = null) {
            state.zoomScale = Math.max(0.7, Math.min(1.65, scale));
            if (!els.floor || !els.viewport) return;

            if (prefersReducedMotion || !hasGSAP()) {
                els.floor.style.transform = `scale(${state.zoomScale})`;
            } else {
                window.gsap.to(els.floor, {
                    scale: state.zoomScale,
                    duration: 0.48,
                    ease: "power3.out"
                });
            }

            if (targetEl) {
                const vpRect = els.viewport.getBoundingClientRect();
                const elRect = targetEl.getBoundingClientRect();
                const scrollLeftTarget = els.viewport.scrollLeft + (elRect.left - vpRect.left) - (vpRect.width - elRect.width) / 2;
                const scrollTopTarget = els.viewport.scrollTop + (elRect.top - vpRect.top) - 40;

                if (!prefersReducedMotion && hasGSAP()) {
                    window.gsap.to(els.viewport, {
                        scrollLeft: Math.max(0, scrollLeftTarget),
                        scrollTop: Math.max(0, scrollTopTarget),
                        duration: 0.52,
                        ease: "power3.out"
                    });
                } else {
                    els.viewport.scrollTo({
                        left: Math.max(0, scrollLeftTarget),
                        top: Math.max(0, scrollTopTarget)
                    });
                }
            }
        }

        function resetMapView() {
            state.selectedDepartment = null;
            state.selectedRoom = null;
            state.selectedBed = null;
            closeDrawer();
            renderAll(false);
            applyZoomTransform(1);
            if (els.viewport && hasGSAP() && !prefersReducedMotion) {
                window.gsap.to(els.viewport, { scrollLeft: 0, scrollTop: 0, duration: 0.45, ease: "power2.out" });
            }
        }

        function fitMapToScreen() {
            if (!els.viewport || !els.floor) return;
            const naturalWidth = 960;
            const ratio = Math.min(1.15, Math.max(0.72, (els.viewport.clientWidth - 42) / naturalWidth));
            applyZoomTransform(ratio);
        }

        // ------------------------------------------------------------------
        // Contextual Side Drawer (Department / Room / Bed Inspector)
        // ------------------------------------------------------------------
        function openDrawer(kicker, title, bodyHtml) {
            if (!els.drawer || !els.drawerBackdrop) return;
            els.drawerKicker.textContent = kicker;
            els.drawerTitle.textContent = title;
            els.drawerBody.innerHTML = bodyHtml;
            els.drawerBackdrop.classList.add("is-open");

            if (prefersReducedMotion || !hasGSAP()) {
                els.drawer.style.transform = "translateX(0%)";
            } else {
                window.gsap.to(els.drawer, {
                    x: "0%",
                    duration: 0.36,
                    ease: "power3.out"
                });
                window.gsap.fromTo(
                    "#m7-drawer-body > *",
                    { y: 10, opacity: 0 },
                    { y: 0, opacity: 1, duration: 0.28, stagger: 0.04, ease: "power2.out" }
                );
            }
        }

        function closeDrawer() {
            if (!els.drawer || !els.drawerBackdrop) return;
            els.drawerBackdrop.classList.remove("is-open");
            if (prefersReducedMotion || !hasGSAP()) {
                els.drawer.style.transform = "translateX(104%)";
            } else {
                window.gsap.to(els.drawer, {
                    x: "104%",
                    duration: 0.28,
                    ease: "power2.in"
                });
            }
        }

        function selectDepartment(deptKey) {
            if (!deptKey) {
                resetMapView();
                return;
            }
            // Si on clique sur un service depuis le Tableau de Bord (Page 1 sans la carte), rediriger vers la page Visualiser l'Hôpital
            if (!els.floor && window.M7_BOOT_DATA.hopitalPlanUrl) {
                window.location.href = `${window.M7_BOOT_DATA.hopitalPlanUrl}?service=${encodeURIComponent(deptKey)}`;
                return;
            }
            state.selectedDepartment = deptKey;
            state.selectedRoom = null;
            state.selectedBed = null;
            renderAll(false);

            const departments = buildDepartmentsModel();
            const dept = departments.find((d) => d.key === deptKey);
            if (!dept) return;

            const deptDom = els.floor?.querySelector(`[data-dept-key="${deptKey}"]`);
            applyZoomTransform(1.08, deptDom);

            const patientsInDept = dept.beds
                .filter((b) => b.effective.code === "occupied" || b.effective.code === "reserved")
                .map((b) => `
                    <div class="m7-kv-row">
                        <span><i class="fa-solid fa-bed" aria-hidden="true"></i> <strong>${b.id}</strong> (Ch. ${b.room_id})</span>
                        <strong>${b.effective.patientName || "Occupé"}</strong>
                    </div>
                `).join("") || `<p style="font-size:0.82rem; color:#64748b;">Aucun patient actuellement hospitalisé dans ce service.</p>`;

            const waitingHtml = dept.waitingPatients.length
                ? dept.waitingPatients.map((p) => `
                    <div class="m7-kv-row">
                        <span><i class="fa-regular fa-clock" aria-hidden="true"></i> ${p.nom || p.id} (Urgence ${p.urgency}/10)</span>
                        <strong>Séjour ${p.stay_duration} j</strong>
                    </div>
                `).join("")
                : `<p style="font-size:0.82rem; color:#047857;">Aucun patient en file d'attente pour ce service.</p>`;

            openDrawer(
                `Service Médical · ${dept.wing}`,
                dept.name,
                `
                <div class="m7-drawer-stat-grid">
                    <div class="m7-drawer-stat"><span>Capacité Totale</span><strong>${dept.total} lits (${dept.rooms.length} ch.)</strong></div>
                    <div class="m7-drawer-stat"><span>Taux d'Occupation</span><strong>${dept.occupancyPct} %</strong></div>
                    <div class="m7-drawer-stat"><span>Lits Disponibles</span><strong style="color:#047857;">${dept.available} libre(s)</strong></div>
                    <div class="m7-drawer-stat"><span>Occupés / Maint.</span><strong>${dept.occupied} occ. · ${dept.unavailable} maint.</strong></div>
                </div>
                <div class="m7-drawer-section">
                    <h4>Patients présents dans le service</h4>
                    <div class="m7-kv-list">${patientsInDept}</div>
                </div>
                <div class="m7-drawer-section">
                    <h4>Demandes d'admission en attente</h4>
                    <div class="m7-kv-list">${waitingHtml}</div>
                </div>
                <div class="m7-drawer-section" style="display:flex; gap:0.5rem; flex-wrap:wrap;">
                    <a class="m7-btn m7-btn-primary" href="${window.M7_BOOT_DATA.affectationUrl || '/m7/affectation'}?choix=urgence&service=${encodeURIComponent(dept.key)}">
                        ✚ Affecter un patient en ${dept.name} (Page 2)
                    </a>
                    <button type="button" class="m7-btn m7-btn-outline" data-crumb-reset="1">
                        ← Retour vue globale
                    </button>
                </div>
                `
            );
        }

        function selectRoom(deptKey, roomId) {
            state.selectedDepartment = deptKey;
            state.selectedRoom = roomId;
            state.selectedBed = null;
            renderAll(false);

            const departments = buildDepartmentsModel();
            const dept = departments.find((d) => d.key === deptKey);
            const room = dept?.rooms.find((r) => r.id === roomId);
            if (!dept || !room) return;

            const roomDom = els.floor?.querySelector(`.m7-hospital-room[data-room-id="${roomId}"]`);
            applyZoomTransform(1.14, roomDom);

            const occupantsHtml = room.beds.map((b) => `
                <div class="m7-kv-row" style="align-items:center;">
                    <span><strong>${b.id}</strong> · Soins niv. ${b.care_level}</span>
                    <strong>${b.effective.patientName || '<i class="fa-solid fa-check" aria-hidden="true"></i> Libre'}</strong>
                </div>
            `).join("");

            openDrawer(
                `Chambre Hospitalière · ${dept.name}`,
                `Chambre ${room.id}`,
                `
                <div class="m7-drawer-stat-grid">
                    <div class="m7-drawer-stat"><span>Type de chambre</span><strong>${room.roomType}</strong></div>
                    <div class="m7-drawer-stat"><span>Capacité</span><strong>${room.capacity} lit(s)</strong></div>
                    <div class="m7-drawer-stat"><span>Lits Occupés</span><strong>${room.occupied}</strong></div>
                    <div class="m7-drawer-stat"><span>Lits Libres</span><strong style="color:#047857;">${room.available}</strong></div>
                </div>
                <div class="m7-drawer-section">
                    <h4>Caractéristiques cliniques & Isolement</h4>
                    <div class="m7-kv-list">
                        <div class="m7-kv-row"><span>Statut d'isolement</span><strong>${room.isolationActive ? '<i class="fa-solid fa-shield-virus" aria-hidden="true"></i> Isolement actif (Chambre privatisée)' : (room.isolationCapable ? '<i class="fa-solid fa-shield-halved" aria-hidden="true"></i> Chambre équipée isolement' : "Standard")}</strong></div>
                        <div class="m7-kv-row"><span>Équipements installés</span><strong>${room.equipments.length ? room.equipments.join(", ") : "Standard hôtelier"}</strong></div>
                        <div class="m7-kv-row"><span>Aile / Bloc</span><strong>${room.wing}</strong></div>
                    </div>
                </div>
                <div class="m7-drawer-section">
                    <h4>Lits & Patients dans la chambre ${room.id}</h4>
                    <div class="m7-kv-list">${occupantsHtml}</div>
                </div>
                `
            );
        }

        function selectBed(deptKey, roomId, bedId) {
            state.selectedDepartment = deptKey;
            state.selectedRoom = roomId;
            state.selectedBed = bedId;
            renderAll(false);

            const departments = buildDepartmentsModel();
            const dept = departments.find((d) => d.key === deptKey);
            const bed = dept?.beds.find((b) => b.id === bedId);
            if (!dept || !bed) return;

            const eff = bed.effective;
            const bedDom = els.floor?.querySelector(`.m7-hospital-bed[data-bed-id="${bedId}"]`);
            if (bedDom && hasGSAP() && !prefersReducedMotion) {
                window.gsap.fromTo(bedDom, { scale: 0.94 }, { scale: 1, duration: 0.25, ease: "back.out(2)" });
            }

            const patientBlock = eff.patientName && eff.code !== "unavailable" && eff.code !== "blocked-iso"
                ? `
                <div class="m7-drawer-section">
                    <h4>Patient assigné</h4>
                    <div class="m7-kv-list">
                        <div class="m7-kv-row"><span>Nom & Prénom</span><strong>${eff.patientName}</strong></div>
                        ${eff.patientAge !== null && eff.patientAge !== undefined ? `<div class="m7-kv-row"><span>Âge</span><strong>${eff.patientAge} ans</strong></div>` : ""}
                        ${eff.patientGenderLabel ? `<div class="m7-kv-row"><span>Sexe</span><strong>${eff.patientGenderLabel}</strong></div>` : ""}
                        <div class="m7-kv-row"><span>Date d'entrée</span><strong>${eff.admissionDay ? "Jour " + eff.admissionDay : eff.arrivalDay}</strong></div>
                        ${eff.stayDuration ? `<div class="m7-kv-row"><span>Durée estimée</span><strong>${eff.stayDuration} jour(s)</strong></div>` : ""}
                        <div class="m7-kv-row"><span>Sortie estimée</span><strong>${typeof eff.dischargeDay === "number" ? "Jour " + eff.dischargeDay : eff.dischargeDay}</strong></div>
                    </div>
                </div>
                `
                : `
                <div class="m7-drawer-section">
                    <h4>Patient assigné</h4>
                    <p style="font-size:0.84rem; color:#475569;">${eff.code === "available" ? "Aucun patient assigné — ce lit est prêt à accueillir une admission immédiate." : eff.label}</p>
                </div>
                `;

            let actionButtons = "";
            if (eff.code === "available") {
                actionButtons = `
                    <a class="m7-btn m7-btn-primary" href="${window.M7_BOOT_DATA.affectationUrl || '/m7/affectation'}?choix=urgence&service=${encodeURIComponent(dept.key)}&lit=${encodeURIComponent(bed.id)}">
                        <i class="fa-solid fa-bolt" aria-hidden="true"></i> Affecter un patient à ${bed.id} (Page 2)
                    </a>
                    <button type="button" class="m7-btn m7-btn-outline" data-change-bed-state="${bed.id}" data-target-state="maintenance">
                        <i class="fa-solid fa-screwdriver-wrench" aria-hidden="true"></i> Maintenance
                    </button>
                `;
            } else if (eff.code === "occupied") {
                actionButtons = `
                    <button type="button" class="m7-btn m7-btn-outline" data-change-bed-state="${bed.id}" data-target-state="free">
                        <i class="fa-solid fa-circle-check" aria-hidden="true"></i> Sortie patient (Libérer ${bed.id})
                    </button>
                `;
            } else if (eff.code === "unavailable") {
                actionButtons = `
                    <button type="button" class="m7-btn m7-btn-primary" data-change-bed-state="${bed.id}" data-target-state="free">
                        <i class="fa-solid fa-circle-check" aria-hidden="true"></i> Réouvrir le lit ${bed.id}
                    </button>
                `;
            }

            const matchedBloc = (state.hospital.blocs || []).find((bl) => bl.nom === bed.bloc)
                || (state.hospital.blocs || []).find((bl) => (bl.services || []).includes(bed.service));
            const blocServicesSet = new Set(
                (matchedBloc?.services || []).map((s) => String(s).trim().toLowerCase()).filter(Boolean)
            );
            if (bed.service) blocServicesSet.add(String(bed.service).trim().toLowerCase());
            const blocServiceOptions = Array.from(blocServicesSet).map((srv) => {
                const lbl = srv.charAt(0).toUpperCase() + srv.slice(1);
                return `<option value="${srv}" ${srv === String(bed.service || "").toLowerCase() ? "selected" : ""}>${lbl}</option>`;
            }).join("");

            const inlineEditForm = `
                <div class="m7-drawer-section">
                    <h4>Modifier ce lit dans l'hôpital</h4>
                    <form method="post" action="/m7/hopital/modifier-lit" style="display:flex; flex-direction:column; gap:0.5rem; font-size:0.82rem;">
                        <input type="hidden" name="bed_id" value="${bed.id}">
                        <div style="display:grid; grid-template-columns:1fr 1fr; gap:0.5rem;">
                            <label>Chambre<input name="room_id" value="${bed.room_id || ''}" style="width:100%; padding:0.35rem; border:1px solid #cbd5e1; border-radius:6px;"></label>
                            <label>Service du bloc
                                <select name="service" style="width:100%; padding:0.35rem; border:1px solid #cbd5e1; border-radius:6px;">
                                    ${blocServiceOptions}
                                </select>
                            </label>
                        </div>
                        <div style="display:grid; grid-template-columns:1fr 1fr 1fr; gap:0.5rem;">
                            <label>Soins max
                                <select name="care_level" style="width:100%; padding:0.35rem; border:1px solid #cbd5e1; border-radius:6px;">
                                    <option value="1" ${Number(bed.care_level) <= 1 ? 'selected' : ''}>Niv. 1</option>
                                    <option value="2" ${Number(bed.care_level) === 2 ? 'selected' : ''}>Niv. 2</option>
                                    <option value="3" ${Number(bed.care_level) >= 3 ? 'selected' : ''}>Niv. 3</option>
                                </select>
                            </label>
                            <label>Isolement
                                <select name="isolation" style="width:100%; padding:0.35rem; border:1px solid #cbd5e1; border-radius:6px;">
                                    <option value="false" ${!bed.isolation ? 'selected' : ''}>Non</option>
                                    <option value="true" ${bed.isolation ? 'selected' : ''}>Oui</option>
                                </select>
                            </label>
                            <label>Coût<input type="number" step="any" name="assignment_cost" value="${bed.assignment_cost ?? 10}" style="width:100%; padding:0.35rem; border:1px solid #cbd5e1; border-radius:6px;"></label>
                        </div>
                        <label>Équipements (virgules)<input name="equipment" value="${(bed.equipment || []).join(',')}" style="width:100%; padding:0.35rem; border:1px solid #cbd5e1; border-radius:6px;"></label>
                        <div style="display:flex; gap:0.45rem; justify-content:space-between; margin-top:0.2rem;">
                            <button type="submit" class="m7-btn m7-btn-outline" style="flex:1; justify-content:center;"><i class="fa-solid fa-floppy-disk" aria-hidden="true"></i> Enregistrer les modifications</button>
                        </div>
                    </form>
                    <form method="post" action="/m7/hopital/supprimer-lit" style="margin-top:0.4rem;">
                        <input type="hidden" name="bed_id" value="${bed.id}">
                        <button type="submit" class="m7-btn m7-btn-outline" style="width:100%; justify-content:center; color:#be123c; border-color:#fecdd3;"><i class="fa-solid fa-trash" aria-hidden="true"></i> Supprimer le lit ${bed.id}</button>
                    </form>
                </div>
            `;

            openDrawer(
                `Unité de Lit Hospitalier · ${bed.hospital_id || "CHR-Nord"}`,
                `Lit ${bed.id}`,
                `
                <div class="m7-drawer-stat-grid">
                    <div class="m7-drawer-stat"><span>Statut actuel</span><strong>${eff.label}</strong></div>
                    <div class="m7-drawer-stat"><span>Service & Chambre</span><strong>${dept.name} · Ch. ${bed.room_id}</strong></div>
                    <div class="m7-drawer-stat"><span>Niveau soins compatible</span><strong>Niveau 1 à ${bed.care_level}</strong></div>
                    <div class="m7-drawer-stat"><span>Isolement autorisé</span><strong>${bed.isolation ? "Oui (Chambre isolée)" : "Non (Standard)"}</strong></div>
                </div>
                <div class="m7-drawer-section">
                    <h4>Équipements médicaux & Paramètres</h4>
                    <div class="m7-kv-list">
                        <div class="m7-kv-row"><span>Hôpital</span><strong>${bed.hospital_id || "CHR-Nord"}</strong></div>
                        <div class="m7-kv-row"><span>Équipements présents</span><strong>${(bed.equipment && bed.equipment.length) ? bed.equipment.join(", ") : "Aucun équipement spécialisé"}</strong></div>
                        <div class="m7-kv-row"><span>Nettoyage post-séjour</span><strong>${bed.cleaning_days || 0} jour(s)</strong></div>
                        <div class="m7-kv-row"><span>Score / Coût d'affectation</span><strong>${bed.assignment_cost ?? 0}</strong></div>
                    </div>
                </div>
                ${patientBlock}
                <div class="m7-drawer-section" style="display:flex; gap:0.5rem; flex-wrap:wrap;">
                    ${actionButtons}
                </div>
                ${inlineEditForm}
                `
            );
        }

        // ------------------------------------------------------------------
        // Live Backend Actions (AJAX Bed Status & Gurobi Allocation Preview)
        // ------------------------------------------------------------------
        async function updateSavedBedStateAjax(bedId, newStatus) {
            const formData = new FormData();
            formData.append("bed_id", bedId);
            formData.append("new_status", newStatus);
            const resp = await fetch("/m7/hopital/lit-etat", {
                method: "POST",
                headers: { "X-Requested-With": "XMLHttpRequest" },
                body: formData
            });
            const data = await resp.json();
            if (data.ok && data.state) {
                state.hospital = data.state;
                state.allocationResult = null;
                closeDrawer();
                renderAll(false);
            }
        }

        async function runLiveOptimizationOnMap(commitToDisk = false) {
            const btn = document.getElementById("m7-run-map-opt-btn");
            if (btn) {
                btn.disabled = true;
                btn.textContent = "Calcul Gurobi en cours…";
            }
            try {
                const resp = await fetch("/m7/api/optimize", {
                    method: "POST",
                    headers: { "Content-Type": "application/json" },
                    body: JSON.stringify({
                        horizon_jours: 5,
                        commit: commitToDisk
                    })
                });
                const payload = await resp.json();
                if (payload.ok) {
                    if (payload.empty_queue) {
                        if (els.allocationBanner) {
                            els.allocationBanner.hidden = false;
                            els.allocationBanner.innerHTML = `
                                <div class="m7-allocation-head" style="margin-bottom:0;">
                                    <div>
                                        <strong style="font-size:0.94rem; color:#0f172a;"><i class="fa-solid fa-circle-check" aria-hidden="true"></i> Aucun patient n'est actuellement en liste d'attente (0)</strong>
                                        <div style="font-size:0.83rem; color:#475569; margin-top:0.2rem;">
                                            Lorsqu'une affectation en <strong>Page 2 (Urgence ou Planification)</strong> ne trouve pas de lit disponible, le patient est automatiquement placé en attente ici et Gurobi pourra le réaffecter dès qu'un lit se libère.
                                        </div>
                                    </div>
                                    <button type="button" class="m7-btn m7-btn-outline" id="m7-clear-opt-preview">Fermer</button>
                                </div>
                            `;
                        }
                        return;
                    }
                    if (commitToDisk) {
                        state.hospital = payload.state;
                        state.pendingPatients = payload.state.patients_attente_urgences || [];
                        state.allocationResult = null;
                    } else {
                        state.allocationResult = payload.result;
                    }
                    state.beforeAfter = payload.before_after;
                    renderBeforeAfterBanner(payload.before_after, payload.result, commitToDisk);
                    renderAll(false);

                    // Animate newly allocated beds on map
                    if (!prefersReducedMotion && hasGSAP()) {
                        const newBeds = document.querySelectorAll(".m7-hospital-bed.is-new-allocation");
                        if (newBeds.length) {
                            window.gsap.fromTo(
                                newBeds,
                                { scale: 0.86 },
                                { scale: 1, duration: 0.5, stagger: 0.08, ease: "elastic.out(1, 0.55)" }
                            );
                        }
                    }
                }
            } finally {
                if (btn) {
                    btn.disabled = false;
                    btn.innerHTML = '<i class="fa-solid fa-bolt" aria-hidden="true"></i> Simuler l’allocation optimale (Gurobi)';
                }
            }
        }

        function renderBeforeAfterBanner(ba, result, committed) {
            if (!els.allocationBanner || !ba) return;
            els.allocationBanner.hidden = false;
            const assignments = result?.solution?.details_admissions || [];
            const summaryList = assignments.map(
                (a) => `<span style="display:inline-block; background:#fff; border:1px solid #cbd5e1; border-radius:6px; padding:0.18rem 0.5rem; font-size:0.78rem; font-weight:650;">${a.nom || a.patient_id} → <strong>${a.lit_id}</strong> (${formatDeptName(a.service)}, J${a.jour_admission})</span>`
            ).join(" ");

            els.allocationBanner.innerHTML = `
                <div class="m7-allocation-head">
                    <div>
                        <strong style="font-size:0.95rem; color:#0f172a;">
                            ${committed ? '<i class="fa-solid fa-circle-check" aria-hidden="true"></i> Nouvelles affectations enregistrées dans l’hôpital' : '<i class="fa-solid fa-wand-magic-sparkles" aria-hidden="true"></i> Prévisualisation de l’optimisation mathématique Gurobi sur la carte'}
                        </strong>
                        <span style="font-size:0.8rem; color:#475569; margin-left:0.5rem;">
                            Résolu en ${(result?.temps || 0).toFixed(4)} s · Statut : ${result?.statut || "optimal"}
                        </span>
                    </div>
                    <div style="display:flex; gap:0.45rem; flex-wrap:wrap;">
                        ${!committed && ba.after.new_assignments > 0 ? `<button type="button" class="m7-btn m7-btn-primary" id="m7-commit-opt-btn"><i class="fa-solid fa-circle-check" aria-hidden="true"></i> Confirmer & Enregistrer ces ${ba.after.new_assignments} affectations</button>` : ""}
                        <button type="button" class="m7-btn m7-btn-outline" id="m7-clear-opt-preview">Fermer l'aperçu</button>
                    </div>
                </div>
                <div class="m7-before-after-grid">
                    <div class="m7-ba-card">
                        <div class="m7-ba-title">Avant Optimisation</div>
                        <div class="m7-ba-metrics">
                            <div><strong>${ba.before.occupied_beds}</strong> lits occupés</div>
                            <div><strong>${ba.before.available_beds}</strong> ${ba.before.available_beds > 1 ? "lits libres" : "lit libre"}</div>
                            <div><strong>${ba.before.waiting_patients}</strong> patients en attente</div>
                            <div><strong>${ba.before.occupancy_rate_pct}%</strong> occupation</div>
                        </div>
                    </div>
                    <div style="font-size:1.3rem; font-weight:800; color:#0d9488; text-align:center;"><i class="fa-solid fa-arrow-right" aria-hidden="true"></i></div>
                    <div class="m7-ba-card after">
                        <div class="m7-ba-title">Après Optimisation Gurobi</div>
                        <div class="m7-ba-metrics">
                            <div><strong style="color:#0d9488;">+${ba.after.new_assignments}</strong> nouvelles affectations</div>
                            <div><strong>${ba.after.available_beds}</strong> ${ba.after.available_beds > 1 ? "lits libres restants" : "lit libre restant"}</div>
                            <div><strong>${ba.after.waiting_patients}</strong> en attente</div>
                            <div><strong>${ba.after.occupancy_rate_pct}%</strong> occupation</div>
                        </div>
                    </div>
                </div>
                ${summaryList ? `<div style="margin-top:0.65rem; display:flex; gap:0.4rem; flex-wrap:wrap;">${summaryList}</div>` : ""}
            `;

            if (!prefersReducedMotion && hasGSAP()) {
                window.gsap.fromTo(els.allocationBanner, { y: -8, opacity: 0 }, { y: 0, opacity: 1, duration: 0.35, ease: "power2.out" });
            }
        }

        // ------------------------------------------------------------------
        // Event Delegation & Interactive Controls
        // ------------------------------------------------------------------
        root.addEventListener("click", (e) => {
            // 1. Bed click (highest specificity inside map)
            const bedEl = e.target.closest(".m7-hospital-bed[data-bed-id]");
            if (bedEl) {
                e.stopPropagation();
                selectBed(bedEl.dataset.deptKey, bedEl.dataset.roomId, bedEl.dataset.bedId);
                return;
            }

            // 2. Room click
            const roomEl = e.target.closest(".m7-hospital-room[data-room-id]");
            if (roomEl) {
                e.stopPropagation();
                selectRoom(roomEl.dataset.deptKey, roomEl.dataset.roomId);
                return;
            }

            // 3. Department click on floor plan
            const deptEl = e.target.closest(".m7-hospital-department[data-dept-key]");
            if (deptEl) {
                selectDepartment(deptEl.dataset.deptKey);
                return;
            }

            // 4. Jumpbar / comparison table department jump
            const jumpBtn = e.target.closest("[data-jump-dept]");
            if (jumpBtn) {
                const key = jumpBtn.dataset.jumpDept;
                selectDepartment(key || null);
                return;
            }

            // 5. Reset view breadcrumb
            if (e.target.closest("[data-crumb-reset]")) {
                resetMapView();
                return;
            }

            // 6. Drawer bed state action
            const stateBtn = e.target.closest("[data-change-bed-state]");
            if (stateBtn) {
                updateSavedBedStateAjax(stateBtn.dataset.changeBedState, stateBtn.dataset.targetState);
                return;
            }

            // 7. Drawer quick emergency assign to specific bed
            const assignBtn = e.target.closest("[data-assign-to-bed]");
            if (assignBtn) {
                const bedId = assignBtn.dataset.assignToBed;
                const srv = assignBtn.dataset.assignService;
                closeDrawer();
                switchWorkspaceSection("urgence");
                const srvSelect = document.getElementById("urg-service");
                const prefSelect = document.getElementById("urg-pref-bed");
                if (srvSelect && srv) srvSelect.value = srv;
                if (prefSelect) {
                    if (![...prefSelect.options].some((o) => o.value === bedId)) {
                        const opt = document.createElement("option");
                        opt.value = bedId;
                        opt.textContent = `Lit ${bedId}`;
                        prefSelect.appendChild(opt);
                    }
                    prefSelect.value = bedId;
                }
                document.getElementById("urg-nom")?.focus();
                return;
            }

            // 8. Drawer open emergency for department
            const openDeptUrg = e.target.closest("[data-open-emergency-for-dept]");
            if (openDeptUrg) {
                const srv = openDeptUrg.dataset.openEmergencyForDept;
                closeDrawer();
                switchWorkspaceSection("urgence");
                const srvSelect = document.getElementById("urg-service");
                if (srvSelect && srv) srvSelect.value = srv;
                document.getElementById("urg-nom")?.focus();
                return;
            }

            // 9. Commit or close live Gurobi preview
            if (e.target.closest("#m7-commit-opt-btn")) {
                runLiveOptimizationOnMap(true);
                return;
            }
            if (e.target.closest("#m7-clear-opt-preview")) {
                state.allocationResult = null;
                if (els.allocationBanner) els.allocationBanner.hidden = true;
                renderAll(false);
                return;
            }
        });

        // Map zoom & heatmap toolbar buttons
        document.getElementById("m7-zoom-in")?.addEventListener("click", () => applyZoomTransform(state.zoomScale + 0.14));
        document.getElementById("m7-zoom-out")?.addEventListener("click", () => applyZoomTransform(state.zoomScale - 0.14));
        document.getElementById("m7-zoom-reset")?.addEventListener("click", () => resetMapView());
        document.getElementById("m7-zoom-fit")?.addEventListener("click", () => fitMapToScreen());

        const heatmapBtn = document.getElementById("m7-toggle-heatmap");
        heatmapBtn?.addEventListener("click", () => {
            state.heatmapMode = !state.heatmapMode;
            heatmapBtn.classList.toggle("is-active", state.heatmapMode);
            if (els.floor) els.floor.classList.toggle("heatmap-active", state.heatmapMode);
        });

        document.getElementById("m7-run-map-opt-btn")?.addEventListener("click", () => runLiveOptimizationOnMap(false));
        document.getElementById("m7-drawer-close")?.addEventListener("click", closeDrawer);
        els.drawerBackdrop?.addEventListener("click", closeDrawer);

        document.addEventListener("keydown", (e) => {
            if (e.key === "Escape") closeDrawer();
        });

        // Tooltip hover on beds
        root.addEventListener("mouseover", (e) => {
            const bedEl = e.target.closest(".m7-hospital-bed[data-tooltip]");
            if (!bedEl || !els.tooltip) return;
            els.tooltip.textContent = bedEl.dataset.tooltip;
            els.tooltip.style.opacity = "1";
        });
        root.addEventListener("mousemove", (e) => {
            if (!els.tooltip || els.tooltip.style.opacity !== "1") return;
            els.tooltip.style.left = `${Math.min(window.innerWidth - 260, e.clientX + 14)}px`;
            els.tooltip.style.top = `${Math.max(12, e.clientY - 38)}px`;
        });
        root.addEventListener("mouseout", (e) => {
            if (e.target.closest(".m7-hospital-bed") && els.tooltip) {
                els.tooltip.style.opacity = "0";
            }
        });

        // Smart Bed Finder controls
        document.getElementById("finder-dept")?.addEventListener("change", (e) => {
            state.finder.department = e.target.value;
            renderAll(false);
        });
        document.getElementById("finder-care")?.addEventListener("change", (e) => {
            state.finder.careLevel = Number(e.target.value || 0);
            renderAll(false);
        });
        document.getElementById("finder-iso")?.addEventListener("change", (e) => {
            state.finder.isolationOnly = e.target.checked;
            renderAll(false);
        });
        document.getElementById("finder-avail")?.addEventListener("change", (e) => {
            state.finder.availableOnly = e.target.checked;
            renderAll(false);
        });
        document.querySelectorAll("[data-finder-eq]").forEach((pill) => {
            pill.addEventListener("click", () => {
                const eq = pill.dataset.finderEq;
                if (state.finder.equipments.has(eq)) {
                    state.finder.equipments.delete(eq);
                    pill.classList.remove("is-selected");
                } else {
                    state.finder.equipments.add(eq);
                    pill.classList.add("is-selected");
                }
                renderAll(false);
            });
        });
        document.getElementById("finder-reset-btn")?.addEventListener("click", () => {
            state.finder = {
                department: "ALL",
                careLevel: 0,
                isolationOnly: false,
                availableOnly: true,
                equipments: new Set()
            };
            state.searchQuery = "";
            if (els.globalSearch) els.globalSearch.value = "";
            const fd = document.getElementById("finder-dept");
            const fc = document.getElementById("finder-care");
            const fi = document.getElementById("finder-iso");
            const fa = document.getElementById("finder-avail");
            if (fd) fd.value = "ALL";
            if (fc) fc.value = "0";
            if (fi) fi.checked = false;
            if (fa) fa.checked = true;
            document.querySelectorAll("[data-finder-eq]").forEach((p) => p.classList.remove("is-selected"));
            renderAll(false);
        });

        // Topbar Hospital Selector & Search
        els.hospitalSelector?.addEventListener("change", (e) => {
            state.selectedHospitalFilter = e.target.value;
            resetMapView();
        });
        els.globalSearch?.addEventListener("input", (e) => {
            state.searchQuery = e.target.value || "";
            renderAll(false);
        });
        document.getElementById("m7-notif-trigger")?.addEventListener("click", () => {
            document.getElementById("m7-alerts-module")?.scrollIntoView({ behavior: "smooth", block: "center" });
        });

        // Workspace View Switcher (1. Plan Interactif Digital Twin | 2. Admission Urgence | 3. Planificateur Gurobi)
        function switchWorkspaceSection(viewName) {
            const views = {
                map: document.getElementById("m7-view-map"),
                urgence: document.getElementById("m7-view-urgence"),
                planning: document.getElementById("m7-view-planning")
            };
            Object.entries(views).forEach(([k, el]) => {
                if (!el) return;
                const show = k === viewName;
                el.hidden = !show;
                if (show && !prefersReducedMotion && hasGSAP()) {
                    window.gsap.fromTo(el, { opacity: 0, y: 8 }, { opacity: 1, y: 0, duration: 0.3, ease: "power2.out" });
                }
            });
            document.querySelectorAll("[data-m7-switch-view]").forEach((btn) => {
                btn.classList.toggle("is-active", btn.dataset.m7SwitchView === viewName);
            });
        }

        document.querySelectorAll("[data-m7-switch-view]").forEach((btn) => {
            btn.addEventListener("click", () => switchWorkspaceSection(btn.dataset.m7SwitchView));
        });

        // Initial render with entrance animation
        renderAll(true);
        const initDept = new URLSearchParams(window.location.search).get("service");
        if (initDept && els.floor) {
            setTimeout(() => selectDepartment(initDept.toLowerCase()), 120);
        }
        if (state.beforeAfter && state.allocationResult) {
            renderBeforeAfterBanner(state.beforeAfter, state.allocationResult, false);
        }
    }

    if (document.readyState === "loading") {
        document.addEventListener("DOMContentLoaded", initHospitalCommandCenter);
    } else {
        initHospitalCommandCenter();
    }
})();
