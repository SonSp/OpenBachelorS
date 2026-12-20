"""Certificate shops: Low (green), High (yellow), Extra (red), Classic, EPGS, and REP."""

import copy
import json
import time
from pathlib import Path

from fastapi import APIRouter, Request

from ..const.filepath import CHARACTER_TABLE
from ..util.const_json_loader import const_json_loader
from ..util.player_data import player_data_decorator
from .gacha_service import grant_gacha_character

router = APIRouter()

_LEGACY_SHOP_KEYS = ("LOW", "HIGH", "EXTRA")
_CERT_SHOP_DIR = Path(__file__).resolve().parents[3] / "data" / "cert_shop"
_PERMANENT_END_TS = 2147483647


def _normalize_end_ts(val):
    if isinstance(val, int) and val > 0:
        return _PERMANENT_END_TS
    return val


def _load_shop_payload(filename: str) -> dict:
    data = json.loads((_CERT_SHOP_DIR / filename).read_text(encoding="utf-8"))
    if "shopEndTime" in data:
        data["shopEndTime"] = _normalize_end_ts(data["shopEndTime"])
    for g in data.get("goodList", []):
        if "goodEndTime" in g:
            g["goodEndTime"] = _normalize_end_ts(g["goodEndTime"])
        if "endTime" in g:
            g["endTime"] = _normalize_end_ts(g["endTime"])
    return data


_LOW_DATA = _load_shop_payload("shop_low.json")
_HIGH_DATA = _load_shop_payload("shop_high.json")
_CLASSIC_DATA = _load_shop_payload("shop_classic.json")
_EXTRA_DATA = _load_shop_payload("shop_extra.json")
_EPGS_DATA = _load_shop_payload("shop_epgs.json")
_REP_DATA = _load_shop_payload("shop_rep.json")

LOW_GOODS = _LOW_DATA["goodList"]
HIGH_GOODS = _HIGH_DATA["goodList"]
HIGH_PROGRESS_GOODS = _HIGH_DATA.get("progressGoodList", {})
CLASSIC_GOODS = _CLASSIC_DATA["goodList"]
CLASSIC_PROGRESS_GOODS = _CLASSIC_DATA.get("progressGoodList", {})
EXTRA_GOODS = _EXTRA_DATA["goodList"]
EPGS_GOODS = _EPGS_DATA["goodList"]
REP_GOODS = _REP_DATA["goodList"]

_LOW_GROUPS_INFO = sorted(_LOW_DATA.get("groupsInfo", []), key=lambda x: int(x["lggThreshold"]))
_LOW_GROUP_THRESHOLDS = {g["groupId"]: int(g["lggThreshold"]) for g in _LOW_GROUPS_INFO}
_LOW_SHOP_ID = (
    _LOW_GROUPS_INFO[0]["groupId"].rsplit("_Group_", 1)[0]
    if _LOW_GROUPS_INFO
    else "lggShdShopnumber92"
)


def _grant_shop_item(
    player_data, item_dict: dict, count: int, is_classic: bool = False
) -> list[dict]:
    item_id = item_dict["id"]
    item_type = item_dict["type"]
    total_cnt = int(item_dict["count"]) * count
    status = player_data["status"]

    if item_type == "CHAR":
        res = []
        for _ in range(total_cnt):
            char_get = grant_gacha_character(player_data, item_id, is_classic=is_classic)
            res.append({"id": item_id, "count": 1, "type": "CHAR", "charGet": char_get})
        return res

    if item_type == "CHAR_SKIN":
        player_data["skin"]["characterSkins"][item_id] = 1
        player_data["skin"]["skinTs"][item_id] = int(time.time())
        return [{"id": item_id, "count": total_cnt, "type": "CHAR_SKIN"}]

    if item_type == "DIAMOND" or item_id == "4002":
        status["androidDiamond"] = int(status["androidDiamond"]) + total_cnt
    elif item_type == "DIAMOND_SHD" or item_id == "4003":
        status["diamondShard"] = int(status["diamondShard"]) + total_cnt
    elif item_type == "GOLD" or item_id == "4001":
        status["gold"] = int(status["gold"]) + total_cnt
    elif item_type == "TKT_RECRUIT" or item_id == "7001":
        status["recruitLicense"] = int(status["recruitLicense"]) + total_cnt
    elif item_type == "TKT_INST_FIN" or item_id == "7002":
        status["instantFinishTicket"] = int(status["instantFinishTicket"]) + total_cnt
    elif item_type == "TKT_GACHA" or item_id == "7003":
        status["gachaTicket"] = int(status["gachaTicket"]) + total_cnt
    elif item_type == "TKT_GACHA_10" or item_id == "7004":
        status["tenGachaTicket"] = int(status["tenGachaTicket"]) + total_cnt
    elif item_type == "CLASSIC_TKT_GACHA":
        status["classicGachaTicket"] = int(status["classicGachaTicket"]) + total_cnt
    elif item_type == "CLASSIC_TKT_GACHA_10":
        status["classicTenGachaTicket"] = int(status["classicTenGachaTicket"]) + total_cnt
    else:
        cur = int(player_data["inventory"][item_id]) if item_id in player_data["inventory"] else 0
        player_data["inventory"][item_id] = cur + total_cnt
    return [{"id": item_id, "count": total_cnt, "type": item_type}]


