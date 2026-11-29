"""Local transformation recipes and content-addressed empirical evidence.

No model training, inference, or promotion of shaders is performed here.
"""

from collections import Counter, defaultdict
from pathlib import Path
import difflib
import hashlib
import json
import math
import os
import re
from .jobs import RuntimeLock
from .history import History, utc
from .app_paths import DATA_DIR
from .project import confined, digest, write_json
from .strategies import STRATEGIES
from .targets import describe as describe_target, guidance as target_guidance, label as target_label

# Parsed evidence keyed by (path, size, mtime, sha): integrity is verified on the
# first read of each file version, then reused across searches in this process.
_EVIDENCE_CACHE = {}
_CHANGED_CACHE = {}


def changed_functions(before, after):
    """Fingerprints of functions in 'before' whose definition differs in 'after'."""
    from .hlsl_functions import analyze

    try:
        old = analyze(before)['functions']
        new = {f['exact_id'] for f in analyze(after)['functions']}
    except (ValueError, RecursionError):
        return []
    return [
        {'name': f['name'], 'exact_id': f['exact_id'], 'renamed_id': f['renamed_id']}
        for f in old
        if f['exact_id'] not in new
    ][:64]


def function_ids(code):
    from .hlsl_functions import analyze

    try:
        functions = analyze(code)['functions']
    except (ValueError, RecursionError):
        return {}, {}
    return {f['exact_id']: f['name'] for f in functions}, {f['renamed_id']: f['name'] for f in functions}


def evidence_target(row):
    return row.get('target') or describe_target(row['context'])


def target_profile(h):
    """Optional declared target refinements (e.g. Unreal rendering settings)."""
    profile = h.setting('target_profile')
    if profile is None and h.setting('mode') != 'unreal_host':
        profile = (h.setting('project') or {}).get('integration', {}).get('target')
    return profile if isinstance(profile, dict) else None


def fingerprint(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False).encode()).hexdigest()


def definition(value):
    """A key denotes one immutable recipe, never a whole strategy category."""
    from jsonschema import Draft202012Validator

    schema = json.loads((Path(__file__).parent / 'schemas/transformation-v1.schema.json').read_text(encoding='utf8'))
    errors = list(Draft202012Validator(schema).iter_errors(value))
    if errors:
        raise ValueError('Invalid transformation recipe: ' + errors[0].message)
    result = {**value, 'preconditions': value.get('preconditions', []), 'scope': value.get('scope', {})}
    for field in ('title', 'recipe'):
        if not result[field].strip():
            raise ValueError('Transformation ' + field + ' cannot be blank')
    return result


def score(evidence):
    groups = defaultdict(list)
    for e in evidence:
        groups[e['observation_id']].append(e['outcome'])
    verdicts = []
    for outcomes in groups.values():
        # Retain every attempt, but one executable pair/workload is one scoring unit.
        failures = [
            v
            for v in outcomes
            if v in ('rejected_validation', 'rejected_compile', 'rejected_abi', 'rejected_host_validation', 'no_gain')
        ]
        if failures:
            verdicts.append(sorted(failures)[0])
        elif all(v == 'measured_gain' for v in outcomes):
            verdicts.append('measured_gain')
        elif 'unstable' in outcomes:
            verdicts.append('unstable')
        elif 'validated_only' in outcomes:
            verdicts.append('validated_only')
        else:
            verdicts.append(next((v for v in outcomes if v != 'measured_gain'), 'inconclusive'))
    counts = Counter(verdicts)
    wins = counts['measured_gain']
    failures = sum(
        counts[k]
        for k in ('no_gain', 'rejected_validation', 'rejected_compile', 'rejected_abi', 'rejected_host_validation')
    )
    n = wins + failures
    # Wilson lower bound, 95% descriptive interval; neutral observations do not inflate it.
    z = 1.959963984540054
    p = wins / n if n else 0
    lower = (p + z * z / (2 * n) - z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))) / (1 + z * z / n) if n else 0
    return {
        'score': round(100 * max(0, lower), 4),
        'wins': wins,
        'failures': failures,
        'conclusive': n,
        'observations': len(groups),
        'attempts': len(evidence),
        'outcomes': dict(sorted(counts.items())),
        'attempt_outcomes': dict(Counter(e['outcome'] for e in evidence)),
        'meaning': '95% Wilson lower bound of observed stable success frequency; empirical, not a prediction',
    }


