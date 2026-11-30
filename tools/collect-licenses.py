"""Write LICENSES/ and THIRD-PARTY-NOTICES.txt for everything bundled with Simple Site Rip.

    python\\python.exe tools\\collect-licenses.py [--python <folder>] [--out <folder>]

Reads the licence files of every Python package installed in the bundled Python,
Python's own licence, and the licences of the browser libraries in app/static/vendor
(kept in tools/vendor-licenses). Run it again after updating packages.
"""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)

LICENSE_NAMES = re.compile(r"^(LICEN[CS]E|COPYING|NOTICE|AUTHORS)([.-].*)?$", re.I)


def python_packages(py):
    code = (
        "import json, importlib.metadata as m\n"
        "out=[]\n"
        "for d in m.distributions():\n"
        "    md=d.metadata\n"
        "    lic=(md.get('License-Expression') or '').strip()\n"
        "    if not lic:\n"
        "        cls=[c.split('::')[-1].strip() for c in (md.get_all('Classifier') or []) if c.startswith('License ::')]\n"
        "        lic='; '.join(cls) or (md.get('License') or '').strip().splitlines()[0] if (cls or md.get('License')) else 'see licence file'\n"
        "    files=[str(f) for f in (d.files or []) if f.name and __import__('re').match(r'^(LICEN[CS]E|COPYING|NOTICE|AUTHORS)([.-].*)?$', f.name, 2)]\n"
        "    out.append({'name':md['Name'],'version':md['Version'],'license':lic,'home':md.get('Home-page') or '',"
        "'files':[str(d.locate_file(f)) for f in files]})\n"
        "print(json.dumps(out))\n")
    r = subprocess.run([py, "-I", "-c", code], capture_output=True, text=True, check=True)
    return sorted(json.loads(r.stdout), key=lambda x: x["name"].lower())


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--python", default=os.path.join(ROOT, "python"))
    ap.add_argument("--out", default=ROOT)
    a = ap.parse_args()
    py = os.path.join(a.python, "python.exe")
    ldir = os.path.join(a.out, "LICENSES")
    if os.path.isdir(ldir):
        shutil.rmtree(ldir)
    os.makedirs(ldir)
    rows = []

    # Python itself
    ver = subprocess.run([py, "-I", "-c", "import platform;print(platform.python_version())"], capture_output=True, text=True).stdout.strip()
    shutil.copy(os.path.join(a.python, "LICENSE.txt"), os.path.join(ldir, "Python.LICENSE.txt"))
    rows.append(("Python (python-build-standalone build)", ver,
                 "PSF License 2.0 (+ licences of bundled libraries such as OpenSSL, SQLite, zlib - all in the file)",
                 "Python.LICENSE.txt", "python/"))

    # Python packages
    for p in python_packages(py):
        files = [f for f in p["files"] if os.path.isfile(f)]
        if len(files) > 2:   # packages that bundle other libraries (e.g. pip): one folder each
            sub = os.path.join(ldir, p["name"])
            for f in files:
                rel = os.path.relpath(f, os.path.commonpath(files)) if len(files) > 1 else os.path.basename(f)
                dst = os.path.join(sub, rel)
                os.makedirs(os.path.dirname(dst), exist_ok=True)
                shutil.copy(f, dst)
            label = f"{p['name']}/ ({len(files)} files: its own licence and those of the libraries it bundles)"
        else:
            names = []
            for f in files:
                n = f"{p['name']}.{os.path.basename(f)}"
                n = n if n.lower().endswith(".txt") else n + ".txt"
                shutil.copy(f, os.path.join(ldir, n))
                names.append(n)
            label = ", ".join(names) or "(licence text in the package metadata)"
        rows.append((p["name"], p["version"], p["license"], label, "python/Lib/site-packages"))

    # Browser libraries
    vdir = os.path.join(HERE, "vendor-licenses")
    shutil.copy(os.path.join(vdir, "bootstrap.LICENSE.txt"), os.path.join(ldir, "bootstrap.LICENSE.txt"))
    rows.append(("Bootstrap", "5.3.3", "MIT", "bootstrap.LICENSE.txt", "app/static/vendor/bootstrap.*"))
    for v in json.load(open(os.path.join(vdir, "vendor.json"), encoding="utf-8")):
        shutil.copy(os.path.join(vdir, v["file"]), os.path.join(ldir, v["file"]))
        rows.append((v["name"], v["version"], v["license"], v["file"], v["used_in"]))

    shutil.copy(os.path.join(vdir, "kavita.LICENSE.txt"), os.path.join(ldir, "kavita.LICENSE.txt"))
    rows.append(("Kavita (optional)", "latest", "GPL-3.0", "kavita.LICENSE.txt",
                 "not included - downloaded unmodified from github.com/Kareadita/Kavita only when you press "
                 "Config > Library > Install Kavita; its source: https://github.com/Kareadita/Kavita"))

    # The project Simple Site Rip is based on (credit details are data in vendor-licenses/origin.json)
    origin_lines = []
    opath = os.path.join(vdir, "origin.json")
    if os.path.exists(opath):
        o = json.load(open(opath, encoding="utf-8"))
        shutil.copy(os.path.join(vdir, o["file"]), os.path.join(ldir, o["file"]))
        rows.insert(0, (o["name"] + " (original project)", "-", o["license"], o["file"],
                        "the parts of app/ based on it - " + o["url"]))
        origin_lines = [
            f"Simple Site Rip is based on {o['name']} by {o['author']} ({o['url']}),",
            f"used under the {o['license']} licence (LICENSES/{o['file']}). The parts based on it keep that",
            "licence and copyright notice; Simple Site Rip's own additions are public domain",
            "(The Unlicense, see LICENSE).",
            "",
        ]

    w = max(len(r[0]) for r in rows) + 2
    lines = [
        "THIRD-PARTY NOTICES - Simple Site Rip",
        "=" * 72,
        "",
        *origin_lines,
        ("Simple Site Rip's own code is" if origin_lines else "Simple Site Rip itself is")
        + " public domain (The Unlicense, see LICENSE). It bundles or downloads the",
        "following third-party software. Each keeps its own licence; the full texts are in",
        "the LICENSES folder. gallery-dl is GPL-2.0: it is included unmodified as Python",
        "source code (python/Lib/site-packages/gallery_dl), which satisfies the GPL's source",
        "requirement; its source is also at https://github.com/mikf/gallery-dl.",
        "",
        f"{'Component':{w}}{'Version':14}Licence  [licence file(s) in LICENSES/]  (location)",
        "-" * 72,
    ]
    for name, version, lic, files, where in rows:
        lines.append(f"{name:{w}}{version:14}{lic}")
        lines.append(f"{'':{w}}{'':14}[{files}]  ({where})")
    open(os.path.join(a.out, "THIRD-PARTY-NOTICES.txt"), "w", encoding="utf-8").write("\n".join(lines) + "\n")
    print(f"{len(rows)} components, {len(os.listdir(ldir))} licence files -> {ldir}")


if __name__ == "__main__":
    main()
