"""Where Mira keeps its files. None of them holds gaze samples or what you type.

- your settings:   ~/.config/mira/mira.toml   (else the defaults that come with Mira)
- screen maps:     ~/.config/mira/screens.toml (eight numbers per screen and its error, from --extend)
- button log:      ~/.config/mira/botones.log  (what the presenter's buttons did; new at each start)
"""

from __future__ import annotations

from pathlib import Path

HERE = Path(__file__).resolve().parent
CONFIG_DIR = Path.home() / ".config" / "mira"
USER_CONFIG = CONFIG_DIR / "mira.toml"
DEFAULT_CONFIG = HERE / "mira.toml"
SCREENS = CONFIG_DIR / "screens.toml"
BUTTON_LOG = CONFIG_DIR / "botones.log"


def config_file() -> Path:
    """Your settings if you made them (python -m mira --init), else Mira's defaults."""
    return USER_CONFIG if USER_CONFIG.is_file() else DEFAULT_CONFIG
