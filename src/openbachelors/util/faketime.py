import json
import time
from pathlib import Path

from .const_json_loader import LazyLoadedConstJson, const_json_loader
from ..const.filepath import CONFIG_JSON

FAKETIME = const_json_loader[CONFIG_JSON]["faketime"]
_FAKETIME_SET_AT = time.time()


def get_faketime() -> int:
    return int(FAKETIME)


def set_faketime(val: int) -> int:
    global FAKETIME, _FAKETIME_SET_AT
    FAKETIME = int(val)
    _FAKETIME_SET_AT = time.time()
    cfg_path = Path(CONFIG_JSON)
    cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
    cfg["faketime"] = FAKETIME
    cfg_path.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")
    const_json_loader.const_json_dict[CONFIG_JSON] = LazyLoadedConstJson(CONFIG_JSON)
    return FAKETIME


def faketime():
    t = time.time()

    if FAKETIME > 0:
        return FAKETIME + max(0.0, t - _FAKETIME_SET_AT)

    return t
