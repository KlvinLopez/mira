"""Where Mira keeps its files. None of them holds gaze samples or what you type.

- your settings:   ~/.config/mira/mira.toml   (else the defaults that come with Mira)
- screen maps:     ~/.config/mira/screens.toml (eight numbers per screen and its error, from --extend)
- button log:      ~/.config/mira/botones.log  (what the presenter's buttons did; new at each start)

Mira's defaults come twice, with the same settings: mira.toml explains them in Spanish,
mira.en.toml in English.
"""

from __future__ import annotations

from pathlib import Path

HERE = Path(__file__).resolve().parent
CONFIG_DIR = Path.home() / ".config" / "mira"
USER_CONFIG = CONFIG_DIR / "mira.toml"
DEFAULT_CONFIG = HERE / "mira.toml"  # Mira's defaults, with Spanish comments
DEFAULT_CONFIG_EN = HERE / "mira.en.toml"  # the same defaults, with English comments
SCREENS = CONFIG_DIR / "screens.toml"
BUTTON_LOG = CONFIG_DIR / "botones.log"


def default_config(lang: str) -> Path:
    """Mira's defaults, with comments in this language ("es" or "en")."""
    return DEFAULT_CONFIG_EN if lang == "en" else DEFAULT_CONFIG


def config_file() -> Path:
    """Your settings if you made them (python -m mira --init), else Mira's defaults."""
    return USER_CONFIG if USER_CONFIG.is_file() else DEFAULT_CONFIG


def config_named(argv: list[str]) -> Path:
    """The settings file --config names on this command line, else config_file(). Read before the
    arguments are parsed, so that --help already speaks the language that file asks for."""
    for i, arg in enumerate(argv):
        if arg == "--config" and i + 1 < len(argv):
            return Path(argv[i + 1])
        if arg.startswith("--config="):
            return Path(arg.split("=", 1)[1])
    return config_file()
