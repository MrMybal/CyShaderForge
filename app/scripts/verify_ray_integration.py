"""Audit CLI, MCP cleanup/resume and visually inspected CyUI delivery receipts."""

import json
from pathlib import Path
from cyshaderforge.project import ROOT, digest, write_json
from cyshaderforge.history import History
from qualify_ray_pipelines import verify

root = ROOT / 'data/reports/ray-pipelines'


def audit(name, configuration):
    folder = root / name
    environment = json.loads((root / configuration / 'qualification.json').read_text(encoding='utf8'))['environment']
    report = verify(folder, environment)
    for file in (folder / 'experiment').glob('variants/*/benchmark/**/measurement.json'):
        m = json.loads(file.read_text(encoding='utf8'))
        if environment['hardware']['backend'] == 'vulkan':
            assert m['validation_layer']
        else:
            assert m['hardware']['debug_layer']
    return report


cli = audit('cli-intersection-vulkan', 'vulkan-nvidia')
assert len(cli['variants']) == 3 and cli['variants'][-1]['status'] == 'rejected_validation'
mcp = []
for name, configuration in [('mcp-d3d12', 'd3d12-nvidia'), ('mcp-vulkan', 'vulkan-amd')]:
    report = audit(name, configuration)
    assert len(report['variants']) == 2 and report['variants'][-1]['status'].startswith('valid_')
    with History(root / name / 'experiment', writable=False) as history:
        original = Path(history.setting('origin_root'))
    assert not original.exists(), 'MCP task cleanup did not delete its private experiment'
    mcp.append(
        {
            'proof': name,
            'passed': True,
            'original_private_workspace_deleted': True,
            'report_sha256': digest(root / name / 'report.json'),
        }
    )
resumed = audit('resume-after-mcp', 'vulkan-amd')
assert len(resumed['variants']) == 3 and resumed['variants'][-1]['status'].startswith('valid_')
assert resumed['variants'][-1]['result']['binary_identical_to_reference']
receipt = json.loads((root / 'resume-after-mcp/integration-result.json').read_text(encoding='utf8'))
mcp_receipt = json.loads((root / 'mcp-vulkan/integration-result.json').read_text(encoding='utf8'))
assert receipt['variant'] == resumed['variants'][-1]['id'] and receipt['parent'] == mcp_receipt['variant']
ui = json.loads((root / 'ui-smoke.json').read_text(encoding='utf8'))
assert len(ui['captures']) == 3
for capture in ui['captures']:
    assert capture['exit_code'] == 0 and capture['visually_inspected']
    assert digest(root / capture['file']) == capture['sha256']
write_json(
    root / 'integration-smoke.json',
    {
        'cli': {
            'passed': True,
            'proof': 'cli-intersection-vulkan',
            'report_sha256': digest(root / 'cli-intersection-vulkan/report.json'),
        },
        'mcp': mcp,
        'resume_after_mcp_cleanup': {
            'passed': True,
            'proof': 'resume-after-mcp',
            'report_sha256': digest(root / 'resume-after-mcp/report.json'),
        },
        'ui': ui,
    },
)
print(root / 'integration-smoke.json')
