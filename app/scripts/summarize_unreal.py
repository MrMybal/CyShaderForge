"""Audit delivered Unreal proofs and generate an honest coverage report."""

import collections
import json
from pathlib import Path
import re
import struct
import subprocess
import platform
import xml.etree.ElementTree as ET
from cyshaderforge.project import ROOT, digest, write_json
from cyshaderforge.history import History
from cyshaderforge import unreal

root = ROOT / 'data/reports/unreal55'
matrix = json.loads((root / 'compile-matrix/qualification.json').read_text(encoding='utf8'))
plugin = ROOT / 'integrations/unreal/Host/Binaries/Win64/UnrealEditor-CyShaderForge.dll'
assert digest(plugin) == matrix['plugin_sha256']


def bundle(folder):
    hashes = json.loads((folder / 'checksums.json').read_text(encoding='utf8'))
    for name, sha in hashes.items():
        assert digest(folder / name) == sha, name
    return unreal.report(folder / 'experiment')


rows = []
for case in matrix['cases']:
    folder = root / 'compile-matrix' / case['id'] / 'export'
    assert digest(folder / 'report.json') == case['sha256']
    report = bundle(folder)
    assert [n['status'] for n in report['variants']] == ['compiled', 'compiled', 'rejected_compile']
    assert all(
        not n['result']['compilation']['outputs_validated'] and not n['result']['compilation']['benchmarked']
        for n in report['variants']
    )
    s = case['selection']
    rows.append(
        f"| {case['id']} | {s['family']} | {s['shader_type']} | {s['stage']} | {s['permutation_id']} | {s['vertex_factory'] or '—'} |"
    )
assert len(rows) == 7
abi = bundle(root / 'abi-export')
assert abi['variants'][-1]['status'] == 'rejected_abi'
assert abi['variants'][-1]['result']['compilation']['compiled']
for name, count in [('mcp-export', 2), ('mcp-resumed', 3)]:
    report = bundle(root / name)
    assert len(report['variants']) == count and all(n['status'] == 'compiled' for n in report['variants'])
receipt = json.loads((root / 'mcp-receipt.json').read_text(encoding='utf8'))
finish = json.loads((root / 'finish-receipt.json').read_text(encoding='utf8'))['result']
assert receipt['original_deleted'] and finish['cleanedAt'] and not finish['cleanupPending']
resumed = unreal.report(root / 'mcp-resumed/experiment')
assert resumed['variants'][-1]['parent'] == receipt['parent']
with History(root / 'mcp-export/experiment', writable=False) as h:
    assert not Path(h.setting('origin_root')).exists()

smoke = json.loads((root / 'smoke-v2/smoke.json').read_text(encoding='utf8'))
assert smoke['outputs_validated'] and not smoke['benchmarked']
assert [c['count'] for c in smoke['cases']] == [1, 63, 64, 65, 257]
for case in smoke['cases']:
    count = case['count']
    assert case['passed']
    values = struct.unpack('<' + 'I' * count, (root / f'smoke-v2/global-{count}.bin').read_bytes())
    assert values == tuple((i * 17) ^ 0x5A5A for i in range(count))
material = json.loads((root / 'material-smoke-v2/material-capture.json').read_text(encoding='utf8'))
assert (
    material['outputs_validated']
    and material['pixels'] == 256
    and material['max_absolute_error'] == 0
    and not material['benchmarked']
)
pixels = struct.unpack('<' + 'f' * 1024, (root / 'material-smoke-v2/preview-rgba32f.bin').read_bytes())
assert all(pixels[i : i + 3] == (0.25, 0.5, 0.75) for i in range(0, len(pixels), 4))
families = dict(collections.Counter(t['family'] for t in material['shader_types']))
assert not material['engine_hooks']

patches = []
for minor in (5, 6, 7, 8):
    engine = Path(f'C:/UnrealEngine/UE_5.{minor}')
    file = root / f'engine-5.{minor}.patch'
    subprocess.run(['git', '-C', str(engine), 'apply', '--check', str(file)], check=True, capture_output=True)
    patches.append({'version': f'5.{minor}', 'sha256': digest(file), 'dry_run': True, 'runtime_validated': False})
