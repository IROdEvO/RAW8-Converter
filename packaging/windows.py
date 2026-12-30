"""Assemble and test Windows release candidates from reviewed inputs only."""
import hashlib
import json
import os
import platform
import shutil
import subprocess
import sys
import tarfile
import tempfile
from importlib import metadata
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

ROOT = Path(__file__).resolve().parents[1]
HERE = ROOT / "packaging"
BUILD = ROOT / "build"
DIST = ROOT / "dist"
APP = "RAW8-Converter"
VERSION = "1.0.0"
NAME = f"{APP}-{VERSION}"
PORTABLE = f"{NAME}-windows-x64.zip"
SOURCE = f"{NAME}-source.zip"
FILES = (HERE / "source-files.txt").read_text(encoding="utf-8").splitlines()
UPSTREAM = json.loads((HERE / "upstream.json").read_bytes())


def require(condition, reason):
    if not condition:
        raise RuntimeError(reason)


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def dependencies():
    archives = {}
    for name, (url, expected) in UPSTREAM.items():
        require(Path(name).name == name and url.startswith("https://"), name)
        path = ROOT / "upstream" / name
        if not path.exists():
            path = BUILD / "sources" / name
        if not path.exists():
            path.parent.mkdir(exist_ok=True, parents=True)
            temporary = path.with_suffix(path.suffix + ".part")
            subprocess.run(["curl.exe", "-fsSL", "--proto", "=https", "--retry", "3",
                            "--max-time", "300", "-o", str(temporary), url], check=True)
            require(digest(temporary) == expected, f"Unexpected download for {name}")
            temporary.replace(path)
        require(digest(path) == expected, f"Source checksum mismatch for {name}")
        archives[name] = path
    return archives


def copy_notices(target, archives):
    target.mkdir()
    for project in ("numpy", "colorama", "pyqtgraph", "pyinstaller", "packaging", "setuptools"):
        dist = metadata.distribution(project)
        found = False
        for entry in dist.files:
            if entry.parts[0].endswith(".dist-info") and entry.name.lower().startswith(("license", "copying")):
                shutil.copyfile(entry.locate(), target / (project + "-" + entry.name))
                found = True
        require(found, f"Missing notice for {project}")
    shutil.copyfile(Path(sys.base_prefix) / "LICENSE.txt", target / "Python-LICENSE.txt")
    for name, path in archives.items():
        if name.startswith("Python-"):
            with tarfile.open(path) as archive:
                for suffix in ("Doc/license.rst", "PC/crtlicense.txt"):
                    member = archive.getmember(name.removesuffix(".tar.xz") + "/" + suffix)
                    (target / ("Python-" + Path(suffix).name)).write_bytes(archive.extractfile(member).read())
        elif name.startswith(("qt", "pyside-setup", "python-build-standalone")):
            # Preserve upstream attributions and license files, including notices
            # for third-party code within Qt. No archive paths are extracted.
            notices = target / (name.split("-")[0] + "-notices.txt")
            with tarfile.open(path, "r|*") as archive, notices.open("wb") as output:
                for member in archive:
                    leaf = Path(member.name).name.casefold()
                    if member.isfile() and (any(word in leaf for word in (
                            "license", "licence", "copying", "notice", "copyright", "qt_attribution.json"))
                            or "/LICENSES/" in member.name or leaf == "lgpl-2.1-or-later.txt"):
                        data = archive.extractfile(member).read()
                        if b"\0" not in data:
                            output.write(("\n\n--- " + member.name + " ---\n").encode() + data)
            require(notices.stat().st_size > 0, f"No upstream notices in {name}")


def source_archive(path, archives):
    require(len(FILES) == len(set(FILES)), "Duplicate source paths")
    with ZipFile(path, "w", ZIP_DEFLATED) as output:
        for name in FILES:
            source = ROOT / name
            require(source.resolve(strict=True) == source and source.is_relative_to(ROOT)
                    and ".." not in source.parts and not source.is_junction(), name)
            output.write(source, f"{NAME}/{name}")
        for name, source in archives.items():
            output.write(source, f"{NAME}/upstream/{name}", compress_type=0)
    with ZipFile(path) as z:
        require(z.testzip() is None, "Source ZIP integrity check failed")


