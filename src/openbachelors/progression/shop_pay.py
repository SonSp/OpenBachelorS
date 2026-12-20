"""Cash shop, gift packs, monthly card, skin shop, and simulated payment routes."""

import logging
from uuid import uuid4

from fastapi import APIRouter, Request

from ..const.filepath import SKIN_TABLE
from ..util.const_json_loader import const_json_loader
from ..util.faketime import faketime
from ..util.player_data import player_data_decorator
from .config import get_progression_config

logger = logging.getLogger(__name__)
router = APIRouter()

CASH_GOODS = [
    {
        "goodId": "CS_1",
        "slotId": 1,
        "price": 6,
        "diamondNum": 1,
        "plusNum": 0,
        "doubleCount": 2,
        "displayName": "1颗至纯源石",
        "desc": "首充双倍：额外赠送1颗至纯源石",
    },
    {
        "goodId": "CS_2",
        "slotId": 2,
        "price": 30,
        "diamondNum": 6,
        "plusNum": 0,
        "doubleCount": 12,
        "displayName": "6颗至纯源石",
        "desc": "首充双倍：额外赠送6颗至纯源石",
    },
    {
        "goodId": "CS_3",
        "slotId": 3,
        "price": 98,
        "diamondNum": 20,
        "plusNum": 4,
        "doubleCount": 40,
        "displayName": "20颗至纯源石",
        "desc": "首充双倍：额外赠送20颗至纯源石",
    },
    {
        "goodId": "CS_4",
        "slotId": 4,
        "price": 198,
        "diamondNum": 40,
        "plusNum": 10,
        "doubleCount": 80,
        "displayName": "40颗至纯源石",
        "desc": "首充双倍：额外赠送40颗至纯源石",
    },
    {
        "goodId": "CS_5",
        "slotId": 5,
        "price": 328,
        "diamondNum": 66,
        "plusNum": 24,
        "doubleCount": 132,
        "displayName": "66颗至纯源石",
        "desc": "首充双倍：额外赠送66颗至纯源石",
    },
    {
        "goodId": "CS_6",
        "slotId": 6,
        "price": 648,
        "diamondNum": 130,
        "plusNum": 55,
        "doubleCount": 260,
        "displayName": "130颗至纯源石",
        "desc": "首充双倍：额外赠送130颗至纯源石",
    },
]