assert (root / 'hooks-checked.obj').stat().st_size > 1000
assert not re.search(
    r'(fatal error|error C\d+)', (root / 'hooks-compile.log').read_text(encoding='utf8', errors='replace')
)
tests = []
for name in ('tests-cpu.xml', 'tests-mcp.xml'):
    suites = list(ET.parse(root / name).getroot().iter('testsuite'))
    counts = {key: sum(int(s.attrib.get(key, 0)) for s in suites) for key in ('tests', 'failures', 'errors', 'skipped')}
    assert counts['failures'] == counts['errors'] == counts['skipped'] == 0
    tests.append({'file': name, 'sha256': digest(root / name), **counts})
ui = json.loads((root / 'ui-smoke.json').read_text(encoding='utf8'))
assert ui['exit_code'] == 0 and ui['visually_inspected'] and digest(root / ui['file']) == ui['sha256']
assert digest(ROOT / 'app/desktop.py') == ui['source_sha256']
for name, sha in json.loads((root / 'source-manifest.json').read_text(encoding='utf8')).items():
    assert digest(ROOT / name) == sha, name

log = (root / 'material-smoke-v2.engine.log').read_text(encoding='utf8', errors='replace')
assert 'Chosen D3D12 Adapter Id = 0' in log and 'NVIDIA GeForce RTX 3090' in log and 'internal:32.0.16.1047' in log
environment = {
    'engine_version': material['engine_version'],
    'rhi': 'D3D12',
    'shader_format': 'PCD3D_SM6',
    'os': platform.platform(),
    'gpu': material['gpu'],
    'adapter': 0,
    'vendor_id': '0x10de',
    'device_id': '0x2204',
    'subsystem_id': '38821462',
    'revision': '00a1',
    'driver_internal': '32.0.16.1047',
    'driver_user': '610.47',
    'driver_date': '5-19-2026',
    'evidence': 'material-smoke-v2.engine.log',
    'evidence_sha256': digest(root / 'material-smoke-v2.engine.log'),
    'gpu_debug_layer': False,
    'gpu_validation': False,
    'conditions': 'Functional checks only. Clocks, power, temperature and concurrent applications uncontrolled. No timing or gain measurements.',
}
engine = Path(matrix['engine'])
environment['compiler_binaries_at_delivery'] = {
    name: digest(engine / 'Engine/Binaries/Win64' / name)
    for name in (
        'UnrealEditor-Cmd.exe',
        'UnrealEditor-ShaderFormatD3D.dll',
        'UnrealEditor-ShaderCompilerCommon.dll',
        'UnrealEditor-RenderCore.dll',
    )
}
write_json(root / 'environment.json', environment)
lines = [
    '# Qualification Unreal 0.9 — UE 5.5',
    '',
    'Priorité : représentation, compilation et gestion des shaders Unreal. Aucune recherche de gains ni mesure de performance n’a été lancée.',
    '',
    f"Plugin Editor compilé et chargé avec **{material['engine_version']}**, Windows x64. Le catalogue de l’hôte contient **{len(material['shader_types'])} types** : "
    + ', '.join(f'{name}={count}' for name, count in families.items())
    + '. Les autres familles restent représentables lorsque leurs plugins sont chargés ; leur absence de ce catalogue ne signifie pas une absence de prise en charge du format.',
    '',
    '| Cas | Famille | Type | Étape | Permutation | Vertex factory |',
    '|---|---|---|---|---:|---|',
    *rows,
    '',
    'Chaque cycle conserve référence, proposition équivalente, rejet de syntaxe et export complet : 14 compilations acceptées et 7 erreurs de syntaxe rejetées. Les propositions restent marquées compiled, avec outputs_validated=false. Un huitième contrôle modifie le nom du buffer de sortie : Unreal compile, puis CyShaderForge rejette la modification avec rejected_abi. Les journaux et binaires UE sont conservés.',
    '',
    '## Validation hôte effectivement exécutée',
    '',
    'Global Shader contrôlé : tailles 1, 63, 64, 65 et 257, dispatch Unreal DX12, readback et comparaison avec une formule CPU. Matériau unlit contrôlé : aperçu canvas 16×16, 256 pixels, écart RGB maximal nul. Ces deux démonstrations valident leurs références ; elles ne prouvent pas la validité de toutes les propositions ou de toutes les scènes.',
    '',
    'RTX 3090, PCI 10de:2204 / sous-système 38821462 / révision 00a1 ; pilote 610.47, interne 32.0.16.1047. Les détails et le hash du journal natif sont dans environment.json. Le RHI de ces essais n’activait pas la couche de debug ni GPU Validation. Les horloges, puissance, température et applications concurrentes n’étaient pas contrôlées. Aucun temps ou gain n’en est déduit.',
    '',
    '## Transport, historique et interface',
    '',
    'Client MCP stdio réel CyToolsCore : import d’un shader Material, contexte agent, proposition compilée, export et cy_finish_task. Le reçu confirme le nettoyage complet. Une branche est ensuite reprise depuis l’export, avec des chemins contenant des espaces. Les fichiers exportés et leurs checksums restent intacts. Les tests CPU contrôlent aussi immutabilité, chemins, versions, erreurs de compilation/ABI et refus de préparer un cook depuis un dump reconstruit.',
    '',
    'L’onglet Unreal utilise CyUI : capture/catalogue, choix du type/permutation/VF, historique, diagnostics, diff, proposition et export. La capture ui-unreal.png a été inspectée visuellement.',
    '',
    '| JUnit | Tests | Échecs | Erreurs | Ignorés |',
    '|---|---:|---:|---:|---:|',
]
for t in tests:
    lines.append(f"| {t['file']} | {t['tests']} | {t['failures']} | {t['errors']} | {t['skipped']} |")