def _compute_low_group_id(lgg_cost_total: int) -> str:
    cur = _LOW_GROUPS_INFO[0]["groupId"] if _LOW_GROUPS_INFO else f"{_LOW_SHOP_ID}_Group_1"
    for g in _LOW_GROUPS_INFO:
        if lgg_cost_total >= int(g["lggThreshold"]):
            cur = g["groupId"]
    return cur


def _build_progress_info(
    player_data, shop_key: str, progress_map: dict, raw_goods: list[dict]
) -> dict:
    prog_save = player_data.extra_save.save_obj.get("cert_shop_progress", {})
    result = {}
    for g in raw_goods:
        if g.get("goodType") != "PROGRESS":
            continue
        pgid = g.get("progressGoodId")
        if not pgid or pgid not in progress_map:
            continue
        steps = progress_map[pgid]
        max_order = max((int(s["order"]) for s in steps), default=0)
        if max_order <= 0:
            continue
        bought_order = int(prog_save.get(f"{shop_key}:{pgid}", 0))
        if bought_order < max_order:
            result[pgid] = {"count": 0, "order": bought_order + 1}
        else:
            result[pgid] = {"count": 1, "order": max_order}
    return result


def _sync_shop_info(player_data, shop_key: str, raw_goods: list[dict]) -> None:
    """Sync purchase counts and progress state into player_data['shop'][shop_key]."""
    shop = player_data["shop"]
    for legacy_key in _LEGACY_SHOP_KEYS:
        if legacy_key in shop:
            del shop[legacy_key]

    bought = player_data.extra_save.save_obj.get("cert_shop_bought", {})
    info_list = []
    for g in raw_goods:
        gid = g["goodId"]
        cnt = int(bought.get(gid, 0))
        if cnt > 0:
            info_list.append({"id": gid, "count": cnt})

    if shop_key == "LS":
        lgg_cost_total = int(player_data.extra_save.save_obj.get("cert_shop_lgg_cost", 0))
        shop["LS"] = {
            "curShopId": _LOW_SHOP_ID,
            "curGroupId": _compute_low_group_id(lgg_cost_total),
            "lggCostTotal": lgg_cost_total,
            "info": info_list,
        }
    elif shop_key == "HS":
        shop["HS"] = {
            "curShopId": "hggShdShop_1",
            "info": info_list,
            "progressInfo": _build_progress_info(player_data, "HS", HIGH_PROGRESS_GOODS, HIGH_GOODS),
        }
    elif shop_key == "ES":
        shop["ES"] = {
            "curShopId": "extraShop_1",
            "info": info_list,
            "progressInfo": {},
            "lastClick": int(_EXTRA_DATA.get("lastClick", 1700000000)),
        }
    elif shop_key == "CLASSIC":
        shop["CLASSIC"] = {
            "curShopId": "classicShop_1",
            "info": info_list,
            "progressInfo": _build_progress_info(player_data, "CLASSIC", CLASSIC_PROGRESS_GOODS, CLASSIC_GOODS),
        }
    elif shop_key == "EPGS":
        shop["EPGS"] = {
            "curShopId": "epgsShop_1",
            "info": info_list,
        }
    elif shop_key == "REP":
        shop["REP"] = {
            "curShopId": "repShop_1",
            "info": info_list,
        }


def _deduct_currency(player_data, currency_kind: str, cost: int) -> bool:
    status = player_data["status"]
    if currency_kind in ("lggShard", "hggShard", "classicShard"):
        cur = int(status[currency_kind])
        if cur < cost:
            return False
        status[currency_kind] = cur - cost
        return True

    inv = player_data["inventory"]
    cur = int(inv[currency_kind]) if currency_kind in inv else 0
    if cur < cost:
        return False
    rem = cur - cost
    if rem <= 0:
        del inv[currency_kind]
    else:
        inv[currency_kind] = rem
    return True