GP_PRODUCTS = {
    "GP_mCard_1": {
        "goodId": "GP_mCard_1",
        "giftPackageId": "mCard_1",
        "displayName": "月卡",
        "price": 30,
        "desc": "立即获得6颗至纯源石，30日内每日领取合成玉与理智药",
        "diamond": 6,
        "monthlyDays": 30,
        "category": "monthlySub",
        "availCount": -1,
        "items": [],
    },
    "GP_Once_1": {
        "goodId": "GP_Once_1",
        "giftPackageId": "Once_1",
        "displayName": "新人组合包",
        "price": 6,
        "desc": "包含至纯源石与实用养成素材",
        "diamond": 1,
        "monthlyDays": 0,
        "category": "oneTimeGP",
        "availCount": 1,
        "items": [
            {"id": "7003", "count": 1, "type": "TKT_GACHA"},
            {"id": "2003", "count": 10, "type": "CARD_EXP"},
            {"id": "4001", "count": 20000, "type": "GOLD"},
        ],
    },
    "GP_Once_206": {
        "goodId": "GP_Once_206",
        "giftPackageId": "Once_206",
        "displayName": "新人月卡组合包",
        "price": 30,
        "desc": "新人专属月卡组合包",
        "diamond": 6,
        "monthlyDays": 30,
        "category": "oneTimeGP",
        "availCount": 1,
        "items": [],
    },
    "GP_Once_524": {
        "goodId": "GP_Once_524",
        "giftPackageId": "Once_524",
        "displayName": "术师芯片礼包",
        "price": 18,
        "desc": "包含术师芯片与双芯片养成素材",
        "diamond": 0,
        "monthlyDays": 0,
        "category": "oneTimeGP",
        "availCount": 1,
        "items": [
            {"id": "3251", "count": 4, "type": "MATERIAL"},
            {"id": "3252", "count": 4, "type": "MATERIAL"},
            {"id": "32001", "count": 2, "type": "MATERIAL"},
        ],
    },
    "GP_Once_525": {
        "goodId": "GP_Once_525",
        "giftPackageId": "Once_525",
        "displayName": "月夜梦城资金箱",
        "price": 30,
        "desc": "包含至纯源石与大量龙门币",
        "diamond": 6,
        "monthlyDays": 0,
        "category": "oneTimeGP",
        "availCount": 1,
        "items": [
            {"id": "4001", "count": 200000, "type": "GOLD"},
        ],
    },
    "GP_Once_526": {
        "goodId": "GP_Once_526",
        "giftPackageId": "Once_526",
        "displayName": "新年寻访组合包·中坚",
        "price": 198,
        "desc": "包含至纯源石与中坚十连寻访凭证",
        "diamond": 24,
        "monthlyDays": 0,
        "category": "oneTimeGP",
        "availCount": 1,
        "items": [
            {"id": "7004", "count": 2, "type": "TKT_GACHA_10"},
        ],
    },
    "GP_Once_527": {
        "goodId": "GP_Once_527",
        "giftPackageId": "Once_527",
        "displayName": "罗德岛新年组合包",
        "price": 328,
        "desc": "包含至纯源石、十连寻访凭证与大量养成素材",
        "diamond": 90,
        "monthlyDays": 0,
        "category": "oneTimeGP",
        "availCount": 1,
        "items": [
            {"id": "7004", "count": 1, "type": "TKT_GACHA_10"},
            {"id": "4001", "count": 200000, "type": "GOLD"},
            {"id": "mod_unlock_token", "count": 4, "type": "MATERIAL"},
        ],
    },
    "GP_Once_528": {
        "goodId": "GP_Once_528",
        "giftPackageId": "Once_528",
        "displayName": "高级特训组合包",
        "price": 198,
        "desc": "包含高级作战记录、技巧概要与模组素材",
        "diamond": 30,
        "monthlyDays": 0,
        "category": "oneTimeGP",
        "availCount": 1,
        "items": [
            {"id": "2004", "count": 50, "type": "CARD_EXP"},
            {"id": "3303", "count": 30, "type": "MATERIAL"},
            {"id": "mod_unlock_token", "count": 4, "type": "MATERIAL"},
        ],
    },
    "GP_gM_109_M_1": {
        "goodId": "GP_gM_109_M_1",
        "giftPackageId": "gM_109_M_1",
        "displayName": "每月寻访组合包",
        "price": 168,
        "desc": "包含42颗至纯源石与十连寻访凭证",
        "diamond": 42,
        "monthlyDays": 0,
        "category": "monthlyGroup",
        "availCount": 1,
        "items": [
            {"id": "7004", "count": 1, "type": "TKT_GACHA_10"},
        ],
    },
    "GP_gM_109_M_2": {
        "goodId": "GP_gM_109_M_2",
        "giftPackageId": "gM_109_M_2",
        "displayName": "每月芯片自选组合包",
        "price": 98,
        "desc": "包含24颗至纯源石与芯片助剂",
        "diamond": 24,
        "monthlyDays": 0,
        "category": "monthlyGroup",
        "availCount": 1,
        "items": [
            {"id": "32001", "count": 4, "type": "MATERIAL"},
        ],
    },
    "GP_gM_109_M_4": {
        "goodId": "GP_gM_109_M_4",
        "giftPackageId": "gM_109_M_4",
        "displayName": "每月材料自选组合包",
        "price": 68,
        "desc": "包含16颗至纯源石与养成素材",
        "diamond": 16,
        "monthlyDays": 0,
        "category": "monthlyGroup",
        "availCount": 1,
        "items": [
            {"id": "4001", "count": 100000, "type": "GOLD"},
        ],
    },
    "GP_gM_109_M_5": {
        "goodId": "GP_gM_109_M_5",
        "giftPackageId": "gM_109_M_5",
        "displayName": "每月资金组合包",
        "price": 30,
        "desc": "包含6颗至纯源石与大量龙门币",
        "diamond": 6,
        "monthlyDays": 0,
        "category": "monthlyGroup",
        "availCount": 1,
        "items": [
            {"id": "4001", "count": 150000, "type": "GOLD"},
        ],
    },
    "GP_gM_109_M_6": {
        "goodId": "GP_gM_109_M_6",
        "giftPackageId": "gM_109_M_6",
        "displayName": "每月作战记录组合包",
        "price": 30,
        "desc": "包含6颗至纯源石与高级作战记录",
        "diamond": 6,
        "monthlyDays": 0,
        "category": "monthlyGroup",
        "availCount": 1,
        "items": [
            {"id": "2004", "count": 40, "type": "CARD_EXP"},
        ],
    },
    "GP_gW_323_W_1": {
        "goodId": "GP_gW_323_W_1",
        "giftPackageId": "gW_323_W_1",
        "displayName": "每周养成组合包",
        "price": 68,
        "desc": "包含13颗至纯源石与每周养成素材",
        "diamond": 13,
        "monthlyDays": 0,
        "category": "weeklyGroup",
        "availCount": 1,
        "items": [
            {"id": "7003", "count": 3, "type": "TKT_GACHA"},
            {"id": "2004", "count": 20, "type": "CARD_EXP"},
        ],
    },
}

