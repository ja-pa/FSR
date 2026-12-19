"""Assemble the portable ZIP after a successful PyInstaller onedir build."""
import re
import shutil
import sys
import tomllib
from importlib.metadata import distribution
from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED

import mistune

ROOT = Path(__file__).resolve().parents[1]
DIST = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else ROOT / "dist"
PORTABLE = DIST / "fNIRS Session Recorder"
if not (PORTABLE/"fNIRS Session Recorder.exe").is_file():
    raise SystemExit("Build the Windows executable first.")
version = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]["version"]
readme = ROOT / "README.md"
shutil.copy2(readme, PORTABLE / readme.name)
markdown = mistune.create_markdown(escape=False, plugins=["table"])
body = markdown(readme.read_text(encoding="utf-8"))
body = re.sub(
    r"<h2>(.*?)</h2>",
    lambda m: f'<h2 id="{m[1].lower().replace(" ", "-")}">{m[1]}</h2>',
    body,
)
for anchor in re.findall(r'href="#([^"]+)"', body):
    if f'id="{anchor}"' not in body:
        raise ValueError(f"Missing README section: {anchor}")
media = set(re.findall(r'(?:src|href)="(assets/[^"]+)"', body))
for gif in ("assets/record.gif", "assets/replay.gif"):
    if gif not in media or not (ROOT / gif).read_bytes().startswith(b"GIF89a"):
        raise ValueError(f"Missing README animation: {gif}")
for name in media:
    (PORTABLE / name).parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(ROOT / name, PORTABLE / name)

style = """
body {font:16px/1.6 'Segoe UI',sans-serif;color:#223344;margin:auto;max-width:970px;padding:42px 5%}
h1,h2,h3 {line-height:1.2;color:#122535} h2 {margin-top:42px;border-bottom:1px solid #d5e0e9}
a,summary {color:#0065a3} img {max-width:100%;height:auto;border-radius:8px}
table {border-collapse:collapse;width:100%} th,td {border:1px solid #dae2e9;padding:9px;text-align:left}
th,tr:nth-child(even),pre,code {background:#f3f7fa} summary {cursor:pointer}
details {border:1px solid #dae2e9;padding:14px;border-radius:9px;margin:16px 0}
li {margin:9px auto} pre {padding:12px;overflow:auto} code {overflow-wrap:anywhere}
"""
guide = PORTABLE / "README.html"
guide.write_text(
    '<!doctype html><html lang="en"><meta charset="utf-8">'
    '<meta name="viewport" content="width=device-width, initial-scale=1">'
    f'<title>FSR {version} · Windows guide</title><style>{style}</style><body>{body}</body></html>',
    encoding="utf-8",
)
notices = PORTABLE/"third-party"
notices.mkdir(exist_ok=True)
for package in ("PySide6-Essentials","shiboken6","pyqtgraph","numpy","bleak","protobuf","winrt-runtime","mendi-link","velopack","ja-pa-updater"):
    dist = distribution(package)
    dest = notices/package
    dest.mkdir(exist_ok=True)
    (dest/"METADATA.txt").write_text(dist.read_text("METADATA") or "",encoding="utf-8")
    for item in dist.files or []:
        if item.name.upper().startswith(("LICENSE","COPYING","NOTICE")) or "licenses" in item.parts:
            source = Path(dist.locate_file(item))
            if source.is_file():
                shutil.copy2(source,dest/item.name)
python_license = Path(sys.base_prefix)/"LICENSE.txt"
if python_license.is_file():
    shutil.copy2(python_license, notices/"Python-LICENSE.txt")
archive = PORTABLE.parent/"fNIRS-Session-Recorder-Windows-x64.zip"
with ZipFile(archive,"w",compression=ZIP_DEFLATED,compresslevel=5) as z:
    for item in PORTABLE.rglob("*"):
        if item.is_file():
            z.write(item,item.relative_to(PORTABLE.parent))
with ZipFile(archive) as z:
    if z.testzip():
        raise RuntimeError("Archive verification failed.")
    for source in [readme, guide, *(ROOT / name for name in media)]:
        path = source.name if source == guide else source.relative_to(ROOT).as_posix()
        if z.read(f"{PORTABLE.name}/{path}") != source.read_bytes():
            raise RuntimeError(f"Archive differs from source: {path}")
print(archive)
