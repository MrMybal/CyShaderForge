"""Collect and verify full 0.6 graphs without modifying retained SQLite histories."""

import argparse
import json
import hashlib
import difflib
import os
from pathlib import Path
from types import SimpleNamespace
import xml.etree.ElementTree as ET
from cyshaderforge import __version__
from cyshaderforge.project import ROOT, digest, write_json
from cyshaderforge.backend import create_backend
from cyshaderforge.history import History
from cyshaderforge.experiment import verify_experiment, export_variant

SCENES = {'descriptor-buffers', 'descriptor-textures', 'sequence-buffer', 'sequence-texture', 'ray-query'}


def qualified_environment(recorded, current):
    """Preserve the original identity; allow only the separately tested probe-timeout patch."""
    if recorded == current:
        return recorded
    snapshot = ROOT / 'data/reports/advanced/qualified-core/cyshaderforge'
    live = ROOT / 'app/cyshaderforge'

    def manifest(root):
        return {
            p.relative_to(root).as_posix(): digest(p)
            for p in sorted(root.rglob('*'))
            if p.is_file() and p.suffix in ('.py', '.json')
        }

    old = manifest(snapshot)
    new = manifest(live)
    sha = hashlib.sha256(json.dumps(old, sort_keys=True).encode()).hexdigest()
    assert sha == recorded['implementation_sha256'], 'Missing/mismatching qualified source snapshot'
    assert {**current, 'implementation_sha256': sha} == recorded, (
        'A compiler, worker, driver, layer or other condition changed'
    )
    changed = {name for name in old.keys() | new.keys() if old.get(name) != new.get(name)}
    assert changed == {'backend.py', 'vulkan_backend.py'}, changed
    diff = []
    for name in sorted(changed):
        before = (snapshot / name).read_text(encoding='utf8')
        after = (live / name).read_text(encoding='utf8')
        expected = before.replace(
            '        self.adapter,self.debug=adapter,debug\n',
            '        self.adapter,self.debug=adapter,debug\n        self.probe_timeout=max(20,min(timeout,120))\n',
        ).replace('timeout=20,', 'timeout=self.probe_timeout,')
        assert after == expected, 'The delivery change exceeds the qualified probe-timeout correction'
        diff.extend(
            difflib.unified_diff(
                before.splitlines(True), after.splitlines(True), fromfile='qualified/' + name, tofile='delivery/' + name
            )
        )
    path = snapshot.parent / 'probe-timeout.diff'
    content = ''.join(diff)
    if path.exists():
        assert path.read_text(encoding='utf8') == content
    else:
        path.write_text(content, encoding='utf8')
    return recorded


def verify(folder, backend):
    data = json.loads((folder / 'report.json').read_text(encoding='utf8'))
    env = qualified_environment(data['environment'], backend.environment())
    checks = json.loads((folder / 'checksums.json').read_text(encoding='utf8'))
    for relative, sha in checks.items():
        assert digest(folder / relative) == sha, relative
    with History(folder / 'experiment', writable=False) as h:
        verify_experiment(h, SimpleNamespace(environment=lambda: env))
        for v in h.variants():
            if v['status'] == 'baseline' or v['status'].startswith('valid_'):
                c = v['result']['compilation']
                assert digest(Path(c['artifact'])) == c['sha256']
                for item in c.get('pipeline', {}).get('stages', {}).values():
                    assert digest(Path(item['artifact'])) == item['sha256']
    for measurement in (folder / 'experiment').glob('variants/*/benchmark/**/measurement.json'):
        m = json.loads(measurement.read_text(encoding='utf8'))
        assert m['validation']['passed'] and not m.get('validation_errors', [])
        if data['project']['name'].startswith('sequence-'):
            assert m['pass_count'] == 3 and set(m['pass_statistics']) == {'prepare', 'adjust', 'finish'}
            assert all(len(values) == len(m['samples_us']) for values in m['pass_samples_us'].values())
        if data['project']['name'] == 'ray-query':
            assert (
                m['acceleration_structures'][0]['triangles'] == 2 and m['acceleration_structures'][0]['instances'] == 3
            )
    return data


