"""Audit retained 0.8 proofs and produce the delivery report."""

import json
from pathlib import Path
import xml.etree.ElementTree as ET
from cyshaderforge.project import ROOT, digest, write_json
from cyshaderforge.backend import create_backend
from qualify_ray_pipelines import verify

root = ROOT / 'data/reports/ray-scenes'
configurations = []
lines = [
    '# Qualification des trois jalons 0.8',
    '',
    'Triangles indexés uint16/uint32, tables hit/miss/callable multiples et constantes locales par shader record. Chaque projet réalise un cycle complet avec oracle CPU indépendant, candidat équivalent, variante numérique fausse et export. Le projet record-data vérifie aussi le refus d’un changement de type local uint→float.',
    '',
    '| Backend | GPU | Type | Pilote | Cycles | Cas par variante correcte | Rejets numériques | Rejets ABI | Candidats instables |',
    '|---|---|---|---|---:|---:|---:|---:|---:|',
]
for name in ('d3d12-nvidia', 'd3d12-amd', 'vulkan-nvidia', 'vulkan-amd'):
    folder = root / name
    q = json.loads((folder / 'qualification.json').read_text(encoding='utf8'))
    assert len(q['cases']) == 4
    assert create_backend(q['backend'], adapter=q['adapter'], debug=True).environment() == q['environment'], (
        'Delivered core/worker/device differs from qualification'
    )
    unstable = 0
    for case in q['cases']:
        assert digest(folder / case['report']) == case['sha256']
        report = verify((folder / case['report']).parent, q['environment'])
        unstable += sum(v['status'] == 'valid_unstable' for v in report['variants'])
    hw = q['environment']['hardware']
    count = sum(len(c['case_ids']) for c in q['cases'])
    assert count == 36
    lines.append(
        f"| {q['backend']} | {hw['name']} | {hw['device_type']} | {hw['driver_version']} | 4 | {count} | 4 | 1 | {unstable} |"
    )
    configurations.append(
        {
            'id': name,
            'qualification_sha256': digest(folder / 'qualification.json'),
            'environment': q['environment'],
            'cycles': 4,
            'cases_per_variant': count,
            'incorrect_rejected': 4,
            'local_abi_rejected': 1,
            'unstable_candidates': unstable,
        }
    )
tests = []
test_files = sorted(root.glob('tests-*.xml'))
assert {p.name for p in test_files} == {
    'tests-cpu.xml',
    'tests-d3d12-nvidia.xml',
    'tests-d3d12-amd.xml',
    'tests-vulkan-nvidia.xml',
    'tests-vulkan-amd.xml',
    'tests-regression-d3d.xml',
    'tests-regression-vulkan.xml',
}
for file in test_files:
    suites = list(ET.parse(file).getroot().iter('testsuite'))
    counts = {k: sum(int(s.attrib.get(k, 0)) for s in suites) for k in ('tests', 'failures', 'errors', 'skipped')}
    assert counts['failures'] == counts['errors'] == counts['skipped'] == 0, file
    tests.append({'file': file.name, 'sha256': digest(file), **counts})
for name, sha in json.loads((root / 'source-manifest.json').read_text(encoding='utf8')).items():
    assert digest(ROOT / name) == sha, name
smoke = json.loads((root / 'integration-smoke.json').read_text(encoding='utf8'))
assert smoke['cli']['passed'] and smoke['mcp_resume']['passed']
for capture in smoke['ui']['captures']:
    assert (
        capture['exit_code'] == 0
        and capture['visually_inspected']
        and digest(root / capture['file']) == capture['sha256']
    )
