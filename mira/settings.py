"""Write your mira.toml from choices: the template in your language, with your values put in.

The setup wizard (setup.py) uses it. Comments stay as the template has them, so every option is still
explained in the file you get; only the `key = value` lines you chose change, and [buttons] gets
your presenter's keys. An earlier mira.toml is kept next to it as mira.toml.bak-<date>.
"""

from __future__ import annotations

import re
import time
from pathlib import Path

from . import app, paths

_KEY_LINE = re.compile(r"^([A-Za-z_][A-Za-z0-9_]*)\s*=")
_BARE_KEY = re.compile(r"^[A-Za-z0-9_-]+$")


def toml_value(v: object) -> str:
    """A Python value as TOML: true/false, numbers, "strings", [lists]."""
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float)):
        return repr(v)
    if isinstance(v, str):
        return '"' + v.replace("\\", "\\\\").replace('"', '\\"') + '"'
    if isinstance(v, (list, tuple)):
        return "[" + ", ".join(toml_value(x) for x in v) + "]"
    raise TypeError(f"cannot write {v!r} to mira.toml")


def toml_key(k: str) -> str:
    return k if _BARE_KEY.match(k) else toml_value(k)


def render(template: str, values: dict[str, object], buttons: dict[str, str] | None = None) -> str:
    """The template with values put in. Keys the template lacks go just before [buttons]; the
    template's own [buttons] entries are replaced by these buttons (key name -> action)."""
    out: list[str] = []
    section = ""
    done: set[str] = set()
    for line in template.splitlines():
        head = line.strip()
        if head.startswith("[") and head.endswith("]"):
            if section == "" and head == "[buttons]":
                out.extend(f"{k} = {toml_value(v)}" for k, v in values.items() if k not in done)
                done.update(values)
            section = head
            out.append(line)
            if head == "[buttons]":
                out.extend(f"{toml_key(k)} = {toml_value(a)}" for k, a in (buttons or {}).items())
            continue
        m = _KEY_LINE.match(line)
        if m and section == "" and m.group(1) in values:
            out.append(f"{m.group(1)} = {toml_value(values[m.group(1)])}")
            done.add(m.group(1))
            continue
        if m and section == "[buttons]":
            continue  # the template's example buttons: yours take their place
        out.append(line)
    rest = [f"{k} = {toml_value(v)}" for k, v in values.items() if k not in done]
    if section != "[buttons]" and (rest or buttons):  # a template with no [buttons]
        out.extend(rest)
        out.append("[buttons]")
        out.extend(f"{toml_key(k)} = {toml_value(a)}" for k, a in (buttons or {}).items())
    return "\n".join(out) + "\n"


def template_for(lang: str) -> Path:
    """Mira's settings template in that language ("es" or "en")."""
    return paths.default_config(lang)


def save(text: str, target: Path | None = None) -> tuple[Path, Path | None]:
    """Check the settings as Mira would read them, then write them; an earlier file is kept
    as mira.toml.bak-<date>. Returns (written, backup or None)."""
    target = target or paths.USER_CONFIG
    target.parent.mkdir(parents=True, exist_ok=True)
    trial = target.with_name(target.name + ".new")
    trial.write_text(text, encoding="utf-8")
    try:
        app.load_config(trial)  # a mistake raises SystemExit here, and nothing is replaced
    except BaseException:
        trial.unlink(missing_ok=True)
        raise
    backup = None
    if target.is_file():
        backup = target.with_name(f"{target.name}.bak-{time.strftime('%Y%m%d-%H%M%S')}")
        target.replace(backup)
    trial.replace(target)
    return target, backup