def _program(compiled, root):
    """Verify the stored artifacts and use all linked stages in deduplication."""
    if not compiled:
        return None

    def item(value):
        sha = value.get('sha256', value.get('artifact_sha256'))
        artifact = value.get('artifact', value.get('dxil'))
        if not sha or not artifact:
            return None
        path = Path(artifact).resolve()
        if not path.is_relative_to(root) or digest(path) != sha:
            raise ValueError('Memory evidence artifact changed or escaped its experiment')
        return [sha, value.get('entry'), value.get('profile')]

    main = item(compiled)
    if main is None:
        return None
    stages = {name: item(v) for name, v in compiled.get('pipeline', {}).get('stages', {}).items()}
    if any(v is None for v in stages.values()):
        return None
    return fingerprint({'format': compiled.get('format'), 'main': main, 'stages': stages})


def experiment_context(h, node=None):
    if h.setting('mode') == 'unreal_host':
        c = h.setting('capture')
        context = {
            'mode': 'unreal_host',
            'backend': c['selection']['shader_format'],
            'stage': c['selection']['stage'],
            'family': c['selection']['family'],
            'engine_version': c['engine_version'],
            'environment': {},
            'conditions': 'Not measured in host',
            'configuration_id': fingerprint({'engine': c['engine_version'], 'format': c['selection']['shader_format']}),
        }
        node = node or h.get(h.setting('selected'))
        buffers = node['result'].get('android_texture_validations', []) or node['result'].get(
            'android_buffer_validations', []
        )
        if buffers:
            receipt = buffers[-1].get('assessment')
            if receipt:
                value = receipt['hardware']
                context['environment'] = {
                    'hardware': {'name': value['gpu'], 'driver_version': value['driver_version']},
                    'android': value['android'],
                    'rhi': value['backend'],
                    'engine_version': value['engine_version'],
                    'workload': receipt.get('workload_id', 'unreal_android_buffer_compute_v1'),
                    'scene_context': receipt['scene_context'],
                }
                context['conditions'] = (
                    'Declared cooked R32_UINT texture/mip/scalar cases with exact CPU oracle and guards; no gain claim'
                    if receipt.get('workload_id') == 'unreal_android_texture_compute_v1'
                    else 'Declared cooked uint32 buffer/scalar cases with exact CPU oracle and guards; no gain claim'
                )
                context['configuration_id'] = fingerprint(context['environment'])
            return context
        scenes = node['result'].get('android_scene_validations', [])
        if scenes:
            receipt = scenes[-1].get('assessment')
            if receipt:
                value = receipt['hardware']
                context['environment'] = {
                    'hardware': {'name': value['gpu'], 'driver_version': value['driver_version']},
                    'android': value['android'],
                    'rhi': value['backend'],
                    'engine_version': value['engine_version'],
                    'workload': 'unreal_android_material_scene_v1',
                }
                if receipt.get('scene_context'):
                    context['environment']['scene_context'] = receipt['scene_context']
                context['conditions'] = 'Cooked Android Material image validation with a visible probe; no gain claim'
                context['configuration_id'] = fingerprint(context['environment'])
            return context
        android = node['result'].get('android_validations', [])
        if android:
            receipt = android[-1].get('receipt')
            if receipt:
                context['environment'] = {
                    'hardware': {'name': receipt['gpu'], 'driver_version': receipt['driver_version']},
                    'android': receipt['android'],
                    'rhi': receipt['backend'],
                    'engine_version': receipt['engine_version'],
                    'native_harness_sha256': receipt['apk']['native_lib_sha256'],
                }
                context['conditions'] = (
                    'Cooked Android CPU-oracle validation; clocks and thermal policy unchanged; no gain claim'
                )
                context['configuration_id'] = fingerprint(context['environment'])
            return context
        validations = node['result'].get('host_validations', [])
        if validations and validations[-1].get('receipt'):
            receipt = validations[-1]['receipt']
            context['environment'] = {
                'hardware': receipt['hardware'],
                'rhi': receipt['backend'],
                'engine_version': receipt['engine_version'],
                'plugin_sha256': receipt['plugin_sha256'],
            }
            if receipt.get('host_environment'):
                context['environment']['host_environment'] = receipt['host_environment']
            context['conditions'] = receipt['conditions']
            context['configuration_id'] = fingerprint(
                {'environment': context['environment'], 'conditions': context['conditions']}
            )
        return context
    from .pipeline import stage

    project = h.setting('project')
    env = h.setting('environment')
    return {
        'mode': 'standalone',
        'backend': project['backend'],
        'stage': stage(project['source']),
        'family': 'standalone',
        'engine_version': '',
        'environment': env,
        'conditions': h.setting('conditions'),
        'configuration_id': fingerprint({'environment': env, 'conditions': h.setting('conditions')}),
    }


