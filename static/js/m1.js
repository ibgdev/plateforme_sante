(() => {
  let activeController = null;
  let themeObserver = null;

  const syncPlotlyTheme = () => {
    if (typeof window.Plotly === 'undefined') return;
    const dark = document.documentElement.getAttribute('data-theme') === 'dark';
    const fontColor = dark ? '#cbd7e6' : '#475569';
    const gridColor = dark ? 'rgba(105, 151, 198, 0.16)' : 'rgba(148, 163, 184, 0.24)';
    const zeroColor = dark ? 'rgba(105, 151, 198, 0.26)' : 'rgba(148, 163, 184, 0.30)';
    const indigo = dark ? '#818cf8' : '#4f46e5';
    const amber = dark ? '#fbbf24' : '#d97706';
    document.querySelectorAll('.m1 .js-plotly-plot').forEach(plot => {
      try {
        window.Plotly.relayout(plot, {
          paper_bgcolor: 'rgba(0,0,0,0)',
          plot_bgcolor: 'rgba(0,0,0,0)',
          'font.color': fontColor,
          'xaxis.gridcolor': gridColor,
          'xaxis.zerolinecolor': zeroColor,
          'yaxis.gridcolor': gridColor,
          'yaxis.zerolinecolor': zeroColor,
        });
        if (plot.closest('.m1-distance-results')) {
          window.Plotly.restyle(plot, { 'marker.color': indigo }, [0]);
        } else if (plot.closest('.m1-sensitivity-results')) {
          window.Plotly.restyle(plot, { 'line.color': indigo, 'marker.color': indigo }, [0]);
          if (plot.data && plot.data.length > 1) {
            window.Plotly.restyle(plot, { 'line.color': amber, 'marker.color': amber }, [1]);
          }
        }
      } catch (_) {
        // Ignorer un graphique non encore monté
      }
    });
  };

  if (!themeObserver && typeof MutationObserver !== 'undefined') {
    themeObserver = new MutationObserver(() => syncPlotlyTheme());
    themeObserver.observe(document.documentElement, { attributes: true, attributeFilter: ['data-theme'] });
  }

  function initM1() {
    if (activeController) activeController.abort();
    activeController = new AbortController();
    const { signal } = activeController;

    const q = (selector, root = document) => root.querySelector(selector);
    const qa = (selector, root = document) => [...root.querySelectorAll(selector)];
    const canAnimate = () => typeof window.gsap !== 'undefined' && !window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    const openAnimatedDialog = dialog => {
      if (!dialog) return;
      if (!dialog.open) dialog.showModal();
      const shell = dialog.firstElementChild;
      if (shell && canAnimate()) {
        window.gsap.fromTo(shell, { y: 14, scale: 0.98, opacity: 0 }, { y: 0, scale: 1, opacity: 1, duration: 0.28, ease: 'power2.out', clearProps: 'transform,opacity' });
      }
    };

    const solveForm = q('[data-m1-solve]');
    const selectionCount = name => qa(`[data-selection-checkbox="${name}"]:checked`).length;
    const updateSelection = name => {
      const boxes = qa(`[data-selection-checkbox="${name}"]`);
      const counter = q(`[data-selected-count="${name}"]`);
      if (counter) counter.textContent = String(boxes.filter(box => box.checked).length);
      boxes.forEach(box => box.closest('.m1-choice')?.classList.toggle('is-selected', box.checked));
    };
    qa('[data-select-all]').forEach(button => button.addEventListener('click', () => {
      const name = button.dataset.selectAll;
      const selected = button.dataset.selectMode === 'all';
      qa(`[data-selection-checkbox="${name}"]`).forEach(box => { box.checked = selected; });
      updateSelection(name);
      updateP();
    }));
    qa('[data-selection-checkbox]').forEach(box => box.addEventListener('change', () => {
      updateSelection(box.dataset.selectionCheckbox);
      updateP();
    }));

    const p = solveForm && q('[name="nb_centres"]');
    const pError = q('[data-p-error]');
    const updateP = () => {
      if (!p) return;
      const count = selectionCount('sites');
      const value = Number(p.value);
      p.max = String(count);
      let message = '';
      if (!Number.isInteger(value) || value < 1) message = 'P doit être un entier supérieur ou égal à 1.';
      else if (count < 1) message = 'Sélectionnez au moins un site candidat.';
      else if (value > count) message = `P ne peut pas dépasser ${count} site${count > 1 ? 's' : ''} sélectionné${count > 1 ? 's' : ''}.`;
      p.setCustomValidity(message);
      if (pError) { pError.textContent = message; pError.hidden = !message; }
    };
    if (solveForm && p) {
      p.addEventListener('input', updateP);
      solveForm.addEventListener('submit', event => {
        updateP();
        if (!solveForm.reportValidity()) event.preventDefault();
      });
    }
    updateSelection('communes');
    updateSelection('sites');
    updateP();

    const wizardRoot = q('[data-m1-wizard]');
    if (wizardRoot) {
      let currentStep = Number(wizardRoot.dataset.currentStep) || 1;
      const stepButtons = qa('[data-go-step]', wizardRoot);
      const wizardPanels = qa('[data-wizard-panel]', wizardRoot);
      const wizardError = q('[data-wizard-error]', wizardRoot);
      const updateRecap = () => ['communes', 'sites'].forEach(kind => {
        const list = q(`[data-recap="${kind}"]`, wizardRoot);
        if (!list) return;
        list.replaceChildren();
        const selected = qa(`[data-selection-checkbox="${kind}"]:checked`);
        selected.forEach(box => {
          const item = document.createElement('li');
          item.textContent = box.closest('.m1-choice')?.querySelector('span')?.textContent.trim() || box.value;
          list.append(item);
        });
        if (!selected.length) {
          const item = document.createElement('li');
          item.textContent = 'Aucun élément sélectionné';
          list.append(item);
        }
      });
      const selectionError = step => {
        if (step === 1 && selectionCount('communes') < 1) return 'Sélectionnez au moins une commune pour continuer.';
        if (step === 2 && selectionCount('sites') < 1) return 'Sélectionnez au moins un site candidat pour continuer.';
        if (step === 3) {
          const value = Number(p?.value);
          if (!Number.isInteger(value) || value < 1 || value > selectionCount('sites')) return 'Le nombre de cliniques doit être compris entre 1 et le nombre de sites sélectionnés.';
        }
        return '';
      };
      const renderStep = (step, shouldScroll = true) => {
        currentStep = Math.min(4, Math.max(1, step));
        wizardRoot.dataset.currentStep = String(currentStep);
        wizardPanels.forEach(panel => { panel.hidden = Number(panel.dataset.wizardPanel) !== currentStep; });
        stepButtons.forEach(button => {
          const number = Number(button.dataset.goStep);
          const item = button.closest('li');
          item?.classList.toggle('is-current', number === currentStep);
          item?.classList.toggle('is-complete', number < currentStep);
          if (number === currentStep) button.setAttribute('aria-current', 'step'); else button.removeAttribute('aria-current');
        });
        const fill = q('[data-progress-fill]', wizardRoot);
        if (fill) fill.style.width = `${((currentStep - 1) / 3) * 100}%`;
        if (wizardError) wizardError.hidden = true;
        updateRecap();
        if (currentStep === 3) updateP();
        if (canAnimate()) {
          const activePanel = wizardPanels.find(panel => Number(panel.dataset.wizardPanel) === currentStep && !panel.hidden);
          if (shouldScroll && activePanel) {
            window.gsap.fromTo(activePanel, { y: 12, opacity: 0 }, { y: 0, opacity: 1, duration: 0.35, ease: 'power2.out', clearProps: 'transform,opacity' });
          }
          if (currentStep === 4) {
            const kpis = qa('.m1-kpi, .m1-clinic-result', wizardRoot);
            if (kpis.length) {
              window.gsap.fromTo(kpis, { y: 14, opacity: 0 }, { y: 0, opacity: 1, duration: 0.38, stagger: 0.05, ease: 'power2.out', clearProps: 'transform,opacity' });
            }
          }
        }
        if (shouldScroll) {
          const destination = wizardPanels.find(panel => Number(panel.dataset.wizardPanel) === currentStep) || wizardRoot;
          destination.scrollIntoView({ behavior: 'smooth', block: 'start' });
        }
      };
      const goForward = target => {
        for (let step = currentStep; step < target; step += 1) {
          const message = selectionError(step);
          if (message) {
            if (wizardError) { wizardError.textContent = message; wizardError.hidden = false; }
            const box = step === 1 ? q('[data-selection-checkbox="communes"]') : q('[data-selection-checkbox="sites"]');
            box?.focus();
            return false;
          }
        }
        renderStep(target);
        return true;
      };
      qa('[data-wizard-next]', wizardRoot).forEach(button => button.addEventListener('click', () => goForward(Number(button.dataset.wizardNext))));
      qa('[data-wizard-prev]', wizardRoot).forEach(button => button.addEventListener('click', () => renderStep(Number(button.dataset.wizardPrev))));
      stepButtons.forEach(button => button.addEventListener('click', () => {
        const target = Number(button.dataset.goStep);
        if (target <= currentStep) renderStep(target);
        else goForward(target);
      }));
      qa('[data-selection-checkbox]').forEach(box => box.addEventListener('change', updateRecap));
      document.addEventListener('submit', event => {
        const form = event.target;
        if (form === solveForm) {
          const failingStep = [1, 2, 3].find(step => selectionError(step));
          const message = failingStep ? selectionError(failingStep) : '';
          if (message) {
            event.preventDefault();
            if (wizardError) { wizardError.textContent = message; wizardError.hidden = false; }
            renderStep(failingStep || 1);
            return;
          }
          updateP();
          if (!solveForm.reportValidity()) { event.preventDefault(); return; }
          event.preventDefault();
          const loading = q('[data-m1-loading]', wizardRoot);
          if (loading) loading.hidden = false;
          const submit = q('.m1-run-button', wizardRoot);
          const originalSubmit = submit?.innerHTML;
          if (submit) { submit.disabled = true; submit.textContent = 'Optimisation en cours...'; }
          void (async () => {
            try {
              const endpoint = solveForm.dataset.solveEndpoint || solveForm.action;
              const response = await fetch(endpoint, {
                method: 'POST',
                body: new FormData(solveForm),
                headers: { 'X-Requested-With': 'XMLHttpRequest', 'Accept': 'application/json' }
              });
              const contentType = response.headers.get('Content-Type') || '';
              if (!contentType.toLowerCase().includes('application/json')) {
                const responseText = await response.text();
                const responseDocument = new DOMParser().parseFromString(responseText, 'text/html');
                const serverMessage = responseDocument.querySelector('[role="alert"]')?.textContent.trim()
                  || responseDocument.querySelector('title')?.textContent.trim()
                  || 'Le serveur a retourné une page HTML.';
                throw new Error(`Réponse serveur inattendue (HTTP ${response.status}, ${contentType || 'type inconnu'}). ${serverMessage}`);
              }
              let payload;
              try {
                payload = await response.json();
              } catch {
                throw new Error(`La réponse JSON du serveur est invalide (HTTP ${response.status}).`);
              }
              if (!response.ok || !payload.ok) throw new Error(payload.error || 'Le calcul a échoué. Vérifiez les paramètres puis réessayez.');
              const resultDocument = new DOMParser().parseFromString(payload.html || '', 'text/html');
              const resultStep = resultDocument.querySelector('#resultats[data-wizard-panel="4"]');
              const newRoot = resultDocument.querySelector('.m1');
              if (payload.step !== 4 || !resultStep || !newRoot) {
                throw new Error('La réponse du serveur ne contient pas le panneau des résultats.');
              }
              const currentRoot = q('.m1');
              currentRoot.replaceWith(newRoot);
              newRoot.querySelectorAll('script').forEach(oldScript => {
                if (oldScript.type && oldScript.type !== 'text/javascript') return;
                const scriptEl = document.createElement('script');
                if (oldScript.textContent) scriptEl.textContent = oldScript.textContent;
                oldScript.replaceWith(scriptEl);
              });
              initM1();
              syncPlotlyTheme();
            } catch (error) {
              if (loading) loading.hidden = true;
              if (submit) { submit.disabled = false; submit.innerHTML = originalSubmit; }
              if (wizardError) { wizardError.textContent = error.message || 'Une erreur est survenue pendant l’optimisation.'; wizardError.hidden = false; }
            }
          })();
          return;
        }
        if (!(form.matches('[data-record-form],[data-csv-form],.m1-hidden-form'))) return;
        const state = (name, values) => {
          form.querySelectorAll(`[name="${name}"]`).forEach(input => input.remove());
          values.forEach(value => { const input = document.createElement('input'); input.type = 'hidden'; input.name = name; input.value = value; form.append(input); });
        };
        state('wizard_step', [String(Math.min(currentStep, 3))]);
        state('wizard_nb_centres', [p?.value || '1']);
        state('wizard_budget', [q('[name="budget"]')?.value || '']);
        state('wizard_communes', qa('[data-selection-checkbox="communes"]:checked').map(box => box.value));
        state('wizard_sites', qa('[data-selection-checkbox="sites"]:checked').map(box => box.value));
      }, { capture: true, signal });
      updateRecap();
      renderStep(currentStep, false);
      if (currentStep === 4) q('#resultats', wizardRoot)?.scrollIntoView({ block: 'start' });
    }

    const scenarioDialog = q('#m1-scenario-dialog');
    if (scenarioDialog && wizardRoot) {
      const scenarioEndpoint = wizardRoot.dataset.scenarioSolveUrl;
      const mapEndpoint = wizardRoot.dataset.scenarioMapUrl;
      const scenarioList = q('[data-scenario-list]', scenarioDialog);
      const comparisonHead = q('[data-comparison-head]', scenarioDialog);
      const comparisonBody = q('[data-comparison-body]', scenarioDialog);
      const comparisonChart = q('[data-scenario-chart]', scenarioDialog);
      const mapHost = q('[data-comparison-map]', scenarioDialog);
      const editorForm = q('[data-scenario-form]', scenarioDialog);
      const scenarioError = q('[data-scenario-error]', scenarioDialog);
      const mapError = q('[data-scenario-map-error]', scenarioDialog);
      const loading = q('[data-scenario-loading]', scenarioDialog);
      const saveButton = q('[data-save-scenario]', scenarioDialog);
      const palette = ['#4f46e5', '#7357c8', '#d97706', '#2563a6', '#bc4c79', '#548235', '#07839a', '#ac6d18'];
      let scenarios = [];
      let finalScenarioId = 'initial';
      let editingScenarioId = null;
      let mapRequestVersion = 0;
      try {
        const seed = JSON.parse(q('#m1-initial-scenario', scenarioDialog).textContent);
        seed.name = 'Scénario initial';
        seed.result = seed.result || {};
        scenarios = [seed];
      } catch (error) {
        scenarioError.textContent = 'Le scénario initial ne peut pas être chargé.';
        scenarioError.hidden = false;
      }
      const metricLabels = [
        ['clinics', 'Cliniques implantées'], ['covered', 'Communes couvertes'],
        ['population', 'Population desservie'], ['weighted_distance', 'Distance pondérée totale (habitants × km)'],
        ['max_distance', 'Distance maximale (km)'], ['cost_total', "Coût total d'implantation (DT)"],
        ['d_ref', 'D_ref commun (habitants × km)'], ['c_ref', 'C_ref commun (DT)'],
        ['budget', 'Budget disponible (DT)'], ['budget_remaining', 'Budget restant (DT)'],
        ['objective', 'Score final Z (sans unité)']
      ];
      const formatMetric = value => typeof value === 'number' && Number.isFinite(value)
        ? new Intl.NumberFormat('fr-TN', { maximumFractionDigits: 2 }).format(value)
        : value;
      const finalScenario = () => scenarios.find(item => item.id === finalScenarioId) || scenarios[0];
      const updateFinalLabel = () => {
        const selected = finalScenario();
        const label = q('[data-final-scenario-label]', scenarioDialog);
        const note = q('[data-final-choice-note]', wizardRoot);
        const chosenName = selected?.name || 'Scénario initial';
        if (label) label.textContent = `Scénario retenu comme solution finale : ${chosenName}`;
        if (note) { note.textContent = `Scénario final retenu dans cette comparaison : ${chosenName}.`; note.hidden = false; }
      };
      const syncScenarioPMax = () => {
        const checkedSites = qa('[data-scenario-site]:checked', editorForm).length;
        const totalSites = qa('[data-scenario-site]', editorForm).length;
        const sp = q('[name="scenario_p"]', editorForm);
        if (sp) sp.max = String(Math.max(1, checkedSites || totalSites || 1));
      };
      const resetEditor = () => {
        editingScenarioId = null;
        editorForm.reset();
        q('[data-scenario-form-title]', scenarioDialog).textContent = 'Créer un scénario';
        saveButton.textContent = 'Calculer le scénario';
        q('[name="scenario_p"]', editorForm).value = scenarios[0]?.nb_centres || 1;
        q('[name="scenario_budget"]', editorForm).value = scenarios[0]?.budget ?? scenarios[0]?.result?.solution?.budget ?? 0;
        qa('[data-scenario-commune]', editorForm).forEach(box => { box.checked = scenarios[0]?.commune_ids?.includes(box.value) || false; });
        qa('[data-scenario-site]', editorForm).forEach(box => { box.checked = scenarios[0]?.site_ids?.includes(box.value) || false; });
        syncScenarioPMax();
        scenarioError.hidden = true;
      };
      qa('[data-scenario-site]', editorForm).forEach(box => box.addEventListener('change', syncScenarioPMax));
      const renderList = () => {
        scenarioList.replaceChildren();
        scenarios.forEach((scenario, index) => {
          const card = document.createElement('article');
          card.className = 'm1-scenario-card';
          const heading = document.createElement('div'); heading.className = 'm1-scenario-card-heading';
          const color = document.createElement('span'); color.className = 'm1-scenario-swatch'; color.style.backgroundColor = palette[index % palette.length];
          const title = document.createElement('strong'); title.textContent = scenario.name;
          heading.append(color, title);
          if (scenario.id === finalScenarioId) { const badge = document.createElement('span'); badge.className = 'm1-scenario-final-badge'; badge.textContent = 'Solution finale'; heading.append(badge); }
          if (scenario.is_initial) { const badge = document.createElement('span'); badge.className = 'm1-scenario-initial-badge'; badge.textContent = 'Référence'; heading.append(badge); }
          const facts = document.createElement('p');
          facts.textContent = `${scenario.metrics?.clinics ?? scenario.nb_centres} clinique(s) · ${scenario.commune_ids.length} commune(s) · ${scenario.site_ids.length} site(s) candidat(s)`;
          const sites = document.createElement('small');
          sites.textContent = `Sites retenus : ${(scenario.result?.solution?.sites_ouverts || []).map(site => `${site.id} · ${site.nom || site.id}`).join(', ') || 'indisponibles'}`;
          const actions = document.createElement('div'); actions.className = 'm1-scenario-card-actions';
          const choose = document.createElement('button'); choose.type = 'button'; choose.className = 'm1-btn small secondary'; choose.textContent = scenario.id === finalScenarioId ? 'Scénario retenu' : 'Retenir comme solution finale'; choose.dataset.scenarioFinal = scenario.id; choose.disabled = scenario.id === finalScenarioId;
          actions.append(choose);
          if (!scenario.is_initial) {
            const edit = document.createElement('button'); edit.type = 'button'; edit.className = 'm1-btn small secondary'; edit.textContent = 'Modifier'; edit.dataset.scenarioEdit = scenario.id;
            const remove = document.createElement('button'); remove.type = 'button'; remove.className = 'm1-btn small danger'; remove.textContent = 'Supprimer'; remove.dataset.scenarioDelete = scenario.id;
            actions.append(edit, remove);
          }
          card.append(heading, facts, sites, actions);
          scenarioList.append(card);
        });
      };
      const renderComparisonTable = () => {
        comparisonHead.replaceChildren(); comparisonBody.replaceChildren();
        const available = metricLabels.filter(([key]) => scenarios.length && scenarios.every(item => typeof item.metrics?.[key] === 'number' && Number.isFinite(item.metrics[key])));
        const headerRow = document.createElement('tr');
        ['Scénario', ...available.map(([, label]) => label)].forEach(label => { const cell = document.createElement('th'); cell.textContent = label; headerRow.append(cell); });
        comparisonHead.append(headerRow);
        scenarios.forEach(scenario => {
          const row = document.createElement('tr');
          const name = document.createElement('th'); name.scope = 'row'; name.textContent = scenario.name; row.append(name);
          available.forEach(([key]) => { const cell = document.createElement('td'); cell.textContent = formatMetric(scenario.metrics[key]); row.append(cell); });
          comparisonBody.append(row);
        });
      };
      const renderChart = () => {
        comparisonChart.replaceChildren();
        const objectiveValues = scenarios.map(item => item.metrics?.objective);
        if (!objectiveValues.length || objectiveValues.some(value => typeof value !== 'number' || !Number.isFinite(value))) {
          comparisonChart.textContent = 'Le score final Z n’est pas disponible pour tous les scénarios.';
          return;
        }
        const maximum = Math.max(...objectiveValues, 0);
        scenarios.forEach((scenario, index) => {
          const line = document.createElement('div'); line.className = 'm1-chart-row';
          const label = document.createElement('span'); label.textContent = scenario.name;
          const track = document.createElement('div'); track.className = 'm1-chart-track';
          const bar = document.createElement('span'); bar.style.width = `${maximum ? Math.max(2, scenario.metrics.objective / maximum * 100) : 100}%`; bar.style.backgroundColor = palette[index % palette.length];
          track.append(bar);
          const value = document.createElement('strong'); value.textContent = formatMetric(scenario.metrics.objective);
          line.append(label, track, value); comparisonChart.append(line);
        });
      };
      const requestJson = async (url, data) => {
        const response = await fetch(url, { method: 'POST', headers: { 'Content-Type': 'application/json', 'Accept': 'application/json' }, body: JSON.stringify(data) });
        const contentType = response.headers.get('Content-Type') || '';
        if (!contentType.toLowerCase().includes('application/json')) throw new Error(`Réponse inattendue du serveur (HTTP ${response.status}, ${contentType || 'type inconnu'}).`);
        const payload = await response.json();
        if (!response.ok || !payload.ok) throw new Error(payload.error || `La requête a échoué (HTTP ${response.status}).`);
        return payload;
      };
      const renderMap = async () => {
        mapError.hidden = true;
        const mapVersion = ++mapRequestVersion;
        try {
          const payload = await requestJson(mapEndpoint, { scenarios: scenarios.map(scenario => ({
            id: scenario.id, name: scenario.name, is_final: scenario.id === finalScenarioId,
            commune_ids: scenario.commune_ids, site_ids: scenario.site_ids,
            solution: scenario.result?.solution
          })) });
          if (mapVersion !== mapRequestVersion) return;
          if (!payload.map_html?.includes('<iframe')) throw new Error('La carte interactive n’est pas présente dans la réponse.');
          mapHost.innerHTML = payload.map_html;
          const legend = q('[data-comparison-legend]', scenarioDialog); legend.replaceChildren();
          scenarios.forEach((scenario, index) => {
            const item = document.createElement('span'); item.className = 'm1-comparison-legend-item';
            const swatch = document.createElement('i'); swatch.style.backgroundColor = palette[index % palette.length];
            const label = document.createElement('span'); label.textContent = scenario.name;
            item.append(swatch, label); legend.append(item);
          });
        } catch (error) {
          if (mapVersion !== mapRequestVersion) return;
          mapHost.innerHTML = '<div class="m1-empty">Carte indisponible pour le moment.</div>';
          mapError.textContent = error.message || 'La carte comparative n’a pas pu être chargée.';
          mapError.hidden = false;
        }
      };
      const renderComparison = () => {
        renderList(); renderComparisonTable(); renderChart(); updateFinalLabel(); void renderMap();
      };
      const loadEditor = scenario => {
        editingScenarioId = scenario.id;
        q('[data-scenario-form-title]', scenarioDialog).textContent = 'Modifier le scénario';
        saveButton.textContent = 'Recalculer le scénario';
        q('[name="scenario_name"]', editorForm).value = scenario.name;
        q('[name="scenario_p"]', editorForm).value = scenario.nb_centres;
        q('[name="scenario_budget"]', editorForm).value = scenario.budget ?? scenario.result?.solution?.budget ?? 0;
        qa('[data-scenario-commune]', editorForm).forEach(box => { box.checked = scenario.commune_ids.includes(box.value); });
        qa('[data-scenario-site]', editorForm).forEach(box => { box.checked = scenario.site_ids.includes(box.value); });
        syncScenarioPMax();
        scenarioError.hidden = true;
        editorForm.scrollIntoView({ behavior: 'smooth', block: 'start' });
      };
      q('[data-open-scenario-compare]', wizardRoot).addEventListener('click', () => {
        resetEditor(); renderComparison(); openAnimatedDialog(scenarioDialog);
      });
      qa('[data-close-scenarios]', scenarioDialog).forEach(button => button.addEventListener('click', () => scenarioDialog.close()));
      scenarioDialog.addEventListener('click', event => { if (event.target === scenarioDialog) scenarioDialog.close(); });
      q('[data-reset-scenario-form]', scenarioDialog).addEventListener('click', resetEditor);
      scenarioList.addEventListener('click', event => {
        const finalButton = event.target.closest('[data-scenario-final]');
        const editButton = event.target.closest('[data-scenario-edit]');
        const deleteButton = event.target.closest('[data-scenario-delete]');
        if (finalButton) { finalScenarioId = finalButton.dataset.scenarioFinal; renderComparison(); }
        if (editButton) { const item = scenarios.find(row => row.id === editButton.dataset.scenarioEdit); if (item) loadEditor(item); }
        if (deleteButton) {
          const deletedId = deleteButton.dataset.scenarioDelete;
          scenarios = scenarios.filter(row => row.id !== deletedId);
          if (finalScenarioId === deletedId) finalScenarioId = 'initial';
          if (editingScenarioId === deletedId) resetEditor();
          renderComparison();
        }
      });
      editorForm.addEventListener('submit', event => {
        event.preventDefault(); scenarioError.hidden = true;
        const communeIds = qa('[data-scenario-commune]:checked', editorForm).map(box => box.value);
        const siteIds = qa('[data-scenario-site]:checked', editorForm).map(box => box.value);
        const pValue = Number(q('[name="scenario_p"]', editorForm).value);
        const budgetValue = Number(q('[name="scenario_budget"]', editorForm).value);
        if (!communeIds.length || !siteIds.length || !Number.isInteger(pValue) || pValue < 1 || pValue > siteIds.length || !Number.isFinite(budgetValue) || budgetValue < 0) {
          scenarioError.textContent = 'Sélectionnez des communes et des sites ; P doit être compris entre 1 et le nombre de sites sélectionnés et le budget doit être positif.';
          scenarioError.hidden = false; return;
        }
        const name = q('[name="scenario_name"]', editorForm).value.trim();
        if (!name) { scenarioError.textContent = 'Donnez un nom à ce scénario.'; scenarioError.hidden = false; return; }
        loading.hidden = false; saveButton.disabled = true;
        void (async () => {
          try {
            const initialCriteria = scenarios.find(item => item.is_initial)?.result?.analyse_multicritere;
            const payload = await requestJson(scenarioEndpoint, {
              name, nb_centres: pValue, budget: budgetValue,
              d_ref: initialCriteria?.d_ref, c_ref: initialCriteria?.c_ref,
              commune_ids: communeIds, site_ids: siteIds
            });
            const solved = payload.scenario;
            const old = editingScenarioId && scenarios.find(item => item.id === editingScenarioId);
            const scenario = {
              id: editingScenarioId || `scenario-${crypto.randomUUID?.() || Date.now()}`, name, is_initial: false,
              commune_ids: solved.commune_ids, site_ids: solved.site_ids, nb_centres: solved.nb_centres,
              budget: solved.budget, d_ref: solved.d_ref, c_ref: solved.c_ref,
              result: solved.result, metrics: solved.result.metrics, assignments: solved.result.assignments
            };
            if (old) scenarios[scenarios.findIndex(item => item.id === old.id)] = scenario;
            else scenarios.push(scenario);
            editingScenarioId = null; resetEditor(); renderComparison();
          } catch (error) {
            scenarioError.textContent = error.message || 'Le solveur n’a pas pu calculer ce scénario.';
            scenarioError.hidden = false;
          } finally {
            loading.hidden = true; saveButton.disabled = false;
          }
        })();
      });
      updateFinalLabel();
    }

    qa('[data-m1-search]').forEach(input => {
      input.addEventListener('input', () => {
        const table = document.getElementById(input.dataset.m1Search);
        const term = input.value.trim().toLocaleLowerCase('fr');
        qa('tbody tr', table).forEach(row => {
          row.hidden = !row.textContent.toLocaleLowerCase('fr').includes(term);
        });
      });
    });

    const assignmentSearch = q('[data-assignment-search]');
    const clinicFilter = q('[data-clinic-filter]');
    const applyAssignmentFilters = () => {
      const term = assignmentSearch ? assignmentSearch.value.trim().toLocaleLowerCase('fr') : '';
      const clinic = clinicFilter ? clinicFilter.value : '';
      qa('[data-assignment-row]').forEach(row => {
        const matchesText = row.textContent.toLocaleLowerCase('fr').includes(term);
        const matchesClinic = !clinic || row.dataset.clinic === clinic;
        row.hidden = !matchesText || !matchesClinic;
      });
    };
    if (assignmentSearch) assignmentSearch.addEventListener('input', applyAssignmentFilters);
    if (clinicFilter) clinicFilter.addEventListener('change', applyAssignmentFilters);

    qa('[data-sort-table] th[data-sort]').forEach(header => {
      header.tabIndex = 0;
      header.setAttribute('role', 'button');
      const sort = () => {
        const body = q('tbody', header.closest('table'));
        const index = [...header.parentElement.children].indexOf(header);
        const direction = header.dataset.direction === 'asc' ? 'desc' : 'asc';
        header.dataset.direction = direction;
        header.setAttribute('aria-sort', direction === 'asc' ? 'ascending' : 'descending');
        qa('tr', body).sort((a, b) => {
          const av = a.children[index].dataset.value ?? a.children[index].textContent.trim();
          const bv = b.children[index].dataset.value ?? b.children[index].textContent.trim();
          const an = Number(av), bn = Number(bv);
          const compare = Number.isFinite(an) && Number.isFinite(bn) ? an - bn : av.localeCompare(bv, 'fr');
          return direction === 'asc' ? compare : -compare;
        }).forEach(row => body.append(row));
      };
      header.addEventListener('click', sort);
      header.addEventListener('keydown', event => { if (event.key === 'Enter' || event.key === ' ') { event.preventDefault(); sort(); } });
    });

    const managerViews = (dialog, name) => qa('[data-manager-view]', dialog).forEach(view => { view.hidden = view.dataset.managerView !== name; });
    qa('[data-open-manager]').forEach(button => button.addEventListener('click', () => {
      const dialog = q(`[data-manager-dialog="${button.dataset.openManager}"]`);
      if (dialog && !dialog.open) openAnimatedDialog(dialog);
    }));
    qa('[data-manager-dialog]').forEach(dialog => {
      if (dialog.dataset.autoOpen === 'true') dialog.showModal();
      qa('[data-close-manager]', dialog).forEach(button => button.addEventListener('click', () => dialog.close()));
      dialog.addEventListener('click', event => { if (event.target === dialog) dialog.close(); });
      qa('[data-open-manager-view]', dialog).forEach(button => button.addEventListener('click', () => managerViews(dialog, button.dataset.openManagerView)));
      qa('[data-back-to-overview]', dialog).forEach(button => button.addEventListener('click', () => managerViews(dialog, 'overview')));
      qa('[data-add-record]', dialog).forEach(button => button.addEventListener('click', () => {
        const form = q(`[data-record-form="${button.dataset.addRecord}"]`, dialog);
        form.reset();
        qa('input:not([type=hidden]),select', form).forEach(field => { field.disabled = false; });
        q('button[type="submit"]', form).hidden = false;
        q('[name="old_id"]', form).value = '';
        q('[data-editor-title]', dialog).textContent = button.dataset.addRecord === 'commune' ? 'Ajouter une commune' : 'Ajouter un site candidat';
        managerViews(dialog, 'editor');
        q('input:not([type=hidden])', form)?.focus();
      }));
      qa('[data-edit-commune],[data-edit-site],[data-view-record]', dialog).forEach(button => button.addEventListener('click', () => {
        const kind = button.dataset.viewRecord || (button.hasAttribute('data-edit-commune') ? 'commune' : 'site');
        const readOnly = button.hasAttribute('data-view-record');
        const form = q(`[data-record-form="${kind}"]`, dialog);
        form.reset();
        for (const [field, value] of Object.entries({ id: button.dataset.id, nom: button.dataset.name, latitude: button.dataset.lat, longitude: button.dataset.lon })) q(`[name="${field}"]`, form).value = value ?? '';
        q('[name="old_id"]', form).value = readOnly ? '' : button.dataset.id;
        if (kind === 'commune') q('[name="population"]', form).value = button.dataset.population;
        else { q('[name="cout_fixe"]', form).value = button.dataset.cost || '0'; q('[name="type"]', form).value = button.dataset.type || 'clinique'; }
        qa('input:not([type=hidden]),select', form).forEach(field => { field.disabled = readOnly; });
        q('button[type="submit"]', form).hidden = readOnly;
        q('[data-editor-title]', dialog).textContent = readOnly ? (kind === 'commune' ? 'Détails de la commune' : 'Détails du site candidat') : (kind === 'commune' ? 'Modifier la commune' : 'Modifier le site candidat');
        managerViews(dialog, 'editor');
      }));
      qa('[data-manager-search]', dialog).forEach(input => input.addEventListener('input', () => {
        const table = document.getElementById(input.dataset.managerSearch);
        const term = input.value.trim().toLocaleLowerCase('fr');
        qa('tbody tr', table).forEach(row => { row.hidden = !row.textContent.toLocaleLowerCase('fr').includes(term); });
      }));
      qa('[data-csv-form]', dialog).forEach(form => {
        const input = q('[data-csv-input]', form), zone = q('[data-dropzone]', form);
        const selection = q('[data-file-selection]', zone), name = q('[data-file-name]', zone), uploadError = q('[data-upload-error]', zone);
        const showFile = file => {
          if (!file) { selection.hidden = true; name.textContent = ''; zone.classList.remove('has-file', 'has-error'); uploadError.hidden = true; return; }
          name.textContent = file.name;
          selection.hidden = false;
          const valid = file.name.toLocaleLowerCase('fr').endsWith('.csv');
          zone.classList.toggle('has-error', !valid); zone.classList.toggle('has-file', valid);
          zone.dataset.fileValid = String(valid); uploadError.hidden = valid; if (!valid) uploadError.textContent = 'Format non valide. Sélectionnez un fichier .csv.';
        };
        q('[data-browse-files]', form).addEventListener('click', event => { event.stopPropagation(); input.click(); });
        zone.addEventListener('click', event => { if (!event.target.closest('[data-remove-file]')) input.click(); });
        zone.addEventListener('keydown', event => { if (event.key === 'Enter' || event.key === ' ') { event.preventDefault(); input.click(); } });
        input.addEventListener('change', () => showFile(input.files[0]));
        q('[data-remove-file]', form).addEventListener('click', event => { event.stopPropagation(); input.value = ''; showFile(null); });
        ['dragenter', 'dragover'].forEach(type => zone.addEventListener(type, event => { event.preventDefault(); zone.classList.add('is-dragover'); }));
        ['dragleave', 'drop'].forEach(type => zone.addEventListener(type, event => { event.preventDefault(); zone.classList.remove('is-dragover'); }));
        zone.addEventListener('drop', event => {
          const file = event.dataTransfer.files[0];
          if (!file) return;
          const transfer = new DataTransfer(); transfer.items.add(file); input.files = transfer.files; showFile(file);
        });
        form.addEventListener('submit', event => {
          if (!input.files.length || !input.files[0].name.toLocaleLowerCase('fr').endsWith('.csv')) {
            event.preventDefault(); zone.classList.add('has-error'); uploadError.hidden = false; uploadError.textContent = input.files.length ? 'Format non valide. Sélectionnez un fichier .csv.' : 'Choisissez un fichier au format CSV.'; zone.focus();
          }
        });
      });
    });

    // Lift action menus out of the scrollable table before positioning them.
    let activeRowMenu = null;
    let activeMenuPopover = null;
    let activeMenuAnchor = null;
    let activeMenuPlaceholder = null;
    const restoreRowMenu = () => {
      if (!activeRowMenu) return;
      const details = activeRowMenu;
      const popover = activeMenuPopover;
      if (popover && activeMenuPlaceholder?.parentNode) activeMenuPlaceholder.parentNode.insertBefore(popover, activeMenuPlaceholder);
      activeMenuPlaceholder?.remove();
      popover?.classList.remove('m1-menu-portal', 'opens-up');
      popover?.removeAttribute('style');
      details.open = false;
      activeRowMenu = activeMenuPopover = activeMenuAnchor = activeMenuPlaceholder = null;
    };
    const positionRowMenu = () => {
      if (!activeRowMenu || !activeMenuPopover || !activeMenuAnchor?.isConnected) return;
      const anchor = activeMenuAnchor.getBoundingClientRect();
      const menu = activeMenuPopover;
      menu.style.visibility = 'hidden';
      menu.style.display = 'block';
      const bounds = menu.getBoundingClientRect();
      const gap = 7, edge = 8;
      const below = window.innerHeight - anchor.bottom;
      const above = anchor.top;
      const opensUp = below < bounds.height + gap && above > below;
      const top = opensUp ? Math.max(edge, anchor.top - bounds.height - gap) : Math.min(window.innerHeight - bounds.height - edge, anchor.bottom + gap);
      const left = Math.max(edge, Math.min(window.innerWidth - bounds.width - edge, anchor.right - bounds.width));
      menu.style.top = `${top}px`;
      menu.style.left = `${left}px`;
      menu.style.visibility = 'visible';
      menu.classList.toggle('opens-up', opensUp);
    };
    qa('.m1-row-menu').forEach(details => details.addEventListener('toggle', () => {
      if (!details.open) {
        if (activeRowMenu === details) restoreRowMenu();
        return;
      }
      if (activeRowMenu && activeRowMenu !== details) restoreRowMenu();
      const popover = q('.m1-row-menu-pop', details);
      const anchor = q('summary', details);
      if (!popover || !anchor) return;
      activeRowMenu = details;
      activeMenuPopover = popover;
      activeMenuAnchor = anchor;
      activeMenuPlaceholder = document.createComment('row-action-menu');
      popover.parentNode.insertBefore(activeMenuPlaceholder, popover);
      // Keep the portal inside the open dialog's top layer, but outside its scrollable shell.
      (details.closest('dialog') || document.body).append(popover);
      popover.classList.add('m1-menu-portal');
      positionRowMenu();
    }));
    document.addEventListener('click', event => {
      if (activeRowMenu && (!activeMenuPopover.contains(event.target) && !activeRowMenu.contains(event.target) || event.target.closest('.m1-row-menu-pop button'))) restoreRowMenu();
    }, { signal });
    document.addEventListener('keydown', event => { if (event.key === 'Escape' && activeRowMenu) { event.preventDefault(); restoreRowMenu(); } }, { signal });
    document.addEventListener('scroll', positionRowMenu, { capture: true, signal });
    window.addEventListener('resize', positionRowMenu, { signal });

    const deleteDialog = q('#m1-delete-confirm');
    let deleteForm = null;
    qa('[data-confirm-delete]').forEach(button => button.addEventListener('click', () => {
      deleteForm = document.getElementById(button.dataset.confirmDelete);
      const label = button.dataset.confirmLabel || '';
      q('[data-delete-message]', deleteDialog).textContent = label.startsWith('du ')
        ? `Confirmer la suppression ${label} ?`
        : `Confirmer la suppression de ${label} ?`;
      button.closest('details')?.removeAttribute('open');
      openAnimatedDialog(deleteDialog);
    }));
    q('[data-cancel-delete]', deleteDialog)?.addEventListener('click', () => deleteDialog.close());
    q('[data-submit-delete]', deleteDialog)?.addEventListener('click', () => deleteForm?.requestSubmit());

    syncPlotlyTheme();
  }

  initM1();
  window.addEventListener('load', syncPlotlyTheme);
})();
