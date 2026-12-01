"""Build the ready-to-run Windows release: dist/SimpleSiteRip-<version>-windows-x64.zip

    python tools/make-release.py --version 1.0.0 [--python-archive <cpython ... install_only_stripped.tar.gz>]
                                 [--forbid <text> ...]

The zip contains the app, a portable Python with all packages installed, the licence
files and the docs - unzip and double-click "Start Simple Site Rip.bat".
--forbid: extra words that must not appear anywhere in the build (e.g. your user name);
the build stops if any are found.
"""
import argparse
import hashlib
import os
import shutil
import subprocess
import sys
import tarfile
import urllib.request
import zipfile

os.environ["PYTHONDONTWRITEBYTECODE"] = "1"   # no .pyc files (they would record this build folder)

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
PY_URL = ("https://github.com/astral-sh/python-build-standalone/releases/download/20261124/"
          "cpython-3.12.16%2B20261124-x86_64-pc-windows-msvc-install_only_stripped.tar.gz")
PY_SHA256 = "96694b50dcfde13d56e40346ddaa552a9cd650290e9b933cecf83c1d82226960"
INCLUDE = ["app", "browser-extension", "setup", "docs", "config/extractors/README.md", "tools", "start.py", "Start Simple Site Rip.bat",
           "requirements.txt", "LICENSE", "README.md", "CHANGELOG.md"]


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--version", required=True)
    ap.add_argument("--python-archive")
    ap.add_argument("--forbid", nargs="*", default=[])
    ap.add_argument("--forbid-own", nargs="*", default=[],
                    help="words checked only in this project's own files (not in the bundled Python/packages)")
    ap.add_argument("--allow-own", nargs="*", default=[], metavar="WORD=PATH[,PATH]",
                    help="let one --forbid-own word appear only in these files/folders (e.g. licence credits)")
    a = ap.parse_args()

    name = f"SimpleSiteRip-{a.version}-windows-x64"
    build = os.path.join(ROOT, "dist", "build")
    out = os.path.join(build, "SimpleSiteRip")
    shutil.rmtree(build, ignore_errors=True)
    os.makedirs(out)

    for item in INCLUDE:
        src = os.path.join(ROOT, item)
        if not os.path.exists(src):
            continue
        dst = os.path.join(out, item)
        if os.path.isdir(src):
            shutil.copytree(src, dst, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
        else:
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            shutil.copy2(src, dst)

    archive = a.python_archive or os.path.join(build, "python.tar.gz")
    if not a.python_archive:
        print("Downloading portable Python...")
        urllib.request.urlretrieve(PY_URL, archive)
    if sha256(archive) != PY_SHA256:
        sys.exit("Python archive checksum mismatch")
    with tarfile.open(archive) as t:
        t.extractall(out, filter="data")
    py = os.path.join(out, "python", "python.exe")
    print("Installing packages...")
    subprocess.run([py, "-m", "pip", "install", "--no-compile", "--no-cache-dir", "--disable-pip-version-check",
                    "--no-warn-script-location", "-q", "-r", os.path.join(out, "requirements.txt")], check=True)
    print("Writing licence notices...")
    subprocess.run([py, "-I", "-B", os.path.join(out, "tools", "collect-licenses.py"), "--python", os.path.join(out, "python"),
                    "--out", out], check=True)

    # Remove things that would contain this build machine's paths
    scripts = os.path.join(out, "python", "Scripts")
    for n in os.listdir(scripts) if os.path.isdir(scripts) else []:
        if n.lower().endswith(".exe"):
            os.remove(os.path.join(scripts, n))
    for base, dirs, _ in os.walk(out):
        for d in list(dirs):
            if d == "__pycache__":
                shutil.rmtree(os.path.join(base, d))
                dirs.remove(d)
    for d in ("config", "tasks", "downloads", "cache"):
        os.makedirs(os.path.join(out, d), exist_ok=True)

    print("Checking for personal or build-machine details...")
    needles = [w.lower() for w in a.forbid + [build, build.replace("\\", "/")] if w]
    own_needles = [w.lower() for w in a.forbid_own if w]
    allowed = {}   # word -> paths (relative to the build) where it may appear
    for spec in a.allow_own:
        word, _, paths = spec.partition("=")
        allowed[word.lower()] = tuple(p.strip().replace("\\", "/") for p in paths.split(",") if p.strip())
    hits = []
    for base, _, files in os.walk(out):
        for fn in files:
            p = os.path.join(base, fn)
            try:
                data = open(p, "rb").read().lower()
            except OSError:
                continue
            rel = os.path.relpath(p, out).replace("\\", "/")
            third_party = rel.startswith(("python/", "LICENSES/"))
            for w in needles + ([] if third_party else own_needles):
                if w in allowed and any(rel == x or (x.endswith("/") and rel.startswith(x)) for x in allowed[w]):
                    continue
                if w.encode() in data or w.encode("utf-16-le") in data:
                    hits.append((os.path.relpath(p, out), w))
    if hits:
        for h in hits[:30]:
            print("  FOUND", h)
        sys.exit("Build stopped: personal/build details found (see above).")

    zpath = os.path.join(ROOT, "dist", name + ".zip")
    with zipfile.ZipFile(zpath, "w", zipfile.ZIP_DEFLATED, compresslevel=7) as z:
        for base, _, files in os.walk(out):
            for fn in files:
                full = os.path.join(base, fn)
                z.write(full, os.path.join("SimpleSiteRip", os.path.relpath(full, out)))
    with open(zpath + ".sha256", "w") as f:
        f.write(f"{sha256(zpath)}  {os.path.basename(zpath)}\n")
    print(f"Release: {zpath} ({os.path.getsize(zpath) / 1e6:.0f} MB)")


if __name__ == "__main__":
    main()
