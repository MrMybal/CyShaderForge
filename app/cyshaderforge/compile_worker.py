"""DXC subprocess owned by CyToolsCore's process worker (including descendants)."""
import json
import subprocess
import sys
import time

def main():
    p=json.load(sys.stdin)["parameters"]
    start=time.perf_counter()
    completed=subprocess.run(p["command"], cwd=p["cwd"], capture_output=True, text=True, encoding="utf-8", errors="replace", shell=False)
    print(json.dumps({"ok":completed.returncode==0,"exit_code":completed.returncode,
                      "stdout":completed.stdout[-131072:],"stderr":completed.stderr[-131072:],
                      "compile_ms":(time.perf_counter()-start)*1000,"command":p["command"]}))

if __name__=="__main__": main()