CASH_GOOD_MAP = {g["goodId"]: g for g in CASH_GOODS}


def _deduct_diamond(player_data, amount: int) -> bool:
    if amount <= 0:
        return True
    status = player_data["status"]
    android_d = int(status["androidDiamond"])
    ios_d = int(status["iosDiamond"])
    if android_d + ios_d < amount:
        return False
    if android_d >= amount:
        status["androidDiamond"] = android_d - amount
    else:
        status["androidDiamond"] = 0
        status["iosDiamond"] = ios_d - (amount - android_d)
    return True


def _grant_item(player_data, item_id: str, count: int, item_type: str) -> None:
    status = player_data["status"]
    if item_type == "DIAMOND" or item_id == "4002":
        status["androidDiamond"] = int(status["androidDiamond"]) + count
    elif item_type == "DIAMOND_SHD" or item_id == "4003":
        status["diamondShard"] = int(status["diamondShard"]) + count
    elif item_type == "GOLD" or item_id == "4001":
        status["gold"] = int(status["gold"]) + count
    elif item_type == "TKT_GACHA" or item_id == "7003":
        status["gachaTicket"] = int(status["gachaTicket"]) + count
    elif item_type == "TKT_GACHA_10" or item_id == "7004":
        status["tenGachaTicket"] = int(status["tenGachaTicket"]) + count
    elif item_type == "TKT_RECRUIT" or item_id == "7001":
        status["recruitLicense"] = int(status["recruitLicense"]) + count
    else:
        cur = (
            int(player_data["inventory"][item_id])
            if item_id in player_data["inventory"]
            else 0
        )
        player_data["inventory"][item_id] = cur + count


