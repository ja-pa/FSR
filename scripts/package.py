"""Assemble the portable ZIP after a successful PyInstaller onedir build."""
import shutil
import sys
from importlib.metadata import distribution
from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED

ROOT = Path(__file__).resolve().parents[1]
PORTABLE = ROOT/"dist"/"fNIRS Session Recorder"
if not (PORTABLE/"fNIRS Session Recorder.exe").is_file():
    raise SystemExit("Build the Windows executable first.")
shutil.copy2(ROOT/"README.md", PORTABLE/"README.md")
shutil.copytree(ROOT/"assets", PORTABLE/"assets", dirs_exist_ok=True)
notices = PORTABLE/"third-party"
notices.mkdir(exist_ok=True)
for package in ("PySide6-Essentials","shiboken6","pyqtgraph","numpy","bleak","protobuf","winrt-runtime","mendi-link"):
    dist = distribution(package)
    dest = notices/package
    dest.mkdir(exist_ok=True)
    (dest/"METADATA.txt").write_text(dist.read_text("METADATA") or "",encoding="utf-8")
    for item in dist.files or []:
        if item.name.upper().startswith(("LICENSE","COPYING","NOTICE")):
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
print(archive)
