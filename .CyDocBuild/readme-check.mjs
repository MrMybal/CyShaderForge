// Local rendering QA only; does not claim parity with GitHub's live renderer.
import assert from 'node:assert/strict';
import { readFile, writeFile, mkdir } from 'node:fs/promises';
import { pathToFileURL, fileURLToPath } from 'node:url';
import { resolve } from 'node:path';
import { marked } from 'marked';
import { chromium } from './.cache/browser/node_modules/playwright/index.mjs';

process.chdir(fileURLToPath(new URL('.', import.meta.url)));
await mkdir('internal/qa', { recursive: true });
const root = pathToFileURL(resolve('..') + '/').href;
const browser = await chromium.launch({ executablePath: process.env.CYDOC_QA_BROWSER || 'C:/Program Files/Google/Chrome/Application/chrome.exe', headless: true });
try {
  const context = await browser.newContext({ offline: true });
  const page = await context.newPage();
  for (const locale of ['en', 'fr']) {
    const file = locale === 'en' ? 'README.md' : 'README.fr.md';
    const body = marked.parse(await readFile(`../${file}`, 'utf8'));
    const html = `<!doctype html><html lang="${locale}"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><base href="${root}"><title>Local README preview</title><style>body{font:16px/1.6 system-ui;margin:24px;max-width:1100px;color:#1f2328;background:#fff}a{color:#0969da}table{border-collapse:collapse;display:block;overflow:auto}td,th{border:1px solid #d0d7de;padding:8px}pre{overflow:auto;background:#f6f8fa;padding:16px}code{overflow-wrap:anywhere}h1,h2{border-bottom:1px solid #d0d7de}details{padding:12px} @media(prefers-color-scheme:dark){body{color:#e6edf3;background:#0d1117}a{color:#58a6ff}pre{background:#161b22}td,th{border-color:#30363d}}</style></head><body>${body}</body></html>`;
    const destination = resolve(`internal/qa/readme-${locale}.html`);
    await writeFile(destination, html);
    await page.goto(pathToFileURL(destination).href);
    assert.equal(await page.locator('body > table').first().locator('tr > td').count(), 3);
    assert.equal(await page.locator('h1').count(), 1);
    assert(await page.locator(`a[href="Documentation/Documentation.html#/${locale}/overview"]`).count() > 0);
    for (const [width, height, scheme] of [[1440, 1000, 'light'], [390, 844, 'dark']]) {
      await page.setViewportSize({ width, height });
      await page.emulateMedia({ colorScheme: scheme });
      await page.screenshot({ path: `internal/qa/readme-${locale}-${width}.png` });
    }
  }
  console.log('Both README editions rendered locally: three native header columns, 1440px/light and 390px/dark. GitHub rendering was not exercised.');
} finally { await browser.close(); }
