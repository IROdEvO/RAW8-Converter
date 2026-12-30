"""Offline UI text. Deferred messages retain their English value in exported files."""

import json
from pathlib import Path

LANGUAGES = {"en": "English", "zh_CN": "简体中文"}
DIRECTORY = Path(__file__).with_name("languages")


def load_catalog(code):
    return json.loads((DIRECTORY / f"{code}.json").read_text(encoding="utf-8"))


ENGLISH = load_catalog("en")
_catalog = ENGLISH


def set_language(code):
    global _catalog
    if code not in LANGUAGES:
        code = "en"
    try:
        _catalog = ENGLISH if code == "en" else load_catalog(code)
    except (OSError, ValueError):
        code, _catalog = "en", ENGLISH
    return code


def tr(key, **values):
    template = _catalog.get(key) or ENGLISH[key]
    return template.format(**{name: display(value) if isinstance(value, (Message, Joined)) else value
                              for name, value in values.items()})


class Message(str):
    """An English string with enough context to translate it at display time.

    The engine can still join notes or write them to a CSV in English. Qt signals
    pass these as objects, so stored errors and log entries can change language.
    """

    def __new__(cls, key, **values):
        obj = super().__new__(cls, ENGLISH[key].format(**values))
        obj.key = key
        obj.values = values
        return obj


class Joined(str):
    """Join messages without discarding the translation keys of individual lines."""

    def __new__(cls, parts, separator="\n"):
        parts = tuple(parts)
        obj = super().__new__(cls, separator.join(parts))
        obj.parts = parts
        obj.separator = separator
        return obj


def diagnostic(exc):
    if isinstance(exc, ValueError) and exc.args and isinstance(exc.args[0], Message):
        return exc.args[0]
    return str(exc) or type(exc).__name__


def display(value):
    if isinstance(value, Exception):
        value = diagnostic(value)
    if isinstance(value, Joined):
        return value.separator.join(map(display, value.parts))
    if isinstance(value, Message):
        return tr(value.key, **value.values)
    return str(value)
