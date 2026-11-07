"""Check retained reports/graphs and summarize the version 0.4 raster evidence."""

import json
from pathlib import Path
import xml.etree.ElementTree as ET
from cyshaderforge.project import ROOT, digest, write_json
from cyshaderforge.backend import create_backend
from cyshaderforge.history import History
from cyshaderforge.experiment import verify_experiment


def main():
    root = ROOT / 'data/reports/raster-states'
    configurations = []
    lines = [
        '# Validation raster 0.4',
        '',
        'Tests réels sous Windows x64. Les shaders identités servent à la conformité ; aucun gain de shader ou de jeu n’est revendiqué.',
        '',
        '| Backend | GPU | Pilote | Pipelines avec oracle CPU | Sorties volontairement fausses rejetées |',
        '|---|---|---|---:|---:|',
    ]
    for name in ('vulkan-nvidia', 'd3d12-nvidia', 'vulkan-amd', 'd3d12-amd'):
        folder = root / name
        q = json.loads((folder / 'qualification.json').read_text(encoding='utf8'))
        env = q['environment']
        backend = create_backend(q['backend'], adapter=q['adapter'], debug=env['debug_layer'])
        assert len(q['cases']) == 21
        bad = 0
        graphs = []
        for case in q['cases']:
            report = folder / case['report']
            assert digest(report) == case['sha256']
            with History(report.parent / 'experiment', writable=False) as history:
                verify_experiment(history, backend)
            data = json.loads(report.read_text(encoding='utf8'))
            assert all(
                c['passed'] and c['oracle']['passed']
                for v in data['variants']
                if v['status'].startswith('valid_') or v['status'] == 'baseline'
                for c in v['result']['validation'].values()
            )
            bad += case['incorrect_variants_rejected_before_benchmark']
            graphs.append(case['id'])
        hw = env['hardware']
        lines.append(
            f"| {q['backend']} | {hw['name']} ({hw['device_type']}) | {hw['driver_version']} | {len(graphs)} | {bad} |"
        )
        configurations.append(
            {
                'id': name,
                'environment': env,
                'verified_graphs': graphs,
                'qualification_sha256': digest(folder / 'qualification.json'),
            }
        )
    tests = []
    for file in sorted(root.glob('tests-*.xml')):
        suites = list(ET.parse(file).getroot().iter('testsuite'))
        result = {
            key: sum(int(s.attrib.get(key, 0)) for s in suites) for key in ('tests', 'failures', 'errors', 'skipped')
        }
        assert result['errors'] == result['failures'] == 0
        tests.append({'file': file.name, 'sha256': digest(file), **result})
    lines += [
        '',
        'Les 21 pipelines comprennent les 7 scènes raster précédentes et 14 nouvelles scènes : huit cibles MRT (dont une entière), blending MRT indépendant avec facteurs constants, alpha blending, masque couleur, profondeur less/greater et écriture désactivée, SV_Depth avec lecture du plan, stencil pass/fail/depth-fail avec lecture des deux plans, MSAA 4x avec/sans depth-stencil et alpha-to-coverage.',
        '',
        'Chaque référence et candidat correct passe un oracle CPU. Les variantes incorrectes modifient une couleur, uniquement la huitième cible MRT, ou uniquement SV_Depth ; elles sont rejetées avant benchmark. Les tests négatifs refusent une sortie sans attachment, un contexte ambigu, des noms/tailles incompatibles, un blend entier et les lectures depth/stencil MSAA non implémentées.',
        '',
        'La couche D3D12 de debug est active et ses erreurs/corruptions sont bloquantes. Vulkan utilise VK_LAYER_KHRONOS_validation avec la validation de synchronisation ; les mesures conservées ne contiennent aucune erreur de validation. Les qualifications des deux cartes ont pu se chevaucher ; horloges, puissance, température et charges externes ne sont pas contrôlées. Les timings enregistrés testent le parcours de mesure, sans conclusion de gain.',
        '',
        'Le temps GPU couvre le draw/passe et la terminaison des écritures, sans clear, transferts ni résolution MSAA couleur. resolve_wall_ms conserve séparément le temps mural CPU de la résolution finale, soumission/attente incluses. Le test MSAA remplit la cible et ne qualifie pas les motifs de couverture aux bords.',
        '',
        'Les hashes du cœur, des workers et compilateurs, le GPU/pilote, les commandes DXC, états, sources, oracles, snapshots et échantillons GPU sont conservés dans chaque export. Les graphes ont été vérifiés contre le cœur et les binaires livrés. Les preuves 0.3 dans ../support/ restent inchangées.',
        '',
        '## Reproduction',
        '',
        'Générer les fixtures avec make_graphics_demo.py puis make_raster_state_demo.py. Définir CYSF_GPU_TEST=1, CYSF_TEST_BACKEND=d3d12 ou vulkan, CYSF_TEST_ADAPTER=indice réel et CYSF_EXTENDED_DEBUG=1. Pour Vulkan, configurer VK_LAYER_PATH et VK_LAYER_ENABLES=VK_VALIDATION_FEATURE_ENABLE_SYNCHRONIZATION_VALIDATION_EXT.',
        '',
        'Exécuter python -m pytest app/tests/test_graphics.py -q --basetemp NOUVEAU_DOSSIER --junitxml RAPPORT.xml, puis collect_raster_state_evidence.py --pytest-root CE_DOSSIER --backend BACKEND --adapter INDEX --debug --destination NOUVEL_EXPORT. Les scripts utilisent le Python privé de runtime/python/Scripts/. Le collecteur refuse des preuves dont les hashes ne correspondent plus au logiciel courant.',
        '',
        'Le lanceur CyShaderForge.exe et l’interface CyUI ont aussi passé deux smoke tests (sortie 0) : projet MRT et onglet de capacités MSAA. Les captures ui-mrt.png et ui-coverage.png ont été inspectées ; ui-smoke.json conserve leurs empreintes.',
        '',
        '## Tests conservés',
        '',
    ]
    lines += [f"- {t['file']} : {t['tests'] - t['skipped']} réussis, {t['skipped']} ignorés." for t in tests]
    lines += [
        '',
        'Limites restantes : lectures depth/stencil MSAA, export shader de référence stencil, replay multipasse, mesh/ray, bindless, intégration Unreal et exécution Android/Quest. Voir app/docs/SUPPORT_MATRIX.md et PROJECT_FORMAT_V2.md.',
    ]
    write_json(
        root / 'validation-summary.json',
        {
            'schemaVersion': 1,
            'application_version': '0.4.0',
            'scope': 'Conformance only, no speedup claim',
            'configurations': configurations,
            'tests': tests,
        },
    )
    (root / 'VALIDATION.md').write_text('\n'.join(lines) + '\n', encoding='utf8')
    print(root / 'VALIDATION.md')


if __name__ == '__main__':
    main()
