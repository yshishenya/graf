const assert = require('node:assert/strict');
const path = require('node:path');
const engines = require('playwright');

const engine = process.env.GRAF_BROWSER || 'chromium';
assert.ok(['chromium', 'webkit'].includes(engine), 'supported browser required');
const assets = path.join(__dirname, '../../src/twobrain_rec_server/cabinet/static/cabinet');

const turn = (speaker, text) => `<article class="segment" data-transcript-turn tabindex="-1">
  <div class="speaker"><span class="speaker-label">${speaker}</span></div><div class="text">${text}</div></article>`;
const searchForm = `<form class="transcript-search" role="search" data-transcript-search aria-label="Поиск по расшифровке" hidden novalidate>
  <label class="transcript-search__field" for="transcript-search-input"><span class="sr-only">Найти в расшифровке</span>
  <input type="search" id="transcript-search-input" placeholder="Найти в расшифровке" data-transcript-search-input aria-describedby="transcript-search-count"></label>
  <span id="transcript-search-count" data-transcript-search-count role="status" aria-live="polite"></span>
  <button type="button" data-transcript-search-prev aria-label="Предыдущее совпадение" disabled>Назад</button>
  <button type="button" data-transcript-search-next aria-label="Следующее совпадение" disabled>Вперед</button></form>`;
const turns = [
  turn('Анна', 'Обсудили бюджет на квартал. Бюджет утвержден.'),
  turn('Борис', 'Елка на корпоратив: ёлка уже заказана, пихту не берем.'),
  turn('Анна', 'Следующий шаг: согласовать БЮДЖЕТ с финансами.'),
].join('');
const page_html = (hidden) => `<meta charset="utf-8"><main><section data-detail-panel="recording">${searchForm}
  <div class="transcript" data-playback-transcript${hidden ? ' hidden aria-hidden="true"' : ''}>${turns}</div></section></main>`;

(async () => {
  const browser = await engines[engine].launch({ headless: true });
  try {
    const page = await browser.newPage({ viewport: { width: 900, height: 500 } });
    const errors = [];
    const requests = [];
    page.on('pageerror', (error) => errors.push(error.message));
    await page.route('https://graf.test/**', async (route) => {
      requests.push(`${route.request().method()} ${route.request().url()}`);
      await route.fulfill({ status: 200, contentType: 'text/html; charset=utf-8', body: page_html(true) });
    });

    // The search box stays out of the way while the transcript is still being prepared.
    await page.goto('https://graf.test/meeting');
    await page.addScriptTag({ path: path.join(assets, 'transcript-search.js') });
    const form = page.getByRole('search', { name: 'Поиск по расшифровке' });
    assert.equal(await page.locator('[data-transcript-search]').isHidden(), true);
    await page.evaluate(() => {
      const transcript = document.querySelector('[data-playback-transcript]');
      transcript.hidden = false;
      transcript.setAttribute('aria-hidden', 'false');
    });
    await form.waitFor();

    const input = page.getByRole('searchbox', { name: 'Найти в расшифровке' });
    const count = page.locator('[data-transcript-search-count]');
    const transcriptHtml = () => page.locator('[data-playback-transcript]').evaluate((node) => node.innerHTML);
    const before = await transcriptHtml();
    const requestsBefore = requests.length;
    const highlighted = (name) => page.evaluate((key) => [...(CSS.highlights.get(key) || [])].map((range) => range.toString()), name);

    // Case-insensitive, "ё" equals "е", all matches across turns are counted.
    await input.fill('бюджет');
    assert.equal(await count.textContent(), '1 из 3');
    assert.deepEqual(await highlighted('transcript-search'), ['бюджет', 'Бюджет', 'БЮДЖЕТ']);
    assert.deepEqual(await highlighted('transcript-search-current'), ['бюджет']);
    await input.press('Enter');
    assert.equal(await count.textContent(), '2 из 3');
    assert.deepEqual(await highlighted('transcript-search-current'), ['Бюджет']);
    await input.press('Shift+Enter');
    await input.press('Shift+Enter');
    assert.equal(await count.textContent(), '3 из 3', 'previous wraps to the last match');
    assert.equal(await page.evaluate(() => document.activeElement.id), 'transcript-search-input', 'Enter and Shift+Enter keep focus in the field');
    await page.getByRole('button', { name: 'Следующее совпадение' }).click();
    assert.equal(await count.textContent(), '1 из 3', 'next wraps to the first match');

    await input.fill('елка');
    assert.deepEqual(await highlighted('transcript-search'), ['Елка', 'ёлка']);
    await input.fill('ЁЛКА');
    assert.equal(await count.textContent(), '1 из 2');

    // Nothing found: honest message, disabled buttons, invalid state for assistive tech.
    await input.fill('несуществующее слово');
    assert.equal(await count.textContent(), 'Ничего не найдено');
    assert.equal(await input.getAttribute('aria-invalid'), 'true');
    assert.equal(await page.getByRole('button', { name: 'Следующее совпадение' }).isDisabled(), true);
    assert.deepEqual(await highlighted('transcript-search'), []);

    // Escape clears a non-empty query and the highlight.
    await input.fill('шаг');
    assert.equal(await count.textContent(), '1 из 1');
    await input.press('Escape');
    assert.equal(await input.inputValue(), '');
    assert.equal(await count.textContent(), '');
    assert.deepEqual(await highlighted('transcript-search'), []);

    // The transcript markup is never touched (the page compares it on refresh) and nothing is sent.
    assert.equal(await transcriptHtml(), before, 'searching must not change the transcript markup');
    assert.equal(requests.length, requestsBefore, 'searching must not make requests');

    // The page may replace the transcript node while processing finishes: results follow the new text.
    await input.fill('бюджет');
    await page.evaluate((extra) => {
      const old = document.querySelector('[data-playback-transcript]');
      const next = old.cloneNode(true);
      next.insertAdjacentHTML('beforeend', extra);
      old.replaceWith(next);
    }, turn('Вера', 'Еще раз про бюджет.'));
    await page.waitForFunction(() => document.querySelector('[data-transcript-search-count]').textContent.endsWith('из 4'));

    // The form hides again if the transcript is hidden (for example after a failed refresh).
    await page.evaluate(() => { document.querySelector('[data-playback-transcript]').hidden = true; });
    await page.waitForFunction(() => document.querySelector('[data-transcript-search]').hidden);
    assert.deepEqual(await highlighted('transcript-search'), []);

    assert.deepEqual(errors, []);
    console.log('transcript search: case, yo-folding, navigation, no markup change, refresh passed');
  } finally {
    await browser.close();
  }
})().catch((error) => { console.error(error); process.exit(1); });