def _buy_cert_good(
    player_data,
    shop_key: str,
    raw_goods: list[dict],
    currency_kind: str,
    good_id: str,
    count: int,
    progress_map: dict | None = None,
) -> dict:
    if count <= 0:
        return {"result": 1}
    good = next((g for g in raw_goods if g["goodId"] == good_id), None)
    if good is None:
        return {"result": 1}

    # Check Green Shop tier threshold lock
    if shop_key == "LS":
        lgg_cost_total = int(player_data.extra_save.save_obj.get("cert_shop_lgg_cost", 0))
        req_threshold = _LOW_GROUP_THRESHOLDS.get(good.get("groupId", ""), 0)
        if lgg_cost_total < req_threshold:
            return {"result": 1}

    # Handle PROGRESS goods (Yellow Shop & Classic Shop)
    if good.get("goodType") == "PROGRESS":
        if count != 1 or not progress_map:
            return {"result": 1}
        pgid = good["progressGoodId"]
        steps = progress_map.get(pgid, [])
        prog_save = player_data.extra_save.save_obj.setdefault("cert_shop_progress", {})
        prog_key = f"{shop_key}:{pgid}"
        cur_order = int(prog_save.get(prog_key, 0))
        next_step = next((s for s in steps if int(s["order"]) == cur_order + 1), None)
        if next_step is None:
            return {"result": 1}
        cost = int(next_step["price"])
        if not _deduct_currency(player_data, currency_kind, cost):
            return {"result": 1}
        prog_save[prog_key] = cur_order + 1
        _sync_shop_info(player_data, shop_key, raw_goods)
        items = _grant_shop_item(
            player_data, next_step["item"], 1, is_classic=(shop_key == "CLASSIC")
        )
        return {"result": 0, "items": items}

    bought = player_data.extra_save.save_obj.setdefault("cert_shop_bought", {})
    avail = int(good["availCount"])
    used = int(bought.get(good_id, 0))
    if avail > 0 and used + count > avail:
        return {"result": 1}

    cost = int(good["price"]) * count
    if not _deduct_currency(player_data, currency_kind, cost):
        return {"result": 1}

    if avail > 0:
        bought[good_id] = used + count
    if shop_key == "LS":
        lgg_cost = int(player_data.extra_save.save_obj.get("cert_shop_lgg_cost", 0))
        player_data.extra_save.save_obj["cert_shop_lgg_cost"] = lgg_cost + cost
    _sync_shop_info(player_data, shop_key, raw_goods)

    items = _grant_shop_item(
        player_data, good["item"], count, is_classic=(shop_key == "CLASSIC")
    )
    return {"result": 0, "items": items}


@router.post("/shop/getLowGoodList")
@player_data_decorator
async def shop_getLowGoodList(player_data, request: Request):
    _sync_shop_info(player_data, "LS", LOW_GOODS)
    return copy.deepcopy(_LOW_DATA)


@router.post("/shop/buyLowGood")
@player_data_decorator
async def shop_buyLowGood(player_data, request: Request):
    req = await request.json()
    return _buy_cert_good(player_data, "LS", LOW_GOODS, "lggShard", req["goodId"], int(req.get("count", 1)))


@router.post("/shop/getHighGoodList")
@player_data_decorator
async def shop_getHighGoodList(player_data, request: Request):
    _sync_shop_info(player_data, "HS", HIGH_GOODS)
    return copy.deepcopy(_HIGH_DATA)


@router.post("/shop/buyHighGood")
@player_data_decorator
async def shop_buyHighGood(player_data, request: Request):
    req = await request.json()
    return _buy_cert_good(
        player_data, "HS", HIGH_GOODS, "hggShard", req["goodId"], int(req.get("count", 1)), HIGH_PROGRESS_GOODS
    )


@router.post("/shop/getExtraGoodList")
@player_data_decorator
async def shop_getExtraGoodList(player_data, request: Request):
    _sync_shop_info(player_data, "ES", EXTRA_GOODS)
    return copy.deepcopy(_EXTRA_DATA)


@router.post("/shop/buyExtraGood")
@player_data_decorator
async def shop_buyExtraGood(player_data, request: Request):
    req = await request.json()
    return _buy_cert_good(player_data, "ES", EXTRA_GOODS, "4006", req["goodId"], int(req.get("count", 1)))


@router.post("/shop/getClassicGoodList")
@player_data_decorator
async def shop_getClassicGoodList(player_data, request: Request):
    _sync_shop_info(player_data, "CLASSIC", CLASSIC_GOODS)
    return copy.deepcopy(_CLASSIC_DATA)


@router.post("/shop/buyClassicGood")
@player_data_decorator
async def shop_buyClassicGood(player_data, request: Request):
    req = await request.json()
    return _buy_cert_good(
        player_data,
        "CLASSIC",
        CLASSIC_GOODS,
        "classicShard",
        req["goodId"],
        int(req.get("count", 1)),
        CLASSIC_PROGRESS_GOODS,
    )