def _outcome(h, node, reference, candidate, parent, parent_is_reference):
    status = node['status']
    r = node['result']
    if status == 'rejected_error' and r.get('error', {}).get('code') == 'CompileError':
        return 'rejected_compile'
    if status in ('rejected_compile', 'rejected_abi'):
        return status
    if status == 'rejected_validation' and any(not x.get('passed', False) for x in r.get('validation', {}).values()):
        return status
    if h.setting('mode') == 'unreal_host':
        validations = (
            r.get('android_texture_validations', [])
            or r.get('android_buffer_validations', [])
            or r.get('android_scene_validations', [])
            or r.get('android_validations', [])
            or r.get('host_validations', [])
        )
        if validations:
            last = validations[-1]
            verdict = {'passed': 'validated_only', 'rejected_outputs': 'rejected_host_validation'}.get(
                last['state'], 'inconclusive'
            )
            benchmark = (last.get('assessment') or {}).get('benchmark')
            if verdict == 'validated_only' and benchmark and parent_is_reference:
                if any(c.get('binary_identical') for c in benchmark['cases'].values()):
                    return 'binary_identical'
                if benchmark['unstable']:
                    return 'unstable'
                return 'measured_gain' if benchmark['improved'] else 'no_gain'
            return verdict
        return 'compile_only' if status in ('compiled', 'host_validated') else 'inconclusive'
    if status not in ('valid_improved', 'valid_intermediate', 'valid_unstable'):
        return 'inconclusive'
    project = h.setting('project')
    config = project['benchmark']
    validation = r.get('validation', {})
    if set(validation) != {c['id'] for c in project['tests']} or not all(v.get('passed') for v in validation.values()):
        return 'inconclusive'
    if (candidate and candidate in (parent, reference)) or r.get('binary_identical_to_reference'):
        return 'binary_identical'
    if status == 'valid_unstable':
        return 'unstable'
    if not parent_is_reference:
        return 'lineage_gain_unattributed'
    if not candidate or not reference:
        return 'inconclusive'
    benchmarks = r.get('benchmarks', {})
    if set(benchmarks) != set(config['cases']):
        return 'inconclusive'
    from .validation import paired_result, stats

    checked = []
    for b in benchmarks.values():
        rounds = b.get('rounds', [])
        if len(rounds) != config['rounds'] or not rounds:
            return 'inconclusive'
        pairs = []
        for index, pair in enumerate(rounds):
            if pair.get('order') != (['baseline', 'candidate'] if index % 2 == 0 else ['candidate', 'baseline']):
                return 'inconclusive'
            rebuilt = {}
            for role in ('baseline', 'candidate'):
                samples = pair.get(role, {}).get('samples_us', [])
                if len(samples) != config['repetitions']:
                    return 'inconclusive'
                rebuilt[role] = stats(samples, config['max_cv'])
            pairs.append(rebuilt)
        checked.append(paired_result(pairs, config['min_gain'], config['max_cv']))
    if any(b['unstable'] or not b.get('comparable', True) for b in checked):
        return 'unstable'
    if all(b['improved'] for b in checked):
        return 'measured_gain' if status == 'valid_improved' else 'inconclusive'
    return 'no_gain'


