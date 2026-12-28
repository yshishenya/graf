const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { chromium } = require('playwright');

(async () => {
  const browser = await chromium.launch();
  try {
    const page = await browser.newPage({viewport: {width: 320, height: 800}});
    const events = [];
    const url = 'https://graf.test/guides/tajmkody-dlya-video?utm_source=test#subtitles';
    await page.route('**/*', route => {
      const req = route.request();
      const {pathname} = new URL(req.url());
      if (req.url() === url.split('#')[0]) return route.fulfill({path: process.argv[2]});
      if (pathname.startsWith('/static/')) {
        const [, , area, ...name] = pathname.split('/');
        const asset = path.join('src/twobrain_rec_server', area, 'static', area, ...name);
        return route.fulfill({path: asset});
      }
      events.push(req.method());
      return route.abort();
    });
    page.on('pageerror', error => events.push(error.message));
    await page.goto(url);
    page.on('request', request => events.push(request.method()));
    page.setDefaultTimeout(4000);
    const tool = page.locator('#subtitles');
    const load = (name, data) => page.setInputFiles('#subtitle-file', {name, mimeType:'text/plain', buffer:Buffer.from(data)});
    const check = () => page.innerText('#chapter-check');
    await page.click('#subtitle-demo');
    assert.match(await check(), /подходят/);
    await page.locator('#subtitle-cues input').nth(1).check();
    assert.match(await check(), /8 с/);
    await page.locator('#subtitle-cues input').nth(1).uncheck();
    await page.fill('#video-length', '01:11');
    assert.match(await check(), /9 с/);
    await page.fill('#video-length', '01:12');
    assert.ok(await tool.evaluate(n => n.scrollWidth <= n.clientWidth));
    await page.context().grantPermissions(['clipboard-write','clipboard-read']);
    const copy = async id => {
      await page.click('#' + id);
      await page.waitForFunction(() => /скопирован/.test(document.querySelector('#copy-result').textContent));
      return page.evaluate(() => navigator.clipboard.readText());
    };
    assert.equal(await copy('copy-chapters'), await page.textContent('#youtube-text pre'));
    await page.selectOption('#chapter-format', 'RUTUBE');
    assert.equal(await copy('copy-chapters'), await page.textContent('#rutube-text pre'));
    await load('sample.srt','\uFEFF1\r\n00:00:00,000 --> 00:00:03,100\r\n<font color="#ffcc00"><i>Пример</i></font>\r\n<FONT face="Arial">строки</FONT>\r\n\r\n2\r\n01:02:03,100 --> 01:02:06,900\r\n<img src="/unexpected">');
    await page.locator('#subtitle-cues label').nth(1).waitFor();
    assert.equal(await tool.locator('img').count(), 0);
    assert.equal(await copy('copy-text'), 'Пример строки\n<img src="/unexpected">');
    await page.check('#with-time');
    const [download] = await Promise.all([page.waitForEvent('download'),page.click('#save-text')]);
    assert.equal(fs.readFileSync(await download.path(), 'utf8'), '00:00 Пример строки\n01:02:03 <img src="/unexpected">');
    const share = 'https://rec.2brain.pro/guides/tajmkody-dlya-video#subtitles';
    assert.equal(await copy('share-tool'), share);
    await load('symbols.vtt', 'WEBVTT\n\n00:00.000 --> 00:10.000\n&quot;A&quot; &#39;B&#39; &#x2192; &copy; &amp;lt; &lt;img src=/unexpected&gt;');
    const decoded = `"A" 'B' → © &lt; <img src=/unexpected>`;
    await page.getByText(/Готово. Реплик: 1/).waitFor();
    assert.equal(await copy('copy-text'), decoded);
    assert.equal(await tool.locator('img').count(), 0);
    await page.check('#subtitle-cues input');
    assert.equal(await page.inputValue('#chapter-list input'), decoded);
    const [txt] = await Promise.all([page.waitForEvent('download'),page.click('#save-text')]);
    assert.equal(fs.readFileSync(await txt.path(), 'utf8'), decoded);
    await load('arrows.srt', '1\n00:00:00,000 --> 00:00:03,100\nA --> B\n\n2\n00:00:05,000 --> 00:00:08,000\n-->');
    await page.getByText(/Готово. Реплик: 2/).waitFor();
    assert.equal(await copy('copy-text'), 'A --> B\n-->');
    const range = '00:00:01,000 --> 00:00:02,000';
    await load('tutorial.srt', `1\n00:00:00,000 --> 00:00:04,000\n${range}\n\n2\n00:00:05,000 --> 00:00:08,000\nКонец`);
    await page.locator('#subtitle-cues label').filter({hasText: 'Конец'}).waitFor();
    assert.equal(await copy('copy-text'), `${range}\nКонец`);
    await load('tutorial.vtt', 'WEBVTT\n\n00:00.000 --> 00:01.000\nA\n00:01.000 --> 00:02.000 align:start\nB');
    await page.getByText(/Готово. Реплик: 1/).waitFor();
    assert.equal(await copy('copy-text'), 'A 00:01.000 --> 00:02.000 align:start B');
    await load('invalid.vtt', 'WEBVTT\n\n00:00.000 --> broken\nA');
    await page.getByText(/Проверьте формат меток/).waitFor();
    await load('sample.vtt','WEBVTT\n\nNOTE note\n\nintro\n00:00.000 --> 00:10.000 align:start\n<v Маша>Пример &amp; тест</v>');
    await page.getByText('Маша: Пример & тест').waitFor();
    await page.check('#subtitle-cues input');
    await page.fill('#chapter-list input', 'Новое название');
    await load('broken.vtt','WEBVTT\n00:00.000 --> 00:03.000\nMissing separator');
    await page.getByText(/предыдущий результат/).waitFor();
    assert.equal(await page.inputValue('#chapter-list input'), 'Новое название');
    await load('large.srt', Buffer.alloc(2000001));
    assert.match(await page.innerText('#subtitle-message'), /2 МБ/);
    await page.evaluate(() => Object.defineProperty(navigator, 'clipboard', {value:{writeText:async () => {throw Error('denied');}}}));
    await page.click('#copy-text');
    assert.equal(await page.inputValue('#manual-copy'), 'Маша: Пример & тест');
    await page.check('#with-time');
    assert.equal(await page.inputValue('#manual-copy'), '');
    await page.click('#share-tool');
    assert.equal(await page.inputValue('#manual-copy'), share);
    // A denied, late text copy must never populate the link fallback.
    await page.evaluate(() => {
      navigator.clipboard.writeText = () => new Promise((_, reject) => {window.rejectCopy = reject;});
      document.querySelector('#copy-text').click();
      document.querySelector('#share-tool').click();
      window.rejectCopy();
    });
    assert.equal(await page.inputValue('#manual-copy'), '');
    assert.match(await page.innerText('#copy-result'), /еще раз/);
    await page.click('#subtitle-clear');
    assert.equal(await page.inputValue('#manual-copy'), '');
    assert.equal(await page.locator('#subtitle-cues label').count(),0);
    assert.deepEqual(await page.evaluate(() => [localStorage.length,sessionStorage.length,document.cookie]), [0,0,'']);
    assert.deepEqual(events, []);
  } finally {
    await browser.close();
  }
})();
