import json
from pathlib import Path
import shutil
import pytest
from cyshaderforge import unreal
from cyshaderforge.history import History
from cyshaderforge.project import digest, write_json
from test_runtime import Context


def capture(tmp_path, family='mesh_material', stage='pixel'):
    root = tmp_path / 'capture'
    root.mkdir()
    (root / 'source.hlsl').write_text('original', encoding='utf8')
    (root / 'job.bin').write_bytes(b'opaque-engine-context')
    write_json(root / 'generated-includes.json', {'/Engine/Generated/Material.ush': 'material source'})
    value = {
        'schemaVersion': 1,
        'producer': 'CyShaderForge.Unreal',
        'engine_version': '5.5.4-40574608+++UE5+Release-5.5',
        'codec': 'FShaderCompileJob.SerializeWorkerInput',
        'context_id': digest(root / 'job.bin'),
        'source': 'source.hlsl',
        'context': 'job.bin',
        'selection': {'family': family, 'stage': stage, 'entry': 'MainPS', 'shader_format': 'PCD3D_SM6'},
        'files': {p.name: digest(p) for p in root.iterdir()},
    }
    write_json(root / 'capture.json', value)
    return root


def test_unreal_preserves_family_and_frequency_without_claiming_replay(tmp_path):
    for index, (family, stage) in enumerate(
        [
            ('global', 'compute'),
            ('material', 'pixel'),
            ('mesh_material', 'vertex'),
            ('niagara', 'compute'),
            ('ocio', 'pixel'),
            ('compute_kernel', 'compute'),
            ('third_party', 'frequency_31'),
            ('global', 'workgraph_root'),
        ]
    ):
        folder = tmp_path / str(index)
        folder.mkdir()
        root = capture(folder, family, stage)
        result = unreal.create(Context(folder / 'job'), root)
        prompt = unreal.prepare(result['experiment'])['prompt']
        assert prompt['selection']['family'] == family and prompt['selection']['stage'] == stage
        assert result['report']['gain_claim'] is None
        assert result['report']['variants'][0]['status'] == 'captured'
        assert prompt['generated_includes']['/Engine/Generated/Material.ush'] == 'material source'


def test_unreal_capture_paths_hashes_and_versions_are_checked(tmp_path):
    root = capture(tmp_path)
    original = json.loads((root / 'capture.json').read_text(encoding='utf8'))
    value = dict(original)
    value['engine_version'] = '5.4.4-123'
    write_json(root / 'capture.json', value)
    with pytest.raises(ValueError, match='5.5 through'):
        unreal.load_capture(root)
    value = dict(original)
    value['files'] = {**original['files'], '../escape': original['files']['source.hlsl']}
    write_json(root / 'capture.json', value)
    with pytest.raises(ValueError, match='escapes'):
        unreal.load_capture(root)
    write_json(root / 'capture.json', original)
    (root / 'job.bin').write_bytes(b'changed')
    with pytest.raises(ValueError, match='hash mismatch'):
        unreal.load_capture(root)


class Compiler:
    def run(self, context, p):
        source = Path(p['candidate']).read_text(encoding='utf8')
        target = Path(p['destination'])
        target.mkdir(parents=True)
        compiled = source != 'syntax error'
        value = {
            'compiled': compiled,
            'bindings': {'resource': 2 if source == 'abi error' else 1},
            'context_id': unreal.load_capture(p['capture'])['context_id'],
            'candidate_sha256': digest(Path(p['candidate'])),
            'outputs_validated': False,
            'benchmarked': False,
        }
        if compiled:
            (target / 'shader.uebin').write_bytes(source.encode('utf8'))
            value['artifact_sha256'] = digest(target / 'shader.uebin')
        return {'ok': True, 'compilation': value, 'log': str(target / 'engine.log')}