def _settle_order(player_data, good_id: str) -> list[dict]:
    """Grant items for a purchased CS_* or GP_* product and return received item list."""
    t = int(faketime())
    granted = []

    if good_id in CASH_GOOD_MAP:
        good = CASH_GOOD_MAP[good_id]
        bought = player_data.extra_save.save_obj.setdefault("cash_first_bought", [])
        if good_id not in bought:
            bought.append(good_id)
            diamond_total = good["doubleCount"]
        else:
            diamond_total = good["diamondNum"] + good["plusNum"]
        _grant_item(player_data, "4002", diamond_total, "DIAMOND")
        granted.append({"id": "4002", "count": diamond_total, "type": "DIAMOND"})

        if "CASH" not in player_data["shop"]:
            player_data["shop"]["CASH"] = {"info": []}
        cash_shop = player_data["shop"]["CASH"]
        if "info" not in cash_shop:
            cash_shop["info"] = []
        raw_info = cash_shop["info"]
        info_list = raw_info.copy() if hasattr(raw_info, "copy") else list(raw_info)
        found = False
        for entry in info_list:
            if entry["id"] == good_id:
                entry["count"] = int(entry["count"]) + 1
                found = True
                break
        if not found:
            info_list.append({"id": good_id, "count": 1})
        cash_shop["info"] = info_list
        return granted

    if good_id in GP_PRODUCTS:
        gp = GP_PRODUCTS[good_id]
        gp_counts = player_data.extra_save.save_obj.setdefault("gp_bought_counts", {})
        gp_counts[good_id] = int(gp_counts.get(good_id, 0)) + 1

        if gp["diamond"] > 0:
            _grant_item(player_data, "4002", gp["diamond"], "DIAMOND")
            granted.append({"id": "4002", "count": gp["diamond"], "type": "DIAMOND"})
        if gp["monthlyDays"] > 0:
            status = player_data["status"]
            cur_exp = (
                int(status["monthlySubscriptionEndTime"] or 0)
                if "monthlySubscriptionEndTime" in status
                else 0
            )
            base_ts = max(t, cur_exp)
            if cur_exp <= t:
                status["monthlySubscriptionStartTime"] = t
            status["monthlySubscriptionEndTime"] = base_ts + gp["monthlyDays"] * 86400
            _grant_item(player_data, "4003", 200, "DIAMOND_SHD")
            granted.append({"id": "4003", "count": 200, "type": "DIAMOND_SHD"})
        for item in gp["items"]:
            _grant_item(player_data, item["id"], item["count"], item["type"])
            granted.append(dict(item))
        return granted

    return granted


@router.post("/shop/getCashGoodList")
@player_data_decorator
async def shop_getCashGoodList(player_data, request: Request):
    bought = set(player_data.extra_save.save_obj.get("cash_first_bought", []))
    good_list = []
    for g in CASH_GOODS:
        is_first = g["goodId"] not in bought
        good_list.append(
            {
                "goodId": g["goodId"],
                "storeId": g["goodId"],
                "slotId": g["slotId"],
                "price": g["price"],
                "diamondNum": g["diamondNum"],
                "plusNum": g["diamondNum"] if is_first else g["plusNum"],
                "doubleCount": g["doubleCount"],
                "firstDiamond": is_first,
                "desc": g["desc"],
                "displayName": g["displayName"],
                "iconId": g["goodId"],
                "goodType": "CS",
            }
        )
    return {"goodList": good_list}


def _build_gp_item_dict(gp: dict, slot_id: int, buy_count: int) -> dict:
    items = []
    if gp["diamond"] > 0:
        items.append({"id": "4002", "count": gp["diamond"], "type": "DIAMOND"})
    items.extend(list(gp["items"]))
    return {
        "goodId": gp["goodId"],
        "storeId": gp["goodId"],
        "giftPackageId": gp["giftPackageId"],
        "priority": slot_id,
        "displayName": gp["displayName"],
        "currencyUnit": "CASH",
        "availCount": gp["availCount"],
        "buyCount": buy_count,
        "originPrice": gp["price"],
        "price": gp["price"],
        "discount": 0,
        "slotId": slot_id,
        "startDateTime": -1,
        "endDateTime": -1,
        "items": items,
    }


