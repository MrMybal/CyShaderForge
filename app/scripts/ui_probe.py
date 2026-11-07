"""Isolate renderer/theme/font initialization during UI diagnostics."""

import ctypes
import faulthandler
import sys

ctypes.windll.kernel32.SetErrorMode(0x0001 | 0x0002)
faulthandler.enable()
from imgui_bundle import hello_imgui as h, imgui as i
import cyui as c

stage = sys.argv[1] if len(sys.argv) > 1 else "minimal"
renderer = sys.argv[2] if len(sys.argv) > 2 else "first_available"
p = h.RunnerParams()
p.app_window_params.window_title = "CyShaderForge UI diagnostic"
p.renderer_backend_type = getattr(h.RendererBackendType, renderer)
frames = 0


def initialize():
    print("context created", flush=True)
    if stage in ("theme", "fonts"):
        c.apply("mid-grey", "compact")
        print("theme applied", flush=True)
    if stage == "fonts":
        c.load_fonts(size=17)
        print("fonts loaded", flush=True)


def draw():
    global frames
    i.text("CyShaderForge diagnostic")
    frames += 1
    if frames == 5:
        p.app_shall_exit = True


p.callbacks.post_init = initialize
p.callbacks.show_gui = draw
print("starting", stage, renderer, flush=True)
h.run(p)
print("closed", flush=True)
