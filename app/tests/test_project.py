import copy
import json
from pathlib import Path
import pytest
from cyshaderforge.project import ROOT, load_project, snapshot, confined, check_source


def test_demo_declares_includes_resources_and_oracle():
    p = load_project(ROOT / 'app/demo/project.cysf.json')
    assert len(p['tests']) == 9
    assert all(c['expected'] for c in p['tests'])


def test_bundle_cannot_escape_root_or_import_undeclared_include(tmp_path):
    with pytest.raises(ValueError):
        confined(tmp_path, '../outside')
    p = snapshot(ROOT / 'app/demo/project.cysf.json', tmp_path / 'snapshot')
    source = tmp_path / 'snapshot' / p['source']['file']
    source.write_text('#include "../../external.hlsl"\n')
    with pytest.raises(ValueError, match='not declared'):
        check_source(p, tmp_path / 'snapshot')


def test_invalid_benchmark_case_and_resource_register_rejected(tmp_path):
    original = json.loads((ROOT / 'app/demo/project.cysf.json').read_text())
    for mutate in (
        lambda p: p['benchmark']['cases'].append('missing'),
        lambda p: p['resources'].append(p['resources'][0]),
    ):
        p = copy.deepcopy(original)
        mutate(p)
        path = tmp_path / 'bad.json'
        path.write_text(json.dumps(p))
        with pytest.raises(ValueError):
            load_project(path)
