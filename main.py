"""Launch RAW8 Converter from VS Code or a terminal."""

import sys
from pathlib import Path

from PySide6.QtCore import QDir
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication

from raw8 import APP_NAME, __version__
from raw8.interface import Window


def main():
    if sys.platform == "win32":
        # Give the converter its own taskbar group when launched via python.exe.
        from ctypes import windll
        windll.shell32.SetCurrentProcessExplicitAppUserModelID("AsiriIroshan.RAW8Converter")

    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setApplicationVersion(__version__)
    app.setStyle("Fusion")
    package = Path(__file__).resolve().parent / "raw8"
    QDir.addSearchPath("raw8assets", str(package / "assets"))
    app.setWindowIcon(QIcon("raw8assets:raw8.svg"))
    app.setStyleSheet((package / "style.qss").read_text(encoding="utf-8"))
    window = Window()
    window.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
