(() => {
  const app = document.querySelector('.m6-app');
  if (!app) return;
  const form = document.getElementById('m6-form');
  form.addEventListener('input',event=>{if(event.target.matches('[name^="besoin_"],[name^="cout_"],[name^="heures_"],#limite_temps,#penalite_preferences,#pref-penalty'))invalidateDisplayedResult()});
  const panels = [...document.querySelectorAll('.m6-panel')];
  const steps = [...document.querySelectorAll('.m6-step')];
  const selected = document.getElementById('m6-selected');
  const hiddenPrefs = document.getElementById('preferences_json');
  let planningState = app.dataset.planningState || (app.dataset.result === 'true' ? 'generated' : 'not_generated');
  let current = app.dataset.result === 'true' ? 4 : 0;
  let preferences = [];
  try { preferences = JSON.parse(hiddenPrefs.value || '[]'); if (!Array.isArray(preferences)) preferences = []; } catch (_) { preferences = []; }

  const esc = (s) => String(s ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  let resultInvalidated = false;
  function invalidateDisplayedResult(){
    if(planningState!=='generated'||resultInvalidated)return;
    resultInvalidated=true;
    planningState='configuration_modified';
    app.dataset.planningState=planningState;
    app.dataset.result='false';
    const actionButton=document.getElementById('m6-submit');
    if(actionButton){actionButton.removeAttribute('name');actionButton.removeAttribute('value');actionButton.classList.remove('m6-new-planning');actionButton.classList.add('m6-primary');actionButton.textContent='Générer le planning';}
    const result=document.getElementById('m6-result');
    if(result)result.innerHTML='<div class="m6-alert m6-alert-info" role="status"><strong>Configuration modifiée</strong><span>Le résultat précédent ne correspond plus à la configuration actuelle. Générez un nouveau planning pour consulter les résultats à jour.</span></div>';
    document.querySelectorAll('.m6-exchange-tools').forEach(section=>section.hidden=true);
    const absences=document.getElementById('m6-absence-section');if(absences)absences.hidden=true;
  }
  const optionFor = id => [...document.querySelectorAll('.m6-person-option')].find(o => o.dataset.id === id);
  const selectedIds = () => [...document.querySelectorAll('.m6-person-check:checked')].map(c => c.value);
  function renderSelected() {
    const previousUnavailable = new Map([...selected.querySelectorAll('.m6-selected-card')].map(card => [
      card.querySelector('[name="infirmier_id[]"]')?.value,
      card.querySelector('[name="indisponibilites[]"]')?.value ?? '',
    ]));
    selected.replaceChildren();
    const ids = selectedIds();
    document.getElementById('m6-selected-empty').hidden = ids.length > 0;
    document.getElementById('m6-selected-count').textContent = `${ids.length} sélectionné${ids.length > 1 ? 's' : ''}`;
    ids.forEach(id => {
      const o = optionFor(id); if (!o) return;
      const prior = previousUnavailable.get(id);
      const abs = prior ?? o.dataset.selAbsences ?? o.dataset.absences ?? '';
      const unavailable = new Set(abs.split(',').filter(Boolean).map(Number));
      const periodDays = Number(document.getElementById('nb_jours').value);
      const calendar = Array.from({length:Math.ceil(periodDays/7)},(_,week)=>{
        const start=week*7,end=Math.min(start+7,periodDays);
        const weekLabel=periodDays===7?'':`<span class="m6-calendar-week">Semaine ${week+1}</span>`;
        const buttons=Array.from({length:end-start},(_,i)=>{const day=start+i,active=unavailable.has(day);return `<button type="button" data-calendar-day="${day}" class="${active?'unavailable':''}" aria-pressed="${active}" aria-label="${active?'Retirer':'Ajouter'} l’indisponibilité du jour ${day+1}">J${day+1}</button>`}).join('');
        return `<div class="m6-calendar-week-group">${weekLabel}<div class="m6-calendar-days">${buttons}</div></div>`;
      }).join('');
      const card = document.createElement('article'); card.className = 'm6-selected-card';
      const fullName = `${o.dataset.first || ''} ${o.dataset.last || ''}`.trim();
      card.innerHTML = `<div class="m6-selected-top"><span class="m6-avatar">${esc((o.dataset.first || o.dataset.last || id).slice(0,1).toUpperCase())}</span><span class="m6-person-name"><strong>${esc(fullName ? `${id} – ${fullName}` : id)}</strong></span><button type="button" class="m6-remove-person" aria-label="Retirer ${esc(id)}">Retirer</button></div>
        <div class="m6-profile-readonly"><div><span>Contrat</span><strong>${esc(o.dataset.contract)}</strong></div><div><span>Maximum de jours par semaine</span><strong>${esc(o.dataset.daysMax)}</strong></div><div><span>Maximum d’heures par semaine</span><strong>${esc(o.dataset.hoursMax)} h</strong></div></div>
        <div class="m6-calendar"><div class="m6-calendar-title">Indisponibilités pour cette période</div>${calendar}<input type="hidden" name="indisponibilites[]" value="${esc([...unavailable].sort((a,b)=>a-b).join(','))}"></div>
        <input type="hidden" name="infirmier_id[]" value="${esc(id)}">`;
      selected.appendChild(card);
    });
    const prevPrefLen = preferences.length;
    preferences = preferences.filter(p => ids.includes(String(p.infirmier)));
    if (preferences.length !== prevPrefLen) renderPreferences();
    if (ids.length > 0) {
      const noticeBox = document.getElementById('m6-client-notice');
      if (noticeBox) noticeBox.hidden = true;
    }
    refreshPreferencePeople();updateLoadPreview();
  }
  document.querySelectorAll('.m6-person-check').forEach(c => c.addEventListener('change',()=>{renderSelected();invalidateDisplayedResult()}));
  document.getElementById('m6-select-all').addEventListener('click', e => { const boxes=[...document.querySelectorAll('.m6-person-check')]; const select=boxes.some(box=>!box.checked); boxes.forEach(box=>box.checked=select); e.currentTarget.textContent=select?'Tout désélectionner':'Tout sélectionner'; renderSelected(); updateLoadPreview();invalidateDisplayedResult(); });
  selected.addEventListener('click', e => {
    const remove = e.target.closest('.m6-remove-person');
    if (remove) { const id = remove.closest('.m6-selected-card').querySelector('[name="infirmier_id[]"]').value; const cb = document.querySelector(`.m6-person-check[value="${CSS.escape(id)}"]`); if(cb) cb.checked = false; renderSelected();invalidateDisplayedResult(); return; }
    const dayButton = e.target.closest('[data-calendar-day]');
    if(dayButton){ dayButton.classList.toggle('unavailable'); dayButton.setAttribute('aria-pressed',dayButton.classList.contains('unavailable')); const card=dayButton.closest('.m6-selected-card'); const vals=[...card.querySelectorAll('[data-calendar-day].unavailable')].map(b=>b.dataset.calendarDay); card.querySelector('[name="indisponibilites[]"]').value=vals.join(',');invalidateDisplayedResult() }
  });
  document.getElementById('m6-search').addEventListener('input', e => { const q=e.target.value.trim().toLocaleLowerCase(); document.querySelectorAll('.m6-person-option').forEach(o=>o.hidden=!o.dataset.search.includes(q)); });

  function refreshPreferencePeople(){ const select=document.getElementById('pref-person'), old=select.value; select.innerHTML='<option value="">Choisir un infirmier</option>'; selectedIds().forEach(id=>{const o=optionFor(id), option=document.createElement('option'); option.value=id; const fullName=`${o.dataset.first} ${o.dataset.last}`.trim(); option.textContent=fullName?`${id} – ${fullName}`:id; select.append(option)}); if(selectedIds().includes(old)) select.value=old; }
  function refreshDays(){ const select=document.getElementById('pref-day'), n=Number(document.getElementById('nb_jours').value), old=Number(select.value||0); select.innerHTML=''; for(let d=0;d<n;d++){const opt=document.createElement('option');opt.value=d;opt.textContent=`Jour ${d+1}`;select.append(opt)} select.value=String(Math.min(old,n-1)); }
  function renderPreferences(){ hiddenPrefs.value=JSON.stringify(preferences); const list=document.getElementById('m6-pref-list'), count=document.getElementById('m6-pref-count'); count.textContent=`${preferences.length} préférence${preferences.length>1?'s':''}`; if(!preferences.length){list.innerHTML='<p class="m6-empty">Aucune préférence ajoutée.</p>';return} list.innerHTML=preferences.map((p,i)=>{const o=optionFor(String(p.infirmier));const fullName=o?`${o.dataset.first} ${o.dataset.last}`.trim():'';const name=fullName?`${p.infirmier} – ${fullName}`:p.infirmier; return `<div class="m6-pref-row"><strong>${esc(name)}</strong><span>Jour ${Number(p.jour)+1}</span><span>${({matin:'Matin',soir:'Soir',nuit:'Nuit'})[p.service]}</span><span>${p.souhaite?'Souhaite ce poste':'Préfère éviter'}</span><span>Pénalité ${p.penalite??document.getElementById('penalite_preferences').value}</span><button type="button" data-remove-pref="${i}" aria-label="Supprimer la préférence">Supprimer</button></div>`}).join(''); }
  function showNotice(msg){let box=document.getElementById('m6-client-notice');if(!box){box=document.createElement('div');box.id='m6-client-notice';box.className='m6-alert m6-alert-info';box.setAttribute('role','alert');box.style.marginBottom='1rem';form.prepend(box)}box.textContent=msg;box.hidden=false;box.scrollIntoView({behavior:'smooth',block:'nearest'})}
  function clearNotice(){const box=document.getElementById('m6-client-notice');if(box)box.hidden=true}
  document.getElementById('m6-add-pref').addEventListener('click',()=>{const id=document.getElementById('pref-person').value;if(!id){document.getElementById('m6-pref-feedback').textContent='Sélectionnez un infirmier avant d’ajouter cette préférence.';return} const penalty=document.getElementById('pref-penalty').value;const p={infirmier:id,jour:Number(document.getElementById('pref-day').value),service:document.getElementById('pref-service').value,souhaite:document.querySelector('[name="pref-type"]:checked').value==='true'};if(penalty!=='')p.penalite=Number(penalty); preferences.push(p);invalidateDisplayedResult();document.getElementById('m6-pref-feedback').textContent='Préférence ajoutée. Elle influence l’objectif sans devenir une contrainte obligatoire.';renderPreferences();});
  document.getElementById('m6-pref-list').addEventListener('click',e=>{const b=e.target.closest('[data-remove-pref]');if(b){preferences.splice(Number(b.dataset.removePref),1);invalidateDisplayedResult();renderPreferences()}});
  document.querySelectorAll('[name="period_choice"]').forEach(r=>r.addEventListener('change',()=>{const days=Number(r.value),adjustments=[];document.getElementById('nb_jours').value=r.value;app.dataset.days=r.value;invalidateDisplayedResult();console.info('[M6 diagnostic] période sélectionnée:',{radio:r.value,hiddenNbJours:document.getElementById('nb_jours').value});const incompatiblePreferences=preferences.filter(p=>!Number.isInteger(Number(p.jour))||Number(p.jour)>=days);if(incompatiblePreferences.length){preferences=preferences.filter(p=>Number.isInteger(Number(p.jour))&&Number(p.jour)<days);adjustments.push(`${incompatiblePreferences.length} préférence(s) située(s) hors période retirée(s)`)}let removedUnavailable=0;document.querySelectorAll('#m6-selected [name="indisponibilites[]"]').forEach(input=>{const all=input.value.split(',').filter(Boolean).map(Number),kept=all.filter(day=>Number.isInteger(day)&&day>=0&&day<days);removedUnavailable+=all.length-kept.length;input.value=[...new Set(kept)].sort((a,b)=>a-b).join(',')});if(removedUnavailable)adjustments.push(`${removedUnavailable} indisponibilité(s) hors période retirée(s)`);const notice=document.getElementById('m6-period-adjustments');notice.hidden=adjustments.length===0;notice.textContent=adjustments.length?`Période mise à jour : ${adjustments.join(' ; ')}. Les autres paramètres, le personnel et les besoins des jours conservés sont maintenus. Vérifiez la configuration avant de générer.`:'';refreshDays();renderSelected();renderPreferences();updatePeriod();updateSummary();updateLoadPreview()}));
  document.querySelectorAll('[data-result-period]').forEach(button=>button.addEventListener('click',()=>{const radio=document.querySelector(`[name="period_choice"][value="${button.dataset.resultPeriod}"]`);if(!radio)return;const currentPlanDays=Number(document.getElementById('m6-calendar-grid')?.dataset.days||document.getElementById('nb_jours').value);radio.checked=true;radio.dispatchEvent(new Event('change',{bubbles:true}));document.querySelectorAll('[data-result-period]').forEach(item=>{const active=item===button;item.classList.toggle('active',active);item.setAttribute('aria-pressed',String(active))});if(Number(button.dataset.resultPeriod)!==currentPlanDays)showStep(1)}));
  function updatePeriod(){const days=Number(document.getElementById('nb_jours').value);const tabs=document.getElementById('m6-week-tabs');tabs.hidden=days===7;document.querySelectorAll('#m6-week-tabs button').forEach((b,i)=>b.hidden=days===7&&i>0);document.querySelectorAll('.m6-day-input').forEach(el=>{const d=Number(el.dataset.day);el.hidden=days===7?d>=7:Math.floor(d/7)!==Number(document.querySelector('#m6-week-tabs button.active')?.dataset.week||0)});document.querySelectorAll('.m6-calendar-days').forEach(grid=>[...grid.children].forEach((b,i)=>b.hidden=i>=days));}
  document.getElementById('m6-week-tabs').addEventListener('click',e=>{const b=e.target.closest('[data-week]');if(!b)return;document.querySelectorAll('#m6-week-tabs button').forEach(x=>x.classList.toggle('active',x===b));const week=Number(b.dataset.week);document.querySelectorAll('.m6-day-input').forEach(el=>el.hidden=Number(document.getElementById('nb_jours').value)===7?Number(el.dataset.day)>=7:Math.floor(Number(el.dataset.day)/7)!==week);updateSummary()});
  document.getElementById('m6-duplicate-weeks').addEventListener('click',()=>{for(const service of ['matin','soir','nuit'])for(let d=7;d<28;d++)document.querySelector(`[name="besoin_${service}_${d}"]`).value=document.querySelector(`[name="besoin_${service}_${d%7}"]`).value;invalidateDisplayedResult();updateSummary();updateLoadPreview()});
  document.getElementById('m6-copy-week').addEventListener('click',()=>{const week=Number(document.querySelector('#m6-week-tabs button.active')?.dataset.week||0),start=week*7;for(const service of ['matin','soir','nuit']){const value=document.querySelector(`[name="besoin_${service}_${start}"]`).value;for(let d=start+1;d<Math.min(start+7,Number(document.getElementById('nb_jours').value));d++)document.querySelector(`[name="besoin_${service}_${d}"]`).value=value}invalidateDisplayedResult();updateSummary();updateLoadPreview()});
  document.getElementById('m6-demand-grid').addEventListener('click',e=>{const b=e.target.closest('[data-delta]');if(!b)return;const input=b.parentElement.querySelector('input');input.value=Math.max(0,Number(input.value||0)+Number(b.dataset.delta));input.dispatchEvent(new Event('input',{bubbles:true}))});
  document.getElementById('m6-demand-grid').addEventListener('input',updateSummary);
  ['matin','soir','nuit'].forEach(s=>document.getElementById(`heures_${s}`)?.addEventListener('input',updateLoadPreview));
  const resultWeekTabs=document.getElementById('m6-result-week-tabs');
  if(resultWeekTabs){const grid=document.getElementById('m6-calendar-grid'),totalDays=Number(grid.dataset.days),weekCount=Math.ceil(totalDays/7);let activeWeek=0;const showResultWeek=week=>{activeWeek=Math.max(0,Math.min(weekCount-1,week));resultWeekTabs.querySelectorAll('[data-result-week]').forEach(tab=>{const active=Number(tab.dataset.resultWeek)===activeWeek;tab.classList.toggle('active',active);tab.setAttribute('aria-selected',String(active))});grid.querySelectorAll('[data-day]').forEach(cell=>{cell.hidden=Math.floor(Number(cell.dataset.day)/7)!==activeWeek});const daysThisWeek=Math.min(7,totalDays-activeWeek*7);grid.style.gridTemplateColumns=`minmax(175px,1.35fr) repeat(${daysThisWeek},minmax(108px,1fr))`;document.getElementById('m6-calendar-week-label').textContent=`Semaine ${activeWeek+1} sur ${weekCount}`;const prev=document.getElementById('m6-result-week-prev'),next=document.getElementById('m6-result-week-next');prev.disabled=activeWeek===0;next.disabled=activeWeek===weekCount-1;console.info('[M6 diagnostic] calendrier rendu:',{joursDansResultat:totalDays,semaineVisible:activeWeek+1,joursVisibles:grid.querySelectorAll('[data-day-header]:not([hidden])').length,infirmiersAffiches:grid.querySelectorAll('[data-person-row]').length,affectationsDansLeModele:grid.querySelectorAll('.m6-calendar-slot').length})};resultWeekTabs.addEventListener('click',event=>{const tab=event.target.closest('[data-result-week]');if(tab)showResultWeek(Number(tab.dataset.resultWeek))});document.getElementById('m6-result-week-prev').addEventListener('click',()=>showResultWeek(activeWeek-1));document.getElementById('m6-result-week-next').addEventListener('click',()=>showResultWeek(activeWeek+1));showResultWeek(0)}
  function updateSummary(){const days=Number(document.getElementById('nb_jours').value),week=Number(document.querySelector('#m6-week-tabs button.active')?.dataset.week||0),items=[];for(let d=0;d<days;d++){if(days===28&&Math.floor(d/7)!==week)continue;const total=['matin','soir','nuit'].reduce((a,s)=>a+Number(document.querySelector(`[name="besoin_${s}_${d}"]`).value||0),0);items.push(`J${d+1} : ${total}`)}document.getElementById('m6-day-summary').textContent=`Total d’infirmiers requis par jour · ${items.join('  |  ')}`;updateLoadPreview()}
  function updateLoadPreview(){const days=Number(document.getElementById('nb_jours').value),staff=selectedIds().map(id=>optionFor(id)),demand=['matin','soir','nuit'].reduce((sum,s)=>sum+Array.from({length:days},(_,d)=>Number(document.querySelector(`[name="besoin_${s}_${d}"]`)?.value||0)*Number(document.getElementById(`heures_${s}`)?.value||8)).reduce((a,b)=>a+b,0),0),weeks=days/7,capacity=staff.reduce((sum,o)=>sum+Math.min(Number(o.dataset.hoursMax||40),Number(o.dataset.daysMax||5)*Math.max(...['matin','soir','nuit'].map(s=>Number(document.getElementById(`heures_${s}`)?.value||8))))*weeks,0),ratio=capacity?Math.round(demand/capacity*100):0;document.querySelectorAll('[data-load-preview]').forEach(el=>{el.innerHTML=`<strong>Charge prévisionnelle</strong><span>Demande : ${demand.toLocaleString('fr-FR')} h</span><span>Capacité contractuelle estimée : ${capacity.toLocaleString('fr-FR')} h</span><progress max="100" value="${Math.min(ratio,100)}" aria-label="Charge prévisionnelle ${ratio}%"></progress><span>${staff.length} infirmier(s) · ${ratio}% de la capacité contractuelle</span>`})}
  function showStep(n,scroll=true){clearNotice();current=Math.max(0,Math.min(4,n));panels.forEach((p,i)=>p.hidden=i!==current);const abs=document.getElementById('m6-absence-section');if(abs)abs.hidden=current!==4;steps.forEach((s,i)=>{s.classList.toggle('active',i===current);s.classList.toggle('done',i<current);s.setAttribute('aria-current',i===current?'step':'false')});if(current===3)refreshDays();if(current===4){renderReview();renderPreferences()}if(scroll)window.scrollTo({top:0,behavior:'smooth'})}
  function validateStep(n){if(n===0&&selectedIds().length===0){document.getElementById('m6-selected-empty').textContent='Sélectionnez au moins un infirmier pour continuer.';showNotice('Sélectionnez au moins un infirmier pour continuer.');return false}const panel=panels[n];if(panel){const inputs=[...panel.querySelectorAll('input,select,textarea')].filter(el=>!el.disabled&&!el.closest('[hidden]'));for(const el of inputs){if(!el.checkValidity()){el.reportValidity();showNotice(`Valeur invalide détectée à l’étape ${n+1} : corrigez le champ en surbrillance.`);return false}}}clearNotice();return true}
  document.querySelectorAll('[data-next]').forEach(b=>b.addEventListener('click',()=>{if(validateStep(current)){if(current===3)renderPreferences();showStep(current+1)}}));document.querySelectorAll('[data-prev]').forEach(b=>b.addEventListener('click',()=>showStep(current-1)));steps.forEach((s,i)=>s.addEventListener('click',()=>{if(i<=current||validateStep(current))showStep(i)}));
  function renderReview(){
    const days=Number(document.getElementById('nb_jours').value), shifts=['matin','soir','nuit'], labels={matin:'Matin',soir:'Soir',nuit:'Nuit'};
    const needs=shifts.map(shift=>{const count=Array.from({length:days},(_,day)=>Number(document.querySelector(`[name="besoin_${shift}_${day}"]`)?.value||0)).reduce((a,b)=>a+b,0);return `<span><strong>${labels[shift]}</strong>${count} poste(s) requis · ${esc(document.getElementById(`heures_${shift}`).value)} h/poste · coût ${esc(document.getElementById(`cout_${shift}`).value)}</span>`}).join('');
    const prefSummary=preferences.length?preferences.map(pref=>{const person=optionFor(String(pref.infirmier)),name=person?`${person.dataset.first} ${person.dataset.last}`.trim():String(pref.infirmier);return `${esc(name)} · J${Number(pref.jour)+1} · ${labels[pref.service]} · ${pref.souhaite?'souhaité':'à éviter'}`}).join(' ; '):'Aucune préférence';
    document.getElementById('m6-review').innerHTML=`<div class="m6-review-overview"><span><strong>${days} jours</strong>Horizon du nouveau cycle</span><span><strong>${selectedIds().length}</strong>Infirmiers sélectionnés</span><span><strong>${preferences.length}</strong>Préférences configurées</span><span><strong>${esc(document.getElementById('limite_temps').value)} s</strong>Limite de calcul</span></div><div class="m6-review-needs"><h3>Besoins et paramètres par poste</h3>${needs}</div><div class="m6-review-preferences"><strong>Préférences</strong><p>${prefSummary}</p></div>`
  }
  const prefKpi=document.getElementById('m6-pref-kpi');if(prefKpi){let kept=0;for(const p of preferences){const cell=[...document.querySelectorAll('[data-pref-person]')].find(td=>td.dataset.prefPerson===String(p.infirmier)&&Number(td.dataset.prefDay)===Number(p.jour));const matched=cell?.dataset.prefService===p.service;const satisfied=p.souhaite?matched:!matched;if(satisfied)kept++;if(cell){const marker=document.createElement('span');marker.className=`m6-pref-marker ${satisfied?'satisfied':'missed'}`;marker.setAttribute('aria-label',satisfied?'Préférence respectée':'Préférence non respectée');marker.textContent=satisfied?'★':'○';cell.append(marker)}}prefKpi.textContent=preferences.length?`${kept}/${preferences.length} · ${Math.round(kept/preferences.length*100)}%`:'Aucune préférence'}
  form.addEventListener('submit',e=>{const submit=e.submitter||document.getElementById('m6-submit');if(submit?.value==='generation_new'){return}for(let s=0;s<panels.length;s++){if(s===0&&selectedIds().length===0){e.preventDefault();showStep(0);validateStep(0);return}const inputs=[...panels[s].querySelectorAll('input,select,textarea')].filter(el=>!el.disabled&&(s===1?!el.closest('.m6-day-input[hidden]'):true));const bad=inputs.find(el=>!el.checkValidity());if(bad){e.preventDefault();showStep(s);bad.reportValidity();showNotice(`Valeur invalide à l’étape ${s+1} : corrigez le champ avant de générer le planning.`);return}}clearNotice();hiddenPrefs.value=JSON.stringify(preferences);const payload=new FormData(form),selectedPeriod=document.querySelector('[name="period_choice"]:checked')?.value;console.info('[M6 diagnostic] requête de génération envoyée:',{périodeSélectionnée:selectedPeriod,nbJoursDansPayload:payload.get('nb_jours'),infirmiersSélectionnés:selectedIds().length,infirmiersDansPayload:payload.getAll('infirmier_id[]').length,besoinsEnvoyés:[...payload.keys()].filter(key=>key.startsWith('besoin_')).length});submit.disabled=true;submit.textContent='Calcul du planning…';submit.setAttribute('aria-busy','true')});
  document.getElementById('m6-print')?.addEventListener('click',()=>window.print());document.getElementById('m6-csv')?.addEventListener('click',()=>{const grid=document.getElementById('m6-calendar-grid'),days=Number(grid.dataset.days),quote=value=>'"'+String(value??'').replaceAll('"','""')+'"',rows=[['Infirmier',...Array.from({length:days},(_,day)=>`J${day+1}`),'Heures','Nuits']];grid.querySelectorAll('[data-person-row]').forEach(person=>{const assignments=[...grid.querySelectorAll('.m6-calendar-slot')].filter(cell=>cell.dataset.prefPerson===person.dataset.personId).sort((a,b)=>Number(a.dataset.day)-Number(b.dataset.day)).map(cell=>cell.innerText.replaceAll('\n',' ').trim());rows.push([person.dataset.personName,...assignments,person.dataset.personHours,person.dataset.personNights])});const csv=rows.map(row=>row.map(quote).join(';')).join('\r\n');const a=document.createElement('a');a.href=URL.createObjectURL(new Blob(['\ufeff'+csv],{type:'text/csv;charset=utf-8'}));a.download='planning-personnel.csv';a.click();URL.revokeObjectURL(a.href)});
  const exchangeDialog=document.getElementById('m6-exchange-dialog');
  const exchangeDataNode=document.getElementById('m6-exchange-data');
  if(exchangeDialog&&exchangeDataNode){
    const data=JSON.parse(exchangeDataNode.textContent);
    const labels={matin:'Matin',soir:'Soir',nuit:'Nuit'};
    const people=new Map(data.personnel.map(person=>[person.id,person.label||person.id]));
    const pending=new Set(data.pending_shifts||[]);
    const picker=document.getElementById('m6-picker-dialog');
    const cellActions=document.getElementById('m6-cell-action-dialog');
    const absenceDialog=document.getElementById('m6-absence-dialog');
    const absenceCalendar=document.getElementById('m6-absence-calendar-dialog');
    let selectedCell=null;
    const table=document.getElementById('m6-picker-table');
    const absenceCalendarGrid=document.getElementById('m6-absence-calendar-grid');
    const requester=document.getElementById('m6-swap-requester');
    const requesterShift=document.getElementById('m6-swap-requester-shift');
    const recipient=document.getElementById('m6-swap-recipient');
    const recipientShift=document.getElementById('m6-swap-recipient-shift');
    const send=exchangeDialog.querySelector('[type="submit"]');
    const absenceValue=document.getElementById('m6-absence-affectation');
    const absenceSubmit=document.getElementById('m6-absence-submit');
    let source=null;
    const key=(id,day,service)=>`${id}|${day}|${service}`;
    const shiftLabel=(person,day,service)=>`${people.get(person)||person} / J${day+1} / ${labels[service]} / ${data.heures_services[service]??0} h`;
    function updateSummary(){
      const own=source?shiftLabel(source.id,source.day,source.service):'Cliquez sur une affectation du planning pour commencer.';
      const proposed=recipient.value?shiftLabel(recipient.value,Number(recipientShift.value.split('|')[0]),recipientShift.value.split('|')[1]):'Aucun poste s\u00e9lectionn\u00e9.';
      document.getElementById('m6-own-summary').textContent=own;
      document.getElementById('m6-proposed-summary').textContent=proposed;
      document.getElementById('m6-swap-summary').innerHTML=`POSTE INITIAL : ${esc(own)}<br>POSTE PROPOS\u00c9 : ${esc(recipient.value?proposed:'\u2014')}`;
      send.disabled=!recipient.value;
    }
    function renderPicker(){
      table.replaceChildren();
      const head=document.createElement('tr');
      ['Infirmier',...Array.from({length:Number(data.nb_jours)},(_,i)=>`J${i+1}`)].forEach(text=>{const th=document.createElement('th');th.textContent=text;head.append(th)});
      const thead=document.createElement('thead');thead.append(head);table.append(thead);
      const body=document.createElement('tbody');
      data.planning.forEach(row=>{
        const tr=document.createElement('tr');const name=document.createElement('th');name.textContent=people.get(row.infirmier)||row.infirmier;tr.append(name);
        row.jours.forEach((service,day)=>{
          const td=document.createElement('td');
          if(!service){td.textContent='Repos';td.className='m6-result-repos';tr.append(td);return}
          const button=document.createElement('button');button.type='button';button.className=`m6-picker-cell m6-result-${service}`;button.dataset.service=service;button.textContent=labels[service]||service;
          const isRequester=row.infirmier===source.id;const isPending=pending.has(key(row.infirmier,day,service));
          button.disabled=isRequester||isPending;
          button.title=isRequester?'Choisissez un autre infirmier':isPending?'Cette affectation est engag\u00e9e dans une demande en attente':`${people.get(row.infirmier)||row.infirmier} / J${day+1} / ${labels[service]}`;
          button.addEventListener('click',()=>{
            recipient.value=row.infirmier;recipientShift.value=`${day}|${service}`;
            table.querySelectorAll('.is-selected').forEach(cell=>cell.classList.remove('is-selected'));button.classList.add('is-selected');
            document.getElementById('m6-picker-feedback').textContent=`Poste s\u00e9lectionn\u00e9 : ${shiftLabel(row.infirmier,day,service)}`;
            updateSummary();picker.close();
          });
          td.append(button);tr.append(td);
        });body.append(tr);
      });table.append(body);
    }
    function renderAbsenceCalendar(week=0){
      const tabs=document.getElementById('m6-absence-week-tabs');tabs.replaceChildren();
      const weekCount=Math.ceil(Number(data.nb_jours)/7);tabs.hidden=weekCount===1;
      for(let w=0;w<weekCount;w++){const tab=document.createElement('button');tab.type='button';tab.role='tab';tab.dataset.absenceWeek=String(w);tab.classList.toggle('active',w===week);tab.setAttribute('aria-selected',String(w===week));tab.textContent=`Semaine ${w+1}`;tab.addEventListener('click',()=>renderAbsenceCalendar(w));tabs.append(tab)}
      absenceCalendarGrid.replaceChildren();
      const start=week*7,end=Math.min(start+7,Number(data.nb_jours));
      const weekday=['Lun.','Mar.','Mer.','Jeu.','Ven.','Sam.','Dim.'];
      for(let day=start;day<end;day++){
        const card=document.createElement('section');card.className='m6-absence-day-card';
        const heading=document.createElement('h3');heading.innerHTML=`<span>${weekday[day%7]}</span><strong>Jour ${day+1}</strong>`;card.append(heading);
        let assignments=0;
        data.planning.forEach(row=>{const service=row.jours[day];if(!service)return;assignments++;
          const button=document.createElement('button');button.type='button';button.className=`m6-absence-assignment ${service}`;
          const selected=absenceValue.value===`${row.infirmier}|${day}|${service}`;button.classList.toggle('is-selected',selected);button.setAttribute('aria-pressed',String(selected));
          const name=document.createElement('span');name.className='m6-absence-assignment-person';name.textContent=people.get(row.infirmier)||row.infirmier;
          const shift=document.createElement('span');shift.className='m6-absence-assignment-shift';shift.textContent=labels[service];button.append(name,shift);
          button.setAttribute('aria-label',`${people.get(row.infirmier)||row.infirmier}, jour ${day+1}, ${labels[service]}`);
          button.addEventListener('click',()=>{absenceCalendarGrid.querySelectorAll('.m6-absence-assignment.is-selected').forEach(item=>{item.classList.remove('is-selected');item.setAttribute('aria-pressed','false')});button.classList.add('is-selected');button.setAttribute('aria-pressed','true');absenceValue.value=`${row.infirmier}|${day}|${service}`;document.getElementById('m6-absence-selection').textContent=`${shiftLabel(row.infirmier,day,service)} · sélectionné`;absenceSubmit.disabled=false;document.getElementById('m6-absence-calendar-feedback').textContent='Affectation sélectionnée. Confirmez la déclaration pour continuer.';absenceCalendar.close()});
          card.append(button);
        });
        if(!assignments){const empty=document.createElement('p');empty.className='m6-absence-day-empty';empty.textContent='Aucun poste';card.append(empty)}
        absenceCalendarGrid.append(card);
      }
    }
    function startFromCell(cell){
      source={id:cell.dataset.swapPerson,day:Number(cell.dataset.swapDay),service:cell.dataset.swapService};
      requester.value=source.id;requesterShift.value=`${source.day}|${source.service}`;recipient.value='';recipientShift.value='';
      document.getElementById('m6-picker-feedback').textContent='';updateSummary();exchangeDialog.showModal();
    }
    document.querySelectorAll('[data-swap-person]').forEach(cell=>{
      const chooseAction=()=>{
        selectedCell=cell;
        document.querySelectorAll('.m6-calendar-slot.is-selected').forEach(item=>item.classList.remove('is-selected'));
        cell.classList.add('is-selected');
        const item={id:cell.dataset.swapPerson,day:Number(cell.dataset.swapDay),service:cell.dataset.swapService};
        document.getElementById('m6-cell-action-summary').textContent=shiftLabel(item.id,item.day,item.service);
        cellActions.showModal();
      };
      cell.setAttribute('aria-label',`Échanger ce poste ou déclarer une absence : ${people.get(cell.dataset.swapPerson)||cell.dataset.swapPerson}, J${Number(cell.dataset.swapDay)+1}, ${labels[cell.dataset.swapService]}`);
      cell.title='Actions sur cette affectation';cell.addEventListener('click',chooseAction);cell.addEventListener('keydown',e=>{if(e.key==='Enter'||e.key===' '){e.preventDefault();chooseAction()}});
    });
    document.getElementById('m6-close-cell-action').addEventListener('click',()=>cellActions.close());
    document.getElementById('m6-cell-exchange').addEventListener('click',()=>{if(!selectedCell)return;cellActions.close();startFromCell(selectedCell)});
    document.getElementById('m6-cell-absence').addEventListener('click',()=>{
      if(!selectedCell)return;
      const item={id:selectedCell.dataset.swapPerson,day:Number(selectedCell.dataset.swapDay),service:selectedCell.dataset.swapService};
      document.getElementById('m6-absence-person').value=item.id;
      document.getElementById('m6-absence-day').value=item.day;
      document.getElementById('m6-absence-service').value=item.service;
      document.getElementById('m6-absence-summary').textContent=shiftLabel(item.id,item.day,item.service);
      cellActions.close();absenceDialog.showModal();
    });
    document.getElementById('m6-close-absence').addEventListener('click',()=>absenceDialog.close());
    document.getElementById('m6-cancel-absence').addEventListener('click',()=>absenceDialog.close());
    document.getElementById('m6-open-absence-calendar').addEventListener('click',()=>{const previousDay=Number(absenceValue.value.split('|')[1]||0);renderAbsenceCalendar(Math.floor(previousDay/7));absenceCalendar.showModal()});
    document.getElementById('m6-close-absence-calendar').addEventListener('click',()=>absenceCalendar.close());
    document.getElementById('m6-cancel-absence-calendar').addEventListener('click',()=>absenceCalendar.close());
    document.getElementById('m6-open-exchange')?.addEventListener('click',()=>{document.getElementById('m6-exchange-instruction').hidden=false;document.querySelector('.m6-calendar-grid [data-swap-person]:not([hidden])')?.focus()});
    document.getElementById('m6-close-exchange').addEventListener('click',()=>exchangeDialog.close());
    document.getElementById('m6-cancel-exchange').addEventListener('click',()=>exchangeDialog.close());
    document.getElementById('m6-choose-proposed').addEventListener('click',()=>{if(!source)return;renderPicker();picker.showModal()});
    document.getElementById('m6-close-picker').addEventListener('click',()=>picker.close());
    document.getElementById('m6-picker-cancel').addEventListener('click',()=>picker.close());
    exchangeDialog.querySelector('form').addEventListener('submit',e=>{if(!source||!recipient.value){e.preventDefault();return}send.disabled=true});
    updateSummary();
  }
  const exchangeFilter=document.getElementById('m6-exchange-filter'),exchangeSearch=document.getElementById('m6-exchange-search');
  function filterExchanges(){const status=exchangeFilter?.value||'all',query=(exchangeSearch?.value||'').trim().toLocaleLowerCase('fr'),cards=[...document.querySelectorAll('.m6-exchange-card')];let visible=0;cards.forEach(card=>{const matchesStatus=status==='all'||(status==='rejected'?['declined','rejected_system'].includes(card.dataset.status):card.dataset.status===status),matchesSearch=!query||(card.dataset.search||'').includes(query);card.hidden=!(matchesStatus&&matchesSearch);if(!card.hidden)visible++});const empty=document.getElementById('m6-exchange-filter-empty');if(empty)empty.hidden=cards.length===0||visible>0}
  exchangeFilter?.addEventListener('change',filterExchanges);exchangeSearch?.addEventListener('input',filterExchanges);
  renderSelected();refreshDays();renderPreferences();updatePeriod();document.querySelectorAll('#m6-week-tabs button').forEach((b,i)=>b.hidden=Number(document.getElementById('nb_jours').value)===7&&i>0);document.querySelectorAll('[data-week="0"]').forEach(b=>b.classList.add('active'));updateSummary();updateLoadPreview();showStep(current,false);
  if(location.hash.startsWith('#m6-absence-'))requestAnimationFrame(()=>document.getElementById(decodeURIComponent(location.hash.slice(1)))?.scrollIntoView({block:'center'}));
  else if(document.querySelector('#m6-absence-section [role="alert"]'))requestAnimationFrame(()=>document.getElementById('m6-absence-section')?.scrollIntoView({block:'start'}));
  else if(location.hash==='#m6-first-step')requestAnimationFrame(()=>{showStep(0,false);document.getElementById('m6-first-step')?.scrollIntoView({block:'start',behavior:'smooth'})});
})();
