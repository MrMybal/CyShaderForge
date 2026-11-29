import { execFileSync } from 'node:child_process';
import { copyFile, mkdir } from 'node:fs/promises';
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