def package(app, path, archives):
    for name in ("LICENSE", "THIRD_PARTY_NOTICES.md", "CHANGELOG.md", "docs/user-guide.md",
                 "docs/windows-release.md", "packaging/upstream.json"):
        shutil.copyfile(ROOT / name, app / Path(name).name)
    copy_notices(app / "licenses", archives)
    internal = app / "_internal"
    for name in FILES:
        if name.startswith(("raw8/assets/", "raw8/languages/")) or name == "raw8/style.qss":
            require(digest(internal / name) == digest(ROOT / name), f"Missing or changed {name}")
    native = sorted(p for p in app.rglob("*") if p.suffix.lower() in (".dll", ".pyd", ".exe"))
    for item in native:
        require(not item.name.lower().startswith(("api-ms-", "ucrtbase", "opengl32sw")), item)
    for name in ("qwindows.dll", "qoffscreen.dll", "qsvg.dll", "qsvgicon.dll", "qtbase_zh_CN.qm",
                 "MSVCP140.dll", "VCRUNTIME140.dll", "VCRUNTIME140_1.dll"):
        require(any(internal.rglob(name)), f"Missing Qt resource {name}")
    manifest = [f"{digest(p)}  {p.relative_to(app).as_posix()}" for p in native]
    (app / "native-files.sha256").write_text("\n".join(manifest) + "\n", encoding="utf-8")
    with ZipFile(path, "w", ZIP_DEFLATED) as output:
        for item in sorted(app.rglob("*")):
            if item.is_file():
                output.write(item, f"{APP}/{item.relative_to(app).as_posix()}")


def test_package(path):
    with tempfile.TemporaryDirectory(prefix="RAW8 package 验证 ", dir=BUILD) as tmp:
        base = Path(tmp)
        with ZipFile(path) as z:
            require(z.testzip() is None, "Package CRC failure")
            z.extractall(base)
        exe = base / APP / (APP + ".exe")
        env = {k: v for k, v in os.environ.items() if not k.upper().startswith(("QT_", "PYTHON", "PYI_"))}
        env.update(PATH=os.path.join(os.environ["SystemRoot"], "System32"),
                   QT_QPA_PLATFORM="offscreen", TEMP=tmp, TMP=tmp)
        run = subprocess.run([exe, "--raw8-package-test"], cwd=tmp, env=env, timeout=240)
        report = json.loads((base / "raw8-package-test.json").read_bytes())
        require(run.returncode == 0 and report == {"version": VERSION, "qt": "6.10.1",
                "verification": ["PASS", 240, 6, 6, 469504, 0, 0]}, report)
        print("Extracted portable ZIP test", report, flush=True)


def build():
    require(sys.platform == "win32" and platform.machine().upper() == "AMD64" and
            platform.python_version() == "3.12.16", "Use the pinned Windows x64 interpreter")
    BUILD.mkdir(exist_ok=True)
    DIST.mkdir(exist_ok=True)
    archives = dependencies()
    with tempfile.TemporaryDirectory(dir=BUILD, prefix="candidate-") as tmp:
        folder = Path(tmp)
        # Hosted runners also put other applications' OpenSSL DLLs on PATH.
        # Restrict only the bundler, keeping the native dependency checks intact.
        python = Path(sys.executable).parent
        search = [python / 'DLLs', python, python / 'Lib/site-packages/PySide6',
                  Path(os.environ['SystemRoot']) / 'System32']
        env = dict(os.environ, PATH=os.pathsep.join(map(str, search)),
                   PYINSTALLER_CONFIG_DIR=str(folder / 'cache'))
        subprocess.run([sys.executable, "-m", "PyInstaller", "--distpath", str(folder),
                        "--workpath", str(folder / "work"), "packaging/portable.spec"],
                       check=True, cwd=ROOT, env=env)
        package(folder / APP, folder / PORTABLE, archives)
        test_package(folder / PORTABLE)
        source_archive(folder / SOURCE, archives)
        sums = "".join(f"{digest(folder / name)}  {name}\n" for name in (PORTABLE, SOURCE))
        (folder / "SHA256SUMS.txt").write_text(sums, encoding="ascii", newline="\n")
        for name in (PORTABLE, SOURCE, "SHA256SUMS.txt"):
            (folder / name).replace(DIST / name)
        print(sums)


if __name__ == "__main__":
    build()
