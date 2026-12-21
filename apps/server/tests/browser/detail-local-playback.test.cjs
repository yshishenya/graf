const assert = require('node:assert/strict');
const path = require('node:path');
const { chromium, webkit } = require('playwright');
const assets = path.join(__dirname, '../../src/twobrain_rec_server/cabinet/static/cabinet');

(async () => {
  const browser = await (process.env.GRAF_BROWSER === 'webkit' ? webkit : chromium).launch({ headless: true });
  try {
    for (const platform of ['macos', 'windows']) {
      const page = await browser.newPage();
      const errors = [];
      page.on('pageerror', error => errors.push(error.message));
      await page.route('https://graf.test/**', route => route.fulfill({ contentType: 'text/html', body: '<body></body>' }));
      await page.goto('https://graf.test/desktop/meetings/meeting');
      await page.setContent(`
        <main data-meeting-id="meeting">
          <div id="meeting-list-region"><section data-meeting-list><ol class="meeting-list"></ol></section></div>
        </main>
        <section class="detail-playback" data-playback-state="ready"></section>
      `);
      await page.evaluate(platform => { window.GRAFDesktopPlatform = platform; }, platform);
      await page.addScriptTag({ path: path.join(assets, 'user-time.js') });
      await page.addScriptTag({ path: path.join(assets, 'cabinet.js') });
      const obsoleteLabel = platform === 'windows'
        ? 'Слушать запись с этого компьютера' : 'Слушать запись с этого Mac';
      const row = { id: 'local-meeting', meetingId: 'MEETING', title: 'Локальная встреча', canSave: true, canSend: false, canDelete: true };
      const publish = rows => page.evaluate(rows => window.GRAFLocalRecordings.update(rows), rows);
      await publish([row]);
      assert.equal(await page.getByRole('button', { name: obsoleteLabel, exact: true }).count(), 0, 'obsolete local playback button must never appear');
      assert.equal(await page.locator('[data-detail-local-playback]').count(), 0, 'detail area never injects local playback button');

      const listRow = { id: 'local-only', title: 'Встреча без сети', startedAt: '2026-12-21T14:30:00Z', durationSeconds: 95, status: 'Ожидает отправки', canSave: true, canSend: true, canDelete: true };
      await publish([listRow]);
      const saveButton = page.locator('[data-graf-local-recording-action="save"]');
      const sendButton = page.locator('[data-graf-local-recording-action="send"]');
      assert.equal(await page.locator('[data-graf-local-recording-action="open"]').count(), 0, 'open action is removed');
      assert.equal(await page.locator('[data-graf-local-recording-row] strong.meeting-title').textContent(), 'Встреча без сети');
      assert.equal(await saveButton.count(), 1);
      assert.equal(await saveButton.textContent(), 'Сохранить аудио');
      assert.equal(await sendButton.count(), 1);
      await saveButton.focus();
      await publish([listRow]);
      assert.equal(await saveButton.evaluate(node => node === document.activeElement), true, 'unchanged save action retains focus');
      await publish([{ ...listRow, canSend: false }]);
      assert.equal(await saveButton.count(), 1, 'save stays available even when send is disabled (offline/quota)');
      assert.equal(await sendButton.count(), 0);
      await publish([{ ...listRow, canSave: false, canSend: false }]);
      assert.equal(await saveButton.count(), 0, 'revoked canSave hides Save button');

      // Backward compatibility for pre-upgrade desktop clients that only expose canOpen.
      const legacyMeetingRow = { id: 'legacy-meeting', meetingId: 'MEETING', title: 'Старая сборка', canOpen: true, canSend: false, canDelete: true };
      await publish([legacyMeetingRow]);
      assert.equal(await page.locator('[data-detail-local-playback][data-graf-local-recording-action="open"]').count(), 1, 'legacy client keeps detail fallback');
      const legacyListRow = { id: 'legacy-only', title: 'Старая локальная', canOpen: true, canSend: false, canDelete: true };
      await publish([legacyListRow]);
      assert.equal(await page.locator('[data-graf-local-recording-row] button[data-graf-local-recording-action="open"]').count(), 1, 'legacy client keeps row open button');
      assert.equal(await saveButton.count(), 0);
      await publish([]);
      assert.deepEqual(errors, []);
      await page.close();
    }
    console.log('PASS: shared detail local playback uses platform copy, current native capabilities and HTMX reconciliation');
  } finally { await browser.close(); }
})().catch(error => { console.error(error); process.exitCode = 1; });