def test_unreal_branch_rejections_and_export_survive_original_cleanup(tmp_path):
    root = capture(tmp_path)
    ctx = Context(tmp_path / 'job')
    experiment = Path(unreal.create(ctx, root)['experiment'])
    compiler = Compiler()
    good = unreal.propose(ctx, experiment, 'equivalent', compiler, 'engine', 'host')
    assert good['report']['variants'][-1]['status'] == 'compiled'
    parent = good['variant']
    for code, status in [('syntax error', 'rejected_compile'), ('abi error', 'rejected_abi')]:
        result = unreal.propose(ctx, experiment, code, compiler, 'engine', 'host', parent)
        assert result['report']['variants'][-1]['status'] == status
        assert result['report']['variants'][-1]['parent'] == parent
    invalid = result['variant']
    with pytest.raises(ValueError, match='Parent'):
        unreal.propose(ctx, experiment, 'anything', compiler, 'engine', 'host', invalid)
    destination = tmp_path / 'export'
    unreal.export(experiment, destination)
    shutil.rmtree(experiment)
    report = unreal.report(destination / 'experiment')
    assert len(report['variants']) == 4 and report['variants'][1]['status'] == 'compiled'
    assert Path(report['variants'][1]['result']['artifact']).is_relative_to(destination)
    saved = destination / 'experiment'
    with History(saved, writable=False) as h:
        file = h.source_dir(parent) / 'source.hlsl'
    file.write_text('changed', encoding='utf8')
    with pytest.raises(ValueError, match='variant source changed'):
        unreal.report(saved)


@pytest.mark.parametrize('identity_codec', ['cysf-ue-input-v1', 'cysf-ue-input-v2'])
def test_unreal_staging_is_bound_to_source_and_never_enables_cooking(tmp_path, identity_codec):
    root = capture(tmp_path)
    value = json.loads((root / 'capture.json').read_text(encoding='utf8'))
    value['identity_codec'] = identity_codec
    write_json(root / 'capture.json', value)
    ctx = Context(tmp_path / 'job')
    experiment = Path(unreal.create(ctx, root)['experiment'])
    result = unreal.propose(ctx, experiment, 'equivalent', Compiler(), 'engine', 'host')
    destination = tmp_path / 'stage'
    staged = unreal.stage(experiment, result['variant'], destination)
    manifest = json.loads((destination / 'overrides.json').read_text(encoding='utf8'))
    row = manifest['overrides'][0]
    assert row['state'] == 'validation_only' and not staged['cook_enabled']
    assert row['identity_codec'] == identity_codec
    assert row['candidate_sha256'] == digest(destination / row['source'])
    assert row['original_sha256'] == value['files']['source.hlsl']
    with pytest.raises(ValueError, match='passing scene'):
        unreal.stage(experiment, result['variant'], tmp_path / 'invalid-promotion', validation_id='unknown')
    value['capture_origin'] = 'unreal_debug_dump'
    other = tmp_path / 'other'
    shutil.copytree(root, other)
    write_json(other / 'capture.json', value)
    second = Path(unreal.create(Context(tmp_path / 'job2'), other)['experiment'])
    result = unreal.propose(ctx, second, 'equivalent', Compiler(), 'engine', 'host')
    with pytest.raises(ValueError, match='Debug-dump'):
        unreal.stage(second, result['variant'], tmp_path / 'invalid-stage')


def test_debug_commands_are_parsed_as_metadata_and_unknown_stages_are_rejected(tmp_path):
    file = tmp_path / 'source.usf'
    file.write_text(
        '/* DIRECT COMPILE\n-directcompile -format=PCD3D_SM6 -entry="closesthit=CH anyhit=AH" -rhs ignored.usf\nDIRECT COMPILE */',
        encoding='utf8',
    )
    selected = unreal.describe_debug_dump(file)
    assert selected['entry'] == 'closesthit=CH anyhit=AH' and selected['stage'] == 'hitgroup'
    file.write_text(
        '/* DIRECT COMPILE\n-directcompile -format=X -entry=Main -cs -ps\nDIRECT COMPILE */', encoding='utf8'
    )
    with pytest.raises(ValueError, match='Incomplete'):
        unreal.describe_debug_dump(file)
