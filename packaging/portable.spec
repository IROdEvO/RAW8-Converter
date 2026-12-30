# PyInstaller executes this file with the spec directory in SPECPATH.
from pathlib import Path
import sys

root = Path(SPECPATH).parent
if sys.platform != "win32" or sys.version_info[:2] != (3, 12) or sys.maxsize <= 2**32:
    raise RuntimeError("Build with standard 64-bit Windows CPython 3.12")
assets = ["raw8/style.qss", "raw8/languages/en.json", "raw8/languages/zh_CN.json"]
assets += ["raw8/assets/" + name for name in (
    "raw8.svg", "raw8.png", "raw8.ico", "tick.svg", "scroll-up.svg", "scroll-down.svg",
    "scroll-right.svg", "scroll-left.svg")]
a = Analysis([str(root / "packaging/launcher.py")], pathex=[str(root)],
             datas=[(str(root / f), str(Path(f).parent)) for f in assets],
             hiddenimports=["PySide6.QtSvg", "pyqtgraph"],
             excludes=["tkinter", "matplotlib", "scipy", "IPython", "pytest", "pip",
                       "PySide6.QtUiTools", "PySide6.QtQuick", "PySide6.QtQml",
                       "PySide6.QtWebEngineWidgets", "PySide6.QtDesigner", "PySide6.QtPdf"])

def needed(entry):
    target, source, kind = entry
    name = target.replace("\\", "/")
    if name.endswith(".qm"):
        return name.endswith("/qtbase_zh_CN.qm")
    if "pyqtgraph/colors/maps/" in name and ("CET" in name or not name.endswith(
            (".txt", "viridis.csv", "plasma.csv", "magma.csv", "inferno.csv", "cividis.csv"))):
        return False
    if "/plugins/" in name and name.startswith("PySide6/"):
        if Path(name).name not in {"qwindows.dll", "qoffscreen.dll", "qsvg.dll", "qsvgicon.dll", "qico.dll"}:
            return False
    # The Universal CRT and API sets are supplied by Windows 10 and 11.
    if Path(name).name.lower().startswith("api-ms-") or name.lower().endswith(
            ("ucrtbase.dll", "opengl32sw.dll", "d3dcompiler_47.dll")):
        return False
    if kind in ("BINARY", "EXTENSION") and not any(
            Path(source).resolve().is_relative_to(Path(p).resolve()) for p in (sys.prefix, sys.base_prefix)):
        raise RuntimeError(f"Unexpected native dependency {target} from {source}")
    return True

a.datas = [item for item in a.datas if needed(item)]
a.binaries = [item for item in a.binaries if needed(item)]
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="RAW8-Converter",
          console=False, upx=False, icon=str(root / "raw8/assets/raw8.ico"))
coll = COLLECT(exe, a.binaries, a.datas, name="RAW8-Converter", upx=False)
