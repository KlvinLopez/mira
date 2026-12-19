"""Mira speaks Spanish or English.

mira.toml's language = "es", "en" or "auto" (Windows' display language: Spanish -> "es", any other
-> "en"). Texts stay next to the code that shows them, as a pair: tr("Hola", "Hello").
"""

from __future__ import annotations

import ctypes

LANGS = ("es", "en")
CHOICES = ("auto",) + LANGS
LANG_SPANISH = 0x0A  # primary language id of every Spanish locale (es-MX, es-ES...)

_current: str | None = None


def system_language() -> str:
    """Windows' display language, as "es" or "en"."""
    try:
        lid = ctypes.windll.kernel32.GetUserDefaultUILanguage()
    except (AttributeError, OSError):  # not on Windows (tests elsewhere)
        return "en"
    return "es" if lid & 0x3FF == LANG_SPANISH else "en"


def resolve(choice: object) -> str:
    """"es" or "en" for a language setting ("auto", "", None or anything else: Windows' own)."""
    c = str(choice or "auto").strip().lower()
    return c if c in LANGS else system_language()


def use(choice: object) -> str:
    """Speak this language from now on; returns "es" or "en"."""
    global _current
    _current = resolve(choice)
    return _current


def current() -> str:
    return _current or use("auto")


def language_of(path: object) -> str:
    """The language = a settings file asks for, read on its own before the rest is checked, so that
    --help, --init and the mistakes found in the file already speak it. "auto" when the file cannot
    be read or the value is not one of CHOICES (load_config then says what is wrong)."""
    import tomllib  # here, not at the top: freefall_voz.py loads this module with Freefall's own Python

    try:
        with open(path, encoding="utf-8-sig") as f:  # -sig: Windows editors may add a BOM
            value = tomllib.loads(f.read()).get("language", "auto")
    except (OSError, ValueError):  # missing, not UTF-8, or not TOML
        return "auto"
    return value if value in CHOICES else "auto"


def tr(es: str, en: str) -> str:
    """The text in the language in use."""
    return es if current() == "es" else en
