"""Delivery matrix based exclusively on retained conformance evidence."""

import json
import xml.etree.ElementTree as ET
from cyshaderforge.project import ROOT, digest, write_json


def main():
    root = ROOT / 'data/reports/support'
    configurations = []
    rows = []
    for name in ('d3d12-nvidia', 'd3d12-amd', 'vulkan-nvidia', 'vulkan-amd'):
        file = root / name / 'qualification.json'
        q = json.loads(file.read_text(encoding='utf8'))
        executed = [c for c in q['cases'] if c['scope'] == 'executed_validated_measured']
        compiled = [c for c in q['cases'] if c['scope'] == 'compilation_only']
        assert len(executed) == 22 and len(compiled) == 3
        for case in compiled:
            scope = json.loads((file.parent / case['report']).read_text())
            assert (
                scope['scope'] == 'compilation_only' and scope['validated'] is False and scope['benchmarked'] is False
            )
            if 'artifact_sha256' in case:
                assert digest((file.parent / case['report']).with_name('shader.bin')) == case['artifact_sha256']
        environments = {}
        incorrect = 0
        for case in executed:
            report = json.loads((file.parent / case['report']).read_text(encoding='utf8'))
            receipt = json.loads((file.parent / case['report']).with_name('integration-result.json').read_text())
            v = next(v for v in report['variants'] if v['id'] == receipt['variant'])
            assert v['status'].startswith('valid_')
            assert all(c['passed'] and c.get('oracle', {}).get('passed') for c in v['result']['validation'].values())
            assert v['result']['benchmarks']
            assert digest(file.parent / case['report']) == case['report_sha256']
            env = report['environment']
            environments[json.dumps(env, sort_keys=True)] = env
            for rejected in report['variants']:
                if rejected['status'] == 'rejected_validation':
                    assert not rejected['result']['benchmarks']
                    incorrect += 1
        hw = next(iter(environments.values()))['hardware']
        configurations.append(
            {
                'id': name,
                'hardware': hw,
                'executed_cases': len(executed),
                'compilation_only_cases': len(compiled),
                'deliberate_incorrect_variants_rejected': incorrect,
                'environments': list(environments.values()),
                'qualification': name + '/qualification.json',
                'qualification_sha256': digest(file),
            }
        )
        rows.append(
            f"| {q['backend']} | {hw['name']} ({hw.get('device_type', '')}) | {hw['driver_version']} | {len(executed)} | {len(compiled)} | {incorrect} |"
        )
    tests = []
    for file in sorted(root.glob('tests-*.xml')):
        suites = list(ET.parse(file).getroot().iter('testsuite'))
        item = {
            'file': file.name,
            **{k: sum(int(s.attrib.get(k, 0)) for s in suites) for k in ('tests', 'errors', 'failures', 'skipped')},
            'sha256': digest(file),
        }
        assert item['failures'] == item['errors'] == 0
        tests.append(item)
    write_json(
        root / 'validation-summary.json',
        {
            'schemaVersion': 1,
            'scope': 'Conformance, not speedup evidence',
            'configurations': configurations,
            'tests': tests,
        },
    )
    lines = [
        '# Qualification de prise en charge 0.3',
        '',
        'Exécutions réelles sous Windows x64, DXC, DirectX 12 et Vulkan 1.2. Les variantes de conformité sont des identités ; **aucun gain d’optimisation n’est revendiqué**. Les timestamps GPU servent à vérifier le parcours de mesure et restent dans chaque graphe.',
        '',
        '| Backend | GPU | Pilote | Scénarios exécutés/validés/mesurés | Compilation seule | Variantes incorrectes rejetées |',
        '|---|---|---|---:|---:|---:|',
        *rows,
        '',
        'Par configuration : 15 scénarios de ressources et 7 pipelines raster. Ressources : structures mixtes, float4, float3 de stride 12, raw/typed buffers, CBV dans un autre espace, textures 1D/2D/3D/array, sampler linéaire, calculs/stockage float16, uint16, float64 et uint64. Raster : vertex, pixel, geometry, hull, domain, image texturée et vertex/index buffers uint16. Les images et sorties numériques sont comparées à des oracles CPU indépendants.',
        '',
        'Mesh, amplification et bibliothèque ray tracing (raygeneration, miss, closesthit, anyhit, intersection, callable) sont compilés réellement en DXIL/SPIR-V. Ils ne sont ni exécutés ni qualifiés comme équivalents/plus rapides. Les résultats portent scope=compilation_only, validated=false et benchmarked=false.',
        '',
        'Les contrôles négatifs rejettent les shaders délibérément faux avant benchmark. Des tests distincts refusent les sorties depth/stencil ou MRT que le contexte actuel ne représente pas. Les tests incluent aussi le MCP stdio compute/raster, la conservation des exports après purge des tâches, les délais/annulations et le démonstrateur historique.',
        '',
        '## Tests conservés',
        '',
    ]
    for item in tests:
        lines.append(
            f"- {item['file']} : {item['tests'] - item['skipped']} passés, {item['skipped']} ignorés, aucun échec."
        )
    lines += [
        '',
        'Les JUnit conservent les tests complets et leurs compléments pendant la stabilisation du contrat 0.3. Le test float3 vérifie la correction finale du layout HLSL sous Vulkan. Les quatre qualifications ont ensuite été rejouées intégralement avec les binaires et le cœur livrés : hashes et 25 scénarios par configuration sont conservés. Les exports du premier contrat sont archivés dans initial-contract-build/ sans réécriture de leurs environnements.',
        '',
        '## Portée et reproduction',
        '',
        'Chaque dossier contient qualification.json, les rapports, sources, artefacts et graphes reprenables. Chaque mesure conserve le GPU/UUID ou LUID, le pilote, options/profils, étapes liées, formats, tailles, dispatch/draw, résultats, échantillons et dispersion. Les rapports individuels conservent leur environnement de mesure ; inspection_environment dans le manifeste décrit seulement le processus de collecte.',
        '',
        'Les deux GPU Vulkan ont été exercés avec VK_LAYER_KHRONOS_validation et validation de synchronisation, sans erreur signalée. Les deux cartes ont été qualifiées en parallèle, un seul backend par carte à la fois ; cette charge connue est consignée dans chaque rapport et les timings de conformité ne servent à aucune revendication de gain. Les conditions de debug sont dans les environnements individuels. Les captures CyUI sont dans ../ui/support-*.png. Horloges, puissance, température et charges externes restent non contrôlées. Aucune performance de jeu ou de scène Unreal n’est établie.',
        '',
        'Reproduire : CYSF_GPU_TEST=1, CYSF_TEST_BACKEND=d3d12 ou vulkan, CYSF_TEST_ADAPTER=indice retourné par devices, puis python -m pytest -q. Pour conserver directement les preuves : app/scripts/qualify_support.py --backend BACKEND --adapter INDEX --destination NOUVEAU_DOSSIER. --debug exige la couche Khronos installée/configurée pour Vulkan.',
        '',
        'Consulter app/docs/SUPPORT_MATRIX.md pour les limites : une cible couleur, pas encore de contexte depth/stencil/blend/MRT/MSAA/bindless, replay mesh/ray et connecteur Unreal/Quest à développer. Les preuves 0.1/0.2 restent conservées avec leurs propres hashes.',
    ]
    (root / 'VALIDATION.md').write_text('\n'.join(lines) + '\n', encoding='utf8')
    print(root / 'VALIDATION.md')


if __name__ == '__main__':
    main()
