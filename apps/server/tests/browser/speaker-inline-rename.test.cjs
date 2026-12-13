const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const engines = require(require.resolve('playwright', { paths: [process.env.GRAF_NODE_MODULES || process.cwd()] }));

const engine = process.env.GRAF_BROWSER || 'chromium';
assert.ok(['chromium', 'webkit'].includes(engine), 'supported browser required');
const assets = path.join(__dirname, '../../src/twobrain_rec_server/cabinet/static/cabinet');
const source = fs.readFileSync(path.join(assets, 'cabinet.js'), 'utf8');
const section = (start, end) => {
  const from = source.indexOf(start);
  assert.notEqual(from, -1, `cabinet.js must contain ${start}`);
  return source.slice(from, source.indexOf(end, from));
};

const ACTION_A = '/meetings/m1/speakers/spk_a';
const ACTION_B = '/meetings/m1/speakers/spk_b';
const turn = (key, label, value, action, text) => `<article class="segment" data-transcript-turn data-speaker-key="${key}" tabindex="-1">
  <div class="speaker"><span class="dot" aria-hidden="true"></span><button type="button" class="speaker-rename" data-speaker-rename-open data-speaker-rename-action="${action}" data-speaker-name-value="${value}" aria-expanded="false" title="Переименовать спикера"><span class="speaker-label">${label}</span><span class="sr-only"> — переименовать спикера</span></button></div>
  <div class="text">${text}</div></article>`;
const searchForm = `<form data-transcript-search aria-label="Поиск по расшифровке" hidden novalidate>
  <input type="search" aria-label="Найти в расшифровке" data-transcript-search-input>
  <span data-transcript-search-count role="status"></span>
  <button type="button" data-transcript-search-prev disabled>Назад</button><button type="button" data-transcript-search-next disabled>Вперед</button></form>`;
const transcript = (labelA) => [
  turn('spk_a', labelA, labelA === 'SPEAKER_00' ? '' : labelA, ACTION_A, 'Обсудили бюджет.'),
  turn('spk_b', 'Борис', 'Борис', ACTION_B, 'Бюджет утвержден.'),
  turn('spk_a', labelA, labelA === 'SPEAKER_00' ? '' : labelA, ACTION_A, 'Нужен бюджет на квартал.'),
].join('');
const page_html = `<meta charset="utf-8"><meta name="csrf-token" content="synthetic-csrf"><main data-detail-panel="recording">${searchForm}
  <div class="transcript" data-playback-transcript>${transcript('SPEAKER_00')}</div></main>`;

