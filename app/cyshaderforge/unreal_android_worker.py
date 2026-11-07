"""One-shot Android APK host; stdout contains only the protocol response."""

import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from cyshaderforge.unreal_android import execute

try:
    value = execute(json.load(sys.stdin)['parameters'])
except Exception as error:
    value = {'ok': False, 'code': getattr(error, 'code', 'AndroidError'), 'error': str(error)}
print(json.dumps(value, allow_nan=False), flush=True)
