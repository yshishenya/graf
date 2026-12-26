// Run with NODE_PATH pointing at the existing Playwright installation.
const { chromium, webkit } = require('playwright');
const assert = require('node:assert/strict');
const path = require('node:path');
const assets = path.join(__dirname, '../../src/twobrain_rec_server/cabinet/static/cabinet');
(async () => {
  const browser = await (process.env.GRAF_BROWSER === 'webkit' ? webkit : chromium).launch({ headless: true });
  try {
    const page = await browser.newPage({ timezoneId: 'Asia/Yekaterinburg' });
    const errors = [];
    page.on('pageerror', (error) => errors.push(error.message));
    await page.route('https://synthetic.invalid/**', (route) => route.fulfill({ contentType: 'text/html', body: '<html><body></body></html>' }));
    await page.goto('https://synthetic.invalid/meetings');
    await page.setContent(`<meta name="graf-timezone" content="Asia/Yekaterinburg"><meta name="graf-time-reload" content="false">
      <input id="meeting-search"><select id="meeting-access"><option value="">Все</option><option value="owner">Мои</option><option value="team">Команда</option></select>
      <select id="meeting-status"><option value="">Все</option><option value="ready">Готовые</option></select>
      <select id="meeting-sort">${['started_desc','started_asc','updated_desc','updated_asc','duration_desc','duration_asc','title_asc'].map(s=>`<option>${s}</option>`).join('')}</select>
      <div id="meeting-list-region"><div data-meeting-result-count>Найдено: 2</div><div data-meeting-result-complete="true"><section data-meeting-list><ol class="meeting-list">
      <li data-meeting-row data-meeting-id="server-a" data-sort-title="Альфа" data-sort-started="2026-09-05T20:30:00Z" data-sort-updated="2026-09-06T10:00:00Z" data-sort-duration="120">Альфа</li>
      <li data-meeting-row data-meeting-id="server-z" data-sort-title="Январь" data-sort-started="2026-09-05T22:30:00Z" data-sort-updated="2026-09-06T09:00:00Z" data-sort-duration="30">Январь</li>
      </ol></section></div></div>`);
    await page.addScriptTag({ path: path.join(assets, 'user-time.js') });
    await page.addScriptTag({ path: path.join(assets, 'cabinet.js') });
    const local = { id:'local-b', title:'Бета', startedAt:'2026-09-05T21:30:00Z', durationSeconds:60, status:'Ожидает отправки', canSave:true, canDelete:true, uploadComplete:false };
    const order = () => page.locator('[data-meeting-row]').evaluateAll(rows=>rows.map(row=>row.dataset.meetingId || row.dataset.grafLocalRecordingId));
    const update = (rows = [local]) => page.evaluate(rows=>window.GRAFLocalRecordings.update(rows),rows);
    const expected = {
      started_desc:['server-z','local-b','server-a'], started_asc:['server-a','local-b','server-z'],
      updated_desc:['server-a','server-z','local-b'], updated_asc:['server-z','server-a','local-b'],
      duration_desc:['server-a','local-b','server-z'], duration_asc:['server-z','local-b','server-a'],
      title_asc:['server-a','local-b','server-z'],
    };
    for (const [sort, ids] of Object.entries(expected)) {
      await page.selectOption('#meeting-sort',sort);
      await update();
      assert.deepEqual(await order(),ids,sort);
      await update();
      assert.deepEqual(await order(),ids,`${sort} stable update`);
    }
    // Missing/invalid native metadata is unknown, not a measured zero.
    const zero = {...local, id:'local-0', title:'Нулевая', durationSeconds:0};
    const localIds = () => page.locator('[data-graf-local-recording-row]').evaluateAll(rows => rows.map(row => row.dataset.grafLocalRecordingId));
    const unknownRow = page.locator('[data-graf-local-recording-id="local-u"][data-graf-local-recording-row]');
    for (const value of [undefined, null, false, -1, '60', NaN, Infinity]) {
      const unknown = {...local, id:'local-u', title:'Неизмерено', showsPartialDuration:true, sessionDurationSeconds:120};
      delete unknown.durationSeconds;
      delete unknown.startedAt;
      if (value !== undefined) unknown.durationSeconds = value;
      await update([unknown, local, zero]);
      assert.equal(await unknownRow.locator('.meeting-duration').textContent(), 'Длительность неизвестна', `unknown duration: ${value}`);
      assert.equal(await unknownRow.getAttribute('data-sort-duration'), '', 'unknown sort key is absent, not zero');
      assert.equal(await page.locator('[data-graf-local-recording-id="local-0"] .meeting-duration').textContent(), '0 с', 'measured zero stays known');
      for (const [sort, ids] of [
        ['duration_asc', ['local-0','server-z','local-b','server-a','local-u']],
        ['duration_desc', ['server-a','local-b','server-z','local-0','local-u']],
      ]) {
        await page.locator('#meeting-sort').selectOption(sort);
        await update([unknown, zero, local]);
        assert.deepEqual(await order(), ids, `${sort}: unknown last (${value})`);
      }
      await page.getByRole('textbox').fill('0 с'); await update([unknown, local, zero]);
      assert.deepEqual(await localIds(), ['local-0'], 'unknown is not searchable as zero');
      await page.getByRole('textbox').fill('1 мин'); await update([unknown, local, zero]);
      assert.deepEqual(await localIds(), ['local-b'], 'invalid numeric string is not a measured minute');
      await page.getByRole('textbox').fill('Неизмерено'); await update([unknown, local, zero]);
      assert.deepEqual(await localIds(), ['local-u'], 'unknown row remains searchable by its title');
      await page.getByRole('textbox').fill('');
    }
    await update([{...local, durationSeconds:30, sessionDurationSeconds:120, showsPartialDuration:true}]);
    assert.equal(await page.locator('[data-graf-local-recording-row] .meeting-duration').textContent(), 'Сохранено 30 с из 2 мин', 'known Mac partial duration is unchanged');
    await update([{...local, durationSeconds:1440, sessionDurationSeconds:1440, showsPartialDuration:true}]);
    assert.equal(await page.locator('[data-graf-local-recording-row] .meeting-duration').textContent(), '24 мин', 'matching rounded durations avoid redundant partial copy');
    await update([{...local, showsPartialDuration:true}]);
    assert.equal(await page.locator('[data-graf-local-recording-row] .meeting-duration').textContent(), '1 мин', 'partial label needs both measured lengths');
    await update([{...local, durationSeconds:undefined}]);
    assert.equal(await page.locator('[data-graf-local-recording-row] .meeting-duration').textContent(), 'Длительность неизвестна', 'same-id refresh revokes the old duration');
    await page.locator('#meeting-sort').selectOption('title_asc'); await update();
    assert.equal(await page.locator('[data-graf-local-recording-row] .meeting-duration').textContent(), '1 мин', 'known duration restores on refresh');
    assert.equal(await page.locator('[data-graf-local-recording-row] time').textContent(),'06.09.2026, 02:30');
    assert.equal(await page.locator('[data-graf-local-recording-row] time').getAttribute('datetime'),local.startedAt);
    assert.equal(await page.locator('[data-graf-local-recording-row] [data-graf-local-recording-action="save"]').getAttribute('aria-describedby'),'graf-local-time-local-b');
    await page.fill('#meeting-search','06.09.2026'); await update();
    assert.equal(await page.locator('[data-graf-local-recording-row]').count(),1);
    await page.fill('#meeting-search','05.09.2026'); await update();
    assert.equal(await page.locator('[data-graf-local-recording-row]').count(),0);
    assert.equal(await page.locator('[data-meeting-result-count]').textContent(),'Найдено: 2');
    await page.fill('#meeting-search','');
    await page.selectOption('#meeting-access','team'); await update();
    assert.equal(await page.locator('[data-graf-local-recording-row]').count(),0);
    await page.selectOption('#meeting-access','owner'); await update();
    assert.equal(await page.locator('[data-graf-local-recording-row]').count(),1);
    await page.selectOption('#meeting-status','ready'); await update();
    assert.equal(await page.locator('[data-graf-local-recording-row]').count(),0);
    await page.selectOption('#meeting-status','');
    await update([{...local, meetingId:'server-a',uploadComplete:true}]);
    assert.equal(await page.locator('[data-graf-local-recording-row]').count(),0);
    // An absent server row (deletion, filters or pagination) cannot resurrect a local alias.
    const retainedServerRow = await page.locator('[data-meeting-id="server-a"]').evaluate(row => { const html = row.outerHTML; row.remove(); return html; });
    await update([{...local, meetingId:'server-a',uploadComplete:true}]);
    assert.equal(await page.locator('[data-graf-local-recording-row]').count(),0);
    await update([{...local, meetingId:'not-on-this-page',uploadComplete:false}]);
    assert.equal(await page.locator('[data-graf-local-recording-row]').count(),0);
    await update([local]);
    assert.equal(await page.locator('[data-graf-local-recording-row] [data-meeting-select]').count(),1);
    await update([{...local, canDelete:false, canSave:false}]);
    assert.equal(await page.locator('[data-graf-local-recording-row] [data-meeting-select]').isDisabled(),true);
    assert.equal(await page.locator('[data-graf-local-recording-row] [data-graf-local-recording-action="save"]').count(),0);
    await update([{...local, canDelete:true, canSave:false}]);
    assert.equal(await page.locator('[data-graf-local-recording-row] [data-meeting-select]').isEnabled(),true);
    assert.equal(await page.locator('[data-graf-local-recording-row] [data-graf-local-recording-action="save"]').count(),0);
    await update([{...local, canDelete:false, canSave:true}]);
    assert.equal(await page.locator('[data-graf-local-recording-row] [data-meeting-select]').isDisabled(),true);
    assert.equal(await page.locator('[data-graf-local-recording-row] [data-graf-local-recording-action="save"]').count(),1);
    assert.equal(await page.locator('[data-graf-local-recording-row] button.meeting-title').count(),0);
    await page.locator("ol.meeting-list").evaluate((list, html) => list.insertAdjacentHTML("beforeend", html), retainedServerRow);
    // Equal instants are ordered by stable IDs regardless of incoming array order.
    await page.selectOption('#meeting-sort','started_asc');
    await update([{...local,id:'local-c'},{...local,id:'local-b',startedAt:'2026-09-06T00:30:00+03:00'}]);
    assert.deepEqual(await order(),['server-a','local-b','local-c','server-z']);
    // An HTML-fragment replacement re-applies the same local projection.
    await page.evaluate(()=>document.body.dispatchEvent(new CustomEvent('htmx:afterSwap',{detail:{target:document.querySelector('#meeting-list-region')}})));
    assert.deepEqual(await order(),['server-a','local-b','local-c','server-z']);
    await update([{...local,title:'Meeting - 2026-09-05 21:30'}]);
    assert.equal(await page.locator('[data-graf-local-recording-row] .meeting-title').textContent(),'Запись 06.09.2026, 02:30');
    // Native generated titles follow the selected display zone even if cookies are blocked.
    await page.evaluate(() => {
      document.querySelector('meta[name="graf-timezone"]').content = 'UTC';
      Object.defineProperty(document, 'cookie', {get: () => '', set: () => {}});
    });
    await page.addScriptTag({ path: path.join(assets, 'user-time.js') });
    await update([{...local,title:'Zoom — 06.09.2026, 02:30',generatedTitlePrefix:'Zoom — '}]);
    assert.equal(await page.locator('[data-graf-local-recording-row] .meeting-title').textContent(),'Zoom — 05.09.2026, 21:30 (UTC)');
    assert.equal(await page.locator('[data-graf-local-recording-row] time').textContent(),'05.09.2026, 21:30 (UTC)');
    // Selection and focus follow the local alias when its server row arrives.
    await page.evaluate(() => {
      document.body.insertAdjacentHTML('beforeend', '<h1 data-list-title tabindex="-1">Встречи</h1><div data-selection-toolbar><span data-selection-count></span><button data-selection-delete>Удалить выбранные</button></div><div id="delete-feedback-region"></div><div data-meeting-result-announcer></div><dialog data-delete-dialog data-title-one="Удаление" data-title-many="Удаление"><h2 data-delete-title></h2><p data-delete-count></p><p data-delete-error hidden></p><button data-delete-cancel>Отмена</button><button data-delete-confirm>Удалить</button></dialog>');
      for (const row of document.querySelectorAll('[data-meeting-id]')) row.insertAdjacentHTML('beforeend', '<input type="checkbox" data-meeting-select><button data-meeting-open>Открыть</button><span class="row-meta"></span>');
    });
    await update([local]);
    await page.locator('[data-graf-local-recording-row] [data-meeting-select]').check();
    await page.locator('[data-graf-local-recording-row] [data-graf-local-recording-action="save"]').focus();
    await update([{...local,meetingId:'server-a'}]);
    assert.equal(await page.locator('[data-meeting-id="server-a"] [data-meeting-select]').isChecked(),true);
    assert.equal(await page.locator('[data-meeting-id="server-a"] [data-meeting-open]').evaluate(node => node === document.activeElement),true);
    await page.evaluate(() => {
      window.GRAFRecordingDeletionBridgeVersion = 1;
      window.aliasDeletionMessages = [];
      window.webkit = {messageHandlers:{grafLocalRecording:{postMessage(message) {
        if (message.action !== 'deleteSelection') return;
        window.aliasDeletionMessages.push(message);
        window.GRAFLocalRecordings.deletionCompleted(message.requestId,{saved:true,accepted:0,pending:1,rejected:0});
      }}}};
    });
    await page.locator('[data-selection-delete]').click();
    await page.locator('[data-delete-confirm]').click();
    const aliasMessages = await page.evaluate(() => window.aliasDeletionMessages);
    assert.equal(aliasMessages.length,1,'handoff produces one bridge command');
    assert.deepEqual(aliasMessages[0].localIds,[]);
    assert.deepEqual(aliasMessages[0].meetingIds,['server-a']);
    await page.evaluate(() => { delete window.GRAFRecordingDeletionBridgeVersion; delete window.webkit; });
    const operation = {id:'synthetic-operation', target:{meeting:{_0:'server-a'}}, phase:'sending'};
    await page.evaluate(op => window.GRAFLocalRecordings.update([], [op]), operation);
    assert.equal(await page.locator('[data-meeting-id="server-a"] input').isDisabled(),true);
    // A background rejection refreshes the list through the real form submission path.
    await page.evaluate(() => {
      const form = document.createElement('form'); form.className = 'cabinet-list-controls';
      form.addEventListener('submit', event => {
        event.preventDefault(); window.rejectionRefreshCount = (window.rejectionRefreshCount || 0) + 1;
        const row = document.querySelector('[data-meeting-id="server-a"]');
        row.querySelectorAll('input,button').forEach(control => { control.disabled = false; });
        row.querySelector('.row-meta').textContent = 'Доступно';
      });
      document.body.append(form);
    });
    await page.evaluate(op => window.GRAFLocalRecordings.update([], [{...op,phase:'rejected'}]), operation);
    assert.equal(await page.evaluate(() => window.rejectionRefreshCount),1);
    assert.equal(await page.locator('[data-meeting-id="server-a"] input').isDisabled(),false);
    await page.evaluate(op => window.GRAFLocalRecordings.update([], [{...op,phase:'rejected'}]), operation);
    assert.equal(await page.evaluate(() => window.rejectionRefreshCount),1,'no refresh storm for unchanged rejection');
    await page.locator('form.cabinet-list-controls').evaluate(form => form.remove());
    // Multiple accepted deletions keep the visible count and selection coherent.
    const aliases = [local, {...local,id:'alias-a',meetingId:'server-a',uploadComplete:true}, {...local,id:'alias-z',meetingId:'server-z',uploadComplete:true}];
    await update(aliases);
    const staleRows = await page.locator('[data-meeting-id]').evaluateAll(rows => rows.map(row => row.outerHTML).join(''));
    for (const checkbox of await page.locator('[data-meeting-id] [data-meeting-select]').all()) await checkbox.check();
    assert.equal(await page.locator('[data-meeting-result-count]').textContent(),'Найдено: 3');
    assert.equal(await page.locator('[data-selection-count]').textContent(),'Выбрано: 2');
    const accepted = ['server-a','server-z'].map(id => ({id:`delete-${id}`,target:{meeting:{_0:id}},phase:'accepted'}));
    await page.evaluate(({rows,operations}) => window.GRAFLocalRecordings.update(rows,operations),{rows:aliases,operations:accepted});
    assert.deepEqual(await order(),['local-b']);
    assert.equal(await page.locator('[data-meeting-result-count]').textContent(),'Найдено: 1');
    assert.equal(await page.locator('[data-selection-count]').textContent(),'Выбрано: 0');
    assert.equal(await page.locator('[data-selection-toolbar]').isHidden(),true);
    await page.locator('ol.meeting-list').evaluate((list,html) => list.insertAdjacentHTML('beforeend',html),staleRows);
    await page.evaluate(() => document.body.dispatchEvent(new CustomEvent('htmx:afterSwap',{detail:{target:document.querySelector('#meeting-list-region')}})));
    assert.deepEqual(await order(),['local-b'],'stale HTML cannot resurrect accepted deletions before a native update');
    assert.equal(await page.locator('[data-meeting-result-count]').textContent(),'Найдено: 1');
    assert.equal(await page.locator('[data-selection-count]').textContent(),'Выбрано: 0');
    assert.equal(await page.locator('[data-selection-toolbar]').isHidden(),true);
    await page.evaluate(({rows,operations}) => window.GRAFLocalRecordings.update(rows,operations),{rows:aliases,operations:accepted});
    assert.deepEqual(await order(),['local-b'],'stale HTML and linked aliases cannot resurrect accepted deletions');
    assert.equal(await page.locator('[data-meeting-result-count]').textContent(),'Найдено: 1');
    assert.equal(await page.locator('[data-selection-count]').textContent(),'Выбрано: 0');
    assert.equal(await page.locator('[data-selection-toolbar]').isHidden(),true);
    await page.locator('[data-meeting-result-complete]').evaluate(node => { node.dataset.meetingResultComplete = 'false'; });
    await page.evaluate(({rows,operations}) => window.GRAFLocalRecordings.update(rows,operations),{rows:aliases,operations:accepted});
    assert.equal(await page.locator('[data-meeting-result-count]').textContent(),'Найдено: больше 1');
    await page.locator('[data-meeting-result-complete]').evaluate(node => { node.dataset.meetingResultComplete = 'true'; });
    // Native bulk keeps a frozen selection and reports accepted/pending/rejected separately.
    await update([local]);
    await page.locator('[data-graf-local-recording-row] [data-meeting-select]').check();
    await page.locator('[data-selection-delete]').click();
    await page.locator('[data-delete-confirm]').click();
    assert.match(await page.locator('[data-delete-error]').textContent(),/обновите приложение GRAF/);
    await page.locator('[data-delete-cancel]').click();
    await page.evaluate(() => {
      window.GRAFRecordingDeletionBridgeVersion = 1;
      window.webkit = {messageHandlers:{grafLocalRecording:{postMessage(message) {
        if (message.action !== 'deleteSelection') return;
        window.syntheticDeletionRequest = message;
        window.GRAFLocalRecordings.deletionCompleted(message.requestId,{saved:true,accepted:0,pending:1,rejected:0});
      }}}};
    });
    await page.locator('[data-selection-delete]').click();
    await page.locator('[data-delete-confirm]').click();
    assert.deepEqual(await page.evaluate(() => window.syntheticDeletionRequest.localIds),['local-b']);
    assert.equal(await page.locator('[data-delete-dialog]').evaluate(node => node.open),false);
    assert.match(await page.locator('#delete-feedback-region').textContent(),/Ожидают подтверждения: 1/);
    await page.evaluate(() => { window.GRAFDesktopPlatform = 'windows'; window.GRAFLocalRecordings.update([
      {id:'protected-unknown',title:'Запись',status:'Ожидает отправки',canSave:false,canSend:false,canDelete:false}
    ], [], false); });
    assert.equal(await page.locator('[data-graf-local-recording-row] time').textContent(), 'На этом компьютере', 'protected inventory has no recording date');
    assert.equal(await page.locator('[data-graf-local-recording-row] .meeting-duration').textContent(), 'Длительность неизвестна');
    assert.equal(await page.locator('[data-graf-local-recording-row] button').count(), 0, 'no unimplemented actions');
    await page.getByRole('textbox').fill('На этом компьютере');
    await page.evaluate(() => window.GRAFLocalRecordings.update([{id:'protected-unknown',title:'Запись'}]));
    assert.equal(await page.locator('[data-graf-local-recording-row]').count(), 1, 'search uses the displayed unknown-date label');
    await page.getByRole('textbox').fill('');
    for (const state of ['checking','unavailable',null,42,'unknown']) {
      await page.evaluate(state => window.GRAFLocalRecordings.update([], [], false, state), state);
      assert.match(await page.locator('[data-local-inventory-state]').textContent(), state === 'checking' ? /проверяются/ : /Не удалось/);
      assert.match(await page.locator('[data-meeting-result-count]').textContent(), /локальные записи/);
    }
    await page.evaluate(() => window.GRAFLocalRecordings.update([], [], false));
    assert.equal(await page.locator('[data-local-inventory-state]').count(), 0, 'existing Mac call defaults to ready');
    const serverMarkup = await page.locator('ol.meeting-list').innerHTML();
    await page.locator('ol.meeting-list').evaluate(list => { list.innerHTML = ''; list.insertAdjacentHTML('afterend', '<p class="empty-state">Записей пока нет.</p>'); });
    for (const state of ['ready', 'checking', 'unavailable', 'ready']) {
      await page.evaluate(state => window.GRAFLocalRecordings.update([{id:'synthetic-only',title:'Запись'}],[],false,state), state);
      assert.equal(await page.locator('.empty-state:visible').count(), 0, 'local rows never coexist with healthy empty state');
      await page.evaluate(state => window.GRAFLocalRecordings.update([],[],false,state), state);
      assert.equal(await page.locator('.empty-state:visible').count(), state === 'ready' ? 1 : 0, 'empty success only after complete ready');
    }
    await page.locator('ol.meeting-list').evaluate((list, markup) => { list.innerHTML = markup; }, serverMarkup);
    await page.evaluate(() => window.GRAFLocalRecordings.update([],[],false));
    await page.evaluate(() => { delete window.GRAFDesktopPlatform; });
    await page.evaluate(() => window.GRAFLocalRecordings.update([], [], true));
    assert.match(await page.locator('[data-local-account-recovery]').textContent(),/аккаунт не подтвержден/);
    await page.evaluate(() => window.GRAFLocalRecordings.update([], [], false));
    assert.equal(await page.locator('[data-local-account-recovery]').count(),0);
    // S44: per-item truth arrives before the late aggregate reply for the same bulk.
    for (const canAccess of [true, false]) {
      const bulk = await browser.newPage();
      try {
        bulk.on('pageerror', error => errors.push(error.message));
        await bulk.route('https://synthetic.invalid/**', route => route.fulfill({contentType:'text/html',body:'<html><body></body></html>'}));
        await bulk.goto('https://synthetic.invalid/desktop/meetings');
        const serverRow = (id, allowed = true) => `<li data-meeting-row data-meeting-id="${id}"><input type="checkbox" data-meeting-select ${allowed ? '' : 'disabled'}><button data-meeting-open ${allowed ? '' : 'disabled'}>Открыть</button><span class="row-meta">${allowed ? 'Доступно' : 'Нет доступа'}</span></li>`;
        const staleAccepted = serverRow('accepted');
        await bulk.setContent(`<form class="cabinet-list-controls"></form><h1 data-list-title tabindex="-1">Встречи</h1>
          <div id="meeting-list-region"><div data-meeting-result-count>Найдено: 2</div><div data-meeting-result-complete="true"><section data-meeting-list><ol class="meeting-list">${staleAccepted}${serverRow('rejected')}</ol></section></div></div>
          <div data-selection-toolbar hidden><span data-selection-count></span><button data-selection-delete>Удалить выбранные</button></div><div id="delete-feedback-region"></div><div data-meeting-result-announcer></div>
          <dialog data-delete-dialog data-title-one="Удаление" data-title-many="Удаление"><h2 data-delete-title></h2><p data-delete-count></p><p data-delete-error hidden></p><button data-delete-cancel>Отмена</button><button data-delete-confirm>Удалить</button></dialog>`);
        await bulk.evaluate(resultHTML => {
          window.GRAFRecordingDeletionBridgeVersion = 1;
          window.bulkMessages = []; window.bulkRefreshes = 0;
          window.webkit = {messageHandlers:{grafLocalRecording:{postMessage(message) {
            if (message.action === 'deleteSelection') window.bulkMessages.push(message);
          }}}};
          document.querySelector('form').addEventListener('submit', event => {
            event.preventDefault(); window.bulkRefreshes += 1;
            // A fresh server list response determines the rejected row's current rights.
            document.querySelector('ol').innerHTML = resultHTML;
            document.body.dispatchEvent(new CustomEvent('htmx:afterSwap', {detail:{target:document.querySelector('#meeting-list-region')}}));
          });
        }, serverRow('rejected', canAccess));
        await bulk.addScriptTag({path:path.join(assets,'user-time.js')});
        await bulk.addScriptTag({path:path.join(assets,'cabinet.js')});
        const alias = {...local,id:'accepted-local',meetingId:'accepted',uploadComplete:true};
        const operations = ['accepted','rejected'].map(id => ({id:`operation-${id}`,target:{meeting:{_0:id}},phase:'sending'}));
        const project = ops => bulk.evaluate(({alias,ops}) => window.GRAFLocalRecordings.update([alias],ops),{alias,ops});
        await project([]);
        for (const checkbox of await bulk.locator('[data-meeting-select]').all()) await checkbox.check();
        await bulk.locator('[data-selection-delete]').click();
        await bulk.locator('[data-delete-confirm]').click();
        const messages = await bulk.evaluate(() => window.bulkMessages);
        assert.equal(messages.length,1);
        assert.deepEqual(messages[0].meetingIds,['accepted','rejected']);
        assert.deepEqual(messages[0].localIds,[]);
        await project(operations);
        assert.equal(await bulk.locator('[data-meeting-select]:disabled').count(),2);
        const settled = operations.map(op => ({...op,phase:op.target.meeting._0}));
        await project(settled);
        assert.equal(await bulk.evaluate(() => window.bulkRefreshes),1,'rejection requests fresh rights');
        const assertResult = async () => {
          assert.equal(await bulk.locator('[data-meeting-id="accepted"], [data-graf-local-recording-row]').count(),0,'accepted and its local alias stay absent');
          assert.equal(await bulk.locator('[data-meeting-row]').count(),1);
          assert.equal(await bulk.locator('[data-meeting-id="rejected"] [data-meeting-select]').isEnabled(),canAccess);
          assert.equal(await bulk.locator('[data-meeting-id="rejected"] [data-meeting-open]').isEnabled(),canAccess);
          assert.equal(await bulk.locator('[data-meeting-result-count]').textContent(),'Найдено: 1');
          assert.equal(await bulk.locator('[data-selection-count]').textContent(),'Выбрано: 0');
          assert.equal(await bulk.locator('[data-selection-toolbar]').isHidden(),true);
          assert.equal(await bulk.evaluate(() => window.bulkMessages.length),1,'no second destructive command');
        };
        await assertResult();
        const result = {saved:true,accepted:1,pending:0,rejected:1};
        await bulk.evaluate(({id,result}) => window.GRAFLocalRecordings.deletionCompleted(id,result),{id:messages[0].requestId,result});
        await bulk.waitForFunction(() => !document.querySelector('[data-delete-dialog]').open);
        assert.match(await bulk.locator('#delete-feedback-region').textContent(),/Удалено из списка: 1\. Ожидают подтверждения: 0\. Отклонено: 1\./);
        await assertResult();
        await bulk.locator('ol').evaluate((list,html) => list.insertAdjacentHTML('beforeend',html),staleAccepted);
        await bulk.evaluate(() => document.body.dispatchEvent(new CustomEvent('htmx:afterSwap',{detail:{target:document.querySelector('#meeting-list-region')}})));
        await assertResult();
        await project(settled);
        await assertResult();
        const refreshes = await bulk.evaluate(() => window.bulkRefreshes);
        await bulk.evaluate(({id,result}) => window.GRAFLocalRecordings.deletionCompleted(id,result),{id:messages[0].requestId,result});
        await assertResult();
        assert.equal(await bulk.evaluate(() => window.bulkRefreshes),refreshes,'duplicate reply does not refresh or repeat deletion');
      } finally { await bulk.close(); }
    }
    console.log('S44 mixed native bulk: late and duplicate replies, accepted alias, current allowed/denied rights passed');
    // Viewport hints include local and linked aliases, never filtered/offscreen history.
    const visibility = await browser.newPage({viewport:{width:800,height:500}});
    await visibility.route('https://synthetic.invalid/**', route => route.fulfill({contentType:'text/html',body:'<html><body></body></html>'}));
    await visibility.goto('https://synthetic.invalid/desktop/meetings');
    await visibility.setContent(`<style>[data-meeting-row]{height:100px} body{margin:0}</style>
      <input id="meeting-search"><div id="meeting-list-region"><div data-meeting-list><ol class="meeting-list">
      <li data-meeting-row data-meeting-id="linked" data-sort-started="2026-09-06T00:00:00Z">Linked</li></ol></div></div>`);
    await visibility.evaluate(() => {
      window.GRAFRecordingDeletionBridgeVersion = 1; window.visibilityMessages = [];
      window.webkit = {messageHandlers:{grafLocalRecording:{postMessage(message) {
        if (message.action === 'visibleRecordings') window.visibilityMessages.push(message);
      }}}};
    });
    await visibility.addScriptTag({path:path.join(assets,'user-time.js')});
    await visibility.addScriptTag({path:path.join(assets,'cabinet.js')});
    await visibility.evaluate(local => window.GRAFLocalRecordings.update([
      {...local,id:'linked-local',meetingId:'linked',uploadComplete:true},
      ...Array.from({length:12},(_,n)=>({...local,id:`visible-${n}`})),
      {...local,id:'absent',meetingId:'not-on-page',uploadComplete:true},
    ]),local);
    await visibility.evaluate(() => document.body.dispatchEvent(new CustomEvent('htmx:afterSwap',
      {detail:{target:document.querySelector('#meeting-list-region')}})));
    await visibility.waitForFunction(() => window.visibilityMessages.at(-1)?.ids.includes('linked-local')
      && window.visibilityMessages.at(-1).ids.includes('visible-0') && !window.visibilityMessages.at(-1).ids.includes('absent'));
    const firstVisible = await visibility.evaluate(() => window.visibilityMessages.at(-1).ids);
    assert.ok(firstVisible.includes('linked-local'));
    assert.ok(firstVisible.includes('visible-0'));
    assert.ok(!firstVisible.includes('visible-9'));
    assert.ok(!firstVisible.includes('absent'));
    await visibility.locator('[data-graf-local-recording-row][data-graf-local-recording-id="visible-9"]').scrollIntoViewIfNeeded();
    await visibility.waitForFunction(() => window.visibilityMessages.at(-1).ids.includes('visible-9'));
    assert.ok(!(await visibility.evaluate(() => window.visibilityMessages.at(-1).ids)).includes('linked-local'));
    await visibility.fill('#meeting-search','does-not-match');
    await visibility.evaluate(() => window.GRAFLocalRecordings.update([]));
    await visibility.waitForFunction(() => window.visibilityMessages.at(-1).ids.length === 0);
    await visibility.setContent('<main data-meeting-id="00000000-0000-0000-0000-000000000262"></main>');
    await visibility.addScriptTag({path:path.join(assets,'user-time.js')});
    await visibility.addScriptTag({path:path.join(assets,'cabinet.js')});
    await visibility.evaluate(local => window.GRAFLocalRecordings.update([
      {...local,id:'detail-local',meetingId:'00000000-0000-0000-0000-000000000262'},
      {...local,id:'unrelated',meetingId:'00000000-0000-0000-0000-000000000263'},
    ]),local);
    await visibility.waitForFunction(() => window.visibilityMessages.at(-1).ids.includes('detail-local'));
    assert.deepEqual(await visibility.evaluate(() => window.visibilityMessages.at(-1).ids),['detail-local']);
    await visibility.setContent('<div data-meeting-list><ol class="meeting-list"></ol></div>');
    await visibility.addScriptTag({path:path.join(assets,'user-time.js')});
    await visibility.addScriptTag({path:path.join(assets,'cabinet.js')});
    await visibility.evaluate(local => {
      window.GRAFLocalRecordings.update(Array.from({length:120},(_,n)=>({...local,id:`bounded-${n}`})));
      document.querySelectorAll('[data-meeting-row]').forEach(row=>{row.style.height='2px';row.style.overflow='hidden'});
    },local);
    await visibility.waitForFunction(() => window.visibilityMessages.at(-1).ids.length === 100);
    const bounded = await visibility.evaluate(() => window.visibilityMessages.at(-1));
    assert.equal(bounded.version,1);
    assert.equal(new Set(bounded.ids).size,100);
    await visibility.close();
    // A completed manual upload is another view of the same meeting, not a permanent link.
    await page.reload();
    await page.setContent(`<meta name="csrf-token" content="synthetic-csrf">
      <div id="meeting-list-region"></div><div data-upload-activity-announcer></div>
      <dialog data-manual-upload-dialog data-upload-available="true">
      <form data-manual-upload-form><input type="file" data-manual-upload-file>
      <input data-manual-upload-title><input data-manual-upload-duration><input data-manual-upload-local-id>
      <input type="checkbox" data-manual-upload-archive checked><button data-manual-upload-submit>Загрузить</button></form></dialog>`);
    await page.evaluate(() => {
      window.XMLHttpRequest = class {
        upload = {}; status = 200;
        responseText = JSON.stringify({meeting:{meeting_id:'00000000-0000-0000-0000-000000000262'},workflow_started:true});
        open() {} setRequestHeader() {} getResponseHeader() { return ''; }
        send() { window.pendingSyntheticUpload = this; this.onload(); }
      };
    });
    await page.addScriptTag({path:path.join(assets,'cabinet.js')});
    const wav = Buffer.alloc(44 + 16000 * 2);
    wav.write('RIFF'); wav.writeUInt32LE(wav.length-8,4); wav.write('WAVEfmt ',8);
    wav.writeUInt32LE(16,16); wav.writeUInt16LE(1,20); wav.writeUInt16LE(1,22);
    wav.writeUInt32LE(16000,24); wav.writeUInt32LE(32000,28); wav.writeUInt16LE(2,32); wav.writeUInt16LE(16,34);
    wav.write('data',36); wav.writeUInt32LE(wav.length-44,40);
    await page.locator('[data-manual-upload-file]').setInputFiles({name:'F262.wav',mimeType:'audio/wav',buffer:wav});
    await page.waitForFunction(() => document.querySelector('[data-manual-upload-duration]').value === '1');
    await page.locator('[data-manual-upload-dialog]').evaluate(dialog => dialog.showModal());
    await page.locator('[data-manual-upload-submit]').click();
    assert.equal(await page.locator('[data-upload-activity-detail]').getAttribute('href'),'/meetings/00000000-0000-0000-0000-000000000262');
    await page.evaluate(() => window.GRAFLocalRecordings.update([], [{id:'manual-delete',phase:'accepted',target:{meeting:{_0:'00000000-0000-0000-0000-000000000262'}}}]));
    assert.equal(await page.locator('[data-upload-activity-row]').count(),0);
    assert.equal(await page.locator('[data-upload-activity-announcer]').textContent(),'');
    const buildLayoutMarkup = (theme) => `<meta name="graf-timezone" content="UTC"><meta name="graf-time-preferred" content="UTC"><meta name="graf-time-reload" content="false">
      <div class="app-shell desktop-embedded" data-theme="${theme}"><aside class="sidebar"></aside><main class="main cabinet-main"><div class="cabinet-workspace"><div id="meeting-list-region"><div data-meeting-result-count hidden></div><section class="card list-card cabinet-card" data-meeting-list><ol class="meeting-list">
        <li class="meeting-row cabinet-row" data-meeting-row data-meeting-id="srv-layout" data-sort-started="2026-09-07T10:00:00Z">
          <span class="row-leading"><label class="row-select-hit"><input class="row-check" type="checkbox" data-meeting-select></label><span class="row-icon"></span></span>
          <div class="meeting-content"><span class="meeting-heading"><a class="meeting-title" data-meeting-open href="/meetings/srv-layout"><span class="row-title">Server meeting</span></a><span class="meeting-duration muted">10 мин</span></span></div>
          <form class="row-delete-form" data-row-delete-form><button class="row-delete icon-button" type="button" data-row-delete></button></form>
          <span class="row-access-icon row-access-icon--private"></span><span class="meeting-date">07.09.2026, 10:00</span>
        </li>
      </ol></section></div></div></main></div>`;
    const layoutRows = [
      {
        id:'local-layout', title:'Yandex Telemost — 06.09.2026, 00:30', startedAt:'2026-09-06T00:30:00Z',
        durationSeconds:1440, sessionDurationSeconds:1440, showsPartialDuration:true,
        status:'Не удалось отправить', canSave:true, canSend:true, canDelete:true,
      },
      {
        id:'local-long-partial', title:'Длинная локальная встреча с частичным сохранением',
        durationSeconds:30, sessionDurationSeconds:120, showsPartialDuration:true,
        status:'Только на этом компьютере', canSave:true, canSend:false, canDelete:true,
      },
      {
        id:'local-send-only', title:'Локальная встреча для повторной отправки без сохранения',
        startedAt:'2026-09-05T10:00:00Z', durationSeconds:60,
        status:'Не удалось отправить', canSave:false, canSend:true, canDelete:false,
      },
    ];
    const measureRowLayout = async (targetPage, rowId) => targetPage.evaluate((id) => {
      const box = selector => {
        const el = document.querySelector(selector);
        if (!el) return null;
        const r = el.getBoundingClientRect();
        const style = getComputedStyle(el);
        return {
          left:r.left,right:r.right,top:r.top,bottom:r.bottom,width:r.width,height:r.height,
          visibility:style.visibility,opacity:style.opacity,display:style.display,
        };
      };
      const p = `[data-graf-local-recording-row][data-graf-local-recording-id="${id}"]`;
      return {
        row: box(p),
        leading: box(`${p} .row-leading`),
        selectHit: box(`${p} .row-select-hit`),
        content: box(`${p} .meeting-content`),
        srvTitle: box('[data-meeting-id="srv-layout"] .meeting-title'),
        localTitle: box(`${p} .meeting-title`),
        duration: box(`${p} .meeting-duration`),
        actions: box(`${p} .local-recording-actions`),
        save: box(`${p} [data-graf-local-recording-action="save"]`),
        send: box(`${p} [data-graf-local-recording-action="send"]`),
        delForm: box(`${p} .row-delete-form`),
        del: box(`${p} [data-row-delete]`),
        date: box(`${p} .meeting-date`),
        overflowX: document.documentElement.scrollWidth > document.documentElement.clientWidth,
      };
    }, rowId);
    for (const theme of ['dark', 'light']) {
      const layoutPage = await browser.newPage({viewport:{width:1000,height:600},timezoneId:'UTC'});
      layoutPage.on('pageerror', error => errors.push(error.message));
      try {
        await layoutPage.route('https://synthetic.invalid/**', route => route.fulfill({contentType:'text/html', body:'<html></html>'}));
        await layoutPage.goto('https://synthetic.invalid/meetings');
        await layoutPage.setContent(buildLayoutMarkup(theme));
        await layoutPage.evaluate((t) => { document.documentElement.dataset.theme = t; document.body.dataset.theme = t; }, theme);
        await layoutPage.addStyleTag({path:path.join(assets,'cabinet.css')});
        await layoutPage.addScriptTag({path:path.join(assets,'user-time.js')});
        await layoutPage.addScriptTag({path:path.join(assets,'cabinet.js')});
        await layoutPage.evaluate((rows) => window.GRAFLocalRecordings.update(rows), layoutRows);
        assert.equal(await layoutPage.locator('[data-graf-local-recording-id="local-send-only"] [data-graf-local-recording-action="send"]').getAttribute('aria-describedby'), 'graf-local-time-local-send-only', `${theme}: send-only keeps time aria-describedby`);
        const desktopBefore = await measureRowLayout(layoutPage, 'local-layout');
        assert.equal(desktopBefore.overflowX, false, `${theme}: desktop local row has no horizontal overflow`);
        assert.equal(Math.abs(desktopBefore.localTitle.left - desktopBefore.srvTitle.left) <= 1, true, `${theme}: local row title aligns with server row title`);
        assert.equal(desktopBefore.save.width > 60 && desktopBefore.send.width > 50, true, `${theme}: desktop local actions are full width`);
        assert.equal(desktopBefore.save.right < desktopBefore.send.left && desktopBefore.send.right < desktopBefore.date.left, true, `${theme}: desktop actions sit left of date`);
        assert.equal(desktopBefore.delForm.visibility, 'hidden', `${theme}: idle delete control stays hidden from accessibility and Shift+Tab`);
        await layoutPage.locator('[data-graf-local-recording-row][data-graf-local-recording-id="local-layout"]').hover();
        const desktopHovered = await measureRowLayout(layoutPage, 'local-layout');
        assert.equal(Math.abs(desktopHovered.save.left - desktopBefore.save.left) <= 1 && Math.abs(desktopHovered.send.left - desktopBefore.send.left) <= 1, true, `${theme}: desktop hover does not shift buttons`);
        assert.equal(desktopHovered.send.right < desktopHovered.del.left, true, `${theme}: desktop hover delete does not overlap Send button`);
        assert.equal(desktopHovered.delForm.visibility, 'visible', `${theme}: desktop hover reveals delete button`);
        await layoutPage.mouse.move(0, 0);
        await layoutPage.locator('[data-graf-local-recording-id="local-layout"] [data-meeting-select]').focus();
        const desktopFocused = await measureRowLayout(layoutPage, 'local-layout');
        assert.equal(desktopFocused.delForm.visibility, 'visible', `${theme}: keyboard focus-within reveals delete button for Tab navigation`);
        await layoutPage.evaluate(() => document.activeElement?.blur?.());
        await layoutPage.setViewportSize({width:390,height:600});
        const narrowBefore = await measureRowLayout(layoutPage, 'local-layout');
        assert.equal(narrowBefore.overflowX, false, `${theme}: narrow embedded row has no horizontal overflow`);
        assert.equal(narrowBefore.save.top >= narrowBefore.content.bottom - 1, true, `${theme}: narrow embedded wraps actions cleanly beneath content`);
        assert.equal(narrowBefore.date.top < narrowBefore.save.top, true, `${theme}: narrow embedded keeps date on row line 1`);
        const rectsDisjoint = (a, b) => a.right <= b.left + 1 || b.right <= a.left + 1 || a.bottom <= b.top + 1 || b.bottom <= a.top + 1;
        assert.equal(rectsDisjoint(narrowBefore.save, narrowBefore.send), true, `${theme}: narrow embedded keeps Save and Send non-overlapping`);
        assert.equal(narrowBefore.save.right <= narrowBefore.send.left + 1 || narrowBefore.send.top >= narrowBefore.save.bottom - 1, true, `${theme}: narrow embedded keeps Save before Send in visual flow`);
        await layoutPage.locator('[data-graf-local-recording-row][data-graf-local-recording-id="local-layout"]').hover();
        const narrowHovered = await measureRowLayout(layoutPage, 'local-layout');
        assert.equal(Math.abs(narrowHovered.row.height - narrowBefore.row.height) <= 1, true, `${theme}: narrow hover keeps row height stable`);
        assert.equal(Math.abs(narrowHovered.save.top - narrowBefore.save.top) <= 1 && Math.abs(narrowHovered.save.left - narrowBefore.save.left) <= 1, true, `${theme}: narrow hover does not shift actions`);
        assert.equal(narrowHovered.del.top >= narrowHovered.content.bottom - 1 && narrowHovered.send.right <= narrowHovered.del.left + 1 && rectsDisjoint(narrowHovered.send, narrowHovered.del), true, `${theme}: narrow delete aligns on line 2 after Send matching Tab order`);
        const narrowPartial = await measureRowLayout(layoutPage, 'local-long-partial');
        assert.equal(narrowPartial.localTitle.width >= 50, true, `${theme}: narrow long partial duration does not crush title`);
        assert.equal(narrowPartial.duration.right <= narrowPartial.date.left + 1, true, `${theme}: narrow long partial duration does not overlap date`);
      } finally { await layoutPage.close(); }
    }
    const touchContext = await browser.newContext({viewport:{width:390,height:600},hasTouch:true,timezoneId:'UTC'});
    const touchPage = await touchContext.newPage();
    touchPage.on('pageerror', error => errors.push(error.message));
    try {
      await touchPage.route('https://synthetic.invalid/**', route => route.fulfill({contentType:'text/html', body:'<html></html>'}));
      await touchPage.goto('https://synthetic.invalid/meetings');
      await touchPage.setContent(buildLayoutMarkup('dark'));
      await touchPage.evaluate(() => {
        document.documentElement.dataset.theme = 'dark';
        document.body.dataset.theme = 'dark';
        window.GRAFDesktopPlatform = 'windows';
      });
      await touchPage.addStyleTag({path:path.join(assets,'cabinet.css')});
      await touchPage.addScriptTag({path:path.join(assets,'user-time.js')});
      await touchPage.addScriptTag({path:path.join(assets,'cabinet.js')});
      await touchPage.evaluate((rows) => window.GRAFLocalRecordings.update(rows), layoutRows);
      assert.equal(await touchPage.locator('[data-graf-local-recording-id="local-long-partial"] time').textContent(), 'На этом компьютере', 'touch embedded tests real Windows unknown-date label');
      const touchPartial = await measureRowLayout(touchPage, 'local-long-partial');
      assert.equal(touchPartial.overflowX, false, 'touch embedded has no horizontal overflow');
      assert.equal(touchPartial.localTitle.width >= 40, true, 'touch embedded keeps title legible beside На этом компьютере');
      assert.equal(touchPartial.duration.right <= touchPartial.date.left + 1, true, 'touch embedded keeps partial duration clear of date');
      assert.equal(touchPartial.save.right <= touchPartial.del.left + 1 && touchPartial.del.top >= touchPartial.content.bottom - 1, true, 'touch embedded separates Save and visible delete on line 2');
      assert.equal(touchPartial.selectHit.opacity, '1', 'touch embedded keeps local checkbox visible when canDelete is true');
      const touchSendOnly = await measureRowLayout(touchPage, 'local-send-only');
      assert.equal(touchSendOnly.leading.width <= 26 && touchSendOnly.selectHit.display === 'none', true, 'touch embedded hides disabled checkbox when canDelete is false');
    } finally {
      await touchPage.close();
      await touchContext.close();
    }
    assert.deepEqual(errors,[]);
    console.log('mixed meeting list: seven sorts, stable ties, filters, dates, upload handoff and HTMX passed');
  } finally { await browser.close(); }
})().catch(error=>{ console.error(error); process.exitCode=1; });
