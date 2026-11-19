"""One-shot CyShaderForge bridge. Stdout is exclusively the worker JSON response."""

import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from cyshaderforge.android_transport import Adb


def main():
    try:
        request = json.load(sys.stdin)['parameters']
        settings = request.pop('_android')
        adb = Adb(settings['device'], settings['adb'])
        response = adb.invoke(
            settings['runner'],
            settings['root'],
            settings['local'],
            request,
            timeout=settings['timeout'],
            levels=settings.get('levels'),
        )
    except Exception as error:
        response = {'ok': False, 'code': getattr(error, 'code', 'DeviceError'), 'error': str(error)}
    print(json.dumps(response, ensure_ascii=True, allow_nan=False))


if __name__ == '__main__':
    main()
