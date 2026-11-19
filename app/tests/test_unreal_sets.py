from pathlib import Path
import json
import shutil
import pytest
from cyshaderforge.jobs import CyToolError
from cyshaderforge import unreal, unreal_sets, unreal_jobs as jobs
from cyshaderforge.project import digest, write_json
from test_unreal import capture, Compiler
from test_unreal_jobs import Context


SELECTIONS = [{'shader_type': 'TestCS', 'permutation': 0, 'shader_format': f} for f in ('PCD3D_SM6', 'SF_VULKAN_SM6')]


class Worker(Compiler):
    calls = []

    def __init__(self):
        self.calls = []
        self.cancel = False

    def run(self, context, p):
        action = p.get('action', 'Compile')
        self.calls.append(action)
        target = Path(p['destination'])
        if action == 'Catalog':
            return {
                'ok': True,
                'result': {
                    'engine_version': '5.5.4-40574608+++UE5+Release-5.5',
                    'shader_types': [{'name': 'TestCS', 'family': 'global', 'permutation_count': 1}],
                    'shader_formats': ['PCD3D_SM6', 'SF_VULKAN_SM6'],
                },
            }
        if action == 'ExportGlobal':
            if self.cancel and len(self.calls) > 2:
                raise CyToolError('Timeout', 'Synthetic deadline')
            target.parent.mkdir(parents=True, exist_ok=True)
            folder = target.parent / ('source-' + target.name)
            folder.mkdir()
            cap = capture(folder, 'global', 'compute')
            value = unreal.load_capture(cap)
            value['selection'].update(
                shader_type=p['shader_type'],
                permutation_id=p['permutation'],
                shader_format=p['shader_format'],
                vertex_factory='',
            )
            write_json(cap / 'capture.json', value)
            shutil.move(str(cap), str(target))
            return {'ok': True, 'result': value, 'directory': str(target), 'log': 'synthetic'}
        assert action == 'Compile'
        return super().run(context, p)


def test_native_selection_batch_snapshots_resume_and_reexport(tmp_path):
    worker = Worker()
    ctx = Context(tmp_path / 'job')
    selected = tmp_path / 'selected'
    result = unreal_sets.capture_set(ctx, SELECTIONS, selected, worker, 'engine', 'host')
    data = jobs.inventory(result['index'])
    assert data['total'] == 2 and not data['errors']
    assert len(data['coverage']['cells']) == 2 and data['capture_completed']
    batch = tmp_path / 'batch'
    jobs.create_batch(result['index'], [r['id'] for r in data['jobs']], batch)
    shutil.rmtree(selected)
    first = jobs.run(ctx, batch, worker, 'engine', 'host', max_jobs=1)
    assert first['counts'] == {'compiled': 1, 'pending': 1}
    assert jobs.run(ctx, batch, worker, 'engine', 'host')['finished']
    assert worker.calls == ['Catalog', 'ExportGlobal', 'ExportGlobal', 'Compile', 'Compile']
    jobs.export(batch, tmp_path / 'export')
    shutil.rmtree(batch)
    assert jobs.inspect(tmp_path / 'export')['counts'] == {'compiled': 2}
    jobs.export(tmp_path / 'export', tmp_path / 'again')
    hashes = json.loads((tmp_path / 'again/checksums.json').read_text())
    assert all(digest(tmp_path / 'again' / p) == s for p, s in hashes.items())
    row = data['jobs'][0]
    source = tmp_path / 'export' / f"jobs/{row['id']}/capture/source.hlsl"
    source.write_text('tampered')
    with pytest.raises(ValueError, match='hash mismatch'):
        jobs.inspect(tmp_path / 'export')


