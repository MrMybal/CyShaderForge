# Documentation workspace

The human manual is in `manual/en` and `manual/fr`. The export is `../Documentation/Documentation.html`; distribute its entire folder. This workspace is not part of the application payload.

Requires Node.js 22+. The official CyDoc package is built from main commit `9837f815cdaa67e3206f68e15d04f4700f040dbf` (0.2.0) and retained in `vendor/`; it is not the npm registry package of the same name. Provenance and archive SHA256 are in `vendor/provenance.json`.

```powershell
cd .CyDocBuild
npm ci --cache .cache/npm-cache
npm run build
npm run check
```

Both build and check write the export. The second check verifies locale parity, routes, anchors, local runtime files and source provenance. Fix Markdown/configuration inputs and regenerate; never edit compiled bundles or manifests. Keep revisions aligned only after reviewing the translation.

The legacy `app/docs/*.md` reference files retain their paths and headings. They remain detailed engineering references, including historical evidence. They are not imported wholesale into the human reader. The bilingual manual reorganizes their user workflows and current contracts. New routes use stable semantic IDs; uppercase filename-stem aliases provide additional topic entry points. There was no previous CyDoc export or public CyDoc route catalog in this checkout.

Only the graph reader is enabled. Diagrams are accessible SVG compiled by CyDoc; no mesh/Three.js, remote fonts or CDN is needed. No application logo was present, so the standard book icon is retained.

Keep maintenance records and verification output under `internal/`, outside the human content roots. `Documentation/DocAI.md` is the generated assistant sidecar. Run `node browser-check.mjs` after installing the optional local Playwright QA tooling as described in that script; it tests the actual file export without a web server. `node readme-check.mjs` renders both README editions locally for desktop/light and compact/dark inspection. Local previews do not establish GitHub rendering parity.