@router.post("/shop/getGPGoodList")
@player_data_decorator
async def shop_getGPGoodList(player_data, request: Request):
    gp_counts = player_data.extra_save.save_obj.get("gp_bought_counts", {})

    m = GP_PRODUCTS["GP_mCard_1"]
    m_buy = int(gp_counts.get("GP_mCard_1", 0))
    monthly_sub = [
        {
            "goodId": m["goodId"],
            "storeId": m["goodId"],
            "giftPackageId": m["giftPackageId"],
            "cardId": m["giftPackageId"],
            "displayName": m["displayName"],
            "currencyUnit": "CASH",
            "originPrice": m["price"],
            "price": m["price"],
            "discount": 0,
            "availCount": -1,
            "buyCount": m_buy,
            "slotId": 1,
            "startDateTime": -1,
            "endDateTime": -1,
            "dailyBonus": [{"id": "4003", "count": 200, "type": "DIAMOND_SHD"}],
            "items": [{"id": "4002", "count": m["diamond"], "type": "DIAMOND"}],
        }
    ]

    one_time_gp = []
    for idx, gp in enumerate(GP_PRODUCTS.values(), start=1):
        if gp["category"] == "monthlySub":
            continue
        gid = gp["goodId"]
        buy_cnt = int(gp_counts.get(gid, 0))
        if gp["availCount"] > 0 and buy_cnt >= gp["availCount"]:
            continue
        one_time_gp.append(_build_gp_item_dict(gp, idx, buy_cnt))

    return {
        "weeklyGroup": {},
        "monthlyGroup": {},
        "monthlySub": monthly_sub,
        "levelGP": [],
        "oneTimeGP": one_time_gp,
        "chooseGroup": [],
        "condtionTriggerGroup": [],
    }


@router.post("/shop/getGoodPurchaseState")
@player_data_decorator
async def shop_getGoodPurchaseState(player_data, request: Request):
    return {"result": {}}


@router.post("/shop/getSkinGoodList")
@player_data_decorator
async def shop_getSkinGoodList(player_data, request: Request):
    skin_table = const_json_loader[SKIN_TABLE]
    good_list = []
    slot_id = 1
    for skin_id, skin_obj in skin_table["charSkins"]:
        if "@" not in skin_id:
            continue
        display_skin = skin_obj["displaySkin"]
        skin_name = display_skin["skinName"] or skin_id
        good_list.append(
            {
                "goodId": f"SS_{skin_id}",
                "skinId": skin_id,
                "charId": skin_obj["charId"],
                "skinName": skin_name,
                "slotId": slot_id,
                "originPrice": 18,
                "price": 18,
                "discount": 0,
                "currencyUnit": "DIAMOND",
                "startDateTime": -1,
                "endDateTime": -1,
                "desc": display_skin["dialog"] or skin_name,
            }
        )
        slot_id += 1
    return {"goodList": good_list}


@router.post("/shop/buySkinGood")
@player_data_decorator
async def shop_buySkinGood(player_data, request: Request):
    request_json = await request.json()
    good_id = request_json.get("goodId", "")
    skin_id = request_json.get("skinId") or (
        good_id[3:] if good_id.startswith("SS_") else good_id
    )

    skin_table = const_json_loader[SKIN_TABLE]
    if skin_id not in skin_table["charSkins"]:
        return {"result": 1}

    if skin_id in player_data["skin"]["characterSkins"]:
        return {"result": 0}

    if not _deduct_diamond(player_data, 18):
        return {"result": 1}

    t = int(faketime())
    player_data["skin"]["characterSkins"][skin_id] = 1
    player_data["skin"]["skinTs"][skin_id] = t
    return {"result": 0}


@router.post("/u8/pay/getAllProductList")
async def u8_pay_getAllProductList(request: Request):
    try:
        req_body = await request.json()
    except Exception:
        req_body = {}
    logger.info("u8 getAllProductList req=%s", req_body)

    product_list = []
    for idx, g in enumerate(CASH_GOODS, start=1):
        gid = g["goodId"]
        price = g["price"]
        product_list.append(
            {
                "app_id": "1",
                "channel_id": "1",
                "world_id": 1,
                "store_id": idx,
                "product_id": gid,
                "appstore_id": gid,
                "channel_product_id": gid,
                "name": g["displayName"],
                "desc": g["desc"],
                "type": 0,
                "price": price * 100,
                "display_price": f"{price}.00",
                "extra_data": "",
            }
        )
    for idx, gp in enumerate(GP_PRODUCTS.values(), start=101):
        gid = gp["goodId"]
        price = gp["price"]
        product_list.append(
            {
                "app_id": "1",
                "channel_id": "1",
                "world_id": 1,
                "store_id": idx,
                "product_id": gid,
                "appstore_id": gid,
                "channel_product_id": gid,
                "name": gp["displayName"],
                "desc": gp["desc"],
                "type": 1,
                "price": price * 100,
                "display_price": f"{price}.00",
                "extra_data": "",
            }
        )
    return {"productList": product_list}


