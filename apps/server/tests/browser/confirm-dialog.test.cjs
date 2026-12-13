const assert = require('node:assert/strict');
const path = require('node:path');
const engines = require('playwright');

const engine = process.env.GRAF_BROWSER || 'chromium';
assert.ok(['chromium', 'webkit'].includes(engine), 'supported browser required');
const assets = path.join(__dirname, '../../src/twobrain_rec_server/cabinet/static/cabinet');

(async () => {
  const browser = await engines[engine].launch({ headless: true });
  try {
    const page = await browser.newPage({ viewport: { width: 800, height: 600 } });
    const errors = [];
    page.on('pageerror', (error) => errors.push(error.message));
    // The whole point: no native prompt may appear.
    page.on('dialog', (dialog) => { errors.push(`native prompt: ${dialog.message()}`); dialog.dismiss(); });
    const html = `<main><button id="opener">Заменить ссылку</button>
      <button id="second">Другое действие</button><form id="unlink" method="post" action="/unlink">
      <button id="unlink-button" type="submit" data-confirm="Отключить этот способ входа?"
        data-confirm-label="Отключить" data-confirm-tone="danger">Отключить</button></form></main>`;
    let posts = 0;
    await page.route('https://graf.test/**', async (route) => {
      if (route.request().method() === 'POST') posts += 1;
      await route.fulfill({ status: 200, contentType: 'text/html; charset=utf-8', body: `<meta charset="utf-8">${html}` });
    });
    await page.goto('https://graf.test/settings');
    await page.addStyleTag({ path: path.join(assets, 'cabinet.css') });
    await page.addScriptTag({ path: path.join(assets, 'confirm-dialog.js') });

    const ask = (options) => {
      const pending = page.evaluate((value) => window.GRAFConfirm.ask(value), options);
      pending.catch(() => {}); // a failed assertion closes the browser; report that failure, not this one
      return pending;
    };
    const activeInfo = () => page.evaluate(() => ({
      id: document.activeElement.id,
      cancel: document.activeElement.hasAttribute('data-confirm-cancel'),
      accept: document.activeElement.hasAttribute('data-confirm-accept'),
      inside: !!document.activeElement.closest('dialog[data-graf-confirm-dialog]'),
    }));
    const danger = { title: 'Заменить ссылку?', message: 'Прежняя ссылка перестанет работать.', confirmLabel: 'Заменить', tone: 'danger' };

    // 1. Labels, modality, safe default focus for a destructive action, focus trap, Escape, focus return.
    await page.focus('#opener');
    let result = ask(danger);
    const dialog = page.getByRole('alertdialog', { name: 'Заменить ссылку?' });
    await dialog.waitFor();
    assert.equal(await dialog.evaluate((el) => el.matches(':modal')), true, 'the dialog must be modal');
    assert.equal(await dialog.getAttribute('aria-describedby') !== null, true);
    assert.equal(await page.getByRole('alertdialog', { name: 'Заменить ссылку?' })
      .getByText('Прежняя ссылка перестанет работать.').count(), 1);
    assert.equal((await activeInfo()).cancel, true, 'a destructive dialog starts on the safe button');
    for (let i = 0; i < 4; i += 1) {
      await page.keyboard.press('Tab');
      assert.equal((await activeInfo()).inside, true, 'Tab must stay inside the dialog');
    }
    await page.keyboard.press('Shift+Tab');
    assert.equal((await activeInfo()).inside, true, 'Shift+Tab must stay inside the dialog');
    await page.keyboard.press('Escape');
    assert.equal(await result, false, 'Escape means no');
    assert.equal(await page.locator('dialog[data-graf-confirm-dialog]').count(), 0, 'the dialog is removed');
    await page.waitForFunction(() => document.activeElement.id === 'opener');

    // 2. Confirm button, non-destructive default focus on the action.
    await page.focus('#second');
    result = ask({ title: 'Продлить срок ссылки?', confirmLabel: 'Продлить' });
    await page.getByRole('alertdialog', { name: 'Продлить срок ссылки?' }).waitFor();
    assert.equal((await activeInfo()).accept, true, 'a regular dialog starts on the action');
    await page.getByRole('button', { name: 'Продлить', exact: true }).click();
    assert.equal(await result, true);
    await page.waitForFunction(() => document.activeElement.id === 'second');

    // 3. Cancel button and backdrop click; a drag that ends on the backdrop does not cancel.
    result = ask(danger);
    await page.getByRole('alertdialog').waitFor();
    await page.getByRole('button', { name: 'Отмена', exact: true }).click();
    assert.equal(await result, false);

    result = ask(danger);
    await page.getByRole('alertdialog').waitFor();
    const heading = await page.getByRole('heading', { name: 'Заменить ссылку?' }).boundingBox();
    await page.mouse.move(heading.x + 4, heading.y + heading.height / 2);
    await page.mouse.down();
    await page.mouse.move(2, 2);
    await page.mouse.up();
    assert.equal(await page.locator('dialog[data-graf-confirm-dialog]').count(), 1, 'a text-selection drag must not cancel');
    await page.mouse.click(2, 2);
    assert.equal(await result, false, 'a click on the backdrop means no');

    // 4. Two questions in a row are shown one after another and answered separately.
    const first = ask({ title: 'Первый вопрос?' });
    const secondQuestion = ask({ title: 'Второй вопрос?' });
    await page.getByRole('alertdialog', { name: 'Первый вопрос?' }).waitFor();
    assert.equal(await page.locator('dialog[data-graf-confirm-dialog]').count(), 1, 'one dialog at a time');
    await page.getByRole('button', { name: 'Подтвердить', exact: true }).click();
    assert.equal(await first, true);
    await page.getByRole('alertdialog', { name: 'Второй вопрос?' }).waitFor();
    await page.keyboard.press('Escape');
    assert.equal(await secondQuestion, false);

    // 5. Declarative [data-confirm] buttons in cabinet.js: cancel blocks the request, confirm sends it once.
    await page.addScriptTag({ path: path.join(assets, 'cabinet.js') });
    await page.getByRole('button', { name: 'Отключить', exact: true }).click();
    const unlinkDialog = page.getByRole('alertdialog', { name: 'Отключить этот способ входа?' });
    await unlinkDialog.waitFor();
    await unlinkDialog.getByRole('button', { name: 'Отмена' }).click();
    await page.waitForTimeout(150);
    assert.equal(posts, 0, 'cancelling must not send the form');
    await page.getByRole('button', { name: 'Отключить', exact: true }).click();
    await unlinkDialog.waitFor();
    await Promise.all([
      page.waitForRequest((request) => request.method() === 'POST' && request.url().endsWith('/unlink')),
      unlinkDialog.getByRole('button', { name: 'Отключить', exact: true }).click(),
    ]);
    await page.waitForTimeout(200);
    assert.equal(posts, 1, 'confirming sends the form exactly once');

    assert.deepEqual(errors, []);
    console.log('confirm dialog: labels, focus trap, Escape, backdrop, queue, data-confirm passed');
  } finally {
    await browser.close();
  }
})().catch((error) => { console.error(error); process.exit(1); });