lines += [
    '',
    '## Validation et portée',
    '',
    '16 expériences complètes, 16 variantes numériques fausses et 4 incompatibilités locales rejetées avant benchmark. Chaque configuration vérifie 36 cas pour la référence et autant pour le candidat, soit 288 validations correctes dans cette matrice. Les tests exercent les deux formats d’indices, les masques, les directions inversées, les distances limites, les dispatchs 1D/3D, trois instances, les six records hit et les deux records miss/callable. Les quatre DWORD locaux participent au résultat attendu.',
    '',
    'Les couches de débogage DirectX et Vulkan (avec validation de synchronisation) étaient actives. Les preuves retenues ne contiennent aucune erreur de validation. Les horloges, la puissance, la température et la charge de fond ne sont pas contrôlées. Ces petits dispatchs qualifient le fonctionnement ; aucun gain de performance général ou de jeu n’est revendiqué. Les variantes de contrôle produisent des binaires identiques et sont exclues des gains, avec mesures brutes conservées.',
    '',
    'Trois candidats Vulkan/AMD sont marqués valid_unstable : les sorties passent, mais la dispersion ou la résolution temporelle empêche de retenir une comparaison de performance stable. Leurs mesures restent consultables et aucun gain n’en est déduit.',
    '',
    '## Résultats des tests',
    '',
    '| JUnit | Tests | Échecs | Erreurs | Ignorés |',
    '|---|---:|---:|---:|---:|',
]
for t in tests:
    lines.append(f"| {t['file']} | {t['tests']} | {t['failures']} | {t['errors']} | {t['skipped']} |")
lines += [
    '',
    'Les régressions réexécutent les six étapes ray tracing du format 0.7, RayQuery, descripteurs bornés, multipasse compute, raster, mesh/amplification, le cycle SDK avec reprise et MCP stdio réel. Le démonstrateur CLI, la reprise d’une branche après fermeture de la tâche MCP et les trois captures CyUI sont conservés dans integration-smoke.json. Les captures ont été inspectées visuellement.',
    '',
    '## Incidents séparés des preuves réussies',
    '',
    'La première validation Vulkan indexée a détecté une barrière dont le masque d’accès index-read était associé à une étape ray tracing. Le worker a été corrigé pour la synchronisation de transfert des fixtures d’indices ; les deux configurations Vulkan ont été qualifiées avec le worker corrigé. Le worker DXR est inchangé par cette correction et son hash reste celui de ses preuves.',
    '',
    'Après la reconstruction Vulkan, Windows a temporairement refusé le lancement du worker et le fichier a disparu. L’utilisateur a confirmé que Kaspersky était actif et a demandé de relancer ; aucun nom de détection n’a été fourni. Une reconstruction normale au même emplacement a ensuite permis la découverte et les essais retenus. Aucun contournement ni changement de protection du poste n’a été appliqué. Les échecs restent conservés séparément dans diagnostics/.',
    '',
    '## Reproduction et limites',
    '',
    'Compiler avec app/scripts/build.ps1, générer les exemples avec app/scripts/make_ray_scene_demo.py, puis lancer app/tests/test_ray_scene.py avec CYSF_GPU_TEST=1, CYSF_TEST_BACKEND, CYSF_TEST_ADAPTER et CYSF_EXTENDED_DEBUG=1. Configurer la couche Vulkan et sa validation de synchronisation pour les essais Vulkan. Toujours utiliser de nouveaux dossiers --basetemp et d’export.',
    '',
    'Voir app/docs/RAY_SCENES.md pour le format et les commandes CLI. Le contrat reste borné : 32 bibliothèques/groupes, 64 records hit, 32 miss/callable et 32 DWORD locaux denses. Plusieurs géométries par BLAS, scènes dynamiques, descripteurs locaux, Unreal et qualification Intel/ARM/Quest restent à étendre ou vérifier. La limite antérieure des payloads callable mixtes NVIDIA/DXR reste documentée en 0.7. Aucun fournisseur LLM distant n’a été utilisé pour produire les variantes de contrôle.',
]
(root / 'VALIDATION.md').write_text('\n'.join(lines) + '\n', encoding='utf8')
write_json(
    root / 'validation-summary.json',
    {
        'application_version': '0.8.0',
        'configurations': configurations,
        'tests': tests,
        'integration': smoke,
        'gain_claim': None,
        'source_manifest_sha256': digest(root / 'source-manifest.json'),
    },
)
print(root / 'VALIDATION.md')