@router.post("/shop/buyCashGood")
@player_data_decorator
async def shop_buyCashGood(player_data, request: Request):
    request_json = await request.json()
    good_id = request_json.get("goodId", "")
    items = _settle_order(player_data, good_id)
    return {"result": 0, "items": items}


@router.post("/pay/createOrder")
@router.post("/pay/createOrderV2")
@router.post("/pay/order/v1/create")
@player_data_decorator
async def pay_createOrder(player_data, request: Request):
    request_json = await request.json()
    good_id = request_json.get("goodId", "")
    order_id = f"OB_{uuid4().hex[:16]}"
    logger.info("pay createOrder: goodId=%s orderId=%s payload=%s", good_id, order_id, request_json)

    orders = player_data.extra_save.save_obj.setdefault("orders", {})
    orders[order_id] = {
        "goodId": good_id,
        "confirmed": False,
        "items": [],
    }

    return {
        "result": 0,
        "orderId": order_id,
        "orderIdList": [],
        "extension": "{}",
    }


@router.post("/u8/pay/confirmOrderState")
@router.post("/pay/order/v1/state")
@router.post("/pay/order/v1/check")
async def u8_pay_confirmOrderState(request: Request):
    try:
        request_json = await request.json()
    except Exception:
        request_json = {}
    logger.info("u8 confirmOrderState: payload=%s", request_json)
    return {
        "payState": 3,
        "status": 0,
    }


@router.post("/pay/confirmOrder")
@player_data_decorator
async def pay_confirmOrder(player_data, request: Request):
    request_json = await request.json()
    order_id = request_json.get("orderId", "")
    logger.info("pay confirmOrder: orderId=%s payload=%s", order_id, request_json)

    orders = player_data.extra_save.save_obj.setdefault("orders", {})
    order = orders.get(order_id)
    items = []
    good_id = ""
    display_name = ""
    shop_type = "CASH"
    if order is not None:
        good_id = order["goodId"]
        if not order.get("confirmed"):
            order["items"] = _settle_order(player_data, good_id)
            order["confirmed"] = True
        items = order.get("items", [])
        if good_id in CASH_GOOD_MAP:
            display_name = CASH_GOOD_MAP[good_id]["displayName"]
            shop_type = "CASH"
        elif good_id in GP_PRODUCTS:
            display_name = GP_PRODUCTS[good_id]["displayName"]
            shop_type = "GP"

    return {
        "result": 0,
        "goodId": good_id,
        "quantity": 1,
        "displayName": display_name,
        "shopType": shop_type,
        "receiveItems": {"items": items, "checkInItems": []},
        "specialGroup": None,
    }


@router.post("/pay/pollUnconfirmedOrders")
@player_data_decorator
async def pay_pollUnconfirmedOrders(player_data, request: Request):
    orders = player_data.extra_save.save_obj.get("orders", {})
    order_list = [
        {"id": oid, "type": "UNREDEEMED"}
        for oid, o in orders.items()
        if not o.get("confirmed")
    ]
    return {"orderList": order_list}


@router.post("/pay/getUnconfirmedOrderIdList")
@player_data_decorator
async def pay_getUnconfirmedOrderIdList(player_data, request: Request):
    orders = player_data.extra_save.save_obj.get("orders", {})
    return {
        "orderIdList": [
            oid for oid, o in orders.items() if not o.get("confirmed")
        ]
    }