def collect(args):
    if args.destination.exists():
        raise ValueError('Choose a new evidence destination')
    backend = create_backend(args.backend, adapter=args.adapter, debug=True)
    current = backend.environment()
    cases = []
    env = None
    for report in sorted(args.pytest_root.glob('test_advanced_real_cycle*/export/report.json')):
        data = verify(report.parent, backend)
        name = data['project']['name']
        assert name in SCENES
        if env is None:
            env = data['environment']
        else:
            assert env == data['environment']
        receipt = json.loads((report.parent / 'integration-result.json').read_text(encoding='utf8'))
        selected = next(v for v in data['variants'] if v['id'] == receipt['variant'])
        assert selected['status'].startswith('valid_') and selected['result']['benchmarks']
        assert all(c['passed'] and c['oracle']['passed'] for c in selected['result']['validation'].values())
        rejected = [v for v in data['variants'] if v['status'].startswith('rejected_')]
        assert sum(v['status'] == 'rejected_validation' for v in rejected) == 1
        assert sum(v['status'] == 'rejected_error' for v in rejected) == (1 if name.startswith('descriptor-') else 0)
        assert all(not v['result']['benchmarks'] for v in rejected)
        target = args.destination / name
        export_variant(report.parent / 'experiment', target, receipt['variant'])
        verify(target, backend)
        cases.append(
            {
                'id': name,
                'report': name + '/report.json',
                'sha256': digest(target / 'report.json'),
                'verified_cases': list(selected['result']['validation']),
                'incorrect_rejected': sum(v['status'] == 'rejected_validation' for v in rejected),
                'incompatible_rejected': sum(v['status'] == 'rejected_error' for v in rejected),
            }
        )
    assert {c['id'] for c in cases} == SCENES
    write_json(
        args.destination / 'qualification.json',
        {
            'schemaVersion': 1,
            'application_version': __version__,
            'backend': args.backend,
            'adapter': args.adapter,
            'environment': env,
            'delivery_environment': current,
            'qualified_core': '../qualified-core/cyshaderforge',
            'cases': cases,
            'scope': 'Conformance on the retained qualified core and current native workers; separate delivery MCP regression after a probe-timeout-only correction; no general speedup claim',
        },
    )
    print(args.destination)