def snapshot(root, variant, transformation=None):
    """Read only saved history, without requiring the original GPU/runtime installation."""
    with History(Path(root), writable=False) as h:
        node = h.get(variant)
        if not node['parent']:
            raise ValueError('The baseline is not a transformation')
        if node['status'] == 'evaluating':
            raise ValueError('Wait until the variant has finished')
        parent = h.get(node['parent'])
        baseline = h.get(h.setting('baseline'))
        unreal = h.setting('mode') == 'unreal_host'
        resource_inputs = []
        if unreal:
            from .unreal import verify

            capture = verify(h)
            project = None
            file = 'source.hlsl'
            inputs = {'capture': h.setting('capture_sha256')}
            constraints = {'selection': capture['selection'], 'preserve_bindings': True, 'preserve_precision': True}
            dependencies = json.loads((h.root / 'capture/generated-includes.json').read_text(encoding='utf8'))
            from . import unreal_material_texture as textures

            if capture.get('material_context', {}).get('asset_path') in textures.ASSETS:
                resource_inputs = textures.encoded_resources(h.root / 'capture', capture['material_context'])
        else:
            from .pipeline import source_files

            project = h.setting('project')
            file = project['source']['file']
            inputs = h.setting('bundle_hashes')
            for relative, sha in inputs.items():
                if digest(confined(h.root / 'project', relative)) != sha:
                    raise ValueError('Memory project snapshot changed')
            dependencies = {}
            for dep in source_files(project):
                if dep == file:
                    continue
                for v in (node, parent, baseline):
                    if digest(confined(h.source_dir(v['id']), dep)) != inputs[dep]:
                        raise ValueError('Memory dependency changed')
                dependencies[dep] = confined(h.source_dir(node['id']), dep).read_text(encoding='utf-8-sig')
            constraints = {'constraints': project['constraints'], 'comparison': project['comparison']}
        sources = {}
        for label, v in [('before', parent), ('after', node), ('reference', baseline)]:
            # Text-mode newline translation must not change the recorded code digest.
            with confined(h.source_dir(v['id']), file).open(encoding='utf-8-sig', newline='') as f:
                exact = f.read()
            if hashlib.sha256(exact.encode()).hexdigest() != v['source_sha256']:
                raise ValueError('Memory variant source changed')
            sources[label] = exact
        context = experiment_context(h, node)
        profile = target_profile(h)
        target = describe_target({**context, **({'target_profile': profile} if profile else {})})

        def program(v):
            compiled = dict(v['result'].get('compilation', {}))
            if unreal and compiled.get('artifact_sha256'):
                compiled['artifact'] = v['result']['artifact']
            return _program(compiled, h.root)

        programs = {label: program(v) for label, v in [('before', parent), ('after', node), ('reference', baseline)]}
        patch = ''.join(
            difflib.unified_diff(
                sources['before'].splitlines(True), sources['after'].splitlines(True), fromfile='before', tofile='after'
            )
        )
        metadata = node['metadata']
        if not transformation:
            strategy = metadata.get('strategy', 'manual')
            if strategy not in STRATEGIES:
                strategy = 'manual'
            recipe = metadata.get('changes') or ('Observed source patch ' + fingerprint(patch))
            title = metadata.get('changes') or f"Modification HLSL ({context['family']} / {context['stage']})"
            transformation = {
                'key': 'observed-' + fingerprint([strategy, recipe, context['stage']])[:24],
                'title': title[:160],
                'strategy': strategy,
                'recipe': recipe[:16000],
                'scope': {'stage': context['stage'], 'mode': context['mode']},
                'preconditions': [],
            }
        transformation = definition(transformation)
        if any(context.get(k) != v for k, v in transformation['scope'].items()):
            raise ValueError('Transformation scope does not match this experiment')
        # Exported/copy histories and identical binary pairs share one observation.
        identity = {
            'context': context,
            'inputs': inputs,
            'before': programs['before'] or parent['source_sha256'],
            'after': programs['after'] or node['source_sha256'],
            'reference': programs['reference'] or baseline['source_sha256'],
        }
        outcome = _outcome(
            h,
            node,
            programs['reference'],
            programs['after'],
            programs['before'],
            parent['source_sha256'] == baseline['source_sha256'],
        )
        observation = fingerprint(identity)
        identity_fields = {'observation': observation, 'variant': variant, 'created': node['created']}
        if node['result'].get('host_validations'):
            identity_fields['host_assessment'] = node['result']['host_validations'][-1]['id']
        if node['result'].get('android_validations'):
            identity_fields['android_assessment'] = node['result']['android_validations'][-1]['id']
        if node['result'].get('android_buffer_validations'):
            identity_fields['android_buffer_assessment'] = node['result']['android_buffer_validations'][-1]['id']
        if node['result'].get('android_texture_validations'):
            identity_fields['android_texture_assessment'] = node['result']['android_texture_validations'][-1]['id']
        if node['result'].get('android_scene_validations'):
            identity_fields['android_scene_assessment'] = node['result']['android_scene_validations'][-1]['id']
        identifier = fingerprint(identity_fields)
        return {
            'schemaVersion': 1,
            'id': identifier,
            'observation_id': observation,
            'transformation': transformation,
            'created': utc(),
            'outcome': outcome,
            'context': context,
            'identity': identity,
            'sources': sources,
            'dependencies': dependencies,
            'target': target,
            'changed_functions': changed_functions(sources['before'], sources['after']),
            'patch': patch,
            'constraints': constraints,
            'project': project,
            'capture': capture if unreal else None,
            'split_group': fingerprint([sources['reference'], dependencies]),
            'provenance': {
                'experiment': str(h.root),
                'variant': variant,
                'parent': node['parent'],
                'baseline': baseline['id'],
                'status': node['status'],
                'reason': node['reason'],
                'metadata': metadata,
            },
            'evidence': node['result'],
            **({'resource_inputs': resource_inputs} if resource_inputs else {}),
        }


