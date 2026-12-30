"""Plan relative output paths without creating anything during review."""

from __future__ import annotations

import hashlib
import json
import os
import re
from dataclasses import dataclass
from pathlib import Path

from .localization import Message
from .reader import directory


ORGANIZATION = {
    "mirror": "Preserve directory structure",
    "prefix": "Include folder names in filenames",
    "flat": "One folder, no folder prefixes",
}
NAMING = ("standard", "filename", "folder")
METHOD_NAMES = {
    "separate": "Separate", "next": "Next", "previous": "Previous",
    "auto": "Midpoint", "manual": "Manual", "keep": "KeepAll",
}
LAYOUTS = {"avasoft": "AvaSoft-style", "analysis": "Analysis-ready"}


@dataclass(frozen=True)
class Output:
    path: Path
    kind: str
    layout: str
    serial: str | None = None


def validate_name(name):
    if (not name or re.search(r'[<>:"/\\|?*\x00-\x1f]', name) or name.endswith((" ", "."))
            or re.fullmatch(r"CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9]", name.split(".")[0], re.I)):
        raise ValueError(Message("name.invalid", name=name))
    if len(name.encode("utf-16-le")) > 510 or (os.name != "nt" and len(os.fsencode(name)) > 255):
        raise ValueError(Message("name.long"))


def _short_label(text, fallback, details, limit=36):
    if len(text) <= limit:
        return text
    # Use the complete, ordered settings, never a truncated identifier.
    encoded = json.dumps(details, separators=(",", ":"), allow_nan=False).encode("utf-8")
    code = hashlib.blake2s(encoded, digest_size=8).hexdigest()
    return f"{fallback}-{code}"


def configuration_label(settings):
    """Describe the request, common to a batch even if some scans are absent."""
    if settings.naming == "standard":
        return ""
    if settings.naming not in NAMING or settings.method not in METHOD_NAMES:
        raise ValueError(Message("name.unknown"))
    method = METHOD_NAMES[settings.method]
    if settings.method == "manual":
        joins = sorted((settings.manual or {}).items(),
                       key=lambda pair: (pair[0].low, pair[0].left, pair[0].right))
        cuts = [(join.left, join.right, value) for join, value in joins]
        if cuts:
            description = "+".join(f"{a}-{b}-{v}" for a, b, v in cuts)
            method += "_" + _short_label(description, "Cuts", cuts)
    complete = "_CompleteOnly" if settings.method != "separate" and settings.exclude else ""
    label = f"{method}_AllScans{complete}"
    validate_name(label)
    return label


def export_root(settings):
    if settings.naming == "folder":
        return settings.destination / configuration_label(settings)
    return settings.destination


def check_output_length(path):
    # Allow room in the same directory for the temporary filename as well.
    # Use the same compatibility limit for all naming and folder options.
    for candidate in (path, path.with_name(".raw8-XXXXXXXX.tmp")):
        absolute = str(candidate.absolute())
        if os.name == "nt":
            too_long = len(absolute.encode("utf-16-le")) // 2 >= 260
        else:
            too_long = len(os.fsencode(absolute)) >= 4096
        if too_long:
            raise ValueError(Message("name.pathLength", path=path))


def _output_base(folder, settings):
    """Use the chosen input root, never the common parent of the checked subset."""
    root = settings.source_root or folder
    relative = folder.relative_to(root)
    directory_out = export_root(settings)
    stem = folder.name
    validate_name(stem)
    if settings.organization == "mirror":
        parts = relative.parts if settings.keep_folder else relative.parent.parts
        if not relative.parts and settings.keep_folder and settings.destination != folder:
            parts = (folder.name,)
        for part in parts:
            validate_name(part)
            directory_out /= part
    elif settings.organization == "prefix":
        stem = "_".join((*relative.parent.parts, stem))
    elif settings.organization != "flat":
        raise ValueError(Message("name.unknown"))
    if settings.method != "separate":
        stem += "_merged"
    if settings.naming == "filename":
        stem += "_" + configuration_label(settings)
    elif settings.naming not in NAMING:
        raise ValueError(Message("name.unknown"))
    return directory_out, stem


def _variants(folder, serials, settings, formats, layouts, *, validate):
    directory_out, stem = _output_base(folder, settings)
    separate = settings.method == "separate"
    if not formats or not layouts:
        raise ValueError(Message("name.layout"))
    for kind in formats:
        for layout in layouts:
            if kind not in ("xlsx", "csv") or layout not in LAYOUTS:
                raise ValueError(Message("name.format"))
            # Each output keeps its name when another format or layout is added.
            for serial in (serials if separate and kind == "csv" else (None,)):
                detector = f"_{serial}" if serial else ""
                name = f"{stem}{detector}_{layout}.{kind}"
                if validate:
                    validate_name(name)
                path = directory_out / name
                if validate:
                    check_output_length(path)
                yield Output(path, kind, layout, serial)


def related_paths(folder, serials, settings):
    """Include both formats and layouts in the conflict check."""
    for output in _variants(folder, serials, settings, ("xlsx", "csv"), LAYOUTS, validate=False):
        yield output.path


def output_paths(folder, serials, settings):
    yield from _variants(folder, serials, settings, settings.formats, settings.layouts, validate=True)


def check_directory(path, reviewed):
    if reviewed is None:
        return
    info = path.lstat()
    identity = info.st_dev, info.st_ino
    if reviewed.setdefault(path, identity) != identity:
        raise ValueError(Message("name.changed", path=path))


def output_directory(root, parent, create=False, reviewed=None):
    """Reject redirected ancestors before creating each missing child."""
    current = directory(root)
    check_directory(current, reviewed)
    for part in parent.relative_to(root).parts:
        validate_name(part)
        child = current / part
        if not os.path.lexists(child):
            if reviewed is not None and child in reviewed:
                raise ValueError(Message("name.changed", path=child))
            if not create:
                break
            child.mkdir(exist_ok=True)
        current = directory(child)
        check_directory(current, reviewed)
    if not os.access(current, os.W_OK):
        raise ValueError(Message("name.denied", path=current))
    return current
