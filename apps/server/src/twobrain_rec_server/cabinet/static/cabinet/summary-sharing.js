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
  const currentTemplateKey = () => {
    const fc = document.querySelector('[data-summary-format-controls]');
    return fc?.dataset.currentTemplateKey || fc?.dataset.currentSummaryFormatKey || 'graf-auto-v1';
  };
  const currentTemplateName = () => {
    const fc = document.querySelector('[data-summary-format-controls]');
    return fc?.dataset.currentTemplateName || 'Выбранные итоги';
  };

  function appendPreview(preview, data) {
    preview.replaceChildren();
    const summary = data.summary?.projection || data.summary || data.projection || data;
    preview.append(node('h3', summary.meeting_label || 'Итоги'));
    const sectionLabels = {summary:'Кратко',decisions:'Решения',action_items:'Задачи',key_points:'Ключевое',followups:'Следующие шаги'};
    for (const section of summary.summary_sections || []) {
      preview.append(node('h4', section.label || sectionLabels[section.category] || 'Итоги'));
      if (section.text) preview.append(node('p', section.text));
      for (const item of section.items || []) preview.append(node('p', item.text || ''));
    }
    if (!summary.summary_sections?.length && summary.protocol) {
      const p = summary.protocol;
      const appendRows = (heading, rows) => {
        if (!Array.isArray(rows) || !rows.length) return;
        preview.append(node('h4', heading));
        for (const row of rows) {
          const text = typeof row === 'string' ? row : (row?.text || row?.task || '');
          if (!text) continue;
          const extra = [row?.owner_text, row?.due_date_text].filter(Boolean).join(' · ');
          preview.append(node('p', extra ? `${text} (${extra})` : text));
        }
      };
      appendRows('Ключевые итоги', p.executive_summary);
      appendRows('Цели встречи', p.objectives);
      for (const topic of Array.isArray(p.topics) ? p.topics : []) {
        if (!topic) continue;
        if (topic.title) preview.append(node('h4', topic.title));
        for (const key of ['context','discussion','proposals','outcome']) {
          for (const item of topic[key] || []) if (item?.text) preview.append(node('p', item.text));
        }
      }
      appendRows('Принятые решения', p.decisions);
      appendRows('Задачи', p.action_items);
      appendRows('Открытые вопросы и следующие шаги', [...(p.open_questions || []), ...(p.next_steps || [])]);
      appendRows('Примечания', p.notes);
    }
  }

  let dialogEvents = null;
  function initDialog(dialog) {
    if (dialog.dataset.summaryReady === 'true') return;
    dialog.dataset.summaryReady = 'true';
    dialogEvents?.abort();
    dialogEvents = new AbortController();
    const eventSignal = dialogEvents.signal;
    const find = selector => dialog.querySelector(selector);
    const meetingId = dialog.dataset.meetingId, workspace = dialog.dataset.shareWorkspaceId || currentWorkspace;
    const base = `/api/v1/cabinet/meetings/${meetingId}/summary-sharing`;
    const api = (suffix, options={}) => request(base + suffix, {workspace, ...options});
    const opener = document.querySelector(`[data-share-dialog-open][aria-controls="${dialog.id}"]`);
    const status = find('[data-share-status]'), title = find('[data-summary-share-title]');
    const copy = find('[data-summary-share-copy]');
    let general = null, link = null, busy = false;
    const setStatus = (text, error=false) => { status.textContent = text; status.dataset.tone = error ? 'error' : 'neutral'; };
    function close() {
      dismissPeople();
      dialog.close();
      opener?.setAttribute('aria-expanded', 'false');
      opener?.focus({preventScroll:true});
    }
    find('[data-summary-share-close]').addEventListener('click', close);
    dialog.addEventListener('cancel', event => { event.preventDefault(); close(); });
    dialog.addEventListener('click', event => { if (event.target === dialog) close(); });
    function setBusy(value) {
      busy = value;
      copy.disabled = value || !general || (general.audience === 'link' && general.capabilities?.link === false);
      dialog.querySelectorAll('[data-sharing-audience],[data-sharing-scope],[data-summary-share-expiry]').forEach(control => { control.disabled = value || !general; });
      find('[data-sharing-invite-form] button[type=submit]').disabled = value;
      find('[data-sharing-invite-role]').disabled = value;
      find('[data-sharing-invite-export]').disabled = value || find('[data-sharing-invite-role]').value === 'summary';
      dialog.setAttribute('aria-busy', String(value));
    }
    async function action(fn) {
      if (busy) return;
      setBusy(true);
      setStatus('');
      try { await fn(); }
      catch (error) {
        if (error.status === 409) { await loadLink(); await loadGeneral(); await loadAccess(); }
        setStatus(errorText(error), true);
      } finally { setBusy(false); }
    }
    function renderLink(data) {
      link = ['active','expired','replacement_required'].includes(data.state) ? data : null;
      find('[data-summary-link-controls]').hidden = !link;
      const full = data.content_scope === 'full_meeting';
      find('[data-sharing-link-label]').textContent = full ? 'Ссылка на встречу' : 'Ссылка на итоги';
      find('[data-summary-link-action="update"]').hidden = full;
      find('[data-sharing-update-description]').textContent = full
        ? 'По ссылке доступны текущие итоги, расшифровка и запись.'
        : 'Изменения итогов появятся по ссылке только после обновления.';
      const field = find('[data-summary-share-url]');
      field.value = data.share_url || '';
      find('[data-summary-share-url-label]').hidden = true;
      find('[data-summary-share-expiry-date]').textContent = data.expires_at ? `До ${date(data.expires_at)}` : '';
      const publicAudience = general?.audience === 'link';
      find('[data-sharing-copy-label]').textContent = publicAudience && data.state === 'replacement_required'
        ? 'Заменить и скопировать ссылку'
        : publicAudience && data.state === 'expired'
          ? 'Продлить и скопировать ссылку'
          : 'Скопировать ссылку';
      if (publicAudience && data.state === 'expired') setStatus('Срок ссылки истёк. Продлите его, чтобы снова открыть доступ.');
      if (publicAudience && data.state === 'replacement_required') setStatus('Чтобы скопировать прежнюю ссылку, нужен её адрес. Здесь можно явно заменить её.');
    }
    async function loadLink() { try { renderLink(await api('/link')); } catch (error) { setStatus(errorText(error), true); } }
    async function copyURL(value) {
      const shareURL = new URL(value, window.location.origin);
      if (!['https:','http:'].includes(shareURL.protocol)) { setStatus('Ссылка пока недоступна.', true); return; }
      const field = find('[data-summary-share-url]');
      field.value = shareURL.href;
      const label = find('[data-summary-share-url-label]');
      try { await navigator.clipboard.writeText(shareURL.href); label.hidden = true; setStatus('Ссылка скопирована'); }
      catch (_) { label.hidden = false; field.focus(); field.select(); setStatus('Выделите и скопируйте ссылку.'); }
    }
    copy.addEventListener('click', () => action(async () => {
      if (!general) { setStatus('Обновите настройки доступа.', true); return; }
      if (general.audience !== 'link') {
        const shareURL = new URL(`/shared-meetings/${encodeURIComponent(meetingId)}`, window.location.origin);
        shareURL.searchParams.set('workspace_id', workspace);
        find('[data-sharing-link-label]').textContent = 'Ссылка с проверкой доступа';
        await copyURL(shareURL.href);
        return;
      }
      if (link?.state === 'replacement_required' && !await confirmAction({title:'Заменить ссылку?',message:'Прежняя ссылка перестанет работать.',confirmLabel:'Заменить',tone:'danger'})) return;
      if (link?.state === 'expired' && !await confirmAction({title:'Продлить срок ссылки?',message:'Итоги снова станут доступны по прежнему адресу.',confirmLabel:'Продлить'})) return;
      const options = {template_key:currentTemplateKey(),content_scope:find('[data-sharing-scope]').value,expires_in_days:Number(find('[data-summary-share-expiry]').value)};
      const data = link && link.state !== 'active'
        ? await api(link.state === 'expired' ? '/link/expiry' : '/link/rotate', {method:'POST',body:{grant_id:link.grant_id,expected_version:link.version,...options}})
        : await api('/link', {method:'POST',body:options});
      renderLink(data);
      await loadGeneral();
      if (data.state !== 'active' || !data.share_url) { setStatus('Ссылка пока недоступна. Проверьте её настройки.', true); return; }
      await copyURL(data.share_url);
    }));
    dialog.querySelectorAll('[data-summary-link-action]').forEach(button => button.addEventListener('click', () => action(async () => {
      if (!link) return;
      const operation = button.dataset.summaryLinkAction;
      const confirmation = {
        rotate:{title:'Заменить ссылку?',message:'Прежняя ссылка перестанет работать.',confirmLabel:'Заменить',tone:'danger'},
        revoke:{title:'Отключить ссылку?',message:'Итоги по ней станут недоступны.',confirmLabel:'Отключить',tone:'danger'},
        update:{title:'Обновить итоги по ссылке?',message:'Получатели увидят выбранную редакцию.',confirmLabel:'Обновить'}
      };
      if (confirmation[operation] && !await confirmAction(confirmation[operation])) return;
      const data = await api(operation === 'revoke' ? '/link' : `/link/${operation}`, {
        method:operation === 'revoke' ? 'DELETE' : 'POST',
        body:{grant_id:link.grant_id,expected_version:link.version,template_key:currentTemplateKey(),expires_in_days:Number(find('[data-summary-share-expiry]').value)}
      });
      renderLink(data);
      await loadGeneral();
      setStatus(operation === 'revoke' ? 'Ссылка отключена' : operation === 'update' ? 'Итоги по ссылке обновлены' : 'Настройки ссылки сохранены');
    })));
    const meetingBase = `/api/v1/cabinet/meetings/${meetingId}`;
    const meetingAPI = (path, options={}) => request(meetingBase + path, {workspace, ...options});
    const audience = find('[data-sharing-audience]'), scope = find('[data-sharing-scope]');
    const audienceDescription = find('[data-sharing-audience-description]');
    function describeAudience(value) {
      if (value === 'invite_only') return 'Доступ по приглашению. Для просмотра нужен вход.';
      return value === 'workspace' ? 'Доступ участникам вашего пространства после входа.' : 'Вход не нужен. Ссылку можно пересылать.';
    }
    function renderGeneral(data) {
      general = data;
      audience.value = data.audience;
      find('[data-sharing-audience-icon]').innerHTML = data.audience === 'invite_only'
        ? '<rect x="5" y="10" width="14" height="11" rx="2"/><path d="M8 10V7a4 4 0 0 1 8 0v3m-4 5v2"/>'
        : data.audience === 'workspace'
          ? '<circle cx="9" cy="7" r="3"/><path d="M3 21v-2a6 6 0 0 1 12 0v2M16 4a3 3 0 0 1 0 6m2 4a5 5 0 0 1 3 5v2"/>'
          : '<circle cx="12" cy="12" r="9"/><ellipse cx="12" cy="12" rx="4" ry="9"/><path d="M3 12h18"/>';
      scope.value = data.audience === 'invite_only' && data.link?.state === 'absent' ? 'full_meeting' : data.content_scope;
      for (const value of ['workspace','link']) {
        const option = audience.querySelector(`[value="${value}"]`);
        if (option) option.disabled = data.capabilities?.[value] === false;
      }
      copy.disabled = busy || (data.audience === 'link' && data.capabilities?.link === false);
      audienceDescription.textContent = describeAudience(data.audience);
      if (data.link) renderLink(data.link);
    }
    async function loadGeneral() { renderGeneral(await meetingAPI('/sharing/general-access')); }
    audience.addEventListener('change', () => action(async () => {
      const value = audience.value;
      if (!general) return;
      const renewal = value === 'link' && general.link?.state === 'expired'
        ? ' Ссылка снова будет действовать ' + find('[data-summary-share-expiry]').value + ' дней.'
        : '';
      if (value !== general.audience && !await confirmAction({title:'Изменить общий доступ?',message:describeAudience(value) + ' Материалы: ' + scope.selectedOptions[0].textContent + '.' + renewal,confirmLabel:'Сохранить',tone:value === 'invite_only' ? 'default' : 'danger'})) {
        audience.value = general.audience;
        return;
      }
      renderGeneral(await meetingAPI('/sharing/general-access', {
        method:'POST',
        body:{audience:value,expected_fingerprint:general.fingerprint,content_scope:scope.value,template_key:currentTemplateKey(),expires_in_days:Number(find('[data-summary-share-expiry]').value)}
      }));
      setStatus('Общий доступ сохранён');
    }));
    scope.addEventListener('change', () => action(async () => {
      const value = scope.value;
      if (general?.audience === 'invite_only') { setStatus('Этот состав будет опубликован после включения общего доступа.'); return; }
      if (!await confirmAction(value === 'full_meeting'
        ? {title:'Открыть получателям также расшифровку и запись?',message:'Получатели смогут читать расшифровку и слушать запись.',confirmLabel:'Открыть',tone:'danger'}
        : {title:'Оставить получателям только итоги?',message:'Расшифровка и запись перестанут быть им доступны.',confirmLabel:'Оставить'})) {
        scope.value = general.content_scope;
        return;
      }
      if (general?.audience === 'link' && link) {
        renderLink(await api('/link/scope', {method:'POST',body:{grant_id:link.grant_id,expected_version:link.version,content_scope:value,template_key:currentTemplateKey()}}));
        await loadGeneral();
      } else {
        renderGeneral(await meetingAPI('/sharing/general-access', {method:'POST',body:{audience:general.audience,expected_fingerprint:general.fingerprint,content_scope:value,template_key:currentTemplateKey()}}));
      }
      setStatus('Состав материалов изменён');
    }));
    const accessList = find('[data-sharing-access-list]'), accessSummary = find('[data-sharing-access-summary]');
    async function loadAccess() {
      let data;
      try { data = await meetingAPI('/access'); }
      catch (error) { accessSummary.textContent = 'Не удалось загрузить'; throw error; }
      const grants = data.share.active_grants || [], invitations = data.share.active_invitations || [];
      accessSummary.textContent = grants.length || invitations.length
        ? `Вы · Доступ: ${grants.length} · Приглашения: ${invitations.length}`
        : 'Владелец: вы';
      const restoreFocus = accessList.contains(document.activeElement);
      accessList.replaceChildren();
      for (const grant of grants) {
        const row = node('div', null, 'share-viewer-row'), identity = node('span');
        identity.append(node('strong', grant.display_name), node('small', grant.content_scope === 'full_meeting' ? 'Вся встреча' : 'Только итоги', 'muted'));
        row.append(identity);
        const role = node('select');
        role.setAttribute('aria-label', `Права ${grant.display_name}`);
        for (const [value, label] of [['summary','Только итоги'],['viewer','Просмотр встречи'],['commenter','Комментирование'],['editor','Редактирование']]) {
          const option = node('option', label);
          option.value = value;
          role.append(option);
        }
        role.value = grant.content_scope === 'summary_only' ? 'summary' : grant.can_edit ? 'editor' : grant.can_comment ? 'commenter' : 'viewer';
        role.disabled = !data.share.can_manage_roles;
        role.addEventListener('change', () => action(async () => {
          await meetingAPI(`/shares/${grant.grant_id}/permissions`, {method:'PATCH',body:{expected_version:grant.version,content_scope:role.value === 'summary' ? 'summary_only' : 'full_meeting',can_comment:['commenter','editor'].includes(role.value),can_edit:role.value === 'editor'}});
          await loadAccess();
          setStatus('Права изменены');
        }));
        identity.append(role);
        const revoke = node('button', 'Отозвать');
        revoke.type = 'button';
        revoke.setAttribute('aria-label', `Отозвать доступ у ${grant.display_name}`);
        revoke.addEventListener('click', () => action(async () => {
          await meetingAPI(`/shares/${grant.grant_id}?expected_version=${grant.version}`, {method:'DELETE'});
          await loadAccess();
          setStatus('Доступ отозван');
        }));
        row.append(revoke);
        accessList.append(row);
      }
      for (const invitation of invitations) {
        const row = node('div', null, 'share-viewer-row'), identity = node('span');
        const roleLabel = invitation.content_scope === 'summary_only' ? 'Только итоги' : invitation.can_edit ? 'Редактирование' : invitation.can_comment ? 'Комментирование' : 'Просмотр встречи';
        identity.append(node('span', invitation.display_label), node('small', roleLabel + ' · ' + (invitation.status === 'outcome_unknown' ? 'Отправка не подтверждена' : 'Приглашение отправлено'), 'muted'));
        row.append(identity);
        const revoke = node('button', 'Отменить');
        revoke.type = 'button';
        revoke.setAttribute('aria-label', `Отменить приглашение для ${invitation.display_label}`);
        revoke.addEventListener('click', () => action(async () => {
          await meetingAPI(`/share-invitations/${invitation.invitation_id}`, {method:'DELETE'});
          await loadAccess();
          setStatus('Приглашение отменено');
        }));
        row.append(revoke);
        accessList.append(row);
      }
      if (restoreFocus) title.focus({preventScroll:true});
    }
    const person = find('[data-sharing-person]'), people = find('[data-sharing-people]');
    let chosen = null, peopleRevision = 0, peopleTimer;
    function dismissPeople() { clearTimeout(peopleTimer); peopleRevision++; people.hidden = true; person.setAttribute('aria-expanded', 'false'); }
    person.addEventListener('input', () => {
      chosen = null;
      dismissPeople();
      if (!person.value.trim()) return;
      const revision = peopleRevision;
      peopleTimer = setTimeout(async () => {
        try {
          const data = await api(`/recipients?query=${encodeURIComponent(person.value)}`);
          if (revision !== peopleRevision) return;
          people.replaceChildren();
          for (const candidate of data.recipients || []) {
            const button = node('button', candidate.display_label === candidate.email ? candidate.email : `${candidate.display_label} · ${candidate.email}`);
            button.type = 'button';
            button.setAttribute('role', 'option');
            button.addEventListener('click', () => { chosen = candidate; person.value = candidate.email; dismissPeople(); person.focus(); });
            people.append(button);
          }
          people.hidden = !people.children.length;
          person.setAttribute('aria-expanded', String(!people.hidden));
        } catch (error) { if (revision === peopleRevision) setStatus(errorText(error), true); }
      }, 250);
    });
    person.addEventListener('keydown', event => {
      if (event.key === 'ArrowDown' && !people.hidden) { event.preventDefault(); people.querySelector('button')?.focus(); }
      if (event.key === 'Escape' && !people.hidden) { event.preventDefault(); event.stopPropagation(); dismissPeople(); }
    });
    people.addEventListener('keydown', event => {
      const buttons = [...people.querySelectorAll('button')], index = buttons.indexOf(document.activeElement);
      if (['ArrowDown','ArrowUp'].includes(event.key)) { event.preventDefault(); buttons[(index + (event.key === 'ArrowDown' ? 1 : buttons.length - 1)) % buttons.length]?.focus(); }
      if (event.key === 'Escape') { event.preventDefault(); event.stopPropagation(); dismissPeople(); person.focus(); }
    });
    const inviteRole = find('[data-sharing-invite-role]'), exportCheck = find('[data-sharing-invite-export]');
    function renderInviteRole() {
      const summary = inviteRole.value === 'summary';
      exportCheck.disabled = summary;
      if (summary) exportCheck.checked = false;
      find('[data-sharing-invite-description]').textContent = (summary ? 'Только итоги, без расшифровки и записи. ' : 'Итоги, расшифровка и доступная запись. ') + 'Вход по почте.';
    }
    inviteRole.addEventListener('change', renderInviteRole);
    renderInviteRole();
    find('[data-sharing-invite-form]').addEventListener('submit', event => {
      event.preventDefault();
      action(async () => {
        if (!emailValid(person.value.trim())) { setStatus('Введите почту или выберите человека из списка.', true); return; }
        dismissPeople();
        const role = inviteRole.value;
        const body = {content_scope:role === 'summary' ? 'summary_only' : 'full_meeting',can_comment:role === 'commenter' || role === 'editor',can_edit:role === 'editor',can_download:exportCheck.checked,can_export:exportCheck.checked};
        if (chosen?.user_id) {
          await meetingAPI('/shares', {method:'POST',body:{...body,audience_type:'user',audience_id:chosen.user_id}});
          setStatus('Доступ предоставлен');
        } else {
          try { await meetingAPI('/share-invitations', {method:'POST',body:{...body,address:person.value.trim()}}); setStatus('Приглашение отправлено'); }
          catch (error) { await loadAccess(); throw error; }
        }
        chosen = null;
        person.value = '';
        await loadAccess();
      });
    });
    const exportLink = find('[data-sharing-open-export]');
    const exportOpener = () => document.querySelector('[data-export-dialog-open]');
    const openExport = () => { const target = exportOpener(); if (!target) return; close(); target.exportReturnFocus = opener; target.click(); };
    const syncExportLink = () => { exportLink.hidden = !exportOpener(); };
    exportLink.addEventListener('click', openExport);
    const placementMain = opener?.closest('main'), heading = find('.sharing-dialog-heading'), footer = find('.sharing-dialog-actions'), control = find('[data-sharing-audience]');
    function place() {
      const rect = opener?.getBoundingClientRect();
      if (!rect) return;
      const mainBottom = Math.min(window.innerHeight, placementMain?.getBoundingClientRect().bottom ?? window.innerHeight);
      const surface = getComputedStyle(find('.share-dialog__surface'));
      const minimumHeight = heading.offsetHeight + footer.offsetHeight + Math.max(44, control.offsetHeight)
        + parseFloat(surface.paddingTop) + parseFloat(surface.paddingBottom) + 2 * parseFloat(surface.rowGap) + 24;
      const bottom = mainBottom < minimumHeight ? window.innerHeight : mainBottom;
      dialog.style.maxHeight = `${Math.max(0, bottom - 24)}px`;
      dialog.style.margin = '0';
      dialog.style.position = 'fixed';
      dialog.style.left = `${Math.max(12, Math.min(window.innerWidth - dialog.offsetWidth - 12, rect.right - dialog.offsetWidth))}px`;
      dialog.style.top = `${Math.max(12, Math.min(rect.bottom + 8, bottom - dialog.offsetHeight - 12))}px`;
    }
    dialog.addEventListener('keydown', event => { if (event.key === 'Escape' && !event.defaultPrevented) { event.preventDefault(); close(); } });
    document.addEventListener('pointerdown', event => {
      if (!dialog.open) return;
      if (event.target instanceof Element && (event.target.closest('[data-graf-confirm-dialog]') || (event.target.closest('dialog[open]') && event.target.closest('dialog[open]') !== dialog))) return;
      if (document.querySelector('dialog[data-graf-confirm-dialog][open]')) return;
      if (!dialog.contains(event.target) && !opener?.contains(event.target)) close();
    }, {signal:eventSignal});
    window.addEventListener('resize', () => { if (dialog.open) place(); }, {signal:eventSignal});
    const placement = new ResizeObserver(() => { if (dialog.open) place(); });
    for (const target of [dialog, placementMain, heading, footer, control]) if (target) placement.observe(target);
    dialog.addEventListener('close', () => placement.disconnect(), {once:true});
    eventSignal.addEventListener('abort', () => placement.disconnect(), {once:true});
    async function open() {
      find('[data-sharing-access-details]').open = false;
      accessSummary.textContent = 'Загрузка…';
      setStatus('');
      syncExportLink();
      setBusy(true);
      if (!dialog.open) dialog.show();
      place();
      title.focus({preventScroll:true});
      try { await loadGeneral(); await loadAccess(); }
      catch (error) {
        if (accessSummary.textContent === 'Загрузка…') accessSummary.textContent = 'Не удалось загрузить';
        setStatus(errorText(error), true);
      } finally { setBusy(false); }
      place();
    }
    open();
  }

  function initSendDialog(dialog) {
    if (dialog.dataset.summaryReady === 'true') return;
    dialog.dataset.summaryReady = 'true';
    const find = selector => dialog.querySelector(selector);
    const meetingId = dialog.dataset.meetingId, workspace = dialog.dataset.shareWorkspaceId || currentWorkspace;
    const base = `/api/v1/cabinet/meetings/${meetingId}/summary-sharing`;
    const api = (suffix, options={}) => request(base + suffix, {workspace, ...options});
    const openers = Array.from(document.querySelectorAll(`[data-summary-send-open][aria-controls="${dialog.id}"]`));
    const status = find('[data-share-status]'), title = find('[data-summary-send-title]');
    const editor = find('[data-summary-share-editor]'), outcome = find('[data-summary-share-result]');
    const input = find('[data-share-recipient-input]'), results = find('[data-share-recipient-results]');
    const recipientsList = find('[data-summary-share-recipients]'), addBtn = find('[data-summary-share-add]');
    const sendBtn = find('[data-summary-share-send]');
    const attendeesBlock = find('[data-summary-send-attendees-block]'), attendeesList = find('[data-summary-send-attendees]');
    const previewBtn = find('[data-summary-share-preview]'), previewEl = find('[data-summary-share-preview-content]');
    const storageKey = `graf-summary-send:${actor}:${workspace}:${meetingId}`;
    let attendees = [], selected = [], batch = null, busy = false, closed = false, returnFocus = null;
    let pollTimer = null, searchTimer = null, searchRevision = 0, sendKey = null, frozenPayload = null, retryUnconfirmed = false;
    try { sendKey = sessionStorage.getItem(storageKey); } catch (_) { /* Memory still prevents repeat clicks. */ }
    const setStatus = (text, error=false) => { status.textContent = text; status.dataset.tone = error ? 'error' : 'neutral'; };
    const rememberKey = value => {
      sendKey = value;
      if (!value) frozenPayload = null;
      try { value ? sessionStorage.setItem(storageKey, value) : sessionStorage.removeItem(storageKey); } catch (_) {}
    };
    const checkedAttendees = () => attendeesList
      ? Array.from(attendeesList.querySelectorAll('input[type="checkbox"]:checked')).map(cb => cb.value.toLowerCase())
      : [];
    const combinedRecipients = () => Array.from(new Set([...checkedAttendees(), ...selected]));
    function updateSendLabel() {
      if (sendKey && retryUnconfirmed) { sendBtn.textContent = 'Повторить отправку'; return; }
      if (sendKey && !retryUnconfirmed) { sendBtn.textContent = 'Проверить отправку'; return; }
      const total = combinedRecipients().length;
      sendBtn.textContent = total > 0 ? `Отправить (${total})` : 'Отправить';
    }
    function setBusy(value) {
      busy = value;
      const locked = value || (!!sendKey && !!frozenPayload);
      input.disabled = locked;
      addBtn.disabled = locked;
      sendBtn.disabled = value;
      dialog.setAttribute('aria-busy', String(value));
    }
    async function action(fn) {
      if (busy) return;
      setBusy(true);
      setStatus('');
      try { await fn(); }
      catch (error) { setStatus(errorText(error), true); }
      finally { setBusy(false); updateSendLabel(); }
    }
    function dismissResults() {
      clearTimeout(searchTimer);
      searchRevision++;
      results.replaceChildren();
      results.hidden = true;
      input.setAttribute('aria-expanded', 'false');
    }
    function showSelected() {
      recipientsList.replaceChildren();
      const locked = !!sendKey && (!retryUnconfirmed || !!frozenPayload);
      for (const email of selected) {
        const row = node('li');
        row.append(node('span', email));
        const remove = node('button', null, 'icon-button');
        remove.type = 'button';
        remove.innerHTML = xIcon;
        remove.setAttribute('aria-label', `Убрать ${email}`);
        remove.disabled = locked;
        remove.addEventListener('click', () => {
          selected = selected.filter(value => value !== email);
          showSelected();
          updateSendLabel();
          input.focus();
        });
        row.append(remove);
        recipientsList.append(row);
      }
      updateSendLabel();
    }
    function renderAttendees() {
      if (!attendeesBlock || !attendeesList) return;
      attendeesList.replaceChildren();
      const eligible = attendees.filter(person => person.email);
      attendeesBlock.hidden = !eligible.length;
      for (const person of eligible) {
        const row = node('label', null, 'summary-send-attendee');
        const cb = node('input');
        cb.type = 'checkbox';
        cb.checked = true;
        cb.value = person.email.toLowerCase();
        cb.disabled = !!sendKey && !!frozenPayload;
        cb.addEventListener('change', updateSendLabel);
        const textWrap = node('span', null, 'summary-send-attendee__text');
        const primary = person.display_name && person.display_name !== person.email ? person.display_name : person.email;
        textWrap.append(node('strong', primary));
        if (primary !== person.email) textWrap.append(node('small', person.email, 'muted'));
        row.append(cb, textWrap);
        if (person.is_external) row.append(node('span', 'внешний', 'summary-send-badge'));
        attendeesList.append(row);
      }
      updateSendLabel();
    }
    async function loadAttendees() {
      try {
        const data = await api('/attendees');
        attendees = data.attendees || [];
        renderAttendees();
      } catch (_) {
        attendees = [];
        renderAttendees();
      }
    }
    function add(email) {
      if (sendKey && (!retryUnconfirmed || frozenPayload)) { setStatus('Сначала проверьте текущую отправку.', true); return; }
      const address = email.trim().toLowerCase();
      if (!emailValid(address)) { setStatus('Введите email или выберите человека из списка.', true); input.focus(); return; }
      const attendeeEmails = new Set(attendees.map(a => a.email?.toLowerCase()).filter(Boolean));
      if (attendeeEmails.has(address)) {
        const match = Array.from(attendeesList.querySelectorAll('input[type="checkbox"]')).find(cb => cb.value === address);
        if (match) match.checked = true;
      } else if (!selected.includes(address)) {
        if (combinedRecipients().length >= 50) { setStatus('Можно выбрать до 50 получателей.', true); return; }
        selected.push(address);
      }
      input.value = '';
      dismissResults();
      showSelected();
      input.focus();
      setStatus('');
    }
    function renderBatch(data) {
      batch = data;
      retryUnconfirmed = false;
      editor.hidden = true;
      outcome.hidden = false;
      const state = batchResult(data);
      const changed = title.textContent !== state.title;
      title.textContent = state.title;
      if (changed) title.focus({preventScroll:true});
      find('[data-summary-share-result-title]').textContent = state.title;
      const list = find('[data-summary-share-result-recipients]');
      list.replaceChildren();
      const labels = {accepted:'Отправлено',failed:'Не отправлено',unknown:'Не удалось подтвердить',pending:'Ожидает отправки',sending:'Отправляем…',cancelled:'Отменено',suppressed:'Автоматические письма отключены'};
      for (const recipient of data.recipients || []) {
        const row = node('li');
        row.append(node('span', recipient.email));
        if (state.title !== 'Итоги отправлены') row.append(node('small', labels[recipient.state] || 'Проверьте отправку'));
        if (recipient.can_retry) {
          const retry = node('button', 'Повторить', 'button quiet');
          retry.type = 'button';
          retry.addEventListener('click', () => action(async () => {
            renderBatch(await api(`/batches/${data.batch_id}/recipients/${recipient.recipient_id}/retry`, {method:'POST',body:{}}));
            schedulePoll();
          }));
          row.append(retry);
        }
        list.append(row);
      }
      find('[data-summary-share-result-copy]').textContent = (data.recipients || []).some(row => row.state === 'unknown')
        ? 'Не отправляйте повторно, пока результат не подтверждён.'
        : '';
      find('[data-summary-share-check]').hidden = state.title === 'Итоги отправлены' || state.title === 'Отправка отменена';
      find('[data-summary-share-cancel]').hidden = !data.can_cancel;
      if (state.complete) {
        clearTimeout(pollTimer);
        if (!(data.recipients || []).some(row => row.state === 'unknown')) rememberKey(null);
      }
    }
    function schedulePoll() {
      clearTimeout(pollTimer);
      if (closed || !batch || batchResult(batch).complete) return;
      pollTimer = setTimeout(async () => {
        try { renderBatch(await api(`/batches/${batch.batch_id}`)); schedulePoll(); }
        catch (error) { setStatus(errorText(error), true); }
      }, 1500);
    }
    async function checkBatch() {
      if (batch) renderBatch(await api(`/batches/${batch.batch_id}`));
      else if (sendKey) {
        try { renderBatch(await api(`/batches?idempotency_key=${encodeURIComponent(sendKey)}`)); }
        catch (error) {
          if (error.code !== 'summary_batch_not_found') throw error;
          retryUnconfirmed = true;
          showSelected();
          setStatus(frozenPayload
            ? 'Отправка пока не найдена. Можно повторить её с теми же получателями.'
            : 'Отправка пока не найдена. Укажите прежних получателей и повторите: уже созданная отправка не продублируется.');
        }
      }
      schedulePoll();
    }
    function close() {
      dismissResults();
      closed = true;
      clearTimeout(pollTimer);
      if (dialog.open) dialog.close();
      openers.forEach(btn => btn.setAttribute('aria-expanded', 'false'));
      (returnFocus || openers[0])?.focus({preventScroll:true});
    }
    find('[data-summary-send-close]').addEventListener('click', close);
    find('[data-summary-share-done]').addEventListener('click', close);
    dialog.addEventListener('cancel', event => { event.preventDefault(); close(); });
    dialog.addEventListener('click', event => { if (event.target === dialog) close(); });
    dialog.addEventListener('close', () => { closed = true; clearTimeout(pollTimer); });
    previewBtn.addEventListener('click', () => action(async () => {
      if (!previewEl.hidden) { previewEl.hidden = true; return; }
      appendPreview(previewEl, await api(`/preview?template_key=${encodeURIComponent(currentTemplateKey())}`));
      previewEl.hidden = false;
      previewEl.focus();
    }));
    addBtn.addEventListener('click', () => add(input.value));
    input.addEventListener('keydown', event => {
      const options = Array.from(results.querySelectorAll('[role="option"]'));
      if (event.key === 'Enter') { event.preventDefault(); add(input.value); }
      else if (event.key === 'ArrowDown' && options.length) { event.preventDefault(); options[0].focus(); }
      else if (event.key === 'Escape' && !results.hidden) { event.preventDefault(); event.stopPropagation(); dismissResults(); }
    });
    input.addEventListener('input', () => {
      clearTimeout(searchTimer);
      const revision = ++searchRevision;
      if (!input.value.trim()) { dismissResults(); return; }
      searchTimer = setTimeout(async () => {
        try {
          const data = await api(`/recipients?query=${encodeURIComponent(input.value)}`);
          if (revision !== searchRevision || !dialog.isConnected) return;
          results.replaceChildren();
          for (const row of data.recipients || []) {
            if (!row.email) continue;
            const option = node('button');
            option.type = 'button';
            option.setAttribute('role', 'option');
            option.append(node('strong', row.display_label || row.email));
            if (row.display_label && row.display_label !== row.email) option.append(node('small', row.email));
            option.addEventListener('click', () => add(row.email));
            option.addEventListener('keydown', event => {
              const all = Array.from(results.children), index = all.indexOf(option);
              if (['ArrowUp','ArrowDown'].includes(event.key)) { event.preventDefault(); all[(index + (event.key === 'ArrowDown' ? 1 : all.length - 1)) % all.length].focus(); }
              if (event.key === 'Escape') { event.preventDefault(); event.stopPropagation(); dismissResults(); input.focus(); }
            });
            results.append(option);
          }
          results.hidden = !results.children.length;
          input.setAttribute('aria-expanded', String(!results.hidden));
        } catch (error) { if (revision === searchRevision) setStatus(errorText(error), true); }
      }, 250);
    });
    find('[data-summary-share-check]').addEventListener('click', () => action(checkBatch));
    find('[data-summary-share-cancel]').addEventListener('click', () => action(async () => {
      if (!batch) return;
      renderBatch(await api(`/batches/${batch.batch_id}/cancel`, {method:'POST',body:{}}));
      schedulePoll();
    }));
    find('[data-summary-share-email-form]').addEventListener('submit', event => {
      event.preventDefault();
      action(async () => {
        if (sendKey && !retryUnconfirmed) { await checkBatch(); return; }
        if (!frozenPayload && input.value.trim()) { add(input.value); if (input.value.trim()) return; }
        const recipients = combinedRecipients();
        if (!recipients.length && !frozenPayload) { setStatus('Выберите получателей.', true); input.focus(); return; }
        if (!sendKey) rememberKey(crypto.randomUUID());
        frozenPayload = frozenPayload || {template_key:currentTemplateKey(),recipients,idempotency_key:sendKey};
        retryUnconfirmed = false;
        showSelected();
        sendBtn.textContent = 'Отправляем…';
        try { renderBatch(await api('/batches', {method:'POST',body:frozenPayload})); schedulePoll(); }
        catch (error) {
          if (error.status && error.status < 500 && error.status !== 409) {
            rememberKey(null);
            frozenPayload = null;
            showSelected();
          }
          throw error;
        }
      });
    });
    async function open(trigger) {
      closed = false;
      returnFocus = trigger || null;
      find('[data-summary-share-format]').textContent = currentTemplateName();
      previewEl.hidden = true;
      setStatus('');
      if (!sendKey) {
        batch = null;
        editor.hidden = false;
        outcome.hidden = true;
        title.textContent = 'Отправить итоги';
      }
      if (!dialog.open) {
        if (typeof dialog.showModal === 'function') dialog.showModal();
        else dialog.show();
      }
      openers.forEach(btn => btn.setAttribute('aria-expanded', 'true'));
      title.focus({preventScroll:true});
      await loadAttendees();
      showSelected();
      if (sendKey) {
        try { await checkBatch(); }
        catch (error) { setStatus(errorText(error), true); }
      } else {
        input.focus({preventScroll:true});
      }
    }
    openers.forEach(btn => btn.addEventListener('click', () => open(btn)));
    dialog.openSendSummary = trigger => open(trigger);
  }

  async function initSettings(section) {
    if (section.dataset.summaryReady === 'true') return;
    section.dataset.summaryReady = 'true';
    const ask = section.querySelector('[data-summary-pref-ask]'), pause = section.querySelector('[data-summary-pref-pause]'), autoMode = section.querySelector('[data-summary-pref-auto-mode]'), viralFooter = section.querySelector('[data-summary-pref-viral-footer]'), status = section.querySelector('[data-summary-pref-status]');
    let confirmed = null, busy = false;
    function render(data) {
      confirmed = data;
      if (ask) { ask.checked = data.ask_enabled; ask.disabled = false; }
      if (pause) { pause.checked = data.paused; pause.disabled = false; }
      if (autoMode) { autoMode.value = data.auto_share_mode || 'manual'; autoMode.disabled = false; }
      if (viralFooter) { viralFooter.checked = data.viral_copy_footer_enabled !== false; viralFooter.disabled = false; }
      const rules = section.querySelector('[data-summary-pref-rules]');
      const rulesHeading = section.querySelector('[data-summary-pref-rules-heading]');
      if (rules) {
        const enabledRules = (data.rules || []).filter(rule => rule.enabled);
        rules.replaceChildren();
        for (const rule of enabledRules) {
          const row = node('li');
          row.append(node('span', rule.label || (rule.scope === 'series' ? 'Серия встреч' : 'Встреча')));
          const disable = node('button', 'Выключить');
          disable.type = 'button';
          disable.addEventListener('click', () => updateRule(rule));
          row.append(disable);
          rules.append(row);
        }
        if (rulesHeading) rulesHeading.hidden = !enabledRules.length;
        rules.hidden = !enabledRules.length;
      }
      const queue = section.querySelector('[data-summary-pref-queue]');
      const queueHeading = section.querySelector('[data-summary-pref-queue-heading]');
      if (queue) {
        const queuedItems = data.queue || [];
        queue.replaceChildren();
        for (const item of queuedItems) {
          const row = node('li');
          row.append(node('span', `Отправка ${date(item.scheduled_at)}`));
          if (item.can_cancel) {
            const cancel = node('button', 'Отменить');
            cancel.type = 'button';
            cancel.addEventListener('click', async () => {
              try {
                await request(`/api/v1/cabinet/meetings/${item.meeting_id}/summary-sharing/batches/${item.batch_id}/cancel`, {method:'POST',body:{}});
                render(await request('/api/v1/cabinet/summary-sharing/preferences'));
                if (status) status.textContent = 'Отправка отменена';
              } catch (error) { if (status) status.textContent = errorText(error); }
            });
            row.append(cancel);
          }
          queue.append(row);
        }
        if (queueHeading) queueHeading.hidden = !queuedItems.length;
        queue.hidden = !queuedItems.length;
      }
    }
    async function updateRule(rule) {
      try {
        await request(`/api/v1/cabinet/summary-sharing/preferences/rules/${rule.id}/disable`, {method:'POST',body:{expected_version:rule.version}});
        render(await request('/api/v1/cabinet/summary-sharing/preferences'));
        if (status) status.textContent = 'Автоотправка выключена';
      } catch (error) { if (status) status.textContent = errorText(error); }
    }
    async function save() {
      if (busy || !confirmed) return;
      const focus = document.activeElement;
      busy = true;
      if (ask) ask.disabled = true;
      if (pause) pause.disabled = true;
      if (autoMode) autoMode.disabled = true;
      if (viralFooter) viralFooter.disabled = true;
      if (status) { status.hidden = false; status.textContent = 'Сохраняем…'; }
      const body = {expected_version:confirmed.version};
      if (ask) body.ask_enabled = ask.checked;
      if (pause) body.paused = pause.checked;
      if (autoMode) body.auto_share_mode = autoMode.value;
      if (viralFooter) body.viral_copy_footer_enabled = viralFooter.checked;
      try { render(await request('/api/v1/cabinet/summary-sharing/preferences', {method:'PATCH',body})); if (status) { status.hidden = false; status.textContent = 'Сохранено'; } }
      catch (error) { if (status) { status.hidden = false; status.textContent = errorText(error); } try { render(await request('/api/v1/cabinet/summary-sharing/preferences')); } catch (_) {} }
      finally {
        busy = false;
        if (ask) ask.disabled = !confirmed;
        if (pause) pause.disabled = !confirmed;
        if (autoMode) autoMode.disabled = !confirmed;
        if (viralFooter) viralFooter.disabled = !confirmed;
        if ([ask, pause, autoMode, viralFooter].includes(focus)) focus?.focus({preventScroll:true});
      }
    }
    if (ask) ask.addEventListener('change', save);
    if (pause) pause.addEventListener('change', save);
    if (autoMode) autoMode.addEventListener('change', save);
    if (viralFooter) viralFooter.addEventListener('change', save);
    try { render(await request('/api/v1/cabinet/summary-sharing/preferences')); }
    catch (error) { if (status) status.textContent = errorText(error); }
  }

  async function initSendAllBanner(banner) {
    if (banner.dataset.summaryReady === 'true') return;
    banner.dataset.summaryReady = 'true';
    const main = banner.closest('[data-meeting-id]');
    if (!main) return;
    const summaryReady = ['ready','available'].includes(main.dataset.summaryRenderedState);
    const meetingId = main.dataset.meetingId, workspace = currentWorkspace;
    let countdownTimer = null;
    try {
      const data = await request(`/api/v1/cabinet/meetings/${meetingId}/summary-sharing/attendees`, {workspace});
      if (main?.dataset) main.dataset.viralCopyFooter = String(data.viral_copy_footer_enabled !== false);
      const attendees = data.attendees || [];
      if (!attendees.length) return;
      const label = banner.querySelector('[data-summary-send-all-label]');
      const btn = banner.querySelector('[data-summary-send-all-btn]');
      const suppressBtn = banner.querySelector('[data-summary-send-all-suppress]');
      const toggle = banner.querySelector('[data-summary-send-all-toggle]');
      const roster = banner.querySelector('[data-summary-send-all-roster]');
      const dismiss = banner.querySelector('[data-summary-send-all-dismiss]');
      dismiss.addEventListener('click', () => { if (countdownTimer) clearInterval(countdownTimer); banner.hidden = true; });

      if (!summaryReady) {
        if (['colleagues_only','all_attendees'].includes(data.auto_share_mode) && !data.auto_suppressed && !data.already_sent) {
          label.textContent = `После обработки итоги автоматически отправятся ${attendees.length} участникам`;
          btn.hidden = true;
          toggle.hidden = true;
          if (suppressBtn) {
            suppressBtn.hidden = false;
            suppressBtn.textContent = 'Не отправлять для этой встречи';
            suppressBtn.addEventListener('click', async () => {
              suppressBtn.disabled = true;
              try {
                await request(`/api/v1/cabinet/meetings/${meetingId}/summary-sharing/suppress-auto`, {method:'POST',workspace,body:{}});
                label.textContent = 'Автоотправка для этой встречи отключена';
                suppressBtn.hidden = true;
              } catch (err) { suppressBtn.disabled = false; label.textContent = errorText(err); }
            });
          }
          banner.hidden = false;
        }
        return;
      }

      if (data.already_sent && !data.suppressed_by_sender_name) return;

      if (data.pending_auto_batch?.scheduled_at) {
        const dueMs = Date.parse(data.pending_auto_batch.scheduled_at);
        const updateCountdown = () => {
          const remSec = Math.max(0, Math.ceil((dueMs - Date.now()) / 1000));
          const mm = String(Math.floor(remSec / 60)).padStart(1, '0');
          const ss = String(remSec % 60).padStart(2, '0');
          label.textContent = remSec > 0
            ? `Автоотправка итогов ${attendees.length} участникам через ${mm}:${ss}`
            : `Отправляем итоги ${attendees.length} участникам…`;
          if (remSec <= 0 && countdownTimer) { clearInterval(countdownTimer); countdownTimer = null; }
        };
        updateCountdown();
        countdownTimer = setInterval(updateCountdown, 1000);
        btn.textContent = 'Отправить сейчас';
        if (suppressBtn) {
          suppressBtn.hidden = false;
          suppressBtn.textContent = 'Не отправлять';
          suppressBtn.addEventListener('click', async () => {
            suppressBtn.disabled = true;
            try {
              await request(`/api/v1/cabinet/meetings/${meetingId}/summary-sharing/suppress-auto`, {method:'POST',workspace,body:{}});
              if (countdownTimer) clearInterval(countdownTimer);
              label.textContent = 'Автоотправка отменена. Вы можете отправить итоги вручную.';
              suppressBtn.hidden = true;
              btn.textContent = `Отправить всем (${attendees.length})`;
            } catch (err) { suppressBtn.disabled = false; label.textContent = errorText(err); }
          });
        }
      } else if (data.suppressed_by_sender_name) {
        label.textContent = `Итоги участникам уже отправил(а) ${data.suppressed_by_sender_name}`;
        btn.textContent = `Отправить и мою версию (${attendees.length})`;
      } else {
        label.textContent = `Участники из календаря: ${attendees.slice(0, 2).map(a => a.display_name || a.email).join(', ')}${attendees.length > 2 ? ` и ещё ${attendees.length - 2}` : ''}`;
        btn.textContent = `Отправить всем (${attendees.length})`;
      }

      const sendDialog = main.querySelector('[data-summary-send-dialog]');
      toggle.hidden = attendees.length <= 1;
      toggle.addEventListener('click', () => {
        if (sendDialog?.openSendSummary) { sendDialog.openSendSummary(toggle); return; }
        roster.hidden = !roster.hidden;
      });
      roster.replaceChildren();
      for (const person of attendees) {
        const row = node('label');
        const cb = node('input');
        cb.type = 'checkbox';
        cb.checked = true;
        cb.value = person.email;
        row.append(cb, node('span', person.display_name && person.display_name !== person.email ? `${person.display_name} (${person.email})` : person.email));
        if (person.is_external) row.append(node('small', ' внешний', 'muted'));
        roster.append(row);
      }
      btn.addEventListener('click', async () => {
        const chosen = Array.from(roster.querySelectorAll('input:checked')).map(i => i.value);
        if (!chosen.length) return;
        btn.disabled = true;
        try {
          await request(`/api/v1/cabinet/meetings/${meetingId}/summary-sharing/send-all`, {method:'POST',workspace,body:{template_key:currentTemplateKey(),recipients:chosen,idempotency_key:crypto.randomUUID()}});
          if (countdownTimer) clearInterval(countdownTimer);
          label.textContent = `✓ Итоги отправляются ${chosen.length} участникам`;
          btn.hidden = true;
          toggle.hidden = true;
          roster.hidden = true;
          if (suppressBtn) suppressBtn.hidden = true;
        } catch (err) { btn.disabled = false; label.textContent = errorText(err); }
      });
      banner.hidden = false;
    } catch (_) {}
  }

  function initSharedWithMeHide(button) {
    if (button.dataset.summaryReady === 'true') return;
    button.dataset.summaryReady = 'true';
    button.addEventListener('click', async () => {
      const grantId = button.dataset.sharedHideGrant, ws = button.dataset.sharedHideWorkspace;
      if (!grantId || !ws) return;
      button.disabled = true;
      try {
        await request(`/api/v1/cabinet/shared-with-me/${grantId}/hide?workspace_id=${encodeURIComponent(ws)}`, {method:'POST',body:{}});
        button.closest('[data-shared-grant-card]')?.remove();
      } catch (_) { button.disabled = false; }
    });
  }
  function initSharedSenderOptOut(button) {
    if (button.dataset.summaryReady === 'true') return;
    button.dataset.summaryReady = 'true';
    button.addEventListener('click', async () => {
      const senderId = button.dataset.sharedOptOutSender, ws = button.dataset.sharedOptOutWorkspace;
      if (!senderId || !ws) return;
      button.disabled = true;
      try {
        await request(`/api/v1/cabinet/shared-with-me/opt-out-sender?sender_user_id=${encodeURIComponent(senderId)}&workspace_id=${encodeURIComponent(ws)}`, {method:'POST',body:{}});
        button.textContent = 'Авто-письма отключены';
      } catch (_) { button.disabled = false; }
    });
  }
  function initRequestAccess(button) {
    if (button.dataset.summaryReady === 'true') return;
    button.dataset.summaryReady = 'true';
    button.addEventListener('click', async () => {
      const endpoint = button.dataset.shareRequestAccess;
      if (!endpoint) return;
      button.disabled = true;
      const statusEl = button.closest('[data-email-mismatch-banner]')?.querySelector('[data-share-request-access-status]');
      try {
        const res = await request(endpoint, {method:'POST',body:{}});
        button.textContent = 'Запрос отправлен';
        if (statusEl) {
          statusEl.hidden = false;
          statusEl.textContent = res?.notified ? 'Отправили владельцу встречи письмо с запросом доступа для вашего аккаунта.' : 'Запрос доступа записан для владельца встречи.';
        }
      } catch (err) {
        button.disabled = false;
        if (statusEl) { statusEl.hidden = false; statusEl.textContent = errorText(err); }
      }
    });
  }
  function initSaveSummaryInvitation(button) {
    if (button.dataset.summaryReady === 'true') return;
    button.dataset.summaryReady = 'true';
    button.addEventListener('click', async () => {
      const endpoint = button.dataset.shareSaveSummary;
      if (!endpoint) return;
      button.disabled = true;
      try {
        const res = await request(endpoint, {method:'POST',body:{}});
        if (res?.redirect_url) { window.location.assign(res.redirect_url); return; }
        button.textContent = 'Сохранено в «Поделились со мной»';
      } catch (_) { button.disabled = false; }
    });
  }
  function init() {
    document.querySelectorAll('[data-summary-send-all-banner]').forEach(initSendAllBanner);
    document.querySelectorAll('[data-shared-hide-grant]').forEach(initSharedWithMeHide);
    document.querySelectorAll('[data-shared-opt-out-sender]').forEach(initSharedSenderOptOut);
    document.querySelectorAll('[data-share-request-access]').forEach(initRequestAccess);
    document.querySelectorAll('[data-share-save-summary]').forEach(initSaveSummaryInvitation);
    document.querySelectorAll('[data-summary-send-dialog]').forEach(initSendDialog);
    document.querySelectorAll('[data-summary-share-dialog]').forEach(initDialog);
    document.querySelectorAll('[data-summary-sharing-settings]').forEach(initSettings);
  }
  init();
  document.addEventListener('htmx:afterSwap', init);
})();
