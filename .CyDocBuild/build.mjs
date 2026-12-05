import { execFileSync } from 'node:child_process';
import { copyFile, mkdir, readFile, readdir, writeFile } from 'node:fs/promises';
import { fileURLToPath } from 'node:url';

process.chdir(fileURLToPath(new URL('.', import.meta.url)));
const command = process.argv[2] || 'build';
if (!['build', 'check'].includes(command)) throw new Error('Expected build or check');
execFileSync(process.execPath, ['node_modules/cydoc/tools/cli.mjs', command, 'cydoc.config.json'], { stdio: 'inherit' });
await mkdir('../Documentation/DocData/notices', { recursive: true });
await copyFile('node_modules/cydoc/LICENSE', '../Documentation/DocData/notices/CyDoc-MIT.txt');
// Stock reader bootstrap, with application-owned metadata and no nonexistent demo favicon.
await copyFile('reader.html', '../Documentation/Documentation.html');
await copyFile('reader.css', '../Documentation/DocData/application.css');
// Text-only counterparts for explicit MCP resource reads. No reader runtime is
// parsed or downloaded by the application, and build inputs stay out of packages.
for (const locale of ['en', 'fr']) {
  const pages = [];
  for (const file of (await readdir(`manual/${locale}`)).filter(name => name.endsWith('.md')).sort()) {
    const text = await readFile(`manual/${locale}/${file}`, 'utf8');
    const title = text.match(/^title:\s*(.+)$/m)?.[1] || file;
    const body = text.replace(/^---\r?\n[\s\S]*?\r?\n---\r?\n/, '');
    pages.push(`# ${title}\n${body}`);
  }
  await writeFile(`../Documentation/Manual.${locale}.md`, pages.join('\n\n'), 'utf8');
}
