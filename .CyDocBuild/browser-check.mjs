// Optional QA tool: npm install --prefix .cache/browser --no-save playwright --cache .cache/npm-cache
// Uses an installed Chrome in headless mode. No desktop control or web server.
import assert from 'node:assert/strict';
import { readFile, mkdir, cp, writeFile } from 'node:fs/promises';
import { pathToFileURL, fileURLToPath } from 'node:url';
import { resolve } from 'node:path';
import { chromium } from './.cache/browser/node_modules/playwright/index.mjs';

process.chdir(fileURLToPath(new URL('.', import.meta.url)));
await mkdir('internal/qa', { recursive: true });
// Also exercise a relocated distribution with spaces, accents and a literal hash.
const relocated = resolve('internal/qa/Export été #1');
await cp('../Documentation', relocated, { recursive: true });
const base = pathToFileURL(resolve(relocated, 'Documentation.html')).href;
const manifest = JSON.parse(await readFile('../Documentation/DocData/manifest.json', 'utf8'));
const browser = await chromium.launch({ executablePath: process.env.CYDOC_QA_BROWSER || 'C:/Program Files/Google/Chrome/Application/chrome.exe', headless: true });
const context = await browser.newContext({ viewport: { width: 1440, height: 1000 }, offline: true });
const page = await context.newPage();
const errors = [], requests = [];
page.on('pageerror', error => errors.push(error.message));
page.on('console', message => { if (message.type() === 'error') errors.push(message.text()); });
page.on('request', request => { if (/^https?:/.test(request.url())) requests.push(request.url()); });
const open = async (id, locale = 'en', anchor = '') => {
  await page.goto(`${base}#/${locale}/${id}${anchor ? `/${anchor}` : ''}`);
  const expected = manifest.pages.find(p => p.id === id && p.locale === locale);
  await page.waitForFunction(title => document.querySelector('main h1')?.textContent === title, expected.title);
  assert.equal(await page.locator('article').getAttribute('lang'), locale);
};
try {
  for (const item of manifest.pages) {
    await open(item.id, item.locale);
    assert.equal(await page.locator('main h1').count(), 1);
    const overflow = await page.evaluate(() => document.documentElement.scrollWidth > innerWidth + 1);
    assert(!overflow, `${item.locale}/${item.id} overflows the window`);
  }
  await open('overview');
  assert(await page.locator('.side-nav details details').count() > 0, 'Nested topic tree');
  await page.screenshot({ path: 'internal/qa/overview-desktop.png', fullPage: true });
  await page.locator('.diagram-expand').click();
  await page.locator('.diagram-dialog').waitFor({ state: 'visible' });
  await page.screenshot({ path: 'internal/qa/diagram-expanded.png' });
  await page.keyboard.press('Escape');
  assert(!(await page.locator('.diagram-dialog').isVisible()));
  assert.equal(await page.locator('.diagram-expand').evaluate(el => el === document.activeElement), true);

  await open('quickstart', 'en', 'steps');
  assert.equal(await page.locator('#steps').count(), 1);
  assert(await page.locator('article').innerText().then(t => t.includes('Expected result')));
  await page.locator('.locale-control select').selectOption('fr');
  await page.waitForFunction(() => location.hash === '#/fr/quickstart/steps');
  await page.waitForFunction(() => document.querySelector('article')?.lang === 'fr');
  assert(await page.locator('article').innerText().then(t => t.includes('Résultat attendu')));
  await page.screenshot({ path: 'internal/qa/quickstart-fr.png', fullPage: true });

  await open('overview');
  await page.keyboard.press('Control+k');
  await page.locator('#documentation-search input[type="search"]').fill('temporal');
  await page.locator('#search-results a').first().waitFor();
  const result = await page.locator('#search-results a').first().getAttribute('href');
  assert(result.includes('/en/'));
  await page.locator('#search-results a').first().click();
  assert(page.url().includes('#/en/'));
  await page.screenshot({ path: 'internal/qa/search-result.png' });

  await open('integration');
  await page.locator('.cy-graph').scrollIntoViewIfNeeded();
  await page.locator('.graph-node').first().waitFor();
  assert.equal(await page.locator('.graph-node').count(), 4);
  await page.locator('.graph-text-view summary').click();
  await page.locator('.graph-node-list > li').first().waitFor();
  assert.equal(await page.locator('.graph-node-list > li').count(), 4);
  await page.locator('[data-graph-search]').fill('observable');
  assert.equal(await page.locator('.graph-node-list > li').count(), 1);
  await page.locator('[data-locate-node="gpu"]').click();
  assert.equal(await page.locator('[data-node="gpu"]').getAttribute('aria-pressed'), 'true');
  await page.locator('[data-graph="explore"]').click();
  assert.equal(await page.locator('[data-graph="explore"]').getAttribute('aria-pressed'), 'true');
  await page.keyboard.press('Escape');
  assert.equal(await page.locator('[data-graph="explore"]').getAttribute('aria-pressed'), 'false');
  await page.locator('[data-graph-search]').fill('');
  assert.equal(await page.locator('.graph-node-list > li a').count(), 4);
  await page.locator('.cy-graph [data-action="expand"]').click();
  assert(await page.locator('.cy-graph').evaluate(el => el.classList.contains('media-expanded')));
  assert(await page.locator('[data-node="gpu"]').evaluate(el => {
    const node = el.getBoundingClientRect(), stage = el.closest('.media-stage').getBoundingClientRect();
    return node.right > stage.left && node.left < stage.right && node.bottom > stage.top && node.top < stage.bottom;
  }), 'Selected graph node stays visible when enlarged with the text view open');
  await page.screenshot({ path: 'internal/qa/graph-expanded.png' });
  await page.keyboard.press('Escape');
  assert(!(await page.locator('.cy-graph').evaluate(el => el.classList.contains('media-expanded'))));

  await open('results');
  await page.locator('[data-bookmark]').click();
  await page.locator('.personal-notes summary').click();
  await page.locator('.personal-notes textarea').fill('Local QA note');
  await page.locator('[data-save-note]').click();
  await page.reload();
  await page.waitForFunction(() => document.querySelector('main h1')?.textContent === 'Interpret validation and timings');
  assert.equal(await page.locator('[data-bookmark]').getAttribute('aria-pressed'), 'true');
  assert.equal(await page.locator('.personal-notes textarea').inputValue(), 'Local QA note');

  await page.setViewportSize({ width: 390, height: 844 });
  for (const locale of ['en', 'fr']) {
    for (const id of ['overview', 'quickstart', 'integration', 'troubleshooting']) {
      await open(id, locale);
      assert(!(await page.evaluate(() => document.documentElement.scrollWidth > innerWidth + 1)), `Mobile overflow: ${locale}/${id}`);
    }
    await page.locator('[data-menu]').click();
    assert.equal(await page.locator('[data-menu]').getAttribute('aria-expanded'), 'true');
    await page.screenshot({ path: `internal/qa/mobile-menu-${locale}.png` });
    await page.locator('[data-dismiss-menu]').click({ position: { x: 380, y: 400 } });
    assert.equal(await page.locator('[data-menu]').getAttribute('aria-expanded'), 'false');
    await open('quickstart', locale);
    await page.screenshot({ path: `internal/qa/mobile-${locale}.png`, fullPage: true });
  }
  assert.deepEqual(errors, [], 'Browser errors');
  assert.deepEqual(requests, [], 'No network request is needed');
  const summary = { browser: await browser.version(), protocol: 'file:', offline: true, relocated, pages: manifest.pages.length, desktop: '1440x1000', mobile: '390x844', checks: ['navigation', 'locale and anchor preservation', 'search', 'diagrams/Escape/focus', 'graph text/search/selection/exploration/enlargement', 'bookmarks/notes persistence', 'compact menu'], errors, networkRequests: requests };
  await writeFile('internal/qa/browser-result.json', JSON.stringify(summary, null, 2));
  console.log(JSON.stringify(summary, null, 2));
} finally {
  await browser.close();
}
