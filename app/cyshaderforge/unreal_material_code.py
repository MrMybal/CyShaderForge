"""Material code replacements applied by the Unreal hook, one manifest per shader format.

The generated `CalcPixelMaterialInputs` of a pixel job is identified by the SHA-256 of its
normalized text: trailing spaces, blank lines, `#line` and `_Pragma` lines removed. Every
permutation (lightmap policy, local lights, vertex factory) whose Material code is identical
gets the same validated replacement, so one validation covers all of them.

Layout in the host project:
    Config/CyShaderForge/Materials/<ShaderFormat>.json        manifest
    Config/CyShaderForge/Materials/<ShaderFormat>/<key>.hlsl  replacement function

`CyShaderForgeRules.cpp` (FindMaterialFunction, NormalizeMaterialFunction) is the C++ twin.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

SIGNATURE = 'void CalcPixelMaterialInputs('


def find_function(source: str) -> tuple[int, int]:
    """Span [start, end) of the single line-initial CalcPixelMaterialInputs definition."""
    starts, at = [], source.find(SIGNATURE)
    while at >= 0:
        if at == 0 or source[at - 1] == '\n':
            starts.append(at)
        at = source.find(SIGNATURE, at + 1)
    if len(starts) != 1:
        raise ValueError(f'expected one CalcPixelMaterialInputs definition, found {len(starts)}')
    start = starts[0]
    depth = 0
    for index in range(source.index('{', start), len(source)):
        depth += (source[index] == '{') - (source[index] == '}')
        if depth == 0:
            return start, index + 1
    raise ValueError('unbalanced CalcPixelMaterialInputs')


def normalize(function: str) -> str:
    lines = []
    for line in function.split('\n'):
        line = line.rstrip()
        stripped = line.lstrip()
        if not stripped or stripped.startswith(('#line', '_Pragma')):
            continue
        lines.append(line)
    return '\n'.join(lines)


def key(source: str) -> str:
    start, end = find_function(source)
    return hashlib.sha256(normalize(source[start:end]).encode('utf-8')).hexdigest()


def replacement(transformed_source: str) -> str:
    """The replacement function: no #line, so it fits every permutation's line numbering."""
    start, end = find_function(transformed_source)
    return '\n'.join(l for l in transformed_source[start:end].split('\n') if not l.lstrip().startswith('#line'))


def install(config_dir: Path, shader_format: str, entries: list[dict]) -> Path:
    """Write (or extend) the manifest of one shader format.

    entries: {'original': source, 'transformed': source, 'materials': [...], 'transformation': str,
    'validation': {...}}. An existing row with the same key is replaced.
    """
    folder = Path(config_dir) / 'Materials'
    (folder / shader_format).mkdir(parents=True, exist_ok=True)
    manifest_path = folder / f'{shader_format}.json'
    manifest = (
        json.loads(manifest_path.read_text(encoding='utf-8'))
        if manifest_path.is_file()
        else {'schemaVersion': 1, 'replacements': []}
    )
    rows = {row['key']: row for row in manifest['replacements']}
    for entry in entries:
        code_key = key(entry['original'])
        text = replacement(entry['transformed'])
        if key(entry['transformed']) == code_key:
            raise ValueError('the transformed Material code is identical to the original')
        file = f'{shader_format}/{code_key}.hlsl'
        (folder / file).write_bytes(text.encode('utf-8'))
        rows[code_key] = {
            'key': code_key,
            'file': file,
            'sha256': hashlib.sha256(text.encode('utf-8')).hexdigest(),
            'materials': entry.get('materials', []),
            'transformation': entry.get('transformation', ''),
            'validation': entry.get('validation', {}),
        }
    manifest['replacements'] = sorted(rows.values(), key=lambda row: row['key'])
    manifest_path.write_text(json.dumps(manifest, indent=2), encoding='utf-8')
    return manifest_path


def apply(source: str, manifest_path: Path) -> tuple[str, str | None]:
    """Reference of the hook behaviour (tests, offline checks): (source, applied key or None)."""
    manifest_path = Path(manifest_path)
    manifest = json.loads(manifest_path.read_text(encoding='utf-8'))
    code_key = key(source)
    row = next((r for r in manifest['replacements'] if r['key'] == code_key), None)
    if row is None:
        return source, None
    body = (manifest_path.parent / row['file']).read_bytes()
    if hashlib.sha256(body).hexdigest() != row['sha256']:
        body = body.replace(b'\r\n', b'\n')
        if hashlib.sha256(body).hexdigest() != row['sha256']:
            raise ValueError('Material code replacement hash mismatch')
    text = body.decode('utf-8')
    start, end = find_function(source)
    return source[:start] + text + source[end:], code_key