def test_selection_errors_and_partial_captures_remain_inspectable(tmp_path):
    ctx = Context(tmp_path / 'job')
    worker = Worker()
    bad = [
        {**SELECTIONS[0], 'shader_type': 'Unknown'},
        {**SELECTIONS[0], 'permutation': 1},
        {**SELECTIONS[0], 'shader_format': 'UNKNOWN'},
    ]
    result = unreal_sets.capture_set(ctx, [SELECTIONS[0], *bad], tmp_path / 'errors', worker, 'engine', 'host')
    data = jobs.inventory(result['index'])
    assert data['total'] == 1 and len(data['errors']) == 3
    worker = Worker()
    worker.cancel = True
    with pytest.raises(CyToolError):
        unreal_sets.capture_set(ctx, SELECTIONS, tmp_path / 'partial', worker, 'engine', 'host')
    data = jobs.inventory(tmp_path / 'partial/index.json')
    assert not data['capture_completed'] and data['total'] == 1 and len(data['errors']) == 1


def test_native_index_hash_paths_and_requested_identity_are_checked(tmp_path):
    result = unreal_sets.capture_set(
        Context(tmp_path / 'job'), SELECTIONS, tmp_path / 'selected', Worker(), 'engine', 'host'
    )
    file = Path(result['index'])
    value = json.loads(file.read_text())
    value['captures'][0]['file'] = '../escape/capture.json'
    value['captures'][1]['requested']['shader_type'] = 'Other'
    write_json(file, value)
    data = jobs.inventory(file)
    assert data['total'] == 0 and len(data['errors']) == 2
    value['captures'] = [{'file': 'bad'}]
    write_json(file, value)
    with pytest.raises(ValueError, match='Invalid native capture index'):
        jobs.inventory(file)


def test_selection_plan_hash_is_verified(tmp_path):
    result = unreal_sets.capture_set(
        Context(tmp_path / 'job'), SELECTIONS, tmp_path / 'selected', Worker(), 'engine', 'host'
    )
    (tmp_path / 'selected/selection.json').write_text('{}')
    with pytest.raises(ValueError, match='selection plan changed'):
        jobs.inventory(result['index'])


def test_native_batches_preserve_material_and_unknown_plugin_frequencies(tmp_path):
    root = tmp_path / 'input'
    root.mkdir()
    rows = []
    selections = [
        ('material', 'pixel'),
        ('mesh_material', 'vertex'),
        ('global', 'workgraph_root'),
        ('third_party', 'frequency_31'),
    ]
    for number, (family, stage) in enumerate(selections):
        folder = root / str(number)
        folder.mkdir()
        cap = capture(folder, family, stage)
        rows.append(
            {'file': (cap / 'capture.json').relative_to(root).as_posix(), 'sha256': digest(cap / 'capture.json')}
        )
    write_json(
        root / 'index.json',
        {
            'schemaVersion': 1,
            'kind': 'CyShaderForge.UnrealCaptureIndex',
            'engine_version': '5.5.4-40574608+++UE5+Release-5.5',
            'completed': True,
            'captures': rows,
            'errors': [],
        },
    )
    data = jobs.inventory(root / 'index.json')
    batch = tmp_path / 'batch'
    jobs.create_batch(root / 'index.json', [r['id'] for r in data['jobs']], batch)
    result = jobs.run(Context(tmp_path / 'job'), batch, Compiler(), 'engine', 'host')
    assert result['counts'] == {'compiled': 4}
    assert [(r['selection']['family'], r['selection']['stage']) for r in result['batch']['jobs']] == selections


@pytest.mark.parametrize(
    'selections', [[], SELECTIONS * 2, [{**SELECTIONS[0], 'raw_command': 'unsafe'}], SELECTIONS * 33]
)
def test_invalid_selection_is_rejected_before_launch(tmp_path, selections):
    worker = Worker()
    with pytest.raises(ValueError, match='Invalid Unreal selection'):
        unreal_sets.capture_set(Context(tmp_path / 'job'), selections, tmp_path / 'selected', worker, 'engine', 'host')
    assert not worker.calls and not (tmp_path / 'selected').exists()
