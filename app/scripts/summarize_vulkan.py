"""Summarize retained Vulkan measurements without inventing or mixing timings."""

import json
import statistics
import xml.etree.ElementTree as ET
from cyshaderforge.project import ROOT, digest, write_json


def main():
    root = ROOT / 'data/reports/vulkan'
    configurations = []
    lines = [
        '# Vérification Vulkan 0.2 — 4 novembre 2026',
        '',
        'Compute HLSL réel, DXC SPIR-V, Vulkan 1.2 sous Windows x64. Deux expériences indépendantes ; aucune comparaison de vitesse entre backends.',
        '',
        '| GPU / pilote Vulkan | Cas | Original apparié µs | Variante µs | Réduction de temps | CV max | Statut |',
        '|---|---|---:|---:|---:|---:|---|',
    ]
    for name in ('nvidia', 'amd'):
        file = root / name / 'report.json'
        report = json.loads(file.read_text(encoding='utf-8'))
        candidate = next(v for v in report['variants'] if v['id'] == report['selected'])
        # The demo exports the explicitly requested correct candidate, even when
        # it is intermediate and the automatically selected node remains baseline.
        receipt = json.loads((file.parent / 'integration-result.json').read_text())
        candidate = next(v for v in report['variants'] if v['id'] == receipt['variant'])
        assert candidate['status'] in ('valid_improved', 'valid_intermediate', 'valid_unstable')
        assert len(candidate['result']['validation']) == 9
        rejected = [v for v in report['variants'] if v['status'] == 'rejected_validation']
        assert rejected and all(v['result']['benchmarks'] == {} for v in rejected)
        hardware = report['environment']['hardware']
        metrics = {}
        for case, m in candidate['result']['benchmarks'].items():
            metrics[case] = {
                **{k: v for k, v in m.items() if k != 'rounds'},
                'baseline_median_us': statistics.median(r['baseline']['median_us'] for r in m['rounds']),
                'candidate_median_us': statistics.median(r['candidate']['median_us'] for r in m['rounds']),
                'maximum_sample_cv': max(r[k]['cv'] for r in m['rounds'] for k in ('baseline', 'candidate')),
            }
            a = metrics[case]
            lines.append(
                f"| {hardware['name']} ({hardware['device_type']}) / {hardware['driver_version']} | {case} | {a['baseline_median_us']:.3f} | {a['candidate_median_us']:.3f} | {100 * a['gain_fraction']:.2f} % | {a['maximum_sample_cv']:.3f} | {candidate['status']} |"
            )
        configurations.append(
            {
                'id': name,
                'configuration_id': report['configuration_id'],
                'environment': report['environment'],
                'conditions': report['conditions'],
                'variant': candidate['id'],
                'status': candidate['status'],
                'metrics': metrics,
                'tested_cases': list(candidate['result']['validation']),
                'incorrect_rejected_before_benchmark': True,
                'report': name + '/report.json',
                'report_sha256': digest(file),
            }
        )
    tests = {}
    for file in sorted((ROOT / 'data/reports').glob('tests-*.xml')):
        if 'vulkan' not in file.name and 'regression' not in file.name:
            continue
        suites = ET.parse(file).getroot().iter('testsuite')
        suites = list(suites)
        tests[file.name] = {
            key: sum(int(s.attrib.get(key, 0)) for s in suites) for key in ('tests', 'failures', 'errors', 'skipped')
        }
        tests[file.name]['sha256'] = digest(file)
        assert tests[file.name]['failures'] == tests[file.name]['errors'] == 0
    write_json(
        root / 'validation-summary.json',
        {'schemaVersion': 1, 'configurations': configurations, 'automated_tests': tests},
    )
    lines += [
        '',
        'Médianes des quatre passages appariés, 10 échauffements et 31 timestamps par passage. Le gain utilise la médiane des rapports appariés ; chaque paire et chaque cas doivent dépasser 3 %, avec un CV maximal de 10 %, pour obtenir valid_improved.',
        '',
        'Neuf cas vérifiés contre la référence, elle-même vérifiée contre un oracle CPU indépendant : tailles 1, 63, 64, 65, 129, 257, 1021, 65536 et 262144. La variante erronée est rejetée avant benchmark sur les deux GPU. Le déroulage correct est déterministe ; aucune inférence LLM réelle n’est revendiquée.',
        '',
        'Les copies de réinitialisation, upload, readback, compilation et création de pipeline sont exclus des timestamps GPU. Les rapports conservent leurs temps muraux séparés et les échantillons bruts dans experiment/variants/.',
        '',
        'Conditions déclarées : CLI, aucune charge GPU lancée volontairement, horloges/puissance non verrouillées, charges externes et température ambiante non enregistrées. Ces résultats appartiennent à ce stencil, ce GPU, ce pilote, ce compilateur et ces conditions. Un résultat instable ou intermédiaire ne constitue pas un gain retenu.',
        '',
        '## Contrôles automatisés',
        '',
    ]
    for name, item in tests.items():
        lines.append(f"- {name} : {item['tests'] - item['skipped']} passés, {item['skipped']} ignorés, aucun échec.")
    lines += [
        '',
        'Les tests comprennent les protocoles MCP/SDK, la reprise/export SPIR-V, float32/int32, changement de numthreads et groupes incomplets, bindings et dtype, contrat de constants, push constants/textures refusés, mémoire partagée, somme wave, resets et limites de dispatch. Les délais/annulations appartiennent au ProcessWorker CyToolsCore réel.',
        '',
        'La validation Khronos de l’API et des synchronisations est enregistrée séparément dans api-validation.json ; ses timings ne servent pas au tableau de gains. Les captures CyUI sont dans ../ui/vulkan-*.png.',
        '',
        '## Reproduire',
        '',
        'Depuis la racine : app/scripts/demo.ps1 -Backend vulkan -Adapter INDEX, avec un nouveau dossier de sortie. Lire d’abord cysf devices --backend vulkan ; les indices sont propres au backend. app/docs/VULKAN.md décrit l’installation, les options et les limites.',
        '',
        'Qualifiés ici : NVIDIA RTX 3090 et AMD Radeon intégré sous Windows x64. Intel, Linux, ARM64, Adreno/Quest, textures et intégration Unreal restent non qualifiés ou prévus. Les preuves historiques D3D12 0.1 sont conservées séparément.',
    ]
    (root / 'VALIDATION.md').write_text('\n'.join(lines) + '\n', encoding='utf-8')
    print(root / 'VALIDATION.md')


if __name__ == '__main__':
    main()
