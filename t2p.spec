# PyInstaller build recipe:  pyinstaller t2p.spec --noconfirm
# Produces dist/T2P Migrator/ (a folder with the program and everything it needs).
from pathlib import Path

root = Path(SPECPATH)
exporter = root / "exporter"          # optional: a pre-built ToscaIRExporter.exe placed here is shipped too

a = Analysis(
    ["app.py"],
    pathex=[str(root)],
    datas=[(str(root / "engine"), "engine")],
    # the conversion scripts are run from source at runtime, so name the standard modules they use
    hiddenimports=["argparse", "ast", "csv", "gzip", "hashlib", "io", "keyword", "operator", "runpy",
                   "shutil", "zipfile", "xml.etree.ElementTree", "collections", "tempfile"],
    excludes=["tkinter", "PySide6.QtNetwork", "PySide6.QtQml", "PySide6.QtQuick"],
)
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="T2P Migrator", console=False)
coll = COLLECT(exe, a.binaries, a.datas, name="T2P Migrator")