(async () => {
  const browser = await engines[engine].launch({ headless: true });
  try {
    const page = await browser.newPage({ viewport: { width: 900, height: 600 } });
    const errors = [];
    page.on('pageerror', (error) => errors.push(error.message));
    const posts = [];
    let reply = { status: 200, labelA: 'Мария' };
    await page.route('https://graf.test/**', async (route) => {
      const request = route.request();
      if (request.method() === 'POST') {
        posts.push({ url: new URL(request.url()).pathname, csrf: request.headers()['x-csrf-token'], body: request.postData() });
        if (reply.status !== 200) return route.fulfill({ status: reply.status, contentType: 'application/problem+json', body: '{"code":"speaker_name_invalid"}' });
        return route.fulfill({ status: 200, contentType: 'text/html; charset=utf-8', body: `<main>${transcript(reply.labelA)}</main>` });
      }
      return route.fulfill({ status: 200, contentType: 'text/html; charset=utf-8', body: page_html });
    });
    await page.goto('https://graf.test/meeting');
    await page.addScriptTag({ path: path.join(assets, 'transcript-search.js') });
    await page.addScriptTag({ content: `(() => {
      const csrfToken = document.querySelector('meta[name="csrf-token"]').content;
      const recoverMeetingDetailFromResponse = async () => false;
      const formatTime = (value) => String(value);
      ${section('const initSpeakerNameForms =', 'const initContentExport =')}
      initSpeakerNameForms();
      window.__initSpeakerNameForms = initSpeakerNameForms;
    })();` });

    const transcriptHtml = () => page.locator('[data-playback-transcript]').evaluate((node) => node.innerHTML);
    const before = await transcriptHtml();
    const firstButton = page.locator('[data-speaker-rename-open]').first();
    const activeIsFirstButton = () => firstButton.evaluate((node) => node === document.activeElement);
    const inline = page.locator('[data-speaker-inline-form]');

    // The label of a renameable speaker is a button with a clear name for screen readers.
    assert.equal(await page.getByRole('button', { name: /SPEAKER_00 — переименовать спикера/ }).count(), 2);

    // Keyboard: Enter on the label opens a small field next to the turn, focus moves into it.
    await firstButton.focus();
    await page.keyboard.press('Enter');
    await inline.waitFor();
    assert.equal(await inline.count(), 1);
    assert.equal(await firstButton.getAttribute('aria-expanded'), 'true');
    assert.equal(await page.evaluate(() => document.activeElement.name), 'display_name');
    assert.equal(await inline.evaluate((form) => form.closest('[data-transcript-turn]') === document.querySelectorAll('[data-transcript-turn]')[0]), true);
    assert.equal(await inline.getAttribute('action'), ACTION_A, 'same route as the separate form');
    assert.equal(await inline.locator('input[name="csrf_token"]').inputValue(), 'synthetic-csrf');
    await page.getByRole('textbox', { name: 'Имя для SPEAKER_00' }).waitFor();

    // Escape cancels, returns focus to the label and leaves the transcript markup as it was.
    await page.keyboard.press('Escape');
    assert.equal(await inline.count(), 0);
    assert.equal(await activeIsFirstButton(), true, 'focus returns to the speaker label');
    assert.equal(await firstButton.getAttribute('aria-expanded'), 'false');
    assert.equal(await transcriptHtml(), before, 'cancel restores the transcript markup');
    assert.equal(posts.length, 0, 'cancel sends nothing');

    // Server rejects the name: a clear message, the field stays and keeps focus.
    reply = { status: 422 };
    await firstButton.click();
    await page.keyboard.type('Мария');
    await page.keyboard.press('Enter');
    await page.locator('[data-speaker-name-error]:not([hidden])').waitFor();
    assert.match(await page.locator('[data-speaker-name-error]').textContent(), /не больше 80 знаков/);
    assert.equal(await inline.locator('input[name="display_name"]').getAttribute('aria-invalid'), 'true');
    assert.equal(await page.evaluate(() => document.activeElement.name), 'display_name');
    assert.equal(posts.length, 1);
    reply = { status: 404 };
    await page.keyboard.press('Enter');
    await page.waitForFunction(() => document.querySelector('[data-speaker-name-error]').textContent.includes('Не удалось сохранить имя'));
    assert.doesNotMatch(await page.locator('[data-speaker-name-error]').textContent(), /встреч|чуж/i, 'no hint about other people meetings');

    // Success: Enter saves through the same route with the CSRF header, every turn of the speaker updates.
    reply = { status: 200, labelA: 'Мария' };
    await page.keyboard.press('Enter');
    await inline.waitFor({ state: 'detached' });
    const last = posts[posts.length - 1];
    assert.equal(last.url, ACTION_A);
    assert.equal(last.csrf, 'synthetic-csrf');
    assert.match(last.body, /display_name/);
    assert.match(decodeURIComponent(last.body.replace(/\+/g, ' ')), /Мария/);
    assert.deepEqual(
      await page.locator('[data-speaker-key="spk_a"] .speaker-label').allTextContents(),
      ['Мария', 'Мария'],
    );
    assert.deepEqual(await page.locator('[data-speaker-key="spk_b"] .speaker-label').allTextContents(), ['Борис']);
    assert.equal(await activeIsFirstButton(), true, 'focus returns to the speaker label after saving');
    assert.equal(await page.locator('[data-speaker-rename-open]').nth(2).getAttribute('data-speaker-name-value'), 'Мария');
    await page.getByRole('button', { name: /Мария — переименовать спикера/ }).first().waitFor();

    // The second turn opens the field prefilled with the saved name; a field opened elsewhere closes first.
    await page.locator('[data-speaker-rename-open]').nth(2).click();
    assert.equal(await inline.locator('input[name="display_name"]').inputValue(), 'Мария');
    await page.locator('[data-speaker-rename-open]').nth(1).click();
    assert.equal(await inline.count(), 1, 'only one inline field at a time');
    await page.keyboard.press('Escape');

    // Search still reads only the turn text: names are not matched and the field does not disturb it.
    const search = page.getByRole('searchbox', { name: 'Найти в расшифровке' });
    const count = page.locator('[data-transcript-search-count]');
    await search.fill('бюджет');
    assert.equal(await count.textContent(), '1 из 3');
    await search.fill('Мария');
    assert.equal(await count.textContent(), 'Ничего не найдено');
    await search.fill('бюджет');
    await page.locator('[data-speaker-rename-open]').first().click();
    await inline.waitFor();
    assert.equal(await count.textContent(), '1 из 3', 'opening the field keeps the search result');
    await page.keyboard.press('Escape');

    assert.deepEqual(errors, []);
    console.log('speaker inline rename: keyboard, cancel, errors, save, all turns, search passed');
  } finally {
    await browser.close();
  }
})().catch((error) => { console.error(error); process.exit(1); });
