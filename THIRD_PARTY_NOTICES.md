# Runtime dependencies and redistribution

RAW8 Converter uses [GPL-3.0-only](LICENSE). The source tree includes the application, original interface resources, documentation and synthetic test tools. Install third-party packages through [requirements.txt](requirements.txt). The packages keep their own copyrights and licenses.

## Source dependency review

The pinned runtime dependency licenses below provide a path compatible with GPL version 3. The Qt bindings and support library offer a GPL version 3 option. The permissive dependencies retain their notice requirements. This assessment covers the declared dependencies. Binary distributions also need a review of the actual files shipped for each platform.

| Component | Version and terms | Use |
| --- | --- | --- |
| [CPython](https://docs.python.org/3.12/license.html) | PSF License Agreement and included notices | Interpreter and standard library |
| [PySide6 Essentials](https://pypi.org/project/PySide6-Essentials/6.10.1/) | 6.10.1, GPL-3.0-only option | Qt desktop interface, icons and localization |
| [Shiboken6](https://pypi.org/project/shiboken6/6.10.1/) | 6.10.1, GPL-3.0-only option | Python binding support |
| [NumPy](https://pypi.org/project/numpy/2.3.5/) | 2.3.5, BSD-3-Clause plus bundled notices | Array support for plotting |
| [PyQtGraph](https://pypi.org/project/pyqtgraph/0.14.0/) | 0.14.0, MIT | Interactive spectrum preview |
| [Colorama](https://pypi.org/project/colorama/0.4.6/) | 0.4.6, BSD-3-Clause | PyQtGraph dependency |

## Windows x64 portable distribution

The Windows package includes the application license and a `licenses` directory. The companion source ZIP includes the reviewed application sources, build scripts and an `upstream` directory. The `upstream.json` manifest identifies upstream URLs and SHA-256 hashes. Both archives are intended for distribution together at the same download location.

- CPython 3.12.16 comes from the 20261215 [python-build-standalone](https://github.com/astral-sh/python-build-standalone/releases/tag/20261215) Windows x64 build. See `Python-LICENSE.txt`, `Python-license.rst`, `Python-crtlicense.txt` and `python-notices.txt` for the interpreter, build and bundled dependencies, including OpenSSL and libffi.
- The Windows runtime uses PySide6 Essentials and Shiboken6 6.10.1 under the GPLv3 option. Qt Base, SVG and translations are 6.10.1. The upstream source archives and collected notices cover the modules and plugins listed in `native-files.sha256`. The notice collection includes additional upstream modules and build components. Inclusion in the notices alone does not mean that a module is shipped.
- PyInstaller 6.22.3 bundles the application with its unmodified bootloader. See [PyInstaller licensing](https://pyinstaller.org/en/stable/license.html) and `pyinstaller-COPYING.txt` for the bootloader exception and other terms.
- The NumPy wheel license covers its bundled numerical libraries. PyQtGraph's bundled map data is restricted to the CC0 set and its legal text. No CET map files are included.
- Microsoft Visual C++ runtime files in Python and the wheels are Microsoft Distributable Code. Microsoft retains the rights to those files. Read the included Windows conditions in `Python-crtlicense.txt` and review [Microsoft's redistribution requirements](https://learn.microsoft.com/en-us/cpp/windows/redistributing-visual-cpp-files?view=msvc-170) before redistribution. The application's GPL grant covers the application's own code.

## Portable distribution checklist

- Include the application license, the relevant Python license, copyright notices, disclaimers and all required third-party license texts in each package.
- Inventory the actual Qt modules, plugins and third-party components. See [Qt licensing](https://doc.qt.io/qt-6/licensing.html) and [Qt for Python notices](https://doc.qt.io/qtforpython-6/licenses.html). Keep only components needed for the application. Check all platform libraries and packaging tools against their distribution terms.
- Preserve the complete license files from each distributed NumPy wheel. The Windows wheel lists OpenBLAS and LAPACK under BSD terms and GCC runtime components with the GCC Runtime Library Exception 3.1. Check the Linux wheel separately.
- If the bundle includes PyQtGraph CET color maps, preserve their separate CC BY 4.0 license and attribution. The converter uses its own channel colors.
- Accompany binary downloads with access to the corresponding source, including the build scripts and source for covered bundled components, as required by [GPL version 3, section 6](https://gcc.gnu.org/onlinedocs/libstdc++/manual/appendix_gpl.html). Record exact versions and any modifications alongside the release.

These notes do not replace the license texts required with redistributed binaries.
