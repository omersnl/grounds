"""Pack the simulator so it can run inside a web page with no server.

Pyodide is Python compiled to WebAssembly. This collects it, two compiled packages, the
model's own source and the campus file into data/engine. Everything is pinned and checked
against a hash, because visitors run it.

    python pipeline/build_engine.py
    cp -r data/engine web/dist-demo/engine
"""
from __future__ import annotations

import hashlib
import io
import json
import shutil
import tarfile
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "data" / "engine"
PYODIDE = "314.0.8"
RUNTIME = ["pyodide.mjs", "pyodide.asm.mjs", "pyodide.asm.wasm", "python_stdlib.zip", "pyodide-lock.json"]
WHEELS = json.loads((ROOT / "web/engine/wheels.json").read_text())
MODEL = ["__init__.py", "baseline.py", "campus.py", "paths.py", "places.py", "planning.py", "scenario.py", "service.py", "simulate.py", "store.py",
         "agent/__init__.py", "agent/rules.py", "agent/tools.py"]


def fetch(url: str) -> bytes:
    with urllib.request.urlopen(url, timeout=120) as r:
        return r.read()


def main() -> None:
    shutil.rmtree(OUT, ignore_errors=True)
    OUT.mkdir(parents=True)
    pack = fetch(f"https://registry.npmjs.org/pyodide/-/pyodide-{PYODIDE}.tgz")
    assert hashlib.sha256(pack).hexdigest() == WHEELS["pyodide"], "Pyodide download does not match its hash"
    with tarfile.open(fileobj=io.BytesIO(pack)) as tar:
        for name in RUNTIME:
            (OUT / name).write_bytes(tar.extractfile(f"package/{name}").read())
    sources = {}
    for name, (url, sha) in WHEELS["packages"].items():
        body = fetch(url)
        assert hashlib.sha256(body).hexdigest() == sha, f"{name} does not match its hash"
        if name.endswith("none-any.whl"):              # pure Python goes in with the model's own source
            with zipfile.ZipFile(io.BytesIO(body)) as z:
                sources |= {n: z.read(n).decode() for n in z.namelist() if n.endswith((".py", "METADATA")) and not n.startswith("tests/")}
        else:
            slim = io.BytesIO()                         # leave out numpy's tests and headers
            with zipfile.ZipFile(io.BytesIO(body)) as z, zipfile.ZipFile(slim, "w", zipfile.ZIP_DEFLATED) as to:
                for n in z.namelist():
                    if not any(x in n for x in ("/tests/", "/include/", "/f2py/", ".pyi", ".a")) or n.endswith(".so"):
                        to.writestr(n, z.read(n))
            (OUT / name).write_bytes(slim.getvalue())
    sources |= {f"grounds/{n}": (ROOT / "backend/grounds" / n).read_text() for n in MODEL}
    sources["browser.py"] = (ROOT / "web/engine/browser.py").read_text()
    (OUT / "model.json").write_text(json.dumps(sources, separators=(",", ":")))
    shutil.copy(ROOT / "data/campus/campus.json", OUT / "campus.json")
    for name in ("worker.js", "paths.js"):
        shutil.copy(ROOT / "web/engine" / name, OUT / name)
    files = [{"name": p.name, "bytes": p.stat().st_size} for p in sorted(OUT.iterdir()) if p.name in ("model.json", "campus.json") or p.suffix in (".whl", ".wasm", ".zip")]
    (OUT / "manifest.json").write_text(json.dumps(files))
    print(f"{sum(p.stat().st_size for p in OUT.iterdir()) / 1e6:.1f} MB in {OUT.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
