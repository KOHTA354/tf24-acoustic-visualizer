"""Static checks of the .vfl files and a VEX -> C++ translator, so they can be compiled and run without Houdini.

This is NOT vcc. It catches syntax slips, undeclared or uninitialised variables, wrong argument types and attributes
that change type between files; Houdini's own compiler still has the last word (build_houdini_scene.py reports it).
"""

from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
VEX = ROOT / "vex"
CTYPE = {"f": "float", "i": "int", "v": "V"}
READ_ONLY = {"Frame": "f", "Time": "f", "TimeInc": "f", "ptnum": "i", "primnum": "i"}
CLANG = shutil.which("clang++")


def files():
    return sorted(VEX.glob("*.vfl"))


def strip(src):
    return re.sub(r"//[^\n]*", "", re.sub(r"(?s)/\*.*?\*/", "", src))


def attributes(src):
    """{name: type letter} of every @binding; raises if one file binds a name with two types."""
    out = {}
    for t, name in re.findall(r"([a-z]?)@(\w+)", strip(src)):
        t = READ_ONLY.get(name, t)
        if not t:
            raise ValueError(f"@{name} has no explicit type prefix")
        if out.setdefault(name, t) != t:
            raise ValueError(f"@{name} bound as {out[name]} and {t}")
    return out


def channels(src):
    """{parameter: 'f' | 'i' | 'v' | 's'}"""
    return {n: t for t, n in re.findall(r"\bch([fivs])\(\"(\w+)\"\)", strip(src))}


def to_cpp(path):
    """C++ function `void run_<stem>(int elem, float frame, float dt)` that runs the snippet on one element."""
    src = strip(path.read_text(encoding="utf-8"))
    attrs = attributes(src)
    funcs = []

    def grab(m):
        depth, i = 0, m.end() - 1
        while True:
            depth += {"{": 1, "}": -1}.get(src[i], 0)
            i += 1
            if depth == 0:
                break
        head = re.sub(
            r"\(([^)]*)\)", lambda a: "(" + a[1].replace(";", ",") + ")", m[0].replace("function ", "static ")
        )
        funcs.append((m.start(), i, head + src[m.end() : i]))
        return m[0]

    re.sub(r"function \w+ \w+\([^)]*\)\s*\{", grab, src)
    body = src
    for a, b, _ in reversed(funcs):
        body = body[:a] + body[b:]

    def common(s):
        s = re.sub(r"\b(int|float|string|vector)\s+(\w+)\[\]", lambda m: f"Arr<{m[1]}> {m[2]}", s)
        s = re.sub(r"foreach \((\w+ \w+); (\w+)\)", r"for (\1 : \2)", s)
        s = re.sub(r"(?<![\w.])(\d+\.\d+(?:e-?\d+)?|\d+e-?\d+)(?![\w.])", r"\1f", s)  # VEX literals are 32-bit floats
        return re.sub(r"\bvector\b", "V", s)

    body = re.sub(r"[a-z]?@(\w+)", r"A_\1", common(body))
    stem = re.sub(r"\W", "_", path.stem)
    load, store = [], []
    for name, t in attrs.items():
        if name in READ_ONLY:
            init = {"Frame": "frame", "Time": "frame / 60.f", "TimeInc": "dt"}.get(name, "elem")
            load.append(f"const {CTYPE[t]} A_{name} = {init};")
        else:
            load.append(
                f'g_in[0]->type("{name}", \'{t}\'); {CTYPE[t]} A_{name} = Get{{g_in[0], "{name}", elem, false}};'
            )
            store.append(f'g_out->type("{name}", \'{t}\'); g_out->a["{name}"].d[elem] = mk(A_{name});')
    glue = "\n  ".join(load)
    fn = "\n".join(common(f) for _, _, f in funcs)
    return (
        f"namespace n{stem} {{\n{fn}\nvoid run(int elem, float frame, float dt) {{\n  {glue}\n"
        f"  auto body = [&]() {{\n{body}\n  }};\n  body();\n  " + "\n  ".join(store) + "\n}\n}\n"
    )


def compile_cpp(main_src, out):
    """Compile all .vfl files + main_src with strict warnings. Returns the compiler output ('' = clean)."""
    code = '#include <cstring>\n#include "vex_shim.h"\nint g_errors = 0; Geo* g_in[4]; Geo* g_out;\n'
    code += "std::map<string, Geo*> g_op;\n"
    code += "std::map<string, Val> g_ch; std::map<string, string> g_chs; std::vector<int> g_kill, g_killprim;\n"
    code += "\n".join(to_cpp(p) for p in files()) + main_src
    cpp = Path(out).with_suffix(".cpp")
    cpp.write_text(code, encoding="utf-8")
    cmd = [CLANG, "-std=c++17", "-O1", "-Wall", "-Wextra", "-Wshadow", "-Wsometimes-uninitialized"]
    cmd += ["-Wuninitialized", "-Wconditional-uninitialized", "-Wno-unused-function", "-Wno-unused-parameter"]
    r = subprocess.run([*cmd, "-I", str(ROOT / "tests"), str(cpp), "-o", str(out)], capture_output=True, text=True)
    return r.stderr
