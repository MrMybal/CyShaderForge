"""Plan function-first work and inspect generated Material expressions, without copies."""

from collections import Counter, defaultdict
import json
from pathlib import Path
import re

from .function_index import MAX_FILES, scan
from .project import confined, digest, load_project


def plan(index, sources, *, roots=None, cancellation=None):
    work = []
    for value in sources:
        path = Path(value).resolve()
        entry = []
        capture = None
        if path.suffix.lower() == '.json':
            data = json.loads(path.read_text(encoding='utf-8-sig'))
            if data.get('producer') == 'CyShaderForge.Unreal':
                from .unreal import load_capture

                capture = load_capture(path.parent)
                entry = [capture['selection']['entry']]
                file = confined(path.parent, capture['source'])
            else:
                data = load_project(path)
                entry = [data['source']['entry']]
                file = confined(path.parent, data['source']['file'])
            selected = [file]
        elif path.is_dir():
            selected = [
                p.resolve()
                for p in path.rglob('*')
                if p.suffix.lower() in ('.hlsl', '.hlsli', '.usf', '.ush') and p.is_file()
            ]
        else:
            selected = [path]
        work.extend((p, list(roots) if roots else entry, capture) for p in selected)
    if len(work) > MAX_FILES:
        raise ValueError('Select at most 512 source files')
    if sum(p.stat().st_size for p, _, _ in work) > 64 * 1024**2:
        raise ValueError('Function campaign source input exceeds 64 MiB')
    for offset in range(0, len(sources), 16):
        scan(index, sources[offset : offset + 16], cancellation=cancellation)
    groups = {}
    programs = []
    with index._db() as db:
        for number, (file, entry, capture) in enumerate(work):
            if cancellation:
                cancellation.check()
            cached = db.execute('SELECT id,sha FROM sources WHERE path=?', (str(file),)).fetchall()
            if not cached or any(s['sha'] != digest(file) for s in cached):
                raise ValueError('Source changed during function planning')
            # One physical definition can have several observed compiler contexts.
            rows = db.execute(
                '''SELECT DISTINCT d.id,d.name,d.signature,d.token_count,d.calls,o.line,o.end_line,o.start,o.end
                FROM definitions d JOIN occurrences o ON o.definition_id=d.id JOIN sources s ON s.id=o.source_id
                WHERE s.path=? ORDER BY o.start''',
                (str(file),),
            ).fetchall()
            by = defaultdict(list)
            for f in rows:
                by[f['name']].append(f)

            def reachable(names):
                queue = [f for name in names for f in by.get(name, [])]
                seen = set()
                while queue:
                    f = queue.pop()
                    if f['id'] in seen:
                        continue
                    seen.add(f['id'])
                    for call in json.loads(f['calls']):
                        queue.extend(by.get(call, []))
                return seen

            material = reachable(['CalcPixelMaterialInputs'])
            live = reachable(entry) if entry else material
            code = file.read_text(encoding='utf-8-sig')
            material_source = '\n'.join(
                code[f['start'] : f['end']] for f in rows if f['name'] == 'CalcPixelMaterialInputs'
            )
            temps = re.findall(r'\b(?:min16float|float|half)[1-4]?\s+Local\d+\s*=\s*([^;]+);', material_source)
            expressions = Counter(re.sub(r'\s+', '', t) for t in temps)
            inputs = {
                'preshader_slots': sorted(
                    {int(n) for n in re.findall(r'Material_PreshaderBuffer\s*\[\s*(\d+)\s*\]', material_source)}
                ),
                'texcoords': sorted(
                    {int(n) for n in re.findall(r'Parameters\.TexCoords\s*\[\s*(\d+)\s*\]', material_source)}
                ),
                'textures': sorted(set(re.findall(r'\bMaterial_Texture\w*', material_source))),
                'uses_vertex_color': bool(re.search(r'\bParameters\.VertexColor\b', material_source)),
                'temporary_expressions': len(temps),
                'repeated_expression_candidates': [
                    {'expression': e, 'count': n} for e, n in expressions.items() if n > 1
                ][:32],
            }
            program = {
                'source': str(file),
                'source_sha256': cached[0]['sha'],
                'roots': entry,
                'missing_roots': [n for n in entry if n not in by],
                'declared_functions': len(rows),
                'entry_reachable_functions': len(live),
                'material_reachable_functions': len(material),
                'material_inputs': inputs,
            }
            if capture:
                program.update(context_id=capture['context_id'], selection=capture['selection'])
            programs.append(program)
            for f in rows:
                g = groups.setdefault(
                    f['id'],
                    {
                        'function_id': f['id'],
                        'name': f['name'],
                        'signature': f['signature'],
                        'token_count': f['token_count'],
                        'calls': json.loads(f['calls']),
                        'occurrences': [],
                        'entry_reachable_occurrences': 0,
                        'material_reachable_occurrences': 0,
                    },
                )
                g['occurrences'].append(
                    {
                        'file': str(file),
                        'line': f['line'],
                        'start': f['start'],
                        'end': f['end'],
                        'context_id': capture['context_id'] if capture else None,
                    }
                )
                g['entry_reachable_occurrences'] += int(f['id'] in live)
                g['material_reachable_occurrences'] += int(f['id'] in material)
    queue = sorted(
        groups.values(),
        key=lambda g: (
            g['material_reachable_occurrences'] > 0,
            g['entry_reachable_occurrences'] > 0,
            g['material_reachable_occurrences'],
            g['entry_reachable_occurrences'],
            g['token_count'],
        ),
        reverse=True,
    )
    return {
        'schemaVersion': 1,
        'kind': 'CyShaderForge.FunctionCampaignPlan',
        'programs': programs,
        'functions': queue,
        'program_count': len(programs),
        'unique_functions': len(groups),
        'material_reachable_unique_functions': sum(g['material_reachable_occurrences'] > 0 for g in queue),
        'scope': 'Conservative lexical call reachability; overloads are pooled. Declared or reachable is not proof of live SPIR-V instructions.',
        'workflow': [
            'Test one representative function with explicit input domain and dependencies.',
            'Store its replacement and evidence in the function library; reuse the source edit on exact matches.',
            'Inspect Material inputs and generated expressions; never specialize runtime uniforms without an explicit contract.',
            'Compile complete variants and compare SPIR-V bytes/operations; identical programs do not gain speed.',
            'Validate Material outputs and time different programs on the target GPU.',
        ],
        'validated': False,
        'benchmarked': False,
        'gain_claim': None,
    }
