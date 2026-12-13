// Поиск и фильтры не должны заменять список скелетоном: прежние строки остаются и тускнеют.
const { chromium } = require('playwright');
const assert = require('node:assert/strict');
const path = require('node:path');

const assets = path.join(__dirname, '../../src/twobrain_rec_server/cabinet/static/cabinet');

const row = (id) => `
  <li data-meeting-row data-meeting-id="${id}" data-sort-title="${id}"
      data-sort-started="2026-09-15T10:00:00Z" data-sort-updated="2026-09-15T10:00:00Z" data-sort-duration="60">
    <input type="checkbox" data-meeting-select><button data-meeting-open>Встреча ${id}</button>
  </li>`;
const region = (rows) => `<div id="meeting-list-region">
  <div class="list-loading-state" data-list-loading-state role="status" aria-live="polite" hidden>
    <span>Загружаем встречи…</span><div class="list-loading-skeleton" aria-hidden="true"><span></span><span></span><span></span></div>
  </div>
  <div data-list-current-content data-meeting-result-complete="true"><section data-meeting-list><ol class="meeting-list">${rows}</ol></section></div>
</div>`;

(async () => {
  const browser = await chromium.launch({ headless: true });
  try {
    const page = await browser.newPage({ timezoneId: 'UTC', viewport: { width: 900, height: 700 } });
    const errors = [];
    page.on('pageerror', (error) => errors.push(error.message));
    await page.route('https://synthetic.invalid/**', (route) => route.fulfill({
      contentType: 'text/html', body: '<html><body></body></html>',
    }));
    await page.goto('https://synthetic.invalid/meetings');
    await page.setContent(`<meta name="graf-timezone" content="UTC"><meta name="graf-time-reload" content="false">
      <h1 data-list-title tabindex="-1">Встречи</h1>
      <form class="cabinet-list-controls" method="get" action="/meetings">
        <input id="meeting-search" name="q" value="">
        <select id="meeting-status" name="status"><option value="">Все</option></select>
        <select id="meeting-access" name="access"><option value="">Любой</option></select>
      </form>
      <div data-selection-toolbar hidden></div><div data-meeting-result-announcer></div>
      ${region(row('one') + row('two') + row('three'))}`);
    await page.addStyleTag({ path: path.join(assets, 'cabinet.css') });
    await page.addScriptTag({ path: path.join(assets, 'user-time.js') });
    await page.addScriptTag({ path: path.join(assets, 'cabinet.js') });

    const begin = (xhr) => page.evaluate((id) => {
      window[id] = {};
      document.body.dispatchEvent(new CustomEvent('htmx:beforeRequest', {
        detail: {
          elt: document.querySelector('.cabinet-list-controls'),
          target: document.querySelector('#meeting-list-region'),
          xhr: window[id],
        },
      }));
    }, xhr);
    const finish = (xhr) => page.evaluate((id) => document.body.dispatchEvent(
      new CustomEvent('htmx:afterRequest', { detail: { xhr: window[id] } }),
    ), xhr);
    const regionHeight = () => page.locator('#meeting-list-region').evaluate((node) => node.getBoundingClientRect().height);

    // 1. With rows on screen the list stays, dims, and the skeleton does not take its place.
    const before = await regionHeight();
    await begin('first');
    assert.equal(await page.locator('[data-list-current-content]').isVisible(), true, 'rows stay visible while searching');
    assert.equal(await page.locator('#meeting-list-region').getAttribute('aria-busy'), 'true');
    assert.equal(await page.locator('[data-meeting-row]').count(), 3);
    await page.waitForFunction(() => {
      const opacity = Number(getComputedStyle(document.querySelector('[data-list-current-content]')).opacity);
      return opacity < 1 && opacity >= 0.5; // the dimming fades in over a short transition
    });
    const loading = page.locator('[data-list-loading-state]');
    const box = await loading.boundingBox();
    assert.ok(box.width <= 1 && box.height <= 1, 'the skeleton is collapsed to a screen-reader-only status');
    assert.equal(await loading.evaluate((node) => node.hidden), false, 'the status text stays for screen readers');
    assert.equal(await page.getByRole('status').filter({ hasText: 'Загружаем встречи…' }).count(), 1);
    assert.ok(Math.abs((await regionHeight()) - before) < 1, 'the list height does not jump');
    await finish('first');

    // 2. Without rows (empty list) the old behaviour stays: loading state instead of an empty area.
    await page.evaluate((html) => {
      document.querySelector('#meeting-list-region').outerHTML = html;
    }, region(''));
    await begin('second');
    assert.equal(await page.locator('[data-list-current-content]').isHidden(), true);
    assert.equal(await page.locator('[data-list-loading-state]').isVisible(), true);
    await finish('second');

    assert.deepEqual(errors, []);
    console.log('meeting list search loading: rows stay, dimmed, no skeleton, no height jump passed');
  } finally {
    await browser.close();
  }
})().catch((error) => { console.error(error); process.exit(1); });
