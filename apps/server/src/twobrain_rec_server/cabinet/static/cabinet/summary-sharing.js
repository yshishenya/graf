/* Sharing owns the saved document and delivery result; search/preview never send. */
(() => {
  function batchResult(batch) {
    const states = (batch.recipients || []).map(row => row.state);
    if (states.some(state => state === 'pending' || state === 'sending')) return {title:'Отправляем…',complete:false};
    if (states.length && states.every(state => state === 'accepted')) return {title:'Итоги отправлены',complete:true};
    if (states.some(state => state === 'failed' || state === 'suppressed')) return {title:'Отправлено не всем',complete:true};
    if (states.includes('unknown')) return {title:'Проверьте отправку',complete:true};
    if (states.length && states.every(state => state === 'cancelled')) return {title:'Отправка отменена',complete:true};
    return {title:'Проверьте отправку',complete:true};
  }
  window.GRAFSummarySharing = {batchResult};
  const confirmAction = options => window.GRAFConfirm ? window.GRAFConfirm.ask(options) : Promise.resolve(window.confirm([options.title, options.message].filter(Boolean).join(' ')));
  const meta = name => document.querySelector(`meta[name="${name}"]`)?.content || '';
  const actor = meta('graf-time-user'), currentWorkspace = meta('graf-workspace');
  const sameActor = () => meta('graf-time-user') === actor && meta('graf-workspace') === currentWorkspace;
  const messages = {
    share_links_disabled:'Ссылки пока недоступны. Отправьте итоги по почте.',
    share_invitations_disabled:'Отправка по почте пока недоступна.',
    summary_unavailable:'Итоги еще не готовы. Откройте окно после их готовности.',
    summary_not_ready:'Итоги еще не готовы. Откройте окно после их готовности.',
    auto_already_ready:'Для готовых итогов нажмите «Отправить». Автоотправку этой встречи можно включить до их готовности.',
    auto_recipient_invalid:'Выберите подтвержденных участников.',
    summary_batch_not_found:'Отправка пока не найдена. Повторите проверку.',
    summary_default_missing:'Выбранные итоги еще не готовы.',
    summary_email_unavailable:'Отправка по почте пока недоступна.',
    summary_operation_conflict:'Эта отправка уже создана. Проверьте ее результат.',
    summary_link_changed:'Настройки доступа изменились. Обновите состояние и повторите действие.',
    summary_sharing_conflict:'Настройки изменились. Обновите состояние и повторите действие.',
    share_workspace_audience_disabled:'Доступ для участников пространства сейчас отключен.',
    conflict:'Настройки изменились. Обновите состояние и повторите действие.',
    invalid_recipient:'Проверьте адрес электронной почты.',
    invalid_invitation:'Проверьте адрес электронной почты.',
    invalid_summary_recipients:'Укажите от 1 до 50 получателей.',
    invalid_share_expiry:'Выберите срок ссылки: 7, 30 или 90 дней.',
    summary_sharing_unavailable:'Не удалось открыть ссылку. Повторите позже.',
    summary_owner_rate_limited:'Слишком много отправок. Попробуйте позже.',
    meeting_not_found:'Доступ к встрече изменился. Обновите страницу.',
    forbidden:'Доступ изменился. Обновите страницу.',
    share_rate_limited:'Слишком много отправок. Попробуйте позже.',
    unavailable:'Не удалось получить ответ. Проверьте соединение и повторите проверку.'
  };
  const errorText = error => messages[error.code] || (error.status === 409 ? messages.conflict : messages.unavailable);
  async function request(path, {method='GET',body,workspace=''}={}) {
    if (!sameActor()) throw Object.assign(new Error(),{code:'forbidden'});
    const url = new URL(path, window.location.origin);
    if (workspace) url.searchParams.set('workspace_id',workspace);
    const controller = new AbortController(), timer = setTimeout(()=>controller.abort(),15000);
    try {
      const response = await fetch(url,{method,credentials:'same-origin',cache:'no-store',signal:controller.signal,
        headers:{Accept:'application/json','Content-Type':'application/json','X-CSRF-Token':meta('csrf-token')},
        ...(body === undefined ? {} : {body:JSON.stringify(body)})});
      if (!sameActor() || response.redirected) throw Object.assign(new Error(),{code:'forbidden'});
      const data = response.status === 204 ? {} : await response.json();
      if (!response.ok) throw Object.assign(new Error(),{code:data.code,status:response.status});
      return data;
    } finally { clearTimeout(timer); }
  }
  function node(tag,text,className) {
    const element = document.createElement(tag); if(text)element.textContent=text;if(className)element.className=className;return element;
  }
  const date = value => value ? new Intl.DateTimeFormat('ru',{day:'numeric',month:'long',year:'numeric',hour:'2-digit',minute:'2-digit'}).format(new Date(value)) : '';
  const xIcon = '<svg class="ui-icon" data-icon="x" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M18 6 6 18"></path><path d="m6 6 12 12"></path></svg>';
  const emailValid = value => /^[^\s@,;]+@[^\s@,;]+\.[^\s@,;]+$/.test(value) && value.length <= 254;
  let dialogEvents=null;
  function initDialog(dialog) {
    if (dialog.dataset.summaryReady === 'true') return;
    dialog.dataset.summaryReady='true';
    dialogEvents?.abort();dialogEvents=new AbortController();
    const eventSignal=dialogEvents.signal;
    const find = selector => dialog.querySelector(selector);
    const meetingId=dialog.dataset.meetingId, workspace=dialog.dataset.shareWorkspaceId || currentWorkspace;
    const base=`/api/v1/cabinet/meetings/${meetingId}/summary-sharing`;
    const api=(suffix,options={})=>request(base+suffix,{workspace,...options});
    const opener=document.querySelector(`[data-share-dialog-open][aria-controls="${dialog.id}"]`);
    const status=find('[data-share-status]'), title=find('[data-summary-share-title]'), input=find('[data-share-recipient-input]');
    const results=find('[data-share-recipient-results]'), recipients=find('[data-summary-share-recipients]');
    const copy=find('[data-summary-share-copy]'), send=find('[data-summary-share-send]');
    const editor=find('[data-summary-share-editor]'), sendBlock=find('[data-sharing-send]'), outcome=find('[data-summary-share-result]');
    const formatControls=document.querySelector('[data-summary-format-controls]');
    const templateKey=()=>formatControls?.dataset.currentTemplateKey || formatControls?.dataset.currentSummaryFormatKey || 'graf-auto-v1';
    find('[data-summary-share-format]').textContent=formatControls?.dataset.currentTemplateName || 'Выбранные итоги';
    let general=null;
    let link=null, batch=null, auto=null, selected=[], busy=false, pollTimer=null, searchTimer=null, searchRevision=0, closed=false;
    const storageKey=`graf-summary-send:${actor}:${workspace}:${meetingId}`;
    let sendKey=null, frozenPayload=null, retryUnconfirmed=false;
    try { sendKey=sessionStorage.getItem(storageKey); } catch (_) { /* Memory still prevents repeat clicks. */ }
    const setStatus=(text,error=false)=>{status.textContent=text;status.dataset.tone=error?'error':'neutral';};
    const rememberKey=value=>{sendKey=value;if(!value)frozenPayload=null;try{value?sessionStorage.setItem(storageKey,value):sessionStorage.removeItem(storageKey);}catch(_){}};
    function close() {
      dismissPeople();closed=true;clearTimeout(pollTimer);dialog.close();opener?.setAttribute('aria-expanded','false');opener?.focus({preventScroll:true});
    }
    find('[data-summary-share-close]').addEventListener('click',close);find('[data-summary-share-done]').addEventListener('click',close);
    dialog.addEventListener('cancel',event=>{event.preventDefault();close();});
    dialog.addEventListener('click',event=>{if(event.target===dialog)close();});
    dialog.addEventListener('close',()=>{closed=true;clearTimeout(pollTimer);});
    function setBusy(value) {
      busy=value;copy.disabled=value||!general||(general.audience==='link'&&general.capabilities?.link===false);send.disabled=value;
      dialog.querySelectorAll('[data-sharing-audience],[data-sharing-scope],[data-summary-share-expiry]').forEach(control=>{control.disabled=value||!general;});
      find('[data-sharing-invite-form] button[type=submit]').disabled=value;
      find('[data-sharing-invite-role]').disabled=value;
      find('[data-sharing-invite-export]').disabled=value||find('[data-sharing-invite-role]').value==='summary';
      dialog.setAttribute('aria-busy',String(value));
    }
    async function action(fn) {
      if(busy)return;setBusy(true);setStatus('');
      try {await fn();}catch(error){if(error.status===409){await loadLink();await loadGeneral();await loadAccess();await loadAuto();}setStatus(errorText(error),true);}
      finally {setBusy(false);}
    }
    function renderLink(data) {
      link=['active','expired','replacement_required'].includes(data.state)?data:null;
      find('[data-summary-link-controls]').hidden=!link;
      const full=data.content_scope==='full_meeting';
      find('[data-sharing-link-label]').textContent=full?'Ссылка на встречу':'Ссылка на итоги';
      find('[data-summary-link-action="update"]').hidden=full;
      find('[data-sharing-update-description]').textContent=full?'По ссылке доступны текущие итоги, расшифровка и запись.':'Изменения итогов появятся по ссылке только после обновления.';
      const field=find('[data-summary-share-url]');field.value=data.share_url||'';
      find('[data-summary-share-url-label]').hidden=true;
      find('[data-summary-share-expiry-date]').textContent=data.expires_at?`До ${date(data.expires_at)}`:'';
      const publicAudience=general?.audience==='link';
      find('[data-sharing-copy-label]').textContent=publicAudience&&data.state==='replacement_required'?'Заменить и скопировать ссылку':publicAudience&&data.state==='expired'?'Продлить и скопировать ссылку':'Скопировать ссылку';
      if(publicAudience&&data.state==='expired')setStatus('Срок ссылки истёк. Продлите его, чтобы снова открыть доступ.');
      if(publicAudience&&data.state==='replacement_required')setStatus('Чтобы скопировать прежнюю ссылку, нужен её адрес. Здесь можно явно заменить её.');
    }
    async function loadLink(){try{renderLink(await api('/link'));}catch(error){setStatus(errorText(error),true);}}
    async function copyURL(value) {
      const shareURL=new URL(value,window.location.origin);
      if(!['https:','http:'].includes(shareURL.protocol)){setStatus('Ссылка пока недоступна.',true);return;}
      const field=find('[data-summary-share-url]');field.value=shareURL.href;
      const label=find('[data-summary-share-url-label]');
      try{await navigator.clipboard.writeText(shareURL.href);label.hidden=true;setStatus('Ссылка скопирована');}
      catch(_){label.hidden=false;field.focus();field.select();setStatus('Выделите и скопируйте ссылку.');}
    }
    copy.addEventListener('click',()=>action(async()=>{
      if(!general){setStatus('Обновите настройки доступа.',true);return;}
      if(general.audience!=='link'){
        const shareURL=new URL(`/shared-meetings/${encodeURIComponent(meetingId)}`,window.location.origin);
        shareURL.searchParams.set('workspace_id',workspace);
        find('[data-sharing-link-label]').textContent='Ссылка с проверкой доступа';
        await copyURL(shareURL.href);return;
      }
      if(link?.state==='replacement_required'&&!await confirmAction({title:'Заменить ссылку?',message:'Прежняя ссылка перестанет работать.',confirmLabel:'Заменить',tone:'danger'}))return;
      if(link?.state==='expired'&&!await confirmAction({title:'Продлить срок ссылки?',message:'Итоги снова станут доступны по прежнему адресу.',confirmLabel:'Продлить'}))return;
      const options={template_key:templateKey(),content_scope:find('[data-sharing-scope]').value,expires_in_days:Number(find('[data-summary-share-expiry]').value)};
      const data=link&&link.state!=='active'?await api(link.state==='expired'?'/link/expiry':'/link/rotate',{method:'POST',body:{grant_id:link.grant_id,expected_version:link.version,...options}}):await api('/link',{method:'POST',body:options});
      renderLink(data);await loadGeneral();
      if(data.state!=='active'||!data.share_url){setStatus('Ссылка пока недоступна. Проверьте её настройки.',true);return;}
      await copyURL(data.share_url);
    }));
    dialog.querySelectorAll('[data-summary-link-action]').forEach(button=>button.addEventListener('click',()=>action(async()=>{
      if(!link)return;const operation=button.dataset.summaryLinkAction;
      const confirmation={rotate:{title:'Заменить ссылку?',message:'Прежняя ссылка перестанет работать.',confirmLabel:'Заменить',tone:'danger'},revoke:{title:'Отключить ссылку?',message:'Итоги по ней станут недоступны.',confirmLabel:'Отключить',tone:'danger'},update:{title:'Обновить итоги по ссылке?',message:'Получатели увидят выбранную редакцию.',confirmLabel:'Обновить'}};
      if(confirmation[operation]&&!await confirmAction(confirmation[operation]))return;
      const data=await api(operation==='revoke'?'/link':`/link/${operation}`,{method:operation==='revoke'?'DELETE':'POST',body:{grant_id:link.grant_id,expected_version:link.version,template_key:templateKey(),expires_in_days:Number(find('[data-summary-share-expiry]').value)}});
      renderLink(data);await loadGeneral();setStatus(operation==='revoke'?'Ссылка отключена':operation==='update'?'Итоги по ссылке обновлены':'Настройки ссылки сохранены');
    })));
    find('[data-summary-share-preview]').addEventListener('click',()=>action(async()=>{
      const preview=find('[data-summary-share-preview-content]');if(!preview.hidden){preview.hidden=true;return;}
      const data=(link?.summary&&!sendBlock.open)?link.summary:await api(`/preview?template_key=${encodeURIComponent(templateKey())}`);
      preview.replaceChildren();
      const summary=data.summary?.projection||data.summary||data.projection||data;preview.append(node('h3',summary.meeting_label||'Итоги'));
      for(const section of summary.summary_sections||[]){preview.append(node('h4',section.label||({summary:'Кратко',decisions:'Решения',action_items:'Задачи',key_points:'Ключевое',followups:'Следующие шаги'}[section.category])||'Итоги'));if(section.text)preview.append(node('p',section.text));for(const item of section.items||[])preview.append(node('p',item.text||''));}
      if(!summary.summary_sections?.length&&summary.protocol){
        const p=summary.protocol;
        const appendRows=(heading,rows)=>{if(!Array.isArray(rows)||!rows.length)return;preview.append(node('h4',heading));for(const row of rows){const text=typeof row==='string'?row:(row?.text||row?.task||'');if(!text)continue;const meta=[row?.owner_text,row?.due_date_text].filter(Boolean).join(' · ');preview.append(node('p',meta?`${text} (${meta})`:text));}};
        appendRows('Ключевые итоги',p.executive_summary);
        appendRows('Цели встречи',p.objectives);
        for(const topic of Array.isArray(p.topics)?p.topics:[]){if(!topic)continue;if(topic.title)preview.append(node('h4',topic.title));for(const key of ['context','discussion','proposals','outcome'])for(const item of topic[key]||[])if(item?.text)preview.append(node('p',item.text));}
        appendRows('Принятые решения',p.decisions);
        appendRows('Задачи',p.action_items);
        appendRows('Открытые вопросы и следующие шаги',[...(p.open_questions||[]),...(p.next_steps||[])]);
        appendRows('Примечания',p.notes);
      }
      preview.hidden=false;preview.focus();
    }));
    function showSelected() {
      input.disabled=!!sendKey&&!!frozenPayload;find('[data-summary-share-add]').disabled=input.disabled;
      recipients.replaceChildren();for(const email of selected){const row=node('li');row.append(node('span',email));const remove=node('button',null,'icon-button');remove.type='button';remove.innerHTML=xIcon;remove.setAttribute('aria-label',`Убрать ${email}`);remove.disabled=!!sendKey&&(!retryUnconfirmed||!!frozenPayload);remove.addEventListener('click',()=>{selected=selected.filter(value=>value!==email);showSelected();input.focus();});row.append(remove);recipients.append(row);}
    }
    function add(email) {
      if(sendKey&&(!retryUnconfirmed||frozenPayload)){setStatus('Сначала проверьте текущую отправку.',true);return;}
      const address=email.trim().toLowerCase();if(!emailValid(address)){setStatus('Введите email или выберите человека из списка.',true);input.focus();return;}
      if(!selected.includes(address)){if(selected.length>=50){setStatus('Можно выбрать до 50 получателей.',true);return;}selected.push(address);}
      input.value='';results.replaceChildren();results.hidden=true;input.setAttribute('aria-expanded','false');showSelected();input.focus();setStatus('');
    }
    find('[data-summary-share-add]').addEventListener('click',()=>add(input.value));
    input.addEventListener('keydown',event=>{
      const options=Array.from(results.querySelectorAll('[role="option"]'));
      if(event.key==='Enter'){event.preventDefault();add(input.value);}
      else if(event.key==='ArrowDown'&&options.length){event.preventDefault();options[0].focus();}
      else if(event.key==='Escape'&&!results.hidden){event.preventDefault();event.stopPropagation();results.hidden=true;input.setAttribute('aria-expanded','false');}
    });
    input.addEventListener('input',()=>{
      clearTimeout(searchTimer);const revision=++searchRevision;searchTimer=setTimeout(async()=>{
        try{const data=await api(`/recipients?query=${encodeURIComponent(input.value)}`);if(revision!==searchRevision||!dialog.isConnected)return;
          results.replaceChildren();for(const row of data.recipients||[]){if(!row.email)continue;const option=node('button');option.type='button';option.setAttribute('role','option');option.append(node('strong',row.display_label||row.email));if(row.display_label!==row.email)option.append(node('small',row.email));option.addEventListener('click',()=>add(row.email));option.addEventListener('keydown',event=>{const all=Array.from(results.children),index=all.indexOf(option);if(['ArrowUp','ArrowDown'].includes(event.key)){event.preventDefault();all[(index+(event.key==='ArrowDown'?1:all.length-1))%all.length].focus();}if(event.key==='Escape'){event.preventDefault();event.stopPropagation();results.hidden=true;input.setAttribute('aria-expanded','false');input.focus();}});results.append(option);}
          results.hidden=!results.children.length;input.setAttribute('aria-expanded',String(!results.hidden));
        }catch(error){if(revision===searchRevision)setStatus(errorText(error),true);}
      },250);
    });
    function renderBatch(data) {
      batch=data;retryUnconfirmed=false;editor.hidden=true;outcome.hidden=false;const state=batchResult(data);const changed=title.textContent!==state.title;title.textContent=state.title;if(changed)title.focus({preventScroll:true});
      find('[data-summary-share-result-title]').textContent=state.title;
      const list=find('[data-summary-share-result-recipients]');list.replaceChildren();
      const labels={accepted:'Отправлено',failed:'Не отправлено',unknown:'Не удалось подтвердить',pending:'Ожидает отправки',sending:'Отправляем…',cancelled:'Отменено',suppressed:'Автоматические письма отключены'};
      for(const recipient of data.recipients||[]){const row=node('li');row.append(node('span',recipient.email));if(state.title!=='Итоги отправлены')row.append(node('small',labels[recipient.state]||'Проверьте отправку'));if(recipient.can_retry){const retry=node('button','Повторить');retry.type='button';retry.addEventListener('click',()=>action(async()=>{renderBatch(await api(`/batches/${data.batch_id}/recipients/${recipient.recipient_id}/retry`,{method:'POST',body:{}}));schedulePoll();}));row.append(retry);}list.append(row);}
      find('[data-summary-share-result-copy]').textContent=(data.recipients||[]).some(row=>row.state==='unknown')?'Не отправляйте повторно, пока результат не подтверждён.':'';
      find('[data-summary-share-check]').hidden=state.title==='Итоги отправлены'||state.title==='Отправка отменена';
      find('[data-summary-share-cancel]').hidden=!data.can_cancel;
      if(state.complete){clearTimeout(pollTimer);if(!(data.recipients||[]).some(row=>row.state==='unknown'))rememberKey(null);}
    }
    function schedulePoll() {
      clearTimeout(pollTimer);if(closed||!batch||batchResult(batch).complete)return;
      pollTimer=setTimeout(async()=>{try{renderBatch(await api(`/batches/${batch.batch_id}`));schedulePoll();}catch(error){setStatus(errorText(error),true);}},1500);
    }
    async function checkBatch(){
      if(batch)renderBatch(await api(`/batches/${batch.batch_id}`));
      else if(sendKey){
        try{renderBatch(await api(`/batches?idempotency_key=${encodeURIComponent(sendKey)}`));}
        catch(error){if(error.code!=='summary_batch_not_found')throw error;
          retryUnconfirmed=true;send.textContent='Повторить отправку';showSelected();
          setStatus(frozenPayload?'Отправка пока не найдена. Можно повторить её с теми же получателями.':'Отправка пока не найдена. Укажите прежних получателей и повторите: уже созданная отправка не продублируется.');
        }
      }
      schedulePoll();
    }
    find('[data-summary-share-check]').addEventListener('click',()=>action(checkBatch));
    find('[data-summary-share-cancel]').addEventListener('click',()=>action(async()=>{if(!batch)return;renderBatch(await api(`/batches/${batch.batch_id}/cancel`,{method:'POST',body:{}}));schedulePoll();}));
    find('[data-summary-share-email-form]').addEventListener('submit',event=>{event.preventDefault();action(async()=>{
      if(sendKey&&!retryUnconfirmed){await checkBatch();return;}if(!frozenPayload&&input.value.trim()){add(input.value);if(input.value.trim())return;}
      if(!selected.length&&!frozenPayload){setStatus('Выберите получателей.',true);input.focus();return;}
      if(!sendKey)rememberKey(crypto.randomUUID());
      frozenPayload=frozenPayload||{template_key:templateKey(),recipients:[...selected],idempotency_key:sendKey};
      retryUnconfirmed=false;showSelected();send.textContent='Отправляем…';
      try{renderBatch(await api('/batches',{method:'POST',body:frozenPayload}));schedulePoll();}
      catch(error){send.textContent='Проверить отправку';if(error.status&&error.status<500&&error.status!==409){rememberKey(null);frozenPayload=null;showSelected();send.textContent='Отправить итоги';}throw error;}
    });});
    const autoStatusText={waiting_summary:'Отправим после готовности итогов.',scheduled:'Отправка запланирована',requires_review:'Состав участников нужно проверить. Отправьте итоги вручную.',paused:'Автоотправка приостановлена в настройках.',off:'Автоотправка выключена.',cancelled:'Отправка отменена.',sending:'Отправляем…',sent:'Итоги отправлены.',completed:'Отправка завершена.',partial:'Отправлено не всем.',unknown:'Проверьте отправку.',expired:'Срок автоотправки истёк. Отправьте итоги вручную.'};
    function renderAuto(data) {
      auto=data;const controls=find('[data-summary-autosend-controls]');controls.hidden=false;
      const scope=find('[data-summary-auto-scope]');scope.querySelector('[value="series"]').disabled=!(data.available_scopes||[]).includes('series');
      if(data.effective_scope)scope.value=data.effective_scope;
      const roster=find('[data-summary-auto-roster]');roster.replaceChildren();for(const person of data.roster||[]){const label=node('label');const checkbox=node('input');checkbox.type='checkbox';checkbox.value=person.user_id||'';checkbox.checked=!!person.selected;checkbox.disabled=!person.eligible;label.append(checkbox,node('span',person.email));roster.append(label);}
      const enabled=!!data.rules?.[scope.value]?.enabled;find('[data-summary-auto-enable]').hidden=enabled;find('[data-summary-auto-disable]').hidden=!enabled;
      find('[data-summary-auto-enable]').disabled=!data.eligible||!(data.roster||[]).some(person=>person.eligible)||data.paused;
      find('[data-summary-auto-cancel]').hidden=!data.batch?.can_cancel;
      find('[data-summary-auto-status]').textContent=(autoStatusText[data.state]||'Автоотправка пока недоступна.')+(data.batch?.scheduled_at?` · ${date(data.batch.scheduled_at)}`:'');
    }
    async function loadAuto(){try{renderAuto(await api('/auto-send'));}catch(error){find('[data-summary-autosend-controls]').hidden=true;}}
    find('[data-summary-auto-scope]').addEventListener('change',()=>{const enabled=!!auto?.rules?.[find('[data-summary-auto-scope]').value]?.enabled;find('[data-summary-auto-enable]').hidden=enabled;find('[data-summary-auto-disable]').hidden=!enabled;});
    async function saveAuto(enabled) {
      const scope=find('[data-summary-auto-scope]').value;const ids=Array.from(find('[data-summary-auto-roster]').querySelectorAll('input:checked')).map(box=>box.value);
      if(enabled&&!ids.length){setStatus('Выберите участников для автоотправки.',true);return;}
      renderAuto(await api('/auto-send',{method:'POST',body:{scope,enabled,template_key:templateKey(),recipient_user_ids:ids,expected_version:auto?.rules?.[scope]?.version||0}}));setStatus(enabled?'Автоотправка включена':'Автоотправка выключена');
    }
    find('[data-summary-auto-enable]').addEventListener('click',()=>action(()=>saveAuto(true)));
    find('[data-summary-auto-disable]').addEventListener('click',()=>action(()=>saveAuto(false)));
    find('[data-summary-auto-cancel]').addEventListener('click',()=>action(async()=>{await api(`/batches/${auto.batch.batch_id}/cancel`,{method:'POST',body:{}});await loadAuto();setStatus('Отправка отменена');}));
    const meetingBase=`/api/v1/cabinet/meetings/${meetingId}`;
    const meetingAPI=(path,options={})=>request(meetingBase+path,{workspace,...options});
    const audience=find('[data-sharing-audience]'), scope=find('[data-sharing-scope]');
    const audienceDescription=find('[data-sharing-audience-description]');
    function describeAudience(value) {
      if(value==='invite_only')return 'Доступ по приглашению. Для просмотра нужен вход.';
      return value==='workspace'?'Доступ участникам вашего пространства после входа.':'Вход не нужен. Ссылку можно пересылать.';
    }
    function renderGeneral(data) {
      general=data;audience.value=data.audience;
      find('[data-sharing-audience-icon]').innerHTML=data.audience==='invite_only'
        ?'<rect x="5" y="10" width="14" height="11" rx="2"/><path d="M8 10V7a4 4 0 0 1 8 0v3m-4 5v2"/>'
        :data.audience==='workspace'
          ?'<circle cx="9" cy="7" r="3"/><path d="M3 21v-2a6 6 0 0 1 12 0v2M16 4a3 3 0 0 1 0 6m2 4a5 5 0 0 1 3 5v2"/>'
          :'<circle cx="12" cy="12" r="9"/><ellipse cx="12" cy="12" rx="4" ry="9"/><path d="M3 12h18"/>';
      scope.value=data.audience==='invite_only'&&data.link?.state==='absent'?'full_meeting':data.content_scope;
      for(const value of ['workspace','link']) {
        const option=audience.querySelector(`[value="${value}"]`);
        if(option)option.disabled=data.capabilities?.[value]===false;
      }
      copy.disabled=busy||(data.audience==='link'&&data.capabilities?.link===false);
      audienceDescription.textContent=describeAudience(data.audience);
      if(data.link)renderLink(data.link);
    }
    async function loadGeneral(){renderGeneral(await meetingAPI('/sharing/general-access'));}
    audience.addEventListener('change',()=>action(async()=>{
      const value=audience.value;
      if(!general)return;
      const renewal=value==='link'&&general.link?.state==='expired'?' Ссылка снова будет действовать '+find('[data-summary-share-expiry]').value+' дней.':'';
      if(value!==general.audience&&!await confirmAction({title:'Изменить общий доступ?',message:describeAudience(value)+' Материалы: '+scope.selectedOptions[0].textContent+'.'+renewal,confirmLabel:'Сохранить',tone:value==='invite_only'?'default':'danger'})){audience.value=general.audience;return;}
      renderGeneral(await meetingAPI('/sharing/general-access',{method:'POST',body:{audience:value,expected_fingerprint:general.fingerprint,content_scope:scope.value,template_key:templateKey(),expires_in_days:Number(find('[data-summary-share-expiry]').value)}}));
      setStatus('Общий доступ сохранён');
    }));
    scope.addEventListener('change',()=>action(async()=>{
      const value=scope.value;
      if(general?.audience==='invite_only'){setStatus('Этот состав будет опубликован после включения общего доступа.');return;}
      if(!await confirmAction(value==='full_meeting'?{title:'Открыть получателям также расшифровку и запись?',message:'Получатели смогут читать расшифровку и слушать запись.',confirmLabel:'Открыть',tone:'danger'}:{title:'Оставить получателям только итоги?',message:'Расшифровка и запись перестанут быть им доступны.',confirmLabel:'Оставить'})){scope.value=general.content_scope;return;}
      if(general?.audience==='link'&&link){renderLink(await api('/link/scope',{method:'POST',body:{grant_id:link.grant_id,expected_version:link.version,content_scope:value,template_key:templateKey()}}));await loadGeneral();}
      else {renderGeneral(await meetingAPI('/sharing/general-access',{method:'POST',body:{audience:general.audience,expected_fingerprint:general.fingerprint,content_scope:value,template_key:templateKey()}}));}
      setStatus('Состав материалов изменён');
    }));
    const accessList=find('[data-sharing-access-list]'),accessSummary=find('[data-sharing-access-summary]');
    async function loadAccess(){
      let data;
      try {data=await meetingAPI('/access');}
      catch(error){accessSummary.textContent='Не удалось загрузить';throw error;}
      const grants=data.share.active_grants||[],invitations=data.share.active_invitations||[];
      accessSummary.textContent=grants.length||invitations.length?`Вы · Доступ: ${grants.length} · Приглашения: ${invitations.length}`:'Владелец: вы';
      const restoreFocus=accessList.contains(document.activeElement);accessList.replaceChildren();
      for(const grant of grants){
        const row=node('div',null,'share-viewer-row'), identity=node('span');identity.append(node('strong',grant.display_name),node('small',grant.content_scope==='full_meeting'?'Вся встреча':'Только итоги','muted'));row.append(identity);
        const role=node('select');role.setAttribute('aria-label',`Права ${grant.display_name}`);
        for(const [value,label] of [['summary','Только итоги'],['viewer','Просмотр встречи'],['commenter','Комментирование'],['editor','Редактирование']]){const option=node('option',label);option.value=value;role.append(option);}
        role.value=grant.content_scope==='summary_only'?'summary':grant.can_edit?'editor':grant.can_comment?'commenter':'viewer';role.disabled=!data.share.can_manage_roles;
        role.addEventListener('change',()=>action(async()=>{await meetingAPI(`/shares/${grant.grant_id}/permissions`,{method:'PATCH',body:{expected_version:grant.version,content_scope:role.value==='summary'?'summary_only':'full_meeting',can_comment:['commenter','editor'].includes(role.value),can_edit:role.value==='editor'}});await loadAccess();setStatus('Права изменены');}));
        identity.append(role);
        const revoke=node('button','Отозвать');revoke.type='button';revoke.setAttribute('aria-label',`Отозвать доступ у ${grant.display_name}`);revoke.addEventListener('click',()=>action(async()=>{await meetingAPI(`/shares/${grant.grant_id}?expected_version=${grant.version}`,{method:'DELETE'});await loadAccess();setStatus('Доступ отозван');}));row.append(revoke);accessList.append(row);
      }
      for(const invitation of invitations){
        const row=node('div',null,'share-viewer-row'),identity=node('span');
        const role=invitation.content_scope==='summary_only'?'Только итоги':invitation.can_edit?'Редактирование':invitation.can_comment?'Комментирование':'Просмотр встречи';
        identity.append(node('span',invitation.display_label),node('small',role+' · '+(invitation.status==='outcome_unknown'?'Отправка не подтверждена':'Приглашение отправлено'),'muted'));row.append(identity);
        const revoke=node('button','Отменить');revoke.type='button';revoke.setAttribute('aria-label',`Отменить приглашение для ${invitation.display_label}`);revoke.addEventListener('click',()=>action(async()=>{await meetingAPI(`/share-invitations/${invitation.invitation_id}`,{method:'DELETE'});await loadAccess();setStatus('Приглашение отменено');}));row.append(revoke);accessList.append(row);
      }
      if(restoreFocus)title.focus({preventScroll:true});
    }
    const person=find('[data-sharing-person]'), people=find('[data-sharing-people]');let chosen=null,peopleRevision=0,peopleTimer;
    function dismissPeople(){clearTimeout(peopleTimer);peopleRevision++;people.hidden=true;person.setAttribute('aria-expanded','false');}
    person.addEventListener('input',()=>{chosen=null;dismissPeople();if(!person.value.trim())return;const revision=peopleRevision;peopleTimer=setTimeout(async()=>{
      try{const data=await api(`/recipients?query=${encodeURIComponent(person.value)}`);if(revision!==peopleRevision)return;
        people.replaceChildren();for(const candidate of data.recipients||[]){const button=node('button',candidate.display_label===candidate.email?candidate.email:`${candidate.display_label} · ${candidate.email}`);button.type='button';button.setAttribute('role','option');button.addEventListener('click',()=>{chosen=candidate;person.value=candidate.email;dismissPeople();person.focus();});people.append(button);}
        people.hidden=!people.children.length;person.setAttribute('aria-expanded',String(!people.hidden));
      }catch(error){if(revision===peopleRevision)setStatus(errorText(error),true);}
    },250);});
    person.addEventListener('keydown',event=>{if(event.key==='ArrowDown'&&!people.hidden){event.preventDefault();people.querySelector('button')?.focus();}if(event.key==='Escape'&&!people.hidden){event.preventDefault();event.stopPropagation();dismissPeople();}});
    people.addEventListener('keydown',event=>{const buttons=[...people.querySelectorAll('button')], index=buttons.indexOf(document.activeElement);if(['ArrowDown','ArrowUp'].includes(event.key)){event.preventDefault();buttons[(index+(event.key==='ArrowDown'?1:buttons.length-1))%buttons.length]?.focus();}if(event.key==='Escape'){event.preventDefault();event.stopPropagation();dismissPeople();person.focus();}});
    const inviteRole=find('[data-sharing-invite-role]'),exportCheck=find('[data-sharing-invite-export]');
    function renderInviteRole(){
      const summary=inviteRole.value==='summary';exportCheck.disabled=summary;if(summary)exportCheck.checked=false;
      find('[data-sharing-invite-description]').textContent=(summary?'Только итоги, без расшифровки и записи. ':'Итоги, расшифровка и доступная запись. ')+'Вход по почте.';
    }
    inviteRole.addEventListener('change',renderInviteRole);renderInviteRole();
    find('[data-sharing-invite-form]').addEventListener('submit',event=>{event.preventDefault();action(async()=>{
      if(!emailValid(person.value.trim())){setStatus('Введите почту или выберите человека из списка.',true);return;}
      dismissPeople();
      const role=inviteRole.value,body={content_scope:role==='summary'?'summary_only':'full_meeting',can_comment:role==='commenter'||role==='editor',can_edit:role==='editor',can_download:exportCheck.checked,can_export:exportCheck.checked};
      if(chosen?.user_id){await meetingAPI('/shares',{method:'POST',body:{...body,audience_type:'user',audience_id:chosen.user_id}});setStatus('Доступ предоставлен');}
      else {try{await meetingAPI('/share-invitations',{method:'POST',body:{...body,address:person.value.trim()}});setStatus('Приглашение отправлено');}catch(error){await loadAccess();throw error;}}
      chosen=null;person.value='';await loadAccess();
    });});
    // Export and files live in one place: the export dialog opened from the meeting menu.
    const exportLink=find('[data-sharing-open-export]');
    const exportOpener=()=>document.querySelector('[data-export-dialog-open]');
    const openExport=()=>{const target=exportOpener();if(!target)return;close();target.exportReturnFocus=opener;target.click();};
    const syncExportLink=()=>{const hasExport=Boolean(exportOpener());exportLink.hidden=!hasExport;};
    exportLink.addEventListener('click',openExport);
    const placementMain=opener?.closest('main'),heading=find('.sharing-dialog-heading'),footer=find('.sharing-dialog-actions'),control=find('[data-sharing-audience]');
    function place(){
      const rect=opener?.getBoundingClientRect();if(!rect)return;
      const mainBottom=Math.min(window.innerHeight,placementMain?.getBoundingClientRect().bottom??window.innerHeight);
      const surface=getComputedStyle(find('.share-dialog__surface'));
      const minimumHeight=heading.offsetHeight+footer.offsetHeight+Math.max(44,control.offsetHeight)
        +parseFloat(surface.paddingTop)+parseFloat(surface.paddingBottom)+2*parseFloat(surface.rowGap)+24;
      // A tall player must not leave the pinned edges covering every control.
      const bottom=mainBottom<minimumHeight?window.innerHeight:mainBottom;
      dialog.style.maxHeight=`${Math.max(0,bottom-24)}px`;
      dialog.style.margin='0';dialog.style.position='fixed';
      dialog.style.left=`${Math.max(12,Math.min(window.innerWidth-dialog.offsetWidth-12,rect.right-dialog.offsetWidth))}px`;
      dialog.style.top=`${Math.max(12,Math.min(rect.bottom+8,bottom-dialog.offsetHeight-12))}px`;
    }
    dialog.addEventListener('keydown',event=>{if(event.key==='Escape'&&!event.defaultPrevented){event.preventDefault();close();}});
    document.addEventListener('pointerdown',event=>{
      if(!dialog.open)return;
      if(event.target instanceof Element&&(event.target.closest('[data-graf-confirm-dialog]')||(event.target.closest('dialog[open]')&&event.target.closest('dialog[open]')!==dialog)))return;
      if(document.querySelector('dialog[data-graf-confirm-dialog][open]'))return;
      if(!dialog.contains(event.target)&&!opener?.contains(event.target))close();
    },{signal:eventSignal});
    window.addEventListener('resize',()=>{if(dialog.open)place();},{signal:eventSignal});
    const placement=new ResizeObserver(()=>{if(dialog.open)place();});
    for(const target of [dialog,placementMain,heading,footer,control])if(target)placement.observe(target);
    dialog.addEventListener('close',()=>placement.disconnect(),{once:true});
    eventSignal.addEventListener('abort',()=>placement.disconnect(),{once:true});
    async function open(mode='link') {
      closed=false;find('[data-sharing-access-details]').open=false;accessSummary.textContent='Загрузка…';sendBlock.open=mode==='email';setStatus('');syncExportLink();setBusy(true);if(!dialog.open)dialog.show();place();title.focus({preventScroll:true});try{await loadGeneral();await loadAccess();}catch(error){if(accessSummary.textContent==='Загрузка…')accessSummary.textContent='Не удалось загрузить';setStatus(errorText(error),true);}finally{setBusy(false);}await loadAuto();place();
      if(sendKey)try{await checkBatch();}catch(error){setStatus(errorText(error),true);}
    }
    const requestedMode=opener?.dataset.summaryShareMode||'link';
    if(opener)delete opener.dataset.summaryShareMode;
    open(requestedMode);
  }
  async function initSettings(section) {
    if(section.dataset.summaryReady==='true')return;section.dataset.summaryReady='true';
    const ask=section.querySelector('[data-summary-pref-ask]'),pause=section.querySelector('[data-summary-pref-pause]'),status=section.querySelector('[data-summary-pref-status]');
    let confirmed=null,busy=false;
    function render(data){confirmed=data;ask.checked=data.ask_enabled;pause.checked=data.paused;ask.disabled=false;pause.disabled=false;
      const rules=section.querySelector('[data-summary-pref-rules]');
      const rulesHeading=section.querySelector('[data-summary-pref-rules-heading]');
      const enabledRules=(data.rules||[]).filter(rule=>rule.enabled);
      rules.replaceChildren();for(const rule of enabledRules){const row=node('li');row.append(node('span',rule.label||(rule.scope==='series'?'Серия встреч':'Встреча')));const disable=node('button','Выключить');disable.type='button';disable.addEventListener('click',()=>updateRule(rule));row.append(disable);rules.append(row);}
      if(rulesHeading)rulesHeading.hidden=!enabledRules.length;
      rules.hidden=!enabledRules.length;
      const queue=section.querySelector('[data-summary-pref-queue]');
      const queueHeading=section.querySelector('[data-summary-pref-queue-heading]');
      const queuedItems=data.queue||[];
      queue.replaceChildren();for(const item of queuedItems){const row=node('li');row.append(node('span',`Отправка ${date(item.scheduled_at)}`));if(item.can_cancel){const cancel=node('button','Отменить');cancel.type='button';cancel.addEventListener('click',async()=>{try{await request(`/api/v1/cabinet/meetings/${item.meeting_id}/summary-sharing/batches/${item.batch_id}/cancel`,{method:'POST',body:{}});render(await request('/api/v1/cabinet/summary-sharing/preferences'));status.textContent='Отправка отменена';}catch(error){status.textContent=errorText(error);}});row.append(cancel);}queue.append(row);}
      if(queueHeading)queueHeading.hidden=!queuedItems.length;
      queue.hidden=!queuedItems.length;
    }
    async function updateRule(rule){try{await request(`/api/v1/cabinet/summary-sharing/preferences/rules/${rule.id}/disable`,{method:'POST',body:{expected_version:rule.version}});render(await request('/api/v1/cabinet/summary-sharing/preferences'));status.textContent='Автоотправка выключена';}catch(error){status.textContent=errorText(error);}}
    async function save(){if(busy||!confirmed)return;const focus=document.activeElement;busy=true;ask.disabled=true;pause.disabled=true;status.textContent='Сохраняем…';
      try{render(await request('/api/v1/cabinet/summary-sharing/preferences',{method:'PATCH',body:{ask_enabled:ask.checked,paused:pause.checked,expected_version:confirmed.version}}));status.textContent='Сохранено';}
      catch(error){status.textContent=errorText(error);try{render(await request('/api/v1/cabinet/summary-sharing/preferences'));}catch(_){}}
      finally{busy=false;ask.disabled=!confirmed;pause.disabled=!confirmed;if(focus===ask||focus===pause)focus.focus({preventScroll:true});}
    }
    ask.addEventListener('change',save);pause.addEventListener('change',save);
    try{render(await request('/api/v1/cabinet/summary-sharing/preferences'));}catch(error){status.textContent=errorText(error);}
  }
  async function initAsk(button) {
    if(button.dataset.summaryReady==='true')return;button.dataset.summaryReady='true';
    const main=button.closest('[data-meeting-id]');
    const opener=main?.querySelector('[data-share-dialog-open]');
    if(!opener||opener.disabled||!['ready','available'].includes(main.dataset.summaryRenderedState))return;
    try{const data=await request('/api/v1/cabinet/summary-sharing/preferences');if(data.ask_enabled)button.hidden=false;}catch(_){return;}
    button.addEventListener('click',()=>{opener.dataset.summaryShareMode='email';opener.click();});
  }
  function init(){document.querySelectorAll('[data-summary-share-ask]').forEach(initAsk);document.querySelectorAll('[data-summary-share-dialog]').forEach(initDialog);document.querySelectorAll('[data-summary-sharing-settings]').forEach(initSettings);}
  init();document.addEventListener('htmx:afterSwap',init);
})();
