  let settingsComboID = 0;
  const settingsCombos = new WeakMap();
  const normalizeSettingSearch = value => value.toLowerCase().normalize('NFKC').replace(/[−–]/g, '-').replace(/\s+/g, ' ').trim();
  const createSettingsCombobox = (source, getOptions, onChoose, filterInput = false) => {
    const tr = (key, fallback, vars) => (globalThis.window?.grafT ? globalThis.window.grafT(key, vars || null, fallback) : (vars ? fallback.replace(/\{(\w+)\}/g, (_, k) => String(vars[k] ?? "")) : fallback));
    if (settingsCombos.has(source)) return settingsCombos.get(source);
    const wrapper = document.createElement('span');
    wrapper.className = 'settings-combobox';
    wrapper.classList.toggle('settings-combobox--filter', filterInput);
    source.before(wrapper);
    const input = filterInput ? source : document.createElement('input');
    if (!filterInput) {
      source.hidden = true;
      source.tabIndex = -1;
      const labels = Array.from(source.labels || []);
      input.id = `settings-combo-${++settingsComboID}`;
      input.setAttribute('aria-label', source.getAttribute('aria-label') || labels.map(label => {
        const copy = label.cloneNode(true);
        copy.querySelectorAll('select, input, .settings-combobox').forEach(control => control.remove());
        return copy.textContent.trim();
      }).join(' ') || tr('settings.choose_option', 'Выберите вариант'));
      for (const attr of ['aria-labelledby', 'aria-describedby']) {
        if (source.hasAttribute(attr)) input.setAttribute(attr, source.getAttribute(attr));
      }
      labels.filter(label => label.htmlFor === source.id && source.id).forEach(label => { label.htmlFor = input.id; });
      input.type = 'text';
      input.autocomplete = 'off';
      wrapper.append(input, source);
    } else {
      input.id ||= `settings-combo-${++settingsComboID}`;
      wrapper.append(input);
    }
    input.setAttribute('role', 'combobox');
    input.setAttribute('aria-autocomplete', 'list');
    input.setAttribute('aria-expanded', 'false');
    const toggle = document.createElement('button');
    toggle.type = 'button'; toggle.tabIndex = -1;
    toggle.className = 'settings-combobox__toggle';
    toggle.setAttribute('aria-label', tr('settings.show_options', 'Показать варианты'));
    const toggleIcon = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
    toggleIcon.setAttribute('class', 'ui-icon');
    toggleIcon.setAttribute('viewBox', '0 0 24 24');
    toggleIcon.setAttribute('fill', 'none');
    toggleIcon.setAttribute('stroke', 'currentColor');
    toggleIcon.setAttribute('stroke-width', '2');
    toggleIcon.setAttribute('stroke-linecap', 'round');
    toggleIcon.setAttribute('stroke-linejoin', 'round');
    toggleIcon.setAttribute('aria-hidden', 'true');
    if (filterInput) {
      const circle = document.createElementNS('http://www.w3.org/2000/svg', 'circle');
      circle.setAttribute('cx', '11');
      circle.setAttribute('cy', '11');
      circle.setAttribute('r', '7');
      const handle = document.createElementNS('http://www.w3.org/2000/svg', 'path');
      handle.setAttribute('d', 'm20 20-3.5-3.5');
      toggleIcon.append(circle, handle);
    } else {
      const togglePath = document.createElementNS('http://www.w3.org/2000/svg', 'path');
      togglePath.setAttribute('d', 'm6 9 6 6 6-6');
      toggleIcon.appendChild(togglePath);
    }
    toggle.appendChild(toggleIcon);
    const popup = document.createElement('span');
    popup.className = 'settings-combobox__popup'; popup.hidden = true;
    if (typeof popup.showPopover === 'function') popup.popover = 'manual';
    const list = document.createElement('span');
    list.id = `${input.id}-options`; list.setAttribute('role', 'listbox');
    input.setAttribute('aria-controls', list.id);
    const status = document.createElement('span');
    status.className = 'settings-combobox__status'; status.dataset.comboboxStatus = '';
    status.setAttribute('role', 'status');
    popup.append(list, status); wrapper.append(toggle, popup);
    let query = '', matches = [], active = -1, restoringFocus = false, composing = false;
    const selectedLabel = () => source.selectedOptions?.[0]?.textContent || '';
    const close = () => {
      if (popup.popover) popup.hidePopover();
      popup.hidden = true; input.setAttribute('aria-expanded', 'false');
      input.removeAttribute('aria-activedescendant'); active = -1;
      if (!filterInput) input.value = selectedLabel();
    };
    const highlight = () => {
      Array.from(list.children).forEach((item, index) => item.classList.toggle('is-active', index === active));
      const item = list.children[active];
      if (item) { input.setAttribute('aria-activedescendant', item.id); item.scrollIntoView({block: 'nearest'}); }
      else input.removeAttribute('aria-activedescendant');
    };
    const choose = index => {
      const option = matches[index];
      if (!option || option.disabled || input.disabled) return;
      onChoose(option.value);
      close();
    };
    const draw = () => {
      matches = getOptions().filter(option => normalizeSettingSearch(filterInput ? option.label : `${option.label} ${option.value}`).includes(query));
      active = -1; list.replaceChildren(); input.removeAttribute('aria-activedescendant');
      matches.forEach((option, index) => {
        const item = document.createElement('span');
        item.id = `${list.id}-${index}`; item.setAttribute('role', 'option');
        item.setAttribute('aria-selected', String(!filterInput && option.value === source.value));
        if (option.disabled) item.setAttribute('aria-disabled', 'true');
        const check = document.createElement('span');
        check.className = 'settings-combobox__check';
        check.setAttribute('aria-hidden', 'true');
        check.textContent = !filterInput && option.value === source.value ? '✓' : '';
        item.append(check, document.createTextNode(option.label));
        item.addEventListener('pointerdown', event => event.preventDefault());
        item.addEventListener('click', event => { event.preventDefault(); choose(index); });
        list.append(item);
      });
      status.textContent = matches.length ? '' : tr('settings.no_matches', 'Совпадений нет. Измените запрос.');
      status.hidden = matches.length > 0;
      popup.scrollTop = 0;
    };
    const reveal = () => {
      popup.hidden = false;
      if (popup.popover && !popup.matches(':popover-open')) popup.showPopover();
      const rect = input.getBoundingClientRect();
      const below = Math.max(0, window.innerHeight - rect.bottom - 12);
      const above = Math.max(0, rect.top - 12);
      const width = Math.max(0, Math.min(rect.width, window.innerWidth - 16));
      popup.style.left = `${Math.max(8, Math.min(rect.left, window.innerWidth - width - 8))}px`;
      popup.style.width = `${width}px`;
      // Reserve a non-overlay scrollbar before measuring wrapped text.
      popup.style.maxHeight = 'none';
      popup.style.overflowY = 'scroll';
      const rows = Array.from(list.children).slice(0, 8);
      const measure = () => rows.length ? rows.map(row => row.getBoundingClientRect().height) : [status.getBoundingClientRect().height];
      let heights = measure();
      const desired = heights.reduce((sum, height) => sum + height, 2);
      const upwards = below < desired && above > below;
      const available = upwards ? above : below;
      if (matches.length <= 8 && desired <= available) {
        popup.style.overflowY = 'auto';
        heights = measure();
      }
      let height = 2;
      for (const rowHeight of heights) {
        if (height + rowHeight > available) break;
        height += rowHeight;
      }
      // Only an exceptionally tall row/small viewport needs partial-row scrolling.
      popup.style.maxHeight = `${height > 2 ? height : available}px`;
      popup.style.top = upwards ? 'auto' : `${rect.bottom + 4}px`;
      popup.style.bottom = upwards ? `${window.innerHeight - rect.top + 4}px` : 'auto';
      input.setAttribute('aria-expanded', 'true');
    };
    const open = () => {
      if (input.disabled) return;
      query = filterInput ? normalizeSettingSearch(input.value) : ''; draw(); reveal();
      if (!filterInput) {
        if (!composing) input.select();
        active = matches.findIndex(option => option.value === source.value && !option.disabled);
        highlight();
      }
    };
    input.addEventListener('compositionstart', () => { composing = true; });
    input.addEventListener('compositionend', () => { composing = false; });
    input.addEventListener('focus', () => { if (!restoringFocus && !filterInput && !composing) input.select(); });
    // Prevent the browser's caret placement from undoing selection on a reopening click.
    input.addEventListener('mousedown', event => {
      if (event.button === 0 && popup.hidden && !filterInput && !composing) {
        event.preventDefault(); input.focus();
      }
    });
    input.addEventListener('click', () => { if (popup.hidden) open(); });
    input.addEventListener('input', () => {
      query = normalizeSettingSearch(input.value); draw();
      reveal();
    });
    input.addEventListener('blur', close);
    input.addEventListener('keydown', event => {
      if (event.isComposing) return;
      if (event.key === 'Escape') { if (!popup.hidden) { event.preventDefault(); event.stopPropagation(); close(); } }
      else if (event.key === 'Tab') close();
      else if (event.key === 'Enter' && !popup.hidden) {
        event.preventDefault();
        choose(active >= 0 ? active : matches.findIndex(option => !option.disabled));
      } else if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
        event.preventDefault();
        if (popup.hidden) open();
        const step = event.key === 'ArrowDown' ? 1 : -1;
        let next = active < 0 ? (step > 0 ? 0 : matches.length - 1) : active + step;
        while (next >= 0 && next < matches.length && matches[next].disabled) next += step;
        if (next >= 0 && next < matches.length) active = next;
        highlight();
      }
    });
    toggle.addEventListener('pointerdown', event => event.preventDefault());
    toggle.addEventListener('click', () => {
      if (input.disabled) return;
      const wasOpen = !popup.hidden;
      input.focus();
      if (wasOpen) close(); else open();
    });
    const defaultAccessibleLabel = input.getAttribute('aria-label');
    const sync = () => {
      if (!filterInput) {
        input.disabled = source.matches(':disabled');
        input.setAttribute('aria-label', source.getAttribute('aria-label') || defaultAccessibleLabel);
      }
      toggle.disabled = input.disabled;
      if (input.disabled) close();
      else if (popup.hidden && !filterInput) input.value = selectedLabel();
      else if (!popup.hidden) {
        const activeValue = matches[active]?.value;
        draw(); reveal();
        active = matches.findIndex(option => option.value === activeValue && !option.disabled);
        highlight();
      }
    };
    const api = { sync, input, close, restoreFocus() { restoringFocus = true; input.focus({preventScroll: true}); restoringFocus = false; } };
    settingsCombos.set(input, api);
    popup.addEventListener('settings:close', close);
    settingsCombos.set(source, api);
    source.addEventListener('change', sync);
    source.addEventListener('settings:sync', sync);
    source.form?.addEventListener('reset', () => window.setTimeout(() => { close(); sync(); }, 0));
    new MutationObserver(sync).observe(source, {childList: true, subtree: true, attributes: true, attributeFilter: ['disabled', 'selected', 'aria-label']});
    sync();
    return api;
  };
  // Close on viewport movement, but keep keyboard scrolling inside the menu and text scrolling inside its input.
  const closeMovedSettingsComboboxes = event => {
    document.querySelectorAll('.settings-combobox__popup:not([hidden])').forEach(popup => {
      if (event.type === 'scroll' && event.target instanceof HTMLInputElement && popup.parentElement?.contains(event.target)) return;
      if (!(event.target instanceof Node) || !popup.contains(event.target)) popup.dispatchEvent(new Event('settings:close'));
    });
  };
  document.addEventListener('scroll', closeMovedSettingsComboboxes, true);
  window.addEventListener('resize', closeMovedSettingsComboboxes);
  window.addEventListener('blur', closeMovedSettingsComboboxes);
  document.addEventListener('visibilitychange', event => { if (document.hidden) closeMovedSettingsComboboxes(event); });
  const initSettingsComboboxes = () => {
    document.querySelectorAll('[data-settings-combobox]').forEach(select => {
      createSettingsCombobox(select,
        () => Array.from(select.options, option => ({value: option.value, label: option.textContent, disabled: option.disabled})),
        value => { if (select.value !== value) { select.value = value; select.dispatchEvent(new Event('change', {bubbles: true})); } }
      ).sync();
    });
  };

  // Native settings use the same draft/confirmation queue as server preferences.
  const nativeSettingsQueue = (root, handler, nonce, snapshotValues, render, status, retry) => {
    const tr = (key, fallback, vars) => (globalThis.window?.grafT ? globalThis.window.grafT(key, vars || null, fallback) : (vars ? fallback.replace(/\{(\w+)\}/g, (_, k) => String(vars[k] ?? "")) : fallback));
    let queue = null, snapshot = null, loading = null, queueIdentity = null;
    status.id ||= `${handler}-status`;
    root.querySelectorAll('input, select').forEach(input=>input.setAttribute('aria-describedby',status.id));
    const post = async (action='read', fields={}) => {
      const identity=nonce(), bridge=window.webkit?.messageHandlers?.[handler];
      if(!identity||!bridge)throw new Error('unavailable');
      let timer;
      try {
        const value=await Promise.race([bridge.postMessage({version:1,nonce:identity,action,...fields}),
          new Promise((_,reject)=>timer=setTimeout(()=>reject(new Error('timeout')),15000))]);
        if(!root.isConnected||nonce()!==identity||value?.version!==1)throw new Error('scope');
        if(typeof value.error==='string'&&value.error.trim()&&!Array.isArray(value.targets)&&!value.preferences){
          const error=new Error('native_error');error.nativeMessage=value.error.trim();throw error;
        }
        snapshotValues(value); // Validate the native payload before showing it.
        snapshot=value;return value;
      }finally{clearTimeout(timer);}
    };
    const disconnect=()=>{queue?.dispose();queue=null;snapshot=null;loading=null;};
    const load = async () => {
      const owner=nonce();
      if(queueIdentity!==owner){disconnect();queueIdentity=owner;}
      if(loading)return;
      if(queue?.pending()){if(await queue.flush())return load();return;}
      const editingScope=(typeof root.closest==='function'&&root.closest('.settings-page'))||root;
      const editing=editingScope.querySelector('input[role="combobox"][aria-expanded="true"]:focus');
      if(editing){editing.addEventListener('blur',load,{once:true});return;}
      loading=(async()=>{
        try {
          const current=await post();const values=snapshotValues(current);
          if(!window.GRAFSettings)throw new Error('unavailable');
          const queueNonce=nonce();
          if(!queue)queue=window.GRAFSettings.create(`native:${handler}:${queueNonce}`, {
            initial:values,
            valid:()=>nonce()===queueNonce&&(handler==='grafRecordingSettings'||snapshot?.canEdit===true),
            render(state,message,draft){
              if(nonce()!==queueNonce)return;
              render({...snapshot, ... (handler==='grafRecordingSettings'?{targets:snapshot.targets.map(t=>({...t,rule:draft[t.id]}))}:{preferences:draft})});
              root.dataset.state=state;status.textContent=message;retry.hidden=!['error','conflict'].includes(state);window.GRAFSettings.offerRemote(status,queue,state);
              retry.textContent=state==='conflict'?tr('autosave.apply_mine','Применить мой выбор'):tr('common.retry','Повторить');
            },
            async save(fields,all){
              if(nonce()!==queueNonce)throw new Error('scope');
              let result;
              if(handler==='grafRecordingSettings'&&Object.keys(fields).length===Object.keys(all).length&&new Set(Object.values(all)).size===1)result=await post('setAll',{rule:Object.values(all)[0]});
              else for(const [field,value] of Object.entries(fields)) {
                result=await post('set',handler==='grafRecordingSettings'?{targetID:field,rule:value}:{field,value});
                if(result.error)throw new Error('unavailable');
              }
              if(!result||result.error)throw new Error('unavailable');
              const scope=window.GRAFSettings.headers();
              return {saved:true,actor:scope['X-Graf-Expected-Actor'],workspace:scope['X-Graf-Expected-Workspace'],values:snapshotValues(result)};
            },
            async load(){if(nonce()!==queueNonce)throw new Error('scope');const current=await post();if(current.error)throw new Error('unavailable');return {values:snapshotValues(current)};}
          });
          queue.refresh(values);render(current);status.textContent=current.error||'';retry.hidden=!current.error;
        }catch(_){if(nonce()===owner){status.textContent=platformText(tr('settings.native_load_failed_mac','Не удалось загрузить настройки этого Mac.'), tr('settings.native_load_failed_pc','Не удалось загрузить настройки этого компьютера.'));retry.hidden=false;}}
        finally{if(nonce()===owner)loading=null;}
      })();await loading;
    };
    retry.addEventListener('click',()=>queue?.pending()?queue.retry(root.dataset.state==='conflict'):load());
    return {load,disconnect,edit:values=>queue?.edit(values),async action(action,fields={}){
      if(queue?.pending()&&!await queue.flush()){if(snapshot)render(snapshot);return {ok:false,message:''};}
      try{const current=await post(action,fields);render(current);const msg=current.error||current.message||'';status.textContent=msg;return {ok:!current.error,message:msg};}
      catch(error){if(snapshot)render(snapshot);const msg=error?.nativeMessage||tr('settings.native_action_failed','Не удалось выполнить действие. Повторите попытку.');status.textContent=msg;return {ok:false,message:msg};}
    }};
  };

  let recordingSettingsNonce = null;
  const initRecordingSettings = () => {
    const root=document.querySelector('[data-recording-settings]');if(!root||root.dataset.ready==='true')return;
    root.dataset.ready='true';
    const controls=root.querySelector('[data-recording-settings-controls]'),list=root.querySelector('[data-recording-settings-targets]');
    const all=root.querySelector('[data-recording-settings-all]'),search=root.querySelector('[data-recording-settings-search]');
    const status=root.querySelector('[data-recording-settings-status]'),retry=root.querySelector('[data-recording-settings-retry]');
    const micSection=document.querySelector('[data-recording-microphone-section]');
    const micSelect=document.querySelector('[data-recording-microphone-select]');
    const micStatus=document.querySelector('[data-recording-microphone-status]');
    const micNote=document.querySelector('[data-recording-microphone-note]');
    const cacheSection=document.querySelector('[data-recording-local-cache-section]');
    const cacheSummary=document.querySelector('[data-recording-local-cache-summary]');
    const cacheFree=document.querySelector('[data-recording-local-cache-free]');
    const cacheWarning=document.querySelector('[data-recording-local-cache-warning]');
    const cacheOpen=document.querySelector('[data-recording-local-cache-open]');
    const rows=new Map();let targets=[];
    const filter=()=>{const query=normalizeSettingSearch(search.value);let visible=0;for(const row of rows.values()){row.hidden=!normalizeSettingSearch(row.firstElementChild.textContent).includes(query);if(!row.hidden)visible++;}root.querySelector('[data-recording-settings-empty]').hidden=visible>0||!rows.size;};
    const appCombo=createSettingsCombobox(search,
      ()=>Array.from(rows.values(),row=>({value:row.firstElementChild.textContent,label:row.firstElementChild.textContent})),
      value=>{search.value=value;filter();},true);
    const values=snapshot=>{
      if(!Array.isArray(snapshot.targets)||snapshot.targets.some(t=>typeof t.id!=='string'||typeof t.name!=='string'||!['always','ask','never'].includes(t.rule)))throw new Error('unsupported');
      return Object.fromEntries(snapshot.targets.map(t=>[t.id,t.rule]));
    };
    const renderMicrophone=microphone=>{
      if(!micSection||!micSelect)return;
      if(!microphone||typeof microphone!=='object'||!Array.isArray(microphone.inputs)){micSection.hidden=true;return;}
      const selected=typeof microphone.selectedID==='string'?microphone.selectedID:'';
      const defaultLabel=typeof microphone.defaultLabel==='string'&&microphone.defaultLabel?microphone.defaultLabel:platformText(tr('settings.recording_default_mic_mac','По умолчанию macOS'),tr('settings.recording_default_mic_win','По умолчанию Windows'));
      const items=[{id:'',name:defaultLabel},...microphone.inputs.filter(item=>item&&typeof item.id==='string'&&typeof item.name==='string')];
      if(selected&&!items.some(item=>item.id===selected))items.push({id:selected,name:tr('settings.recording_mic_unavailable','Выбранный микрофон недоступен')});
      const signature=items.map(item=>`${item.id}\u0000${item.name}`).join('\u0001');
      if(micSelect.dataset.optionsSignature!==signature){
        micSelect.replaceChildren(...items.map(item=>{const option=document.createElement('option');option.value=item.id;option.textContent=item.name;return option;}));
        micSelect.dataset.optionsSignature=signature;
      }
      micSelect.value=selected;
      micSelect.disabled=microphone.disabled===true;
      micSelect.dispatchEvent(new Event('settings:sync'));
      if(micStatus)micStatus.textContent=typeof microphone.status==='string'&&microphone.status?microphone.status:tr('settings.recording_mic_status_default','Используется при ручной и автоматической записи.');
      if(micNote){const note=typeof microphone.note==='string'?microphone.note.trim():'';micNote.dataset.tone='warning';micNote.textContent=note;micNote.hidden=!note;}
      micSection.hidden=false;
    };
    const renderLocalCache=localCache=>{
      if(!cacheSection)return;
      if(!localCache||typeof localCache!=='object'){cacheSection.hidden=true;return;}
      const summary=typeof localCache.summary==='string'?localCache.summary.trim():'';
      const freeSpace=typeof localCache.freeSpace==='string'?localCache.freeSpace.trim():'';
      const warning=typeof localCache.warning==='string'?localCache.warning.trim():'';
      if(cacheSummary)cacheSummary.textContent=summary||tr('settings.recording_local_cache_default','Временные аудиокопии хранятся локально до подтверждения сервером.');
      if(cacheFree){cacheFree.textContent=freeSpace;cacheFree.hidden=!freeSpace;}
      if(cacheWarning){cacheWarning.textContent=warning;cacheWarning.hidden=!warning;}
      if(cacheOpen)cacheOpen.hidden=localCache.canOpenManager!==true;
      cacheSection.hidden=false;
    };
    const render=snapshot=>{
      targets=snapshot.targets;
      for(const [id,row] of rows)if(!targets.some(t=>t.id===id)){row.remove();rows.delete(id);}
      for(const [index,target] of targets.entries()){
        let row=rows.get(target.id);
        if(!row){row=document.createElement('label');row.className='settings-control-row';const name=document.createElement('span');name.className='settings-control-row__title';const select=root.querySelector('[data-recording-settings-select]').content.firstElementChild.cloneNode(true);select.dataset.recordingTarget=target.id;select.setAttribute('aria-describedby',status.id);row.append(name,select);rows.set(target.id,row);}
        if(list.children[index]!==row)list.insertBefore(row,list.children[index]||null);
        row.dataset.rule=target.rule;
        const appTitle=row.firstElementChild;appTitle.textContent=target.name;appTitle.dataset.appInitial=([...target.name.trim()][0]||'•').toUpperCase();
        const select=row.querySelector('select');select.setAttribute('aria-label',tr('settings.autorecord_aria','Автозапись: {name}',{name:target.name}));select.value=target.rule;
      }
      renderMicrophone(snapshot.microphone);
      renderLocalCache(snapshot.localCache);
      const rules=new Set(targets.map(t=>t.rule));all.value=rules.size===1?targets[0].rule:'';all.disabled=!targets.length;controls.hidden=false;filter();appCombo.sync();initSettingsComboboxes();
      micSelect?.dispatchEvent(new Event('settings:sync'));
    };
    const controller=nativeSettingsQueue(root,'grafRecordingSettings',()=>recordingSettingsNonce,values,render,status,retry);
    search.addEventListener('input',filter);
    root.addEventListener('change',event=>{if(event.target===all)controller.edit(Object.fromEntries(targets.map(t=>[t.id,all.value])));else if(event.target.dataset.recordingTarget)controller.edit({[event.target.dataset.recordingTarget]:event.target.value});});
    let micSavedTimer=null;
    micSelect?.addEventListener('change',async()=>{
      if(micSavedTimer){window.clearTimeout(micSavedTimer);micSavedTimer=null;}
      const res=await controller.action('setMicrophone',{microphoneID:micSelect.value});
      if(!micNote)return;
      if(!res.ok&&res.message){
        micNote.dataset.tone='warning';
        micNote.textContent=res.message;
        micNote.hidden=false;
      }else if(res.ok&&micNote.hidden){
        micNote.dataset.tone='ok';
        micNote.textContent=tr('settings.recording_mic_saved','Микрофон сохранен.');
        micNote.hidden=false;
        micSavedTimer=window.setTimeout(()=>{if(micNote.dataset.tone==='ok'){micNote.textContent='';micNote.hidden=true;}},2200);
      }
    });
    cacheOpen?.addEventListener('click',()=>{void controller.action('openLocalCache');});
    root.addEventListener('graf:recording-settings-refresh',controller.load);controller.load();
  };
  window.GRAFRecordingSettings={connect(nonce){recordingSettingsNonce=nonce;initRecordingSettings();this.refresh();},refresh(){document.querySelector('[data-recording-settings]')?.dispatchEvent(new Event('graf:recording-settings-refresh'));}};

  let hotkeySettingsNonce = null;
  const initHotkeySettings = () => {
    const tr = (key, fallback, vars) => (globalThis.window?.grafT ? globalThis.window.grafT(key, vars || null, fallback) : (vars ? fallback.replace(/\{(\w+)\}/g, (_, k) => String(vars[k] ?? "")) : fallback));
    const root=document.querySelector('[data-hotkey-settings]');if(!root||root.dataset.ready==='true')return;
    root.dataset.ready='true';
    const recordBtn=root.querySelector('[data-hotkey-record]');
    const capsEl=root.querySelector('[data-hotkey-caps]');
    const hintEl=root.querySelector('[data-hotkey-hint]');
    const resetBtn=root.querySelector('[data-hotkey-reset]');
    const toggleBtn=root.querySelector('[data-hotkey-toggle]');
    const feedback=root.querySelector('[data-hotkey-feedback]');
    const messageEl=root.querySelector('[data-hotkey-message]');
    let capturing=false;let current=null;let busy=false;
    const isModifierCode=code=>/^(Control|Alt|Shift|Meta)(Left|Right)$/.test(code)||code==='CapsLock';
    const post=async(action='read',extra={})=>{
      const handler=window.webkit?.messageHandlers?.grafHotkeySettings;
      if(!handler||!hotkeySettingsNonce)throw new Error('unavailable');
      return await handler.postMessage({version:1,nonce:hotkeySettingsNonce,action,...extra});
    };
    const renderCaps=(list,disabled=false)=>{
      capsEl.replaceChildren();
      if(disabled||!Array.isArray(list)||!list.length){
        const span=document.createElement('span');span.className='hotkey-recorder__empty';span.textContent=tr('hotkey.unassigned','Не назначено');capsEl.append(span);return;
      }
      for(const cap of list){const kbd=document.createElement('kbd');kbd.className='hotkey-cap';kbd.textContent=cap;capsEl.append(kbd);}
    };
    const render=(snapshot,{persist=true}={})=>{
      if(!snapshot||snapshot.version!==1)return;
      if(persist&&!snapshot.rejected)current=snapshot;
      root.hidden=false;
      const isDisabled=snapshot.mode==='disabled';
      renderCaps(snapshot.keyCaps,isDisabled);
      capsEl.hidden=capturing;hintEl.hidden=!capturing;
      recordBtn.classList.toggle('is-capturing',capturing);
      recordBtn.classList.toggle('has-conflict',snapshot.conflict===true&&!capturing);
      recordBtn.setAttribute('aria-pressed',capturing?'true':'false');
      resetBtn.hidden=snapshot.mode==='default';
      toggleBtn.textContent=isDisabled?tr('hotkey.enable','Включить'):tr('hotkey.disable','Выключить');
      const tone=['ok','info','warning','error','muted'].includes(snapshot.tone)?snapshot.tone:'ok';
      const isAlert=tone==='error'||tone==='warning';
      feedback.dataset.tone=tone;
      feedback.setAttribute('role',isAlert?'alert':'status');
      feedback.setAttribute('aria-live',isAlert?'assertive':'polite');
      messageEl.textContent=snapshot.message||'';
      feedback.hidden=!snapshot.message;
    };
    const showActionError=msg=>{
      if(current)render({...current,tone:'error',conflict:true,message:msg},{persist:false});
    };
    const setCapturing=async next=>{
      if(capturing===next)return;
      capturing=next;
      if(current)render(current,{persist:false});
      try{await post('suspend',{active:next});}catch(_){}
      if(next)recordBtn.focus();
    };
    const load=async()=>{
      try{const snapshot=await post('read');render(snapshot);}catch(_){root.hidden=true;}
    };
    recordBtn.addEventListener('click',()=>{if(!busy)void setCapturing(!capturing);});
    recordBtn.addEventListener('blur',()=>{if(capturing)void setCapturing(false);});
    recordBtn.addEventListener('keydown',async event=>{
      if(!capturing){
        if(event.key==='Enter'||event.key===' '){event.preventDefault();await setCapturing(true);}
        return;
      }
      event.preventDefault();event.stopPropagation();
      if(event.code==='Escape'){await setCapturing(false);return;}
      if(isModifierCode(event.code))return;
      busy=true;
      let snapshot=null;
      try{
        snapshot=await post('set',{code:event.code,ctrl:event.ctrlKey,alt:event.altKey,shift:event.shiftKey,meta:event.metaKey});
        capturing=false;
        let resumed=null;
        try{resumed=await post('suspend',{active:false});}catch(_){}
        render(snapshot.rejected?snapshot:(resumed||snapshot),{persist:!snapshot.rejected});
      }catch(_){
        capturing=false;
        try{await post('suspend',{active:false});}catch(_){}
        showActionError(tr('hotkey.save_failed','Не удалось сохранить сочетание. Повторите попытку.'));
      }finally{busy=false;}
    });
    resetBtn.addEventListener('click',async()=>{
      if(busy)return;busy=true;
      try{
        capturing=false;
        try{await post('suspend',{active:false});}catch(_){}
        render(await post('reset'));
      }catch(_){
        showActionError(tr('hotkey.reset_failed','Не удалось сбросить сочетание. Повторите попытку.'));
      }finally{busy=false;}
    });
    toggleBtn.addEventListener('click',async()=>{
      if(busy||!current)return;busy=true;
      try{
        capturing=false;
        try{await post('suspend',{active:false});}catch(_){}
        render(await post(current.mode==='disabled'?'reset':'disable'));
      }catch(_){
        showActionError(tr('hotkey.toggle_failed','Не удалось изменить состояние клавиши. Повторите попытку.'));
      }finally{busy=false;}
    });
    root.addEventListener('graf:hotkey-settings-refresh',load);
    load();
  };
  window.GRAFHotkeySettings={connect(nonce){hotkeySettingsNonce=nonce;initHotkeySettings();this.refresh();},refresh(){document.querySelector('[data-hotkey-settings]')?.dispatchEvent(new Event('graf:hotkey-settings-refresh'));}};

  let notificationSettingsNonce = null;
  const initLocalNotificationSettings = () => {
    const tr = (key, fallback, vars) => (globalThis.window?.grafT ? globalThis.window.grafT(key, vars || null, fallback) : (vars ? fallback.replace(/\{(\w+)\}/g, (_, k) => String(vars[k] ?? "")) : fallback));
    const root=document.querySelector('[data-local-notification-settings]');if(!root||root.dataset.ready==='true')return;
    root.dataset.ready='true';
    const controls=root.querySelector('[data-local-notification-controls]'),status=root.querySelector('[data-local-notification-status]');
    const retry=root.querySelector('[data-local-notification-retry]'),reload=root.querySelector('[data-local-notification-reload]');
    const fields=[...controls.querySelectorAll('[data-local-notification-field]')];
    const preferenceKeys=['reminders','offsetMinutes','showTitles','showShortRecordings','showSummaryReady','sound','quiet'];
    const values=snapshot=>{
      const prefs=snapshot?.preferences;
      if(snapshot?.version!==2||!prefs||Object.keys(prefs).length!==7||Object.keys(prefs).some(key=>!preferenceKeys.includes(key))||
        !['reminders','showTitles','showShortRecordings','showSummaryReady','sound','quiet'].every(key=>typeof prefs[key]==='boolean')||![0,1,5].includes(prefs.offsetMinutes)||
        typeof snapshot.canEdit!=='boolean'||typeof snapshot.message!=='string'||
        Object.keys(snapshot).some(key=>!['version','preferences','canEdit','message','error'].includes(key))||
        ('error' in snapshot&&(typeof snapshot.error!=='string'||!snapshot.error)))throw new Error('unsupported');
      return prefs;
    };
    const renderAvailability=snapshot=>{
      controls.disabled=!snapshot.canEdit;reload.hidden=snapshot.canEdit;initSettingsComboboxes();
    };
    const render=snapshot=>{
      for(const input of fields){const field=input.dataset.localNotificationField;if(input.type==='checkbox')input.checked=snapshot.preferences[field];else input.value=String(snapshot.preferences[field]);input.disabled=field==='offsetMinutes'&&!snapshot.preferences.reminders;}
      renderAvailability(snapshot);
    };
    // This document has one v2 transport and the shared autosave draft queue.
    let queue=null,snapshot=null,loading=null,refreshPending=false,identity=notificationSettingsNonce,generation=0,serial=Promise.resolve();
    const renderRemote=response=>{
      // Edits may arrive while read/preview waits. Only the draft queue owns
      // their displayed values and save status until they are confirmed.
      if(queue?.pending()){renderAvailability(response);return false;}
      // Both read and preview carry confirmed preferences. Keep the queue's
      // baseline aligned with what is displayed, without creating an edit.
      queue?.refresh(values(response));
      render(response);return true;
    };
    status.id||='grafNotificationSettings-status';
    fields.forEach(input=>input.setAttribute('aria-describedby',[input.getAttribute('aria-describedby'),status.id].filter(Boolean).join(' ')));
    const current=(owner,epoch)=>root.isConnected&&owner===notificationSettingsNonce&&epoch===generation;
    const disconnect=()=>{generation++;queue?.dispose();queue=null;snapshot=null;loading=null;refreshPending=false;serial=Promise.resolve();};
    const post=(action='read',patch={})=>{
      const owner=notificationSettingsNonce,epoch=generation;
      const operation=serial.then(async()=>{
        const bridge=window.webkit?.messageHandlers?.grafNotificationSettings;
        if(!owner||!bridge||!current(owner,epoch))throw new Error('scope');
        if(action!=='read'&&snapshot?.canEdit!==true)throw new Error('unavailable');
        let timer;
        try{
          const response=await Promise.race([bridge.postMessage({version:2,nonce:owner,action,...patch}),
            new Promise((_,reject)=>timer=setTimeout(()=>reject(new Error('timeout')),15000))]);
          if(!current(owner,epoch))throw new Error('scope');
          values(response);snapshot=response;return response;
        }finally{clearTimeout(timer);}
      });
      serial=operation.catch(()=>{});return operation;
    };
    const load=async()=>{
      if(identity!==notificationSettingsNonce){disconnect();identity=notificationSettingsNonce;}
      if(loading){refreshPending=true;return loading;}
      if(queue?.pending()){if(await queue.flush())return load();return;}
      const editingScope=(typeof root.closest==='function'&&root.closest('.settings-page'))||root;
      const editing=editingScope.querySelector('input[role="combobox"][aria-expanded="true"]:focus');
      if(editing){editing.addEventListener('blur',load,{once:true});return;}
      const owner=notificationSettingsNonce,epoch=generation;
      loading=(async()=>{
        try{
          const response=await post();
          if(!window.GRAFSettings)throw new Error('unavailable');
          if(!queue)queue=window.GRAFSettings.create(`native:grafNotificationSettings:${owner}`,{
            initial:values(response),valid:()=>current(owner,epoch)&&snapshot?.canEdit===true,
            render(state,message,draft){
              if(!current(owner,epoch))return;
              render({...snapshot,preferences:draft});root.dataset.state=state;
              status.textContent=message;retry.hidden=!['error','conflict'].includes(state);
              retry.textContent=state==='conflict'?tr('autosave.apply_mine','Применить мой выбор'):tr('common.retry','Повторить');
              window.GRAFSettings.offerRemote(status,queue,state);
            },
            async save(changes){
              let result;
              for(const [field,value] of Object.entries(changes)){
                if(!current(owner,epoch)||!snapshot?.canEdit||!preferenceKeys.includes(field))throw new Error('scope');
                result=await post('set',{field,value});
                if(result.error||!result.canEdit)throw new Error('unavailable');
              }
              if(!result||!current(owner,epoch))throw new Error('scope');
              const scope=window.GRAFSettings.headers();
              return {saved:true,actor:scope['X-Graf-Expected-Actor'],workspace:scope['X-Graf-Expected-Workspace'],values:values(result)};
            },
            async load(){
              if(!current(owner,epoch))throw new Error('scope');
              const result=await post();if(result.error||!result.canEdit)throw new Error('unavailable');return {values:values(result)};
            }
          });
          if(!renderRemote(response))return;
          status.textContent=response.error||response.message||(!response.canEdit?tr('settings.notifications_unavailable','Настройки недоступны. Обновите окно настроек после входа в GRAF.'):'');
          retry.hidden=!response.error;
        }catch(_){if(current(owner,epoch)){controls.disabled=true;initSettingsComboboxes();status.textContent=platformText(tr('settings.notifications_load_failed_mac','Не удалось загрузить настройки этого Mac. Обновите окно настроек или повторите попытку.'), tr('settings.notifications_load_failed_pc','Не удалось загрузить настройки этого компьютера. Обновите окно настроек или повторите попытку.'));retry.hidden=false;}}
        finally{if(current(owner,epoch)){loading=null;if(refreshPending){refreshPending=false;void load();}}}
      })();return loading;
    };
    const preview=async()=>{
      const owner=notificationSettingsNonce,epoch=generation;
      if(queue?.pending()&&!await queue.flush())return;
      if(!current(owner,epoch)||!snapshot?.canEdit)return;
      try{const result=await post('test');if(renderRemote(result))status.textContent=result.error||result.message;}
      catch(_){if(current(owner,epoch))status.textContent=tr('settings.notifications_test_failed','Не удалось показать проверочное уведомление. Повторите попытку.');}
    };
    retry.addEventListener('click',()=>queue?.pending()?queue.retry(root.dataset.state==='conflict'):load());
    root.addEventListener('change',event=>{const input=event.target,field=input.dataset.localNotificationField;if(fields.includes(input)&&snapshot?.canEdit)queue?.edit({[field]:input.type==='checkbox'?input.checked:Number(input.value)});});
    controls.querySelectorAll('[data-local-notification-action="test"]').forEach(button=>button.addEventListener('click',preview));
    root.addEventListener('graf:notification-settings-refresh',load);
    root.addEventListener('graf:notification-settings-disconnect',()=>{disconnect();controls.disabled=true;fields.forEach(input=>{if(input.type==='checkbox')input.checked=false;else input.value='';settingsCombos.get(input)?.close();});initSettingsComboboxes();status.textContent=tr('settings.account_changed_reload','Аккаунт изменился. Обновите страницу настроек.');reload.hidden=false;retry.hidden=true;});
    window.addEventListener('focus',()=>{if(root.isConnected)load();});load();
  };
  window.GRAFNotificationSettings={connect(nonce){notificationSettingsNonce=nonce;initLocalNotificationSettings();this.refresh();},refresh(){document.querySelector('[data-local-notification-settings]')?.dispatchEvent(new Event('graf:notification-settings-refresh'));},disconnect(){notificationSettingsNonce=null;document.querySelector('[data-local-notification-settings]')?.dispatchEvent(new Event('graf:notification-settings-disconnect'));}};

  const initSettingsFormState = () => window.GRAFSettings?.init();

  const initAccountPreferences = () => {
    document.querySelectorAll("[data-account-preferences]").forEach((form) => {
      if (form.dataset.accountPreferencesReady === "true") return;
      form.dataset.accountPreferencesReady = "true";
      const timezoneSelect = form.querySelector("[data-timezone-select]");
      const preview = form.querySelector("[data-timezone-preview]");
      const updateTimezonePreview = () => {
        if (!timezoneSelect || !preview) return;
        preview.hidden = false;
        preview.textContent = tr("settings.timezone_now", "Сейчас: {time}", {
          time: window.GRAFTime.format(new Date(), { timeZone: timezoneSelect.value, showZone: true }),
        });
      };
      timezoneSelect?.addEventListener("change", updateTimezonePreview);
      updateTimezonePreview();

    });
  };

  const initSettingsConfirmations = () => {
    document.querySelectorAll("[data-session-confirmation]").forEach((panel) => {
      if (panel.dataset.confirmReady === "true") return;
      panel.dataset.confirmReady = "true";
      const cancel = () => {
        const target = document.getElementById(panel.dataset.returnFocus) || document.getElementById("account-sessions-title");
        panel.remove();
        target?.focus();
      };
      panel.querySelector("[data-session-cancel]")?.addEventListener("click", (event) => {
        if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
        event.preventDefault();
        cancel();
      });
      panel.addEventListener("keydown", (event) => {
        if (event.key !== "Escape") return;
        event.preventDefault();
        event.stopPropagation();
        cancel();
      });
    });
    document.querySelectorAll("[data-confirm]").forEach((button) => {
      if (button.dataset.confirmReady === "true") return;
      button.dataset.confirmReady = "true";
      button.addEventListener("click", async (event) => {
        // The re-dispatched click below already has the answer.
        if (button.dataset.confirmAnswered === "true") {
          delete button.dataset.confirmAnswered;
          return;
        }
        event.preventDefault();
        const confirmed = await askToConfirm({
          title: button.dataset.confirm || tr("confirm.default_title_q", "Подтвердить действие?"),
          message: button.dataset.confirmDetail || "",
          confirmLabel: button.dataset.confirmLabel || tr("common.confirm", "Подтвердить"),
          tone: button.dataset.confirmTone || "default"
        });
        if (!confirmed || !button.isConnected) return;
        if (button.form && button.type === "submit") {
          button.form.requestSubmit(button);
          return;
        }
        button.dataset.confirmAnswered = "true";
        button.click();
      });
    });
  };

