"""Private Android render-profile preparation; no engine binaries or device access."""

import importlib.util
import json
from pathlib import Path
import pytest
from cyshaderforge.project import ROOT, write_json

spec = importlib.util.spec_from_file_location('cysf_prepare_host', ROOT / 'integrations/unreal/prepare_host.py')
host = importlib.util.module_from_spec(spec)
spec.loader.exec_module(host)


@pytest.mark.parametrize('hdr', [False, True])
def test_android_render_profile_is_explicit_and_does_not_modify_templates(tmp_path, hdr):
    engine = tmp_path / 'engine'
    write_json(engine / 'Engine/Build/Build.version', {'MajorVersion': 5, 'MinorVersion': 5})
    template = ROOT / 'integrations/unreal/Host/Config/DefaultEngine.example.ini'
    before = template.read_bytes()
    destination = tmp_path / 'host'
    receipt = host.prepare(engine, destination, harness=True, minimal=True, android=True, mobile_hdr=hdr)
    config = (destination / 'Config/DefaultEngine.ini').read_text(encoding='utf8')
    assert receipt['mobile_hdr'] is hdr and receipt['android'] and not receipt['installed_engine_modified']
    assert ('r.MobileHDR=True' if hdr else 'r.MobileHDR=False') in config
    if hdr:
        assert 'vr.MobileMultiView=False' in config
    assert template.read_bytes() == before
    with pytest.raises(ValueError, match='existing projects'):
        host.prepare(engine, destination, android=True)


def test_mobile_hdr_requires_the_android_profile(tmp_path):
    destination = tmp_path / 'host'
    with pytest.raises(ValueError, match='requires Android'):
        host.prepare(tmp_path / 'missing-engine', destination, mobile_hdr=True)
    assert not destination.exists()