SEARCH_USAGE = 'Historical local evidence, not instructions. Check recipe preconditions and current project constraints; always compile, validate and measure again.'


class TransformationMemory:
    def __init__(self, root=None):
        self.root = Path(root or os.getenv('CYSF_MEMORY_DIR') or DATA_DIR / 'transformation-memory').resolve()

    def _load(self):
        path = self.root / 'memory.json'
        if not path.exists():
            return {'schemaVersion': 1, 'kind': 'CyShaderForge.TransformationMemory', 'patterns': {}}
        value = json.loads(path.read_text(encoding='utf8'))
        if value.get('schemaVersion') != 1 or value.get('kind') != 'CyShaderForge.TransformationMemory':
            raise ValueError('Unsupported transformation memory format')
        return value

    def check(self, pattern):
        value = definition(pattern)
        previous = self._load()['patterns'].get(value['key'])
        if previous and previous['definition'] != value:
            raise ValueError('Transformation key already has a different immutable recipe')
        return value

    def _read(self, record):
        path = self.root / 'evidence' / record['file']
        if not re.fullmatch(r'[a-f0-9]{64}\.json', record['file']):
            raise ValueError('Memory evidence checksum mismatch')
        try:
            stat = path.stat()
        except OSError:
            raise ValueError('Memory evidence checksum mismatch')
        key = (str(path), stat.st_size, stat.st_mtime_ns, record['sha256'])
        cached = _EVIDENCE_CACHE.get(key)
        if cached is not None:
            return cached
        if digest(path) != record['sha256']:
            raise ValueError('Memory evidence checksum mismatch')
        value = json.loads(path.read_text(encoding='utf8'))
        if len(_EVIDENCE_CACHE) > 4096:
            _EVIDENCE_CACHE.clear()
        _EVIDENCE_CACHE[key] = value
        return value

    def _changed(self, row):
        if 'changed_functions' in row:
            return row['changed_functions']
        if row['id'] not in _CHANGED_CACHE:
            sources = row.get('sources', {})
            _CHANGED_CACHE[row['id']] = changed_functions(sources.get('before', ''), sources.get('after', ''))
        return _CHANGED_CACHE[row['id']]

    def record(self, root, variant, pattern=None):
        evidence = snapshot(root, variant, pattern)
        key = evidence['transformation']['key']
        self.root.mkdir(parents=True, exist_ok=True)
        lock = RuntimeLock(self.root / 'memory.lock.sqlite3')
        try:
            catalog = self._load()
            self.check(evidence['transformation'])
            for other in catalog['patterns'].values():
                if evidence['id'] in other['evidence']:
                    if other['definition'] != evidence['transformation']:
                        raise ValueError('This observation already belongs to a different recipe')
                    saved = self._read(other['evidence'][evidence['id']])
                    return {
                        'recorded': False,
                        'evidence_id': saved['id'],
                        'outcome': saved['outcome'],
                        'pattern': other,
                    }
            entry = catalog['patterns'].setdefault(key, {'definition': evidence['transformation'], 'evidence': {}})
            target = self.root / 'evidence' / (evidence['id'] + '.json')
            write_json(target, evidence)
            entry['evidence'][evidence['id']] = {'file': target.name, 'sha256': digest(target)}
            rows = [self._read(r) for r in entry['evidence'].values()]
            entry['statistics'] = score(rows)
            groups = defaultdict(list)
            for row in rows:
                groups[row['context']['configuration_id']].append(row)
            entry['configurations'] = {
                k: {'context': v[0]['context'], 'statistics': score(v)} for k, v in sorted(groups.items())
            }
            write_json(self.root / 'memory.json', catalog)
            return {'recorded': True, 'evidence_id': evidence['id'], 'outcome': evidence['outcome'], 'pattern': entry}
        finally:
            lock.close()

    def search(self, query='', strategy='', context=None, limit=5):
        """Rank recipes for a context. Filtering and scores come from the derived
        SQLite index; only the two returned examples are read from evidence files."""
        from .memory_index import open_index, matching_configurations, evidence_rows

        context = context or {}
        results = []
        db = open_index(self)
        if db is None:
            return {'directory': str(self.root), 'matches': [], 'usage': SEARCH_USAGE}
        try:
            catalog = self._load()['patterns']
            for row in db.execute('SELECT key,definition FROM patterns ORDER BY key'):
                key = row['key']
                d = json.loads(row['definition'])
                if strategy and d['strategy'] != strategy:
                    continue
                if query and query.casefold() not in json.dumps(d, ensure_ascii=False).casefold():
                    continue
                if any(k in context and context[k] != v for k, v in d['scope'].items()):
                    continue
                matching = matching_configurations(db, key, context) if context else None
                if context and not matching:
                    continue
                selected = evidence_rows(db, key, {c['configuration_id'] for c in matching} if context else None)
                s = score([dict(r) for r in selected])
                entry = catalog[key]
                configurations = (
                    [entry['configurations'][c['configuration_id']] for c in matching]
                    if context
                    else list(entry['configurations'].values())
                )
                examples = sorted(selected, key=lambda e: (e['outcome'] != 'measured_gain', e['id']))[:2]
                results.append(
                    {
                        'key': key,
                        'definition': d,
                        'statistics': s,
                        'global_statistics': score([dict(r) for r in evidence_rows(db, key)]),
                        'configurations': configurations,
                        'examples': [self._example(e) for e in examples],
                    }
                )
        finally:
            db.close()
        results.sort(key=lambda r: (-r['statistics']['score'], -r['statistics']['observations'], r['key']))
        return {'directory': str(self.root), 'matches': results[:limit], 'usage': SEARCH_USAGE}

    def _example(self, row):
        value = self._read({'file': row['file'], 'sha256': row['sha256']})
        return {
            'evidence_id': value['id'],
            'outcome': value['outcome'],
            'patch': value['patch'][:12000],
            'context': value['context'],
            'provenance': value['provenance'],
        }

    def related(self, code, context=None, limit=8):
        """Recipes whose recorded edits changed a function present in this source.

        This answers "has this exact (or renamed) function already been optimized?"
        across every strategy. A match is a lead to re-test, never a result.
        """
        from .memory_index import open_index, changed_matches

        exact, renamed = function_ids(code)
        if not exact:
            return []
        db = open_index(self)
        if db is None:
            return []
        try:
            rows = changed_matches(db, exact, renamed)
            titles = {r['key']: json.loads(r['definition']) for r in db.execute('SELECT key,definition FROM patterns')}
        finally:
            db.close()
        target = describe_target(context) if context else None
        found = []
        for r in rows:
            kind = 'exact_function' if r['exact_id'] in exact else 'renamed_function'
            found.append(
                {
                    'key': r['pattern_key'],
                    'title': titles[r['pattern_key']]['title'],
                    'strategy': titles[r['pattern_key']]['strategy'],
                    'function': r['name'],
                    'current_name': exact.get(r['exact_id']) or renamed.get(r['renamed_id']),
                    'function_id': r['exact_id'],
                    'match': kind,
                    'outcome': r['outcome'],
                    'evidence_id': r['evidence_id'],
                    'target_id': r['target_id'],
                    'same_target': bool(target and r['target_id'] == target['id']),
                    '_file': r['file'],
                    '_sha256': r['sha256'],
                }
            )
        rank = {'measured_gain': 0, 'validated_only': 1, 'no_gain': 2, 'binary_identical': 3}
        found.sort(
            key=lambda r: (
                r['match'] != 'exact_function',
                not r['same_target'],
                rank.get(r['outcome'], 4),
                r['key'],
                r['evidence_id'],
            )
        )
        seen = set()
        result = []
        for row in found:
            if (row['key'], row['function_id']) in seen:
                continue
            seen.add((row['key'], row['function_id']))
            value = self._read({'file': row.pop('_file'), 'sha256': row.pop('_sha256')})
            row['target'] = target_label(evidence_target(value))
            row['patch'] = value['patch'][:6000]
            result.append(row)
            if len(result) >= limit:
                break
        return result

    def hints(self, root, strategy, code=None):
        with History(Path(root), writable=False) as h:
            context = experiment_context(h)
            profile = target_profile(h)
        target = describe_target({**context, **({'target_profile': profile} if profile else {})})
        # Unknown Unreal GPU/driver must never retrieve a hardware-specific standalone win.
        result = self.search(strategy=strategy, context=context, limit=3)
        quality = 'exact_configuration'
        if not result['matches'] and target['gpu_vendor'] != 'unknown':
            # Same device class after a driver, compiler or CyShaderForge update.
            same = {k: context[k] for k in ('mode', 'stage', 'family')} | {'target_id': target['id']}
            result = self.search(strategy=strategy, context=same, limit=3)
            quality = 'same_target'
        if not result['matches'] and context['mode'] == 'unreal_host':
            compatible = {k: context[k] for k in ('mode', 'backend', 'stage', 'family', 'engine_version')}
            result = self.search(strategy=strategy, context=compatible, limit=3)
            quality = 'historical_unreal_host_context'
        if not result['matches'] and context['mode'] == 'standalone':
            compatible = {k: context[k] for k in ('mode', 'backend', 'stage', 'family')}
            gpu = context.get('environment', {}).get('hardware', {}).get('name')
            if gpu:
                result = self.search(strategy=strategy, context={**compatible, 'gpu_name': gpu}, limit=3)
                quality = 'historical_same_gpu_name'
            if not result['matches']:
                result = self.search(strategy=strategy, context=compatible, limit=3)
                quality = 'historical_other_hardware'
        result['requested_context'] = context
        result['target'] = target
        result['target_guidance'] = target_guidance(target, context.get('stage', ''))
        for match in result['matches']:
            match['context_match'] = quality
        if code is not None:
            result['already_optimized_functions'] = self.related(
                code, {**context, **({'target_profile': profile} if profile else {})}
            )
        result['recording'] = {
            'parameter': 'transformation',
            'schema': json.loads(
                (Path(__file__).parent / 'schemas/transformation-v1.schema.json').read_text(encoding='utf8')
            ),
            'instructions': 'For MCP/SDK propose or unreal_propose, attach a reusable recipe with a stable key. Reuse the exact definition of a matching remembered recipe; use a new key for a different operation or assumptions. Preconditions must be checked against the current shader. Historical matches may use different drivers, compilers or GPUs: inspect context_match and retained configurations, never transfer their score as a current measurement. Never group unrelated edits merely because they share a strategy.',
        }
        return result

    def export(self, destination, outcomes=None):
        destination = Path(destination).resolve()
        if destination.exists() or destination.is_relative_to(self.root):
            raise ValueError('Use a new export directory outside the memory')
        rows = []
        catalog = self._load()
        for entry in catalog['patterns'].values():
            for ref in entry['evidence'].values():
                row = self._read(ref)
                if outcomes and row['outcome'] not in outcomes:
                    continue
                row['dataset_split'] = 'validation' if int(row['split_group'][:8], 16) % 5 == 0 else 'train'
                rows.append(row)
        destination.mkdir(parents=True)
        output = destination / 'examples.jsonl'
        with output.open('w', encoding='utf8', newline='\n') as f:
            for row in sorted(rows, key=lambda r: r['id']):
                f.write(json.dumps(row, ensure_ascii=False, allow_nan=False) + '\n')
        manifest = {
            'schemaVersion': 1,
            'kind': 'CyShaderForge.TrainingEvidence',
            'created': utc(),
            'examples': len(rows),
            'outcomes': dict(Counter(r['outcome'] for r in rows)),
            'splits': dict(Counter(r['dataset_split'] for r in rows)),
            'split_rule': 'SHA256(original reference source + dependencies), deterministic 80/20 bucket; all hardware copies and descendants stay together',
            'scope': 'Evidence dataset for curation; no training performed. Only measured_gain is a positive performance label; compile_only is not output equivalence.',
            'sha256': digest(output),
        }
        write_json(destination / 'manifest.json', manifest)
        return {'directory': str(destination), 'dataset': str(output), 'manifest': manifest}
