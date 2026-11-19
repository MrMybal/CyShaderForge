"""Audit the retained delivery artifacts and generate the readable qualification report."""

import json
import xml.etree.ElementTree as ET
from pathlib import Path
from cyshaderforge.project import ROOT, digest, write_json
from qualify_ray_pipelines import verify

root = ROOT / 'data/reports/ray-pipelines'
configurations = []
lines = [
    '# Qualification des trois jalons ray tracing 0.7',
    '',
    'Pipelines dédiés triangles (raygeneration/miss/closesthit), anyhit/callable et AABB procédurales avec intersection. Les six étapes sont sélectionnées à tour de rôle dans des cycles complets SDK CyShaderForge : référence, oracle CPU, candidat équivalent, erreur volontaire, benchmark et export.',
    '',
    '| Backend | GPU | Type | Pilote | Cycles complets | Cas par variante | Erreurs numériques rejetées |',
    '|---|---|---|---|---:|---:|---:|',
]
for name in ('d3d12-nvidia', 'd3d12-amd', 'vulkan-nvidia', 'vulkan-amd'):
    folder = root / name
    q = json.loads((folder / 'qualification.json').read_text(encoding='utf8'))
    for case in q['cases']:
        report = folder / case['report']
        assert digest(report) == case['sha256']
        verify(report.parent, q['environment'])
    assert len(q['cases']) == 6
    hw = q['environment']['hardware']
    count = sum(len(c['case_ids']) for c in q['cases'])
    lines.append(f"| {q['backend']} | {hw['name']} | {hw['device_type']} | {hw['driver_version']} | 6 | {count} | 6 |")
    configurations.append(
        {
            'id': name,
            'qualification_sha256': digest(folder / 'qualification.json'),
            'environment': q['environment'],
            'cycles': 6,
            'cases_per_variant': count,
            'wrong_variants_rejected': 6,
        }
    )
tests = []
for file in sorted(root.glob('tests-*.xml')):
    suites = list(ET.parse(file).getroot().iter('testsuite'))
    counts = {key: sum(int(s.attrib.get(key, 0)) for s in suites) for key in ('tests', 'failures', 'errors', 'skipped')}
    assert counts['failures'] == counts['errors'] == 0, file
    tests.append({'file': file.name, 'sha256': digest(file), **counts})
for file, sha in json.loads((root / 'source-manifest.json').read_text(encoding='utf8')).items():
    assert digest(ROOT / file) == sha, file
smoke = json.loads((root / 'integration-smoke.json').read_text(encoding='utf8'))
assert smoke['cli']['passed'] and smoke['resume_after_mcp_cleanup']['passed']
for capture in smoke['ui']['captures']:
    assert (
        capture['exit_code'] == 0
        and capture['visually_inspected']
        and digest(root / capture['file']) == capture['sha256']
    )
lines += [
    '',
    '## Portée des vérifications',
    '',
    '24 graphes complets, 36 cas par configuration pour chaque variante correcte (référence et candidat), 24 variantes numériques incorrectes rejetées avant benchmark. Oracles indépendants pour les triangles et les sphères ; tests de masques, instances, rayons inversés, distance minimale/maximale, intérieur de sphère et grilles 1D/2D/3D. Les fichiers qualification.json listent chaque cas et son rapport.',
    '',
    'Les couches de débogage DirectX et Vulkan, avec validation de synchronisation Vulkan, étaient actives pour cette matrice. Les rapports ne contiennent aucune erreur de validation des essais retenus. Les conditions de charge, puissance, horloges et température n’étaient pas contrôlées ; les mentions de configuration standard dans les libellés ne constituent pas une mesure de ces paramètres. Les petits dispatchs permettent de vérifier le chemin de mesure, sans démontrer un gain de jeu ou un gain général.',
    '',
    'Les candidats de contrôle retenus compilent en programmes identiques : leurs échantillons restent conservés, mais speedup/gain valent null et aucun ne peut être promu comme amélioré. La comparaison inclut toutes les étapes liées. Cette correction de classement a été retestée dans toute la matrice finale ; les essais antérieurs restent séparés dans diagnostics/pre-binary-guard.',
    '',
    '## Tests et intégration',
    '',
    '| Résultat JUnit | Tests | Échecs | Erreurs | Ignorés |',
    '|---|---:|---:|---:|---:|',
]
for t in tests:
    lines.append(f"| {t['file']} | {t['tests']} | {t['failures']} | {t['errors']} | {t['skipped']} |")
lines += [
    '',
    'Les tests supplémentaires vérifient les contrats CPU, le refus d’un module dont l’étape diffère du projet, les chemins compute/raster/mesh existants, MCP stdio réel et la survie de l’export à la fermeture de sa tâche. Le cycle CLI et une nouvelle proposition depuis un export MCP après suppression de la tâche sont conservés avec leurs reçus. Les captures CyUI ont été inspectées visuellement ; elles couvrent le projet, la prise en charge et le diff des variantes. Voir integration-smoke.json.',
    '',
    '## Limite observée sur le pilote NVIDIA',
    '',
    'En DXR sur RTX 3090 / pilote 610.47 / Windows 10.0.19044, un callable reprenant directement le payload mixte de résultat de 16 octets provoque DXGI_ERROR_DRIVER_INTERNAL_ERROR pendant CreateStateObject. Anyhit seul et un callable à structure dédiée de 4 octets passent. Modifier la récursion, le budget ou le DXC n’a pas supprimé ce cas. L’essai de création/dispatch avec le payload mixte réussit sur AMD, sans établir la cause générale de l’erreur NVIDIA. Le démonstrateur retenu utilise le payload dédié. La reproduction échouée et ses variantes sont conservées dans diagnostics/mixed-callable-dxr-nvidia ; elles sont exclues des preuves réussies.',
    '',
    '## Reproduction',
    '',
    'Compiler avec app/scripts/build.ps1. Les sources et oracles sont générés par app/scripts/make_ray_pipeline_demo.py. Exécuter app/tests/test_ray_pipeline.py avec CYSF_GPU_TEST=1, CYSF_TEST_BACKEND=d3d12 ou vulkan, CYSF_TEST_ADAPTER égal à l’indice retourné par devices et CYSF_EXTENDED_DEBUG=1. Pour Vulkan, configurer VK_LAYER_PATH et VK_LAYER_ENABLES comme indiqué dans la documentation. Toujours utiliser un nouveau dossier --basetemp.',
    '',
    'Le contrat est documenté dans app/docs/RAY_PIPELINES.md. Les ressources et les tables restent bornées : un groupe hit, un miss et un callable facultatif, géométries statiques, aucun argument local de shader record. Plusieurs groupes, géométries indexées/dynamiques, Unreal, Intel et ARM/Quest restent à étendre ou à qualifier. La validation est empirique sur les cas listés ; aucune inférence LLM distante n’a été utilisée pour produire les variantes de contrôle.',
]
(root / 'VALIDATION.md').write_text('\n'.join(lines) + '\n', encoding='utf8')
write_json(
    root / 'validation-summary.json',
    {
        'application_version': '0.7.0',
        'configurations': configurations,
        'tests': tests,
        'integration': smoke,
        'source_manifest_sha256': digest(root / 'source-manifest.json'),
        'gain_claim': None,
        'limitations': [
            'NVIDIA DXR mixed callable payload reproduced',
            'one hit group and no local record data',
            'Unreal/Intel/ARM/Quest unqualified',
        ],
    },
)
print(root / 'VALIDATION.md')
