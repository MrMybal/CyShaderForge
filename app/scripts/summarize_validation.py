"""Produce the delivery matrix from retained real measurements, never estimates."""

from pathlib import Path
from datetime import datetime, timezone
import json
import re
import statistics
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from cyshaderforge.project import ROOT, write_json, digest


def main():
    reports = ROOT / 'data/reports'
    configurations = []
    lines = []
    for key in ('nvidia', 'amd'):
        path = reports / key / 'report.json'
        report = json.loads(path.read_text(encoding='utf-8'))
        candidate = next(v for v in report['variants'] if v['metadata'].get('provider') == 'SDK-fixture')
        metrics = {}
        for case, measurement in candidate['result']['benchmarks'].items():
            metrics[case] = {
                **{k: v for k, v in measurement.items() if k != 'rounds'},
                'baseline_median_us': statistics.median(r['baseline']['median_us'] for r in measurement['rounds']),
                'candidate_median_us': statistics.median(r['candidate']['median_us'] for r in measurement['rounds']),
                'max_sample_cv': max(r[k]['cv'] for r in measurement['rounds'] for k in ('baseline', 'candidate')),
            }
        item = {
            'id': key,
            'configuration_id': report['configuration_id'],
            'environment': report['environment'],
            'conditions': report['conditions'],
            'variant': candidate['id'],
            'status': candidate['status'],
            'test_cases': list(candidate['result']['validation']),
            'metrics': metrics,
            'rejected_variants': [
                {k: v[k] for k in ('id', 'status', 'reason')}
                for v in report['variants']
                if v['status'].startswith('rejected_')
            ],
            'report': key + '/report.json',
            'report_sha256': digest(path),
        }
        if key == 'amd':
            item['hardware_annotation'] = {
                'classification': 'integrated_gpu',
                'source': 'user clarification, 2026-11-04',
                'note': 'The AMD measurements apply to this iGPU; original DXGI evidence is preserved.',
            }
        configurations.append(item)
    summary = {
        'schemaVersion': 1,
        'generated_utc': datetime.now(timezone.utc).isoformat(),
        'automated_tests': {'nvidia_full': 16, 'amd_gpu': 4, 'inspector_shader_checks': 183},
        'ui': {
            'themes': ['mid-grey', 'light-grey', 'amber-night', 'violet', 'navy'],
            'languages': ['en', 'fr'],
            'native_launcher_exit_code': 0,
        },
        'llm': {
            'primary': 'CyToolsCore MCP/SDK external agent',
            'live_inference_tested': False,
            'compatible_http_transport': 'deterministic local stub',
        },
        'configurations': configurations,
    }
    write_json(reports / 'validation-summary.json', summary)
    lines = [
        '# Mesures de livraison — 4 novembre 2026',
        '',
        'Mesures réelles du stencil compute HLSL fourni. Les variantes de ce démonstrateur sont déterministes ; aucune inférence de modèle n’est revendiquée.',
        '',
        '16 tests passent sur la RTX 3090 (12 tests de contrats/transport et 4 tests GPU). Les 4 tests GPU passent aussi sur l’iGPU AMD. Cette identification iGPU a été précisée par l’utilisateur ; les données DXGI brutes restent conservées. Les tests shaders de CyGPUInspector donnent 183 contrôles, aucun échec.',
        '',
        'Le lanceur Windows termine avec le code 0. Les cinq thèmes CyUI et l’interface française ont été exécutés ; captures dans `ui/`.',
        '',
        '| GPU / pilote DXGI | Cas | Original apparié µs | Variante µs | Réduction de temps | Statut |',
        '|---|---|---:|---:|---:|---|',
    ]
    for config in configurations:
        hw = config['environment']['hardware']
        gpu_name = hw['name'] + (' (iGPU)' if config['id'] == 'amd' else '')
        for case, m in config['metrics'].items():
            lines.append(
                f"| {gpu_name} / {hw['driver_version']} | {case} | {m['baseline_median_us']:.3f} | {m['candidate_median_us']:.3f} | {100 * m['gain_fraction']:.2f} % | {config['status']} |"
            )
    lines += [
        '',
        'Les temps du tableau sont les médianes des médianes des quatre passages appariés. Le gain est calculé à partir de la médiane des rapports appariés ; il peut différer légèrement du rapport des deux colonnes arrondies.',
        '',
        'Chaque passage : 10 échauffements, 31 timestamps GPU, un dispatch par échantillon. Ordre AB/BA alterné sur quatre paires. Réinitialisation, transferts, compilation et pipeline exclus de l’intervalle GPU. Seuil de gain 3 %, CV maximal 10 %, chaque paire et chaque cas doivent passer.',
        '',
        'Neuf cas vérifiés : 1, 63, 64, 65, 129, 257, 1021, 65536 et 262144 éléments ; entrées fixées, zéros et débordements. Les références sont aussi vérifiées contre un oracle CPU indépendant. Des tests GPU distincts vérifient float32 et int32.',
        '',
        'Sur l’iGPU AMD, le gain inférieur à 1 % ne passe pas le seuil : le nœud reste un intermédiaire correct. Le shader volontairement faux est rejeté avant tout benchmark sur les deux GPU. Le HLSL syntaxiquement invalide est également conservé comme rejet de compilation.',
        '',
        'Conditions : tests CLI, horloges et puissance non verrouillées, charges externes/température ambiante non enregistrées. Les rapports contiennent les identités DXGI, versions, hashes et tous les échantillons. Ces résultats concernent uniquement ce stencil sur cette machine.',
        '',
        '## Preuves et reproduction',
        '',
        '- `nvidia/report.json`, `amd/report.json` : rapports portables et graphes complets dans les sous-dossiers `experiment/`.',
        '- `tests-nvidia.txt`, `tests-amd.txt`, `inspector-shader-tests.txt` : sorties de tests.',
        '- `validation-summary.json` : mêmes résultats sous forme structurée.',
        '- Reproduction : `app/scripts/demo.ps1 -Adapter INDEX` depuis la racine, avec un nouveau dossier d’export.',
        '',
        'Vulkan, Intel, ARM64/Adreno/Quest, plugin Unreal et mesure en scène restent hors validation de cette livraison. Voir `app/docs/VALIDATION.md` et `app/docs/INTEGRATION.md`.',
    ]
    (reports / 'VALIDATION.md').write_text('\n'.join(lines) + '\n', encoding='utf-8')
    print(reports / 'VALIDATION.md')


if __name__ == '__main__':
    main()