@router.post("/shop/getEPGSGoodList")
@player_data_decorator
async def shop_getEPGSGoodList(player_data, request: Request):
    _sync_shop_info(player_data, "EPGS", EPGS_GOODS)
    res = copy.deepcopy(_EPGS_DATA)
    res.setdefault("newFlag", [])
    return res


@router.post("/shop/buyEPGSGood")
@player_data_decorator
async def shop_buyEPGSGood(player_data, request: Request):
    req = await request.json()
    return _buy_cert_good(player_data, "EPGS", EPGS_GOODS, "EPGS_COIN", req["goodId"], int(req.get("count", 1)))


@router.post("/shop/getRepGoodList")
@player_data_decorator
async def shop_getRepGoodList(player_data, request: Request):
    _sync_shop_info(player_data, "REP", REP_GOODS)
    return copy.deepcopy(_REP_DATA)


@router.post("/shop/buyRepGood")
@player_data_decorator
async def shop_buyRepGood(player_data, request: Request):
    req = await request.json()
    return _buy_cert_good(player_data, "REP", REP_GOODS, "REP_COIN", req["goodId"], int(req.get("count", 1)))


_DECOMPOSE_RATES = {
    "TIER_6": ("hggShard", "4004", "HGG_SHD", 10),
    "TIER_5": ("hggShard", "4004", "HGG_SHD", 5),
    "TIER_4": ("hggShard", "4004", "HGG_SHD", 1),
    "TIER_3": ("lggShard", "4005", "LGG_SHD", 5),
    "TIER_2": ("lggShard", "4005", "LGG_SHD", 1),
    "TIER_1": ("lggShard", "4005", "LGG_SHD", 1),
}

_CLASSIC_DECOMPOSE_RATES = {
    "TIER_6": ("classicShard", "4007", "CLASSIC_SHD", 100),
    "TIER_5": ("classicShard", "4007", "CLASSIC_SHD", 50),
    "TIER_4": ("classicShard", "4007", "CLASSIC_SHD", 10),
    "TIER_3": ("lggShard", "4005", "LGG_SHD", 5),
    "TIER_2": ("lggShard", "4005", "LGG_SHD", 1),
    "TIER_1": ("lggShard", "4005", "LGG_SHD", 1),
}


def _decompose_potential_items(player_data, char_inst_id_list: list, is_classic: bool) -> dict:
    character_table = const_json_loader[CHARACTER_TABLE]
    chars = player_data["troop"]["chars"]
    inv = player_data["inventory"]
    status = player_data["status"]
    rates = _CLASSIC_DECOMPOSE_RATES if is_classic else _DECOMPOSE_RATES

    reward_totals: dict[tuple[str, str, str], int] = {}
    for inst_id in char_inst_id_list:
        key = str(inst_id)
        if key not in chars:
            continue
        char_obj = chars[key]
        char_id = str(char_obj["charId"])
        if char_id not in character_table:
            continue
        char_meta = character_table[char_id]
        if int(char_obj["potentialRank"]) < int(char_meta["maxPotentialLevel"]):
            continue

        if is_classic and "classicPotentialItemId" in char_meta and char_meta["classicPotentialItemId"]:
            pot_item_id = str(char_meta["classicPotentialItemId"])
        elif char_meta["potentialItemId"]:
            pot_item_id = str(char_meta["potentialItemId"])
        else:
            pot_item_id = ""

        if not pot_item_id or pot_item_id not in inv:
            continue
        cnt = int(inv[pot_item_id])
        if cnt <= 0:
            continue

        del inv[pot_item_id]
        rarity = str(char_meta["rarity"])
        rate_info = rates.get(rarity)
        if rate_info is None:
            continue
        status_field, item_id, item_type, per_cnt = rate_info
        gained = cnt * per_cnt
        status[status_field] = int(status[status_field]) + gained
        r_key = (status_field, item_id, item_type)
        reward_totals[r_key] = reward_totals.get(r_key, 0) + gained

    items = [
        {"id": item_id, "count": total, "type": item_type}
        for (_, item_id, item_type), total in reward_totals.items()
    ]
    return {"items": items}


@router.post("/shop/decomposePotentialItem")
@player_data_decorator
async def shop_decomposePotentialItem(player_data, request: Request):
    req = await request.json()
    return _decompose_potential_items(player_data, req.get("charInstIdList", []), is_classic=False)


@router.post("/shop/decomposeClassicPotentialItem")
@player_data_decorator
async def shop_decomposeClassicPotentialItem(player_data, request: Request):
    req = await request.json()
    return _decompose_potential_items(player_data, req.get("charInstIdList", []), is_classic=True)
