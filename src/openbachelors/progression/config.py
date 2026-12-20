"""Configuration helpers for progression mode."""

from ..const.filepath import CONFIG_JSON
from ..util.const_json_loader import const_json_loader

DEFAULT_PROGRESSION_CONFIG = {
    "instant_specialization": True,
    "skip_equip_mission": True,
    "test_starter_kit": True,
    "instant_pay": True,
    "unlock_all_stages": False,
}


def get_progression_config() -> dict:
    """Return the progression configuration merged with defaults."""
    cfg = const_json_loader[CONFIG_JSON]
    if "progression" in cfg:
        raw = cfg["progression"].copy()
    else:
        raw = {}
    merged = dict(DEFAULT_PROGRESSION_CONFIG)
    merged.update(raw)
    return merged
