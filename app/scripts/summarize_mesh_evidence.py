"""Verify retained mesh graphs, files and final binaries before writing the report."""

import json
from pathlib import Path
import xml.etree.ElementTree as ET
from cyshaderforge.project import ROOT, digest, write_json
from cyshaderforge.backend import create_backend
from cyshaderforge.history import History
from cyshaderforge.experiment import verify_experiment


def main():
    root = ROOT / 'data/reports/mesh'
    configurations = []
    lines = [
        '# Qualification mesh/amplification 0.5',
        '',
        'Exécutions réelles sous Windows x64. Les candidats passent numthreads de 32 à 16 ; cette qualification démontre la conformité sur les cas fournis, sans gain général de shader ou de jeu revendiqué.',
        '',
        '| Backend | GPU | Pilote | Pipelines complets | Cas vérifiés par variante | Variantes incorrectes rejetées |',
        '|---|---|---|---:|---:|---:|',
    ]
    for name in ('d3d12-nvidia', 'd3d12-amd', 'vulkan-nvidia', 'vulkan-amd'):
        folder = root / name
        q = json.loads((folder / 'qualification.json').read_text(encoding='utf8'))
        env = q['environment']
        backend = create_backend(q['backend'], adapter=q['adapter'], debug=env['debug_layer'])
        assert backend.environment() == env and len(q['cases']) == 9
        count = 0
        wrong = 0
        graphs = []
        for case in q['cases']:
            report = folder / case['report']
            assert digest(report) == case['sha256']
            checks = json.loads((report.parent / 'checksums.json').read_text(encoding='utf8'))
            # Export manifest lists every relative file and its digest.
            for relative, sha in checks.items():
                assert digest(report.parent / relative) == sha
            with History(report.parent / 'experiment', writable=False) as history:
                verify_experiment(history, backend)
                for v in history.variants():
                    if v['status'] == 'baseline' or v['status'].startswith('valid_'):
                        compiled = v['result']['compilation']
                        assert digest(Path(compiled['artifact'])) == compiled['sha256']
                        for item in compiled['pipeline']['stages'].values():
                            assert digest(Path(item['artifact'])) == item['sha256']
            data = json.loads(report.read_text(encoding='utf8'))
            receipt = json.loads((report.parent / 'integration-result.json').read_text(encoding='utf8'))
            v = next(v for v in data['variants'] if v['id'] == receipt['variant'])
            assert v['status'].startswith('valid_')
            assert all(c['passed'] and c['oracle']['passed'] for c in v['result']['validation'].values())
            for b in v['result']['benchmarks'].values():
                if b.get('comparable') is False:
                    assert b['speedup'] is None and b['gain_fraction'] is None and not b['improved']
            count += len(v['result']['validation'])
            wrong += case['incorrect_variants_rejected_before_benchmark']
            graphs.append(case['id'])
        negative = q.get('negative_contract')
        assert negative
        negative_report = folder / negative['report']
        assert digest(negative_report) == negative['sha256']
        for relative, sha in json.loads((negative_report.parent / 'checksums.json').read_text(encoding='utf8')).items():
            assert digest(negative_report.parent / relative) == sha
        with History(negative_report.parent / 'experiment', writable=False) as history:
            verify_experiment(history, backend)
        hw = env['hardware']
        lines.append(
            f"| {q['backend']} | {hw['name']} ({hw['device_type']}) | {hw['driver_version']} | {len(graphs)} | {count} | {wrong} |"
        )
        configurations.append(
            {
                'id': name,
                'environment': env,
                'verified_graphs': graphs,
                'verified_case_count_per_variant': count,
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
        'Les neuf pipelines couvrent mesh seul, amplification avec payload, grilles multi-groupes 3D, grilles de groupes enfants, SRV/UAV dans les étapes mesh et amplification, attributs par primitive et SV_CullPrimitive, MSAA 4x avec depth/stencil, et dispatch API vide. Les 22 cas par configuration incluent plusieurs couleurs et du culling sans géométrie. Les compteurs UAV contrôlent la réinitialisation entre répétitions.',
        '',
        'Chaque original et candidat correct passe un oracle CPU. Les huit shaders volontairement incorrects par configuration sont rejetés avant benchmark. Les tests refusent aussi le payload incompatible, une entrée payload sans amplification, une allocation de sortie excessive, les dimensions de groupes excessives et les changements de numthreads interdits. Les allocations Vulkan utilisent une borne conservatrice avec granularité du GPU ; le cas de tableau de 66 sommets/496 octets par sommet vérifie le dépassement après arrondi ou le rejet préalable par le compilateur.',
        '',
        'Les timestamps nuls restent des zéros : under_resolution, comparable=false, speedup/gain_fraction=null et classement sans gain numérique. Les timestamps positifs d’un dispatch API vide peuvent mesurer des coûts de commande/passe ; ils ne démontrent aucun travail ni accélération du mesh shader. Le temps GPU englobe le lancement, ses éventuels groupes enfants, la passe raster et la terminaison des écritures ; clear, transferts, compilation, création du pipeline et résolution MSAA couleur sont séparés.',
        '',
        'D3D12 utilise la couche de debug avec erreurs/corruptions bloquantes. Vulkan utilise VK_LAYER_KHRONOS_validation et la validation de synchronisation. Les mesures conservées ne contiennent pas d’erreur de validation Vulkan. Les deux GPU ont pu être qualifiés en parallèle, un seul backend à la fois par carte. Horloges, puissance, température et autres charges restent non contrôlées ; les ratios et classifications bruts restent expérimentaux dans leurs conditions enregistrées.',
        '',
        'Les exports comprennent sources/includes, artefacts liés, fixtures/oracles, mesures brutes, compilation/options, pilote, UUID/LUID, capacités et limites, graphe SQLite et checksums. Chaque graphe est vérifié contre le cœur, les compilateurs et workers livrés. Les preuves de développement et anciennes versions restent archivées avec leurs environnements d’origine.',
        '',
        '## Reproduire',
        '',
        'Exécuter make_mesh_demo.py après installation/build. Définir CYSF_GPU_TEST=1, CYSF_TEST_BACKEND=d3d12 ou vulkan, CYSF_TEST_ADAPTER=indice retourné par devices et CYSF_EXTENDED_DEBUG=1. Pour Vulkan, configurer VK_LAYER_PATH et VK_LAYER_ENABLES=VK_VALIDATION_FEATURE_ENABLE_SYNCHRONIZATION_VALIDATION_EXT.',
        '',
        'Avec le Python privé : python -m pytest app/tests/test_mesh.py -q --basetemp NOUVEAU_DOSSIER --junitxml RAPPORT.xml. Créer le dossier parent de basetemp auparavant. Conserver les preuves avec collect_mesh_evidence.py --pytest-root CE_DOSSIER --backend BACKEND --adapter INDEX --debug --destination NOUVEL_EXPORT. Le collecteur refuse une divergence d’environnement. La génération du rapport est assurée par summarize_mesh_evidence.py.',
        '',
        'Le lanceur et CyUI ont passé trois smoke tests (sortie 0) : projet amplification, capacités mesh Vulkan et comparaison d’une variante à timings sous résolution. Les captures ont été inspectées et leurs empreintes figurent dans ui-smoke.json.',
        '',
        '## Tests conservés',
        '',
    ]
    lines += [f"- {t['file']} : {t['tests'] - t['skipped']} réussis, {t['skipped']} ignorés." for t in tests]
    lines += [
        '',
        'Le MCP stdio est exercé sur compute, raster et mesh, avec export avant nettoyage de la tâche. Les régressions comprennent pipelines classiques pixel/hull/texturé, MRT, stencil, MSAA et ressources float3/structurées. Les captures CyUI et les contrôles du lanceur sont conservés séparément dans ce dossier.',
        '',
        'Restent : replay ray tracing, mesh indirect/multiview et fonctionnalités optionnelles non activées, bindless/ressources avancées, lectures depth/stencil MSAA, export SV_StencilRef, replay multipasse et connecteurs Unreal/Android/Quest. Intel et ARM ne sont pas qualifiés ici.',
    ]
    write_json(
        root / 'validation-summary.json',
        {
            'schemaVersion': 1,
            'application_version': '0.5.0',
            'scope': 'Mesh/task conformance only; no general speedup claim',
            'configurations': configurations,
            'tests': tests,
        },
    )
    (root / 'VALIDATION.md').write_text('\n'.join(lines) + '\n', encoding='utf8')
    print(root / 'VALIDATION.md')


if __name__ == '__main__':
    main()
