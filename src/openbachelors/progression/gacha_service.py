"""Gacha currency consumption and character grant/duplicate settlement."""

import json
import logging
from pathlib import Path

from ..const.filepath import CHARACTER_TABLE
from ..util.const_json_loader import const_json_loader
from ..util.faketime import faketime
from ..util.helper import get_char_num_id
from .template_builder import create_lv1_char_obj

logger = logging.getLogger(__name__)


def _get_gacha_history_path(player_data) -> Path | None:
    filepath = getattr(player_data.extra_save, "filepath", None)
    if not filepath:
        return None
    return Path(filepath).parent / "gacha_history.jsonl"


def append_gacha_history(player_data, entry: dict) -> None:
    """Append a single pull record to per-user gacha_history.jsonl (unlimited)."""
    hist_path = _get_gacha_history_path(player_data)
    if hist_path is not None:
        hist_path.parent.mkdir(parents=True, exist_ok=True)
        with hist_path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")
    else:
        history = player_data.extra_save.save_obj.setdefault("gacha_history", [])
        history.append(entry)


def read_gacha_history(player_data, page: int = 1, page_size: int = 10) -> tuple[list[dict], int]:
    """Read gacha history newest-first with pagination."""
    hist_path = _get_gacha_history_path(player_data)
    if hist_path is not None:
        if not hist_path.is_file():
            return [], 0
        lines = [
            json.loads(line)
            for line in hist_path.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
    else:
        lines = list(player_data.extra_save.save_obj.get("gacha_history", []))

    total = len(lines)
    lines.reverse()
    start = max(0, (page - 1) * page_size)
    return lines[start : start + page_size], total


def _try_deduct(status, key: str, amount: int) -> bool:
    cur = int(status[key])
    if cur < amount:
        return False
    status[key] = cur - amount
    return True


def consume_gacha_cost(
    player_data,
    request_json: dict,
    count: int,
    is_classic: bool = False,
    pool_id: str = "",
) -> bool:
    """Validate and deduct gacha tickets or Orundum (diamondShard)."""
    use_tkt = int(request_json.get("useTkt", 0))
    item_id = request_json.get("itemId")
    logger.info(
        "gacha cost: pool_id=%s count=%s is_classic=%s useTkt=%s itemId=%s",
        pool_id,
        count,
        is_classic,
        use_tkt,
        item_id,
    )
    status = player_data["status"]

    single_tkt_key = "classicGachaTicket" if is_classic else "gachaTicket"
    ten_tkt_key = "classicTenGachaTicket" if is_classic else "tenGachaTicket"
    is_boot = pool_id.startswith("BOOT_")
    unit_shard = 380 if is_boot else 600

    if count == 1:
        if use_tkt == 0:
            return _try_deduct(status, "diamondShard", unit_shard)
        if _try_deduct(status, single_tkt_key, 1):
            return True
        return _try_deduct(status, "diamondShard", unit_shard)

    if count == 10:
        if use_tkt == 0 or is_boot:
            return _try_deduct(status, "diamondShard", unit_shard * 10)
        if _try_deduct(status, ten_tkt_key, 1):
            return True
        cur_single = int(status[single_tkt_key])
        used_tkt = min(cur_single, 10)
        need_shard = (10 - used_tkt) * unit_shard
        if int(status["diamondShard"]) < need_shard:
            return False
        if used_tkt > 0:
            status[single_tkt_key] = cur_single - used_tkt
        if need_shard > 0:
            status["diamondShard"] = int(status["diamondShard"]) - need_shard
        return True

    return False


def _get_duplicate_bonus_item(char_rarity_str: str, is_max_pot: bool) -> dict:
    """Return official HGG_SHD / LGG_SHD bonus for duplicate pull."""
    if char_rarity_str == "TIER_6":
        return {"type": "HGG_SHD", "id": "4004", "count": 15 if is_max_pot else 10}
    if char_rarity_str == "TIER_5":
        return {"type": "HGG_SHD", "id": "4004", "count": 8 if is_max_pot else 5}
    if char_rarity_str == "TIER_4":
        return {"type": "LGG_SHD", "id": "4005", "count": 30}
    if char_rarity_str == "TIER_3":
        return {"type": "LGG_SHD", "id": "4005", "count": 5}
    return {"type": "LGG_SHD", "id": "4005", "count": 1}


def grant_gacha_character(
    player_data, char_id: str, is_classic: bool = False, pool_id: str = ""
) -> dict:
    """Grant a pulled character (new Lv1 into troop/building/dexNav or duplicate token+shards)."""
    character_table = const_json_loader[CHARACTER_TABLE]
    char_meta = character_table[char_id]
    char_num_id = get_char_num_id(char_id)
    char_num_key = str(char_num_id)
    t = int(faketime())

    gacha_item_lst = []

    if char_num_key not in player_data["troop"]["chars"]:
        char_obj = create_lv1_char_obj(char_id, char_num_id, favor_point=0)
        char_obj["gainTime"] = t
        player_data["troop"]["chars"][char_num_key] = char_obj
        player_data["troop"]["charGroup"][char_id] = {"favorPoint": 0}
        player_data["dexNav"]["character"][char_id] = {
            "charInstId": char_num_id,
            "count": 0 if is_classic else 1,
            "classicCount": 1 if is_classic else 0,
        }
        if not char_meta["isNotObtainable"]:
            player_data["building"]["chars"][char_num_key] = {
                "charId": char_id,
                "lastApAddTime": t,
                "ap": 8640000,
                "roomSlotId": "",
                "index": -1,
                "changeScale": 0,
                "bubble": {
                    "normal": {"add": -1, "ts": 0},
                    "assist": {"add": -1, "ts": 0},
                    "private": {"add": -1, "ts": 0},
                },
                "workTime": 0,
                "privateRooms": [],
            }

        player_data["status"]["hggShard"] = int(player_data["status"]["hggShard"]) + 1
        gacha_item_lst.append({"type": "HGG_SHD", "id": "4004", "count": 1})
        is_new = 1
    else:
        existing = player_data["troop"]["chars"][char_num_key]
        is_max_pot = int(existing["potentialRank"]) >= int(char_meta["maxPotentialLevel"])

        if char_id in player_data["dexNav"]["character"]:
            dex_entry = player_data["dexNav"]["character"][char_id]
            if is_classic:
                dex_entry["classicCount"] = int(dex_entry["classicCount"]) + 1
            else:
                dex_entry["count"] = int(dex_entry["count"]) + 1
        else:
            player_data["dexNav"]["character"][char_id] = {
                "charInstId": char_num_id,
                "count": 0 if is_classic else 1,
                "classicCount": 1 if is_classic else 0,
            }

        bonus_item = _get_duplicate_bonus_item(char_meta["rarity"], is_max_pot)
        gacha_item_lst.append(bonus_item)
        if bonus_item["id"] == "4004":
            player_data["status"]["hggShard"] = (
                int(player_data["status"]["hggShard"]) + bonus_item["count"]
            )
        elif bonus_item["id"] == "4005":
            player_data["status"]["lggShard"] = (
                int(player_data["status"]["lggShard"]) + bonus_item["count"]
            )

        pot_item_id = char_meta["potentialItemId"]
        if pot_item_id:
            gacha_item_lst.append({"type": "MATERIAL", "id": pot_item_id, "count": 1})
            cur_inv = (
                int(player_data["inventory"][pot_item_id])
                if pot_item_id in player_data["inventory"]
                else 0
            )
            player_data["inventory"][pot_item_id] = cur_inv + 1

        is_new = 0

    append_gacha_history(
        player_data,
        {
            "ts": t,
            "poolId": pool_id,
            "charId": char_id,
            "rarity": char_meta["rarity"],
            "isNew": is_new,
        },
    )

    return {
        "charInstId": char_num_id,
        "charId": char_id,
        "isNew": is_new,
        "itemGet": gacha_item_lst,
        "logInfo": {},
    }