lines += [
    '',
    '## Extension moteur : portée précise',
    '',
    'Les patchs RenderCore passent git apply --check sur les sources locales 5.5.4, 5.6.1, 5.7.4 et 5.8.3. La branche conditionnelle du plugin utilisant ces hooks a été compilée en objet avec les vrais en-têtes UE 5.5 et MSVC 14.38. Cet objet de contrôle n’a pas été lié dans une DLL moteur. L’installation moteur reste inchangée.',
    '',
    'Le hook de substitution avant stripping/hash, l’identité de contexte, la vérification des sources et la contribution à la clé de shader map sont codés. Le paquet de staging produit validation_only et cook_enabled=false. Le moteur installé ne dispose pas du hook. **Un cook avec moteur patché, l’application réelle d’overrides de matériaux générés et la validation de scènes générales ne sont pas encore qualifiés.** Les versions 5.6–5.8 n’ont pas été compilées/exécutées avec le plugin dans cette livraison. Unreal/Vulkan, Intel/AMD pour ce plugin, Android/Quest et les workloads Niagara/OCIO/Work Graph restent à vérifier.',
    '',
    '## Incidents conservés',
    '',
    'Les premiers essais ont corrigé l’include Platform.ush obligatoire, une API SHA-256 générique non implémentée sur Windows et la double initialisation d’un monde de test. Le premier nettoyage MCP a rencontré un handle de journal hérité par un service auxiliaire ; la redirection a été remplacée par -abslog et le cycle complet a été rejoué avec succès. Les diagnostics échoués sont séparés des preuves retenues.',
    '',
    '## Reproduire',
    '',
    'Construire integrations/unreal/build.ps1 avec UE 5.5 ; utiliser les commandes de app/docs/UNREAL.md. app/scripts/qualify_unreal.py reproduit les sept cycles à partir des indices de matériau, avec de nouveaux dossiers. Activer CYSF_UNREAL_TEST=1 pour app/tests/test_unreal_mcp.py. Les tests CPU se lancent avec -m "not gpu and not unreal". Les preuves autonomes 0.8 restent historiques, avec leurs propres versions et empreintes.',
]
(root / 'VALIDATION.md').write_text('\n'.join(lines) + '\n', encoding='utf8')
write_json(
    root / 'validation-summary.json',
    {
        'version': '0.9.0',
        'compile_matrix': matrix,
        'real_abi_rejected': True,
        'environment': environment,
        'tests': tests,
        'patches': patches,
        'hook_branch_compiled': True,
        'patched_engine_runtime_tested': False,
        'ui': ui,
        'mcp_cleanup': finish,
        'source_manifest_sha256': digest(root / 'source-manifest.json'),
        'gain_claim': None,
    },
)
print(root / 'VALIDATION.md')
