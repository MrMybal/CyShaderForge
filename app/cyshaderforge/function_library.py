"""Reusable exact function replacements with retained, scoped GPU evidence."""

import hashlib
import json
from pathlib import Path
from cytools_core.storage import RuntimeLock
from .hlsl_functions import analyze, fingerprint, lex
from .history import History, VALID, utc
from .project import confined, write_json

LIMIT = 32 * 1024**2


def _tokens(text):
    return [t.value for t in lex(text)[0]]


class FunctionLibrary:
    def __init__(self, directory):
        self.directory = Path(directory).resolve()
        self.path = self.directory / 'library.json'

    def _load(self):
        if not self.path.exists():
            return {'schemaVersion': 1, 'kind': 'CyShaderForge.FunctionLibrary', 'entries': {}}
        if self.path.stat().st_size > LIMIT:
            raise ValueError('Function library exceeds 32 MiB')
        result = json.loads(self.path.read_text(encoding='utf-8'))
        if result.get('kind') != 'CyShaderForge.FunctionLibrary' or result.get('schemaVersion') != 1:
            raise ValueError('Unsupported function library')
        for key, item in result['entries'].items():
            if key != fingerprint(item['replacement']):
                raise ValueError('Function library replacement checksum mismatch')
        return result

    def record(self, experiment, variant, function_id, contract):
        if (
            not isinstance(contract, dict)
            or not isinstance(contract.get('input_domain'), str)
            or not contract['input_domain'].strip()
        ):
            raise ValueError('Provide a nonempty input_domain in the explicit function contract')
        if len(json.dumps(contract, allow_nan=False).encode()) > 16384:
            raise ValueError('Function contract exceeds 16 KiB')
        from .memory import snapshot
        from .experiment import compare_outputs

        evidence = snapshot(experiment, variant)
        if evidence['context']['mode'] != 'standalone':
            raise ValueError('Record numerical function evidence from a standalone experiment')
        with History(Path(experiment), writable=False) as h:
            node = h.get(variant)
            baseline = h.get(h.setting('baseline'))
            project = h.setting('project')
            if node['status'] not in VALID or node['parent'] != baseline['id']:
                raise ValueError('Use a numerically valid direct child of the original')
            expected = {c['id'] for c in project['tests']}
            if set(node['result'].get('validation', {})) != expected:
                raise ValueError('Incomplete function validation cases')
            for case in expected:
                ref = baseline['result']['validation'][case]
                actual = node['result']['validation'][case]
                if (
                    not actual.get('passed')
                    or not compare_outputs(project, ref['outputs'], actual['outputs'])['passed']
                ):
                    raise ValueError('Saved function outputs failed independent revalidation')
            original = evidence['sources']['reference']
            candidate = evidence['sources']['after']
        before = analyze(original)
        after = analyze(candidate)
        matches = [f for f in before['functions'] if f['exact_id'] == function_id]
        if len(matches) != 1:
            raise ValueError('Select one unambiguous original function ID')
        old = matches[0]
        new = [
            f
            for f in after['functions']
            if f['name'] == old['name'] and _tokens(f['signature']) == _tokens(old['signature'])
        ]
        if len(new) != 1:
            raise ValueError('The function signature or overload changed')
        new = new[0]
        if _tokens(original[: old['start']] + original[old['end'] :]) != _tokens(
            candidate[: new['start']] + candidate[new['end'] :]
        ):
            raise ValueError('The candidate changed code outside the selected function')
        if new['exact_id'] == old['exact_id']:
            raise ValueError('Function has no lexical change')
        replacement = {
            'original_id': old['exact_id'],
            'candidate_id': new['exact_id'],
            'name': old['name'],
            'signature': old['signature'],
            'original': original[old['start'] : old['end']],
            'candidate': candidate[new['start'] : new['end']],
            'contract': contract,
            'original_dependency_ids': old['dependency_ids'],
            'candidate_dependency_ids': new['dependency_ids'],
        }
        key = fingerprint(replacement)
        observation = {
            'id': evidence['observation_id'],
            'experiment': str(Path(experiment).resolve()),
            'variant': variant,
            'outcome': evidence['outcome'],
            'context': evidence['context'],
            'target': evidence.get('target'),
            'cases': sorted(expected),
            'comparison': project['comparison'],
            'constraints': project['constraints'],
            'test_project_sha256': fingerprint(project),
            'test_cases': project['tests'],
            'compilation': project['source'],
            'resources': project['resources'],
            'created': utc(),
        }
        self.directory.mkdir(parents=True, exist_ok=True)
        lock = RuntimeLock(self.directory / 'library.lock.sqlite3')
        try:
            catalog = self._load()
            entry = catalog['entries'].setdefault(key, {'replacement': replacement, 'observations': {}})
            recorded = observation['id'] not in entry['observations']
            if recorded:
                entry['observations'][observation['id']] = observation
            encoded = json.dumps(catalog, ensure_ascii=False, indent=2).encode()
            if len(encoded) > LIMIT:
                raise ValueError('Function library capacity reached; no replacement saved')
            write_json(self.path, catalog)
            return {'key': key, 'recorded': recorded, 'entry': entry, 'automatic_promotion': False}
        finally:
            lock.close()

    def query(self, function_id=''):
        rows = [
            {'key': key, **item}
            for key, item in self._load()['entries'].items()
            if not function_id or item['replacement']['original_id'] == function_id
        ]
        return {
            'directory': str(self.directory),
            'entries': rows,
            'count': len(rows),
            'scope': 'Reusable tested source edits; evidence is limited to its inputs/compiler/GPU. Target contexts require validation.',
        }

    def hints(self, code, target=None):
        """Exact replacements available for this source, best evidence on this target first."""
        from .targets import describe, label

        try:
            ids = {f['exact_id'] for f in analyze(code)['functions']}
        except ValueError as exc:
            return {'entries': [], 'error': str(exc), 'usage': 'Function discovery failed; no replacement suggested.'}
        target_id = (target or {}).get('id')
        matches = []
        rank = {'measured_gain': 0, 'validated_only': 1, 'no_gain': 2}
        for key, entry in self._load()['entries'].items():
            r = entry['replacement']
            if r['original_id'] not in ids:
                continue
            observations = []
            for o in entry['observations'].values():
                t = o.get('target') or describe(o['context'])
                observations.append(
                    {
                        'id': o['id'],
                        'outcome': o['outcome'],
                        'configuration_id': o['context']['configuration_id'],
                        'target_id': t['id'],
                        'target': label(t),
                        'same_target': bool(target_id and t['id'] == target_id),
                    }
                )
            best = min(((not o['same_target'], rank.get(o['outcome'], 3)) for o in observations), default=(True, 3))
            matches.append(
                (
                    best,
                    key,
                    {
                        'key': key,
                        'function_id': r['original_id'],
                        'name': r['name'],
                        'candidate': r['candidate'][:16000],
                        'contract': r['contract'],
                        'observations': observations,
                        'measured_on_this_target': any(
                            o['same_target'] and o['outcome'] == 'measured_gain' for o in observations
                        ),
                        'requires_target_validation': True,
                    },
                )
            )
        matches.sort(key=lambda m: (m[0], m[1]))
        return {
            'entries': [m[2] for m in matches[:8]],
            'available': len(matches),
            'usage': 'Reuse the exact edit and its test contract. Prefer entries measured on this target; still compile/validate the complete shader here. Historical performance is not inherited.',
        }

    def apply(self, key, source, destination):
        item = self._load()['entries'].get(key)
        if item is None:
            raise ValueError('Unknown function replacement')
        p = Path(source).resolve()
        target = Path(destination).resolve()
        if target.exists():
            raise ValueError('Choose a new candidate destination')
        if p.stat().st_size > 2 * 1024**2:
            raise ValueError('HLSL source exceeds 2 MiB')
        code = p.read_text(encoding='utf-8-sig')
        replacement = item['replacement']
        matches = [f for f in analyze(code)['functions'] if f['exact_id'] == replacement['original_id']]
        if not matches:
            raise ValueError('No exact original function match; renamed/similar matches need review')
        candidate = code
        for f in sorted(matches, key=lambda f: f['start'], reverse=True):
            candidate = candidate[: f['start']] + replacement['candidate'] + candidate[f['end'] :]
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(candidate, encoding='utf-8', newline='')
        return {
            'candidate': str(target),
            'replacements': len(matches),
            'key': key,
            'contract': replacement['contract'],
            'source_sha256': hashlib.sha256(code.encode()).hexdigest(),
            'candidate_sha256': hashlib.sha256(candidate.encode()).hexdigest(),
            'validated': False,
            'benchmarked': False,
            'requires_target_validation': True,
            'installed': False,
        }
