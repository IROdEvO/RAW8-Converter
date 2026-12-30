"""Translate existing Qt controls without replacing their models or user input."""

from PySide6.QtCore import QLibraryInfo, QSignalBlocker, QTranslator
from PySide6.QtWidgets import QApplication, QWidget

from .localization import tr


def update_qt_language(code):
    """Use the bundled Qt translations for built-in controls when available."""
    app = QApplication.instance()
    previous = getattr(app, "_raw8_translator", None)
    if previous is not None:
        app.removeTranslator(previous)
        app._raw8_translator = None
    if code != "en":
        translator = QTranslator()
        folder = QLibraryInfo.path(QLibraryInfo.LibraryPath.TranslationsPath)
        if translator.load(f"qtbase_{code}", folder):
            app.installTranslator(translator)
            app._raw8_translator = translator


def bind(widget, key, setter="setText", *args, **values):
    if not hasattr(widget, "_translations"):
        widget._translations = {}
    widget._translations[setter, args] = (key, values)
    getattr(widget, setter)(*args, tr(key, **values))
    return widget


def refresh_text(root):
    for widget in [root, *root.findChildren(QWidget)]:
        bindings = getattr(widget, "_translations", None)
        if bindings:
            with QSignalBlocker(widget):
                for (setter, args), (key, values) in bindings.items():
                    getattr(widget, setter)(*args, tr(key, **values))
