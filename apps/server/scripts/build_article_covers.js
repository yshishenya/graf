// NODE_PATH=tests/browser/node_modules node scripts/build_article_covers.js [article-slug ...]
const fs = require('node:fs');
const path = require('node:path');
const { chromium } = require('playwright');

const root = path.join(__dirname, '../src/twobrain_rec_server');
const articles = path.join(root, 'public/templates/public/articles');
const output = path.join(root, 'public/static/public/covers');
const data = file => fs.readFileSync(path.join(root, file)).toString('base64');

async function build(page, slugs) {
  fs.mkdirSync(output, { recursive: true });
  await page.setContent(`<style>
    ${['latin', 'cyrillic'].map(script => `@font-face{font-family:${script};font-weight:100 900;
      src:url(data:font/woff2;base64,${data(`public/static/public/fonts/onest-${script}.woff2`)})}`).join('')}
    body{margin:0;background:#0b0c15;color:white;font:500 30px latin,cyrillic;padding:64px 76px}
    header,footer{display:flex;align-items:center;justify-content:space-between}
    header{color:#b7afda} img{width:170px}
    main{height:375px;display:grid;align-items:center}
    h1{margin:0;font:600 74px/1.1 latin,cyrillic;letter-spacing:-.04em;text-wrap:balance}
    footer{color:#c0a7ff;border-top:2px solid #353244;padding-top:30px}
    i{width:9px;background:#a37aff;border-radius:5px}
    aside{display:flex;align-items:center;gap:7px}
  </style><header><img src="data:image/png;base64,${data('cabinet/static/cabinet/graf-wordmark-dark@2x.png')}">rec.2brain.pro</header>
  <main><h1></h1></main><footer><span></span><aside>${[12,24,40,22,48,32,14,26,36,18,10].map(h => `<i style="height:${h}px"></i>`).join('')}</aside></footer>`);
  for (const file of fs.readdirSync(articles).filter(f => f.endsWith('.html'))) {
    const slug = path.basename(file, '.html');
    if (slugs.length && !slugs.includes(slug)) continue;
    const source = fs.readFileSync(path.join(articles, file), 'utf8');
    await page.evaluate(async ([title, label]) => {
      const heading = document.querySelector('h1');
      heading.textContent = title;
      document.querySelector('span').textContent = label;
      heading.style.fontSize = '74px';
      await document.fonts.ready;
      for (let size = 72; heading.offsetHeight > 340 || heading.scrollWidth > 1048; size -= 2) {
        if (size < 48) throw Error(`Title does not fit: ${title}`);
        heading.style.fontSize = `${size}px`;
      }
      if (document.querySelector('footer').getBoundingClientRect().bottom > 600) throw Error(label);
    }, [source.match(/^title: (.+)$/m)[1], source.match(/^label: (.+)$/m)[1]]);
    await page.screenshot({ path: path.join(output, `${slug}.png`) });
  }
}

(async () => {
  const browser = await chromium.launch();
  try {
    await build(await browser.newPage({ viewport: { width: 1200, height: 630 } }), process.argv.slice(2));
  } finally {
    await browser.close();
  }
})();
