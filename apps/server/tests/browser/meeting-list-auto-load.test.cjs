// Конец списка встреч подгружает следующую порцию сам, без нажатия «Показать еще».
const { chromium } = require('playwright');
const assert = require('node:assert/strict');
const path = require('node:path');

const assets = path.join(__dirname, '../../src/twobrain_rec_server/cabinet/static/cabinet');

const row = (id) => `
  <li data-meeting-row data-meeting-id="${id}" data-sort-title="${id}"
      data-sort-started="2026-09-15T10:00:00Z" data-sort-updated="2026-09-15T10:00:00Z" data-sort-duration="60">
    <input type="checkbox" data-meeting-select><button data-meeting-open>Встреча ${id}</button>
  </li>`;
const region = (ids, more) => `<div id="meeting-list-region">
  <div class="list-loading-state" data-list-loading-state hidden></div>
  <div data-list-current-content data-meeting-result-complete="${more ? 'false' : 'true'}">
    <section data-meeting-list><ol class="meeting-list">${ids.map(row).join('')}</ol></section>
    ${more ? '<p class="meeting-list-more" data-meeting-list-more><a class="button" data-meeting-list-more-link href="/meetings?limit=100#meeting-list-first-new">Показать еще</a></p>' : ''}
  </div>
</div>`;

(async () => {
  const browser = await chromium.launch({ headless: true });
  try {
    const page = await browser.newPage({ timezoneId: 'UTC', viewport: { width: 900, height: 600 } });
    const errors = [];
    const requests = [];
    page.on('pageerror', (error) => errors.push(error.message));
    await page.route('https://synthetic.invalid/**', (route) => {
      const url = new URL(route.request().url());
      if (url.pathname === '/meetings' && url.searchParams.get('limit') === '100') {
        requests.push(url.pathname + url.search + url.hash);
        return route.fulfill({ contentType: 'text/html', body: region(['one', 'two', 'three', 'four'], false) });
      }
      return route.fulfill({ contentType: 'text/html', body: '<html><body></body></html>' });
    });
    await page.goto('https://synthetic.invalid/meetings');
    await page.setContent(`<meta name="graf-timezone" content="UTC"><meta name="graf-time-reload" content="false">
      <h1 data-list-title tabindex="-1">Встречи</h1>
      <form class="cabinet-list-controls" method="get" action="/meetings"><input id="meeting-search" name="q" value=""></form>
      <div data-selection-toolbar hidden></div>
      ${region(['one', 'two'], true).replace('<section', '<div style="height:1600px"></div><section')}`);
    await page.addStyleTag({ path: path.join(assets, 'cabinet.css') });
    await page.addScriptTag({ path: path.join(assets, 'htmx-2.0.10.min.js') });
    await page.addScriptTag({ path: path.join(assets, 'user-time.js') });
    await page.addScriptTag({ path: path.join(assets, 'cabinet.js') });

    await page.waitForFunction(() => document.querySelector('[data-meeting-list-more-armed]'));
    assert.equal(await page.locator('[data-meeting-row]').count(), 2);
    assert.equal(requests.length, 0, 'nothing loads while the end of the list is far below the screen');

    await page.mouse.wheel(0, 3000);
    await page.waitForFunction(() => document.querySelectorAll('[data-meeting-row]').length === 4);
    assert.equal(requests.length, 1, 'one request per page');
    assert.ok(!requests[0].includes('#'), 'the address has no anchor, so the page does not jump');
    assert.equal(await page.locator('[data-meeting-list-more]').count(), 0, 'no tail when the list is complete');
    assert.deepEqual(errors, []);
    console.log('meeting list auto load PASS');
  } finally {
    await browser.close();
  }
})().catch((error) => { console.error(error); process.exit(1); });
