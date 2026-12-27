"""Compile every .vfl with Houdini's own vcc (no licence needed to try; hython does need one).

    source <Houdini>/Resources/houdini_setup, then:  python houdini_scan/tests/vcc_check.py

vcc does not know the @attribute shorthand of wrangles, so each file is wrapped the way a wrangle does it: every
@attribute becomes an exported parameter of a `sop` shader. Exit code 1 if a file does not compile.
"""

from __future__ import annotations

import re
import subprocess
import sys
import tempfile
from pathlib import Path

import vex_check as V

TYPE = {"f": ("float", "0"), "i": ("int", "0"), "v": ("vector", "0")}


def to_shader(path):
    src = path.read_text(encoding="utf-8")
    code = V.strip(src)
    params = [f"export {TYPE[t][0]} _{n} = {TYPE[t][1]}" for n, t in V.attributes(src).items() if n not in V.READ_ONLY]
    if "@primnum" in code:  # not a global of the sop context; the wrangle binds it as a parameter
        params.append("int primnum = 0")
    code = re.sub(r"[a-z]?@(\w+)", lambda m: m[1] if m[1] in V.READ_ONLY else f"_{m[1]}", code)
    # user functions stay in front of the shader, the rest is its body
    cut = 0
    for m in re.finditer(r"function \w+ \w+\([^)]*\)\s*\{", code):
        depth, i = 1, m.end()
        while depth:
            depth += {"{": 1, "}": -1}.get(code[i], 0)
            i += 1
        cut = i
    name = "w" + re.sub(r"\W", "_", path.stem)
    return f"{code[:cut]}\nsop {name}({'; '.join(params)})\n{{\n{code[cut:]}\n}}\n"


def main():
    bad = 0
    with tempfile.TemporaryDirectory() as tmp:
        for path in V.files():
            vfl = Path(tmp) / path.name
            vfl.write_text(to_shader(path), encoding="utf-8")
            r = subprocess.run(["vcc", "-o", str(vfl) + ".vex", str(vfl)], capture_output=True, text=True, timeout=60)
            ok = r.returncode == 0 and Path(str(vfl) + ".vex").exists()
            bad += not ok
            print(f"{'OK' if ok else 'NG'}  {path.name}  {(r.stdout + r.stderr).strip()}")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