def summarize(args):
    root = args.root
    configurations = []
    tests = []
    lines = [
        '# Qualification des trois jalons 0.6',
        '',
        'Les cinq démonstrateurs réalisent le cycle charger, compiler, exécuter, comparer à un oracle CPU, mesurer, proposer un candidat correct, rejeter un candidat incorrect et exporter l’historique. Les mesures sont conservées sans gain général revendiqué.',
        '',
        '| Backend | GPU | Pilote | Cycles complets | Cas par variante | Erreurs numériques rejetées | ABI refusées |',
        '|---|---|---|---:|---:|---:|---:|',
    ]
    for name in ('d3d12-nvidia', 'd3d12-amd', 'vulkan-nvidia', 'vulkan-amd'):
        folder = root / name
        q = json.loads((folder / 'qualification.json').read_text(encoding='utf8'))
        backend = create_backend(q['backend'], adapter=q['adapter'], debug=True)
        assert backend.environment() == q['delivery_environment']
        qualified_environment(q['environment'], q['delivery_environment'])
        assert {c['id'] for c in q['cases']} == SCENES
        for case in q['cases']:
            report = folder / case['report']
            assert digest(report) == case['sha256']
            verify(report.parent, backend)
        count = sum(len(c['verified_cases']) for c in q['cases'])
        wrong = sum(c['incorrect_rejected'] for c in q['cases'])
        incompatible = sum(c['incompatible_rejected'] for c in q['cases'])
        hw = q['environment']['hardware']
        lines.append(
            f"| {q['backend']} | {hw['name']} ({hw['device_type']}) | {hw['driver_version']} | 5 | {count} | {wrong} | {incompatible} |"
        )
        configurations.append(
            {
                'id': name,
                'qualification_sha256': digest(folder / 'qualification.json'),
                'cases_per_variant': count,
                'environment': q['environment'],
                'delivery_environment': q['delivery_environment'],
            }
        )
    for file in sorted(root.glob('tests-*.xml')):
        suites = list(ET.parse(file).getroot().iter('testsuite'))
        result = {
            key: sum(int(s.attrib.get(key, 0)) for s in suites) for key in ('tests', 'failures', 'errors', 'skipped')
        }
        assert result['failures'] == result['errors'] == 0
        tests.append({'file': file.name, 'sha256': digest(file), **result})
    ui = json.loads((root / 'ui-smoke.json').read_text(encoding='utf-8-sig'))
    assert len(ui['captures']) == 3
    for capture in ui['captures']:
        assert (
            capture['exit_code'] == 0
            and capture['visually_inspected']
            and digest(root / capture['capture']) == capture['sha256']
        )
    cli = verify(root / 'cli-ray-query-vulkan', create_backend('vulkan', adapter=0, debug=True))
    assert (
        cli['project']['name'] == 'ray-query'
        and sum(v['status'] == 'rejected_validation' for v in cli['variants']) == 1
    )
    assert all(
        v['result']['validation'] and len(v['result']['validation']) == 6
        for v in cli['variants']
        if v['status'] == 'baseline' or v['status'].startswith('valid_')
    )
    resumed_folder = root / 'resume-sequence-vulkan'
    saved = json.loads((resumed_folder / 'report.json').read_text(encoding='utf8'))
    layer_settings = saved['environment']['layer_environment']
    previous = {k: os.environ.get(k) for k in layer_settings}
    try:
        for key, value in layer_settings.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        resumed = verify(resumed_folder, create_backend('vulkan', adapter=0, debug=saved['environment']['debug_layer']))
    finally:
        for key, value in previous.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
    assert (
        resumed['project']['name'] == 'sequence-buffer'
        and len(resumed['variants']) == 3
        and all(v['status'] == 'baseline' or v['status'].startswith('valid_') for v in resumed['variants'])
    )
    lines += [
        '',
        'Tableaux : SRV/UAV structurés, constant buffers, textures et samplers, indices 0/1/2, quatre tailles d’entrée. Deux tailles de tableaux modifiées sont rejetées avant dispatch par configuration.',
        '',
        'Multipasse : trois passes dans une seule liste de commandes/command buffer, allocations conservées sur GPU, barrières UAV/storage, buffer et texture intermédiaires. Les tests vérifient les sorties finales, le reset entre répétitions, les domaines hérités ou fixes, les temps totaux et les séries/statistiques par passe. Les trois artefacts liés sont exportés.',
        '',
        'RayQuery : triangles opaques, trois instances, masques 0/1/2/3, six fixtures, oracle CPU indépendant pour impacts, identifiants, primitives et distances. BLAS/TLAS natifs construits avant les mesures. Le coût de préparation est dans upload_wall_ms ; il ne s’agit pas d’un benchmark GPU séparé de construction AS.',
        '',
        'Les candidats corrects changent numthreads de 64 à 32. Les variantes qui ne gagnent pas ou dont les mesures sont instables restent dans le graphe. Les gains sont classés sur le temps total et les paires AB/BA ; les temps par passe servent au diagnostic. Un timestamp sous résolution ne fournit aucun gain numérique.',
        '',
        'La matrice et les régressions natives utilisent D3D12 debug et Vulkan validation/synchronisation ; les erreurs bloquent les mesures. Les cycles MCP utilisent leur environnement normal, sans debug. Les cartes sont testées successivement, un seul backend à la fois. Les horloges, températures, puissance et charge extérieure restent non contrôlées. Les pilotes, matériels/LUID/UUID, versions et SHA des compilateurs/workers/cœur, options, dispatchs et échantillons bruts accompagnent chaque graphe.',
        '',
        'Les exports sont vérifiés en lecture seule : SHA de chaque fichier, sources/includes/fixtures et artefacts sélectionnés et liés pour tous les nœuds valides. Le cœur exact de la matrice est archivé dans qualified-core/cyshaderforge avec son empreinte d’origine. Après la matrice, la détection DirectX a répondu en 19 à 29 secondes, dépassant le délai de 20 secondes. Le seul changement livré ensuite concerne ce délai de détection, aligné sur le worker (60 secondes par défaut, borné à 20..120). Les workers natifs, compilateurs, mesures et anciens environnements sont inchangés. Le collecteur contrôle les deux fichiers modifiés, le diff exact et tous les autres champs de l’environnement. Les régressions CPU et MCP/GPU sont exécutées sur le cœur livré. Les preuves de développement restent dans data/test-work/advanced et les versions précédentes.',
        '',
        '## Tests conservés',
        '',
    ]
    lines += [f"- {t['file']} : {t['tests'] - t['skipped']} réussis, {t['skipped']} ignorés." for t in tests]
    lines += [
        '',
        'Le MCP stdio exerce aussi les tableaux, séquences et RayQuery avec export avant suppression de la tâche. Une expérience séquence Vulkan issue du MCP est ensuite reprise par la CLI sur le cœur livré : nouveau candidat validé/mesuré et nouvel export à trois nœuds. Les réglages de layers différents ont été refusés ; les réglages enregistrés ont été restaurés pour la reprise. Voir resume-sequence-vulkan/ et resume-smoke.json. Les régressions couvrent compute classique, structures/float3, raster et mesh. Les trois captures du lanceur/CyUI ont été inspectées et sont associées à ui-smoke.json.',
        '',
        '## Reproduire',
        '',
        'Voir app/docs/ADVANCED_REPLAY.md. Générer make_advanced_demo.py, construire les workers et lancer test_advanced.py avec CYSF_GPU_TEST=1, CYSF_EXTENDED_DEBUG=1, CYSF_TEST_BACKEND et CYSF_TEST_ADAPTER. Pour Vulkan, configurer le layer et VK_LAYER_ENABLES=VK_VALIDATION_FEATURE_ENABLE_SYNCHRONIZATION_VALIDATION_EXT.',
        '',
        'Conserver avec : python app/scripts/qualify_advanced.py collect --pytest-root DOSSIER --backend BACKEND --adapter INDEX --destination NOUVEL_EXPORT. Vérifier et générer ce rapport avec : python app/scripts/qualify_advanced.py summarize.',
        '',
        'Restent : pipelines ray tracing dédiés et shader tables, qualification RayQuery raster/mesh, géométries ray indexées/procédurales/dynamiques, séquences mixtes compute/raster, indexation non uniforme/bindless, compteurs Append/Consume et intégrations Unreal/Quest. Intel et ARM ne sont pas qualifiés sur ce poste.',
    ]
    (root / 'VALIDATION.md').write_text('\n'.join(lines) + '\n', encoding='utf8')
    write_json(
        root / 'validation-summary.json',
        {
            'schemaVersion': 1,
            'application_version': __version__,
            'configurations': configurations,
            'tests': tests,
            'qualified_core_manifest_sha256': digest(root / 'qualified-core/manifest.json'),
            'probe_timeout_diff_sha256': digest(root / 'qualified-core/probe-timeout.diff'),
            'cli_demo_report_sha256': digest(root / 'cli-ray-query-vulkan/report.json'),
            'ui_smoke_sha256': digest(root / 'ui-smoke.json'),
            'resumed_sequence_report_sha256': digest(root / 'resume-sequence-vulkan/report.json'),
            'resume_smoke_sha256': digest(root / 'resume-smoke.json'),
            'passed_test_executions': sum(t['tests'] - t['skipped'] for t in tests),
        },
    )
    print(root / 'VALIDATION.md')


def main():
    p = argparse.ArgumentParser()
    sub = p.add_subparsers(dest='command', required=True)
    c = sub.add_parser('collect')
    c.add_argument('--pytest-root', type=Path, required=True)
    c.add_argument('--destination', type=Path, required=True)
    c.add_argument('--backend', choices=['d3d12', 'vulkan'], required=True)
    c.add_argument('--adapter', type=int, required=True)
    s = sub.add_parser('summarize')
    s.add_argument('--root', type=Path, default=ROOT / 'data/reports/advanced')
    args = p.parse_args()
    (collect if args.command == 'collect' else summarize)(args)


if __name__ == '__main__':
    main()
