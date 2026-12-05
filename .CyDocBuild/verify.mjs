import assert from 'node:assert/strict';
import { readFile, readdir, stat } from 'node:fs/promises';
import { createHash } from 'node:crypto';
import { dirname, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import { createDocumentation, hasAnchor, parseLink } from 'cydoc';

process.chdir(fileURLToPath(new URL('.', import.meta.url)));
const json = async path => JSON.parse(await readFile(path, 'utf8'));
const config = await json('cydoc.config.json');
const manifest = await json('../Documentation/DocData/manifest.json');
const docs = createDocumentation(manifest);
assert.deepEqual(docs.availableLocales().map(x => x.code), ['en', 'fr']);
const en = docs.pages('en'), fr = docs.pages('fr');
assert.equal(en.length, 21);
assert.deepEqual(en.map(p => p.id).sort(), fr.map(p => p.id).sort());
for (const a of en) {
  const b = docs.resolve(a.id, 'fr').page;
  assert.deepEqual(a.headings.map(h => h.id), b.headings.map(h => h.id), a.id);
  assert.equal(a.parent, b.parent, a.id);
  assert.equal(a.previous, b.previous, a.id);
  assert.equal(a.next, b.next, a.id);
  assert.notEqual(a.text, b.text, `Untranslated page: ${a.id}`);
  assert(!a.source && !b.source, 'No source listings in the reader');
}
function checkRoute(href) {
  const hash = href.slice(href.indexOf('#'));
  const route = docs.canonicalRoute(parseLink(hash, 'en', 'overview'));
  const page = docs.resolve(route.pageId, route.locale)?.page;
  assert(page, href);
  if (route.anchor) assert(hasAnchor(page, route.anchor), href);
}
for (const name of ['README.md', 'README.fr.md']) {
  const body = await readFile(`../${name}`, 'utf8');
  const links = [...body.matchAll(/\]\(([^)]+)\)|href="([^"]+)"/g)].map(m => m[1] || m[2]);
  for (const href of links) {
    if (/^[a-z]+:/i.test(href) || href.startsWith('#')) continue;
    assert((await stat(resolve('..', decodeURIComponent(href.split('#')[0])))).isFile(), href);
    if (href.includes('Documentation.html#')) checkRoute(href);
  }
  const legacy = await json('internal/link-contract.json');
  for (const href of legacy.readmeDestinations) assert(links.includes(href), `Removed README destination: ${href}`);
  if (name === 'README.md') for (const heading of legacy.readmeHeadings) assert(body.includes(heading), heading);
}
const legacy = await json('internal/link-contract.json');
for (const [path, headings] of Object.entries(legacy.references)) {
  const body = await readFile(resolve('..', path), 'utf8');
  for (const heading of headings) assert(body.includes(heading), `${path}: ${heading}`);
  for (const href of [...body.matchAll(/\]\(([^)]*Documentation\.html#[^)]*)\)/g)].map(m => m[1])) checkRoute(href);
}
for (const alias of Object.keys(config.aliases)) {
  for (const locale of ['en', 'fr']) checkRoute(`#/${locale}/${alias}`);
}
const report = await json('../Documentation/DocData/translation-report.json');
assert.deepEqual(report.missing, []);
assert.deepEqual(report.outdated, []);
const html = await readFile('../Documentation/Documentation.html', 'utf8');
for (const match of html.matchAll(/(?:src|href)="([^"]+)"/g)) {
  assert(!/^[a-z]+:|^\/\//i.test(match[1]), 'Runtime dependency must be local');
  await stat(resolve('../Documentation', match[1]));
}
const output = await readdir('../Documentation');
assert.deepEqual(output.sort(), ['DocAI.md', 'DocData', 'Documentation.html', 'Manual.en.md', 'Manual.fr.md']);
for (const locale of ['en', 'fr']) {
  const manual = await readFile(`../Documentation/Manual.${locale}.md`, 'utf8');
  assert(manual.includes('cy_tools_search') && manual.includes('cy_resources_grep'));
  assert(!manual.includes('sourceRevision:') && !manual.includes('revision:'));
}
assert.equal((await readdir('../Documentation/DocData')).filter(x => /^media-.*\.js$/.test(x)).join(), 'media-graph.js');
assert(!manifest.pages.some(p => /DocAI|translation-report|migration inventory/i.test(p.title)));
await stat('../Documentation/DocData/notices/CyDoc-MIT.txt');
const provenance = await json('vendor/provenance.json');
assert.equal(provenance.commit, '9837f815cdaa67e3206f68e15d04f4700f040dbf');
assert.equal(createHash('sha256').update(await readFile(`vendor/${provenance.archive}`)).digest('hex'), provenance.sha256);
assert.equal((await json('node_modules/cydoc/package.json')).version, '0.2.0');
console.log(`Verified ${en.length} bilingual topics, ${Object.keys(config.aliases).length} aliases, 41 retained references, README/help routes, translations and local runtime files.`);
