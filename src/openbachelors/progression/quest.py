"""Stage progression: AP recovery, battleStart/battleFinish, drops, doctor level, stage unlocks."""

import json
import logging
import random

from fastapi import APIRouter, Request

from ..const.filepath import GAMEDATA_CONST, STAGE_TABLE
from ..util.battle_log_logger import log_battle_log_if_necessary
from ..util.const_json_loader import const_json_loader
from ..util.faketime import faketime
from ..util.helper import decode_battle_log
from ..util.player_data import player_data_decorator
from .gacha_service import grant_gacha_character

logger = logging.getLogger(__name__)
router = APIRouter()

AP_RECOVERY_SEC = 360

DROP_RATES = {
    "ALWAYS": 1.0,
    "ALMOST": 0.70,
    "USUAL": 0.45,
    "SOMETIMES": 0.25,
    "OFTEN": 0.10,
    "LOW": 0.03,
    "EXTREMELY_LOW": 0.03,
}


def refresh_ap(player_data) -> None:
    """Recover natural AP (1 AP per 360 seconds up to maxAp)."""
    t = int(faketime())
    status = player_data["status"]
    cur_ap = int(status["ap"])
    max_ap = int(status["maxAp"])
    last_ts = int(status["lastApAddTime"])

    if cur_ap >= max_ap:
        status["lastApAddTime"] = t
        return

    elapsed = max(0, t - last_ts)
    recovered = elapsed // AP_RECOVERY_SEC
    if recovered > 0:
        new_ap = min(max_ap, cur_ap + recovered)
        status["ap"] = new_ap
        if new_ap >= max_ap:
            status["lastApAddTime"] = t
        else:
            status["lastApAddTime"] = last_ts + recovered * AP_RECOVERY_SEC


def add_player_exp(player_data, gain_exp: int) -> None:
    """Add doctor EXP and handle level-ups with maxAp growth and AP overflow."""
    if gain_exp <= 0:
        return
    gamedata_const = const_json_loader[GAMEDATA_CONST]
    max_lv = int(gamedata_const["maxPlayerLevel"])
    exp_map = gamedata_const["playerExpMap"]
    ap_map = gamedata_const["playerApMap"]

    status = player_data["status"]
    lv = int(status["level"])
    exp = int(status["exp"]) + gain_exp

    while lv < max_lv:
        need = int(exp_map[lv - 1])
        if exp < need:
            break
        exp -= need
        lv += 1
        new_max_ap = int(ap_map[lv - 1])
        status["maxAp"] = new_max_ap
        status["ap"] = int(status["ap"]) + new_max_ap

    if lv >= max_lv:
        exp = 0

    status["level"] = lv
    status["exp"] = exp


def _grant_reward_item(player_data, item_id: str, count: int, item_type: str) -> dict:
    """Grant a stage reward item to player_data and return wire reward dict."""
    status = player_data["status"]
    if item_type == "CHAR":
        grant_gacha_character(player_data, item_id)
        return {"id": item_id, "count": 1, "type": "CHAR"}
    if item_type == "DIAMOND" or item_id == "4002":
        status["androidDiamond"] = int(status["androidDiamond"]) + count
    elif item_type == "DIAMOND_SHD" or item_id == "4003":
        status["diamondShard"] = int(status["diamondShard"]) + count
    elif item_type == "GOLD" or item_id == "4001":
        status["gold"] = int(status["gold"]) + count
    elif item_type == "TKT_RECRUIT" or item_id == "7001":
        status["recruitLicense"] = int(status["recruitLicense"]) + count
    elif item_type == "TKT_GACHA" or item_id == "7003":
        status["gachaTicket"] = int(status["gachaTicket"]) + count
    elif item_type == "TKT_GACHA_10" or item_id == "7004":
        status["tenGachaTicket"] = int(status["tenGachaTicket"]) + count
    else:
        cur = (
            int(player_data["inventory"][item_id])
            if item_id in player_data["inventory"]
            else 0
        )
        player_data["inventory"][item_id] = cur + count
    return {"id": item_id, "count": count, "type": item_type}


def unlock_next_stages(player_data) -> list[str]:
    """Unlock any stages whose unlockCondition is now satisfied."""
    stage_table = const_json_loader[STAGE_TABLE]
    stages_save = player_data["dungeon"]["stages"]
    newly_unlocked = []

    for stage_id, stage_obj in stage_table["stages"]:
        if stage_id in stages_save:
            continue
        cond_list = stage_obj["unlockCondition"]
        if len(cond_list) == 0:
            continue

        all_met = True
        for _, cond in cond_list:
            req_stage = cond["stageId"]
            req_type = cond["completeState"]
            req_state = 2 if req_type == "PASS" else 3
            if req_stage not in stages_save or int(stages_save[req_stage]["state"]) < req_state:
                all_met = False
                break

        if all_met:
            stages_save[stage_id] = {
                "stageId": stage_id,
                "completeTimes": 0,
                "startTimes": 0,
                "practiceTimes": 0,
                "state": 0,
                "hasBattleReplay": 0,
                "noCostCnt": 0,
            }
            newly_unlocked.append(stage_id)

    return newly_unlocked


def _parse_battle_log_safe(player_data, raw_data: str) -> dict:
    if not raw_data:
        return {"completeState": 3}
    try:
        return decode_battle_log(player_data, raw_data)
    except Exception:
        try:
            return json.loads(raw_data)
        except Exception:
            return {"completeState": 3}


@router.post("/quest/battleStart")
@player_data_decorator
async def quest_battleStart(player_data, request: Request):
    request_json = await request.json()
    stage_id = request_json["stageId"]
    use_practice = int(request_json.get("usePracticeTicket", 0))
    squad_id = str(request_json.get("squadId", "0"))

    refresh_ap(player_data)

    stage_table = const_json_loader[STAGE_TABLE]
    if stage_id not in stage_table["stages"]:
        return {"result": 1}

    stage_meta = stage_table["stages"][stage_id]
    ap_cost = int(stage_meta["apCost"])
    ap_fail_return = int(stage_meta["apFailReturn"])

    if not use_practice and int(player_data["status"]["ap"]) < ap_cost:
        return {
            "result": 1,
            "battleId": "00000000-0000-0000-0000-000000000000",
            "apFailReturn": ap_fail_return,
            "isApProtect": 0,
            "inApProtectPeriod": False,
            "notifyPowerScoreNotEnoughIfFailed": False,
        }

    player_data.extra_save.save_obj["cur_stage_id"] = stage_id
    player_data.extra_save.save_obj["cur_is_practice"] = bool(use_practice)
    player_data.extra_save.save_obj["cur_squad_id"] = squad_id

    return {
        "result": 0,
        "battleId": "00000000-0000-0000-0000-000000000000",
        "apFailReturn": ap_fail_return,
        "isApProtect": 0,
        "inApProtectPeriod": False,
        "notifyPowerScoreNotEnoughIfFailed": False,
    }


@router.post("/quest/battleFinish")
@player_data_decorator
async def quest_battleFinish(player_data, request: Request):
    request_json = await request.json()
    raw_data = request_json.get("data", "")
    log_battle_log_if_necessary(player_data, raw_data)
    battle_log = _parse_battle_log_safe(player_data, raw_data)

    stage_id = player_data.extra_save.save_obj.get("cur_stage_id", "")
    is_practice = bool(player_data.extra_save.save_obj.get("cur_is_practice", False))
    squad_id = str(player_data.extra_save.save_obj.get("cur_squad_id", "0"))

    stage_table = const_json_loader[STAGE_TABLE]
    if stage_id not in stage_table["stages"]:
        return {"result": 0, "rewards": [], "firstRewards": [], "unlockStages": []}

    stage_meta = stage_table["stages"][stage_id]
    ap_cost = int(stage_meta["apCost"])
    ap_fail_return = int(stage_meta["apFailReturn"])
    complete_state = int(battle_log.get("completeState", 3))

    stages_save = player_data["dungeon"]["stages"]
    if stage_id not in stages_save:
        stages_save[stage_id] = {
            "stageId": stage_id,
            "completeTimes": 0,
            "startTimes": 0,
            "practiceTimes": 0,
            "state": 0,
            "hasBattleReplay": 0,
            "noCostCnt": 0,
        }
    stage_save = stages_save[stage_id]

    if is_practice:
        stage_save["practiceTimes"] = int(stage_save["practiceTimes"]) + 1
        return {
            "result": 0,
            "apFailReturn": 0,
            "expScale": 1.0,
            "goldScale": 1.0,
            "rewards": [],
            "firstRewards": [],
            "unlockStages": [],
            "unusualRewards": [],
            "additionalRewards": [],
            "furnitureRewards": [],
            "overrideRewards": [],
            "alert": [],
            "suggestFriend": False,
            "pryResult": [],
            "itemReturn": [],
        }

    # Failed or retreated
    if complete_state < 2:
        stage_save["startTimes"] = int(stage_save["startTimes"]) + 1
        net_cost = max(0, ap_cost - ap_fail_return)
        player_data["status"]["ap"] = max(0, int(player_data["status"]["ap"]) - net_cost)
        return {
            "result": 0,
            "apFailReturn": ap_fail_return,
            "expScale": 1.0,
            "goldScale": 1.0,
            "rewards": [],
            "firstRewards": [],
            "unlockStages": [],
            "unusualRewards": [],
            "additionalRewards": [],
            "furnitureRewards": [],
            "overrideRewards": [],
            "alert": [],
            "suggestFriend": False,
            "pryResult": [],
            "itemReturn": [],
        }

    # Cleared (2-star or 3-star)
    player_data["status"]["ap"] = max(0, int(player_data["status"]["ap"]) - ap_cost)
    new_state = 3 if complete_state >= 3 else 2
    prev_state = int(stage_save["state"])

    stage_save["startTimes"] = int(stage_save["startTimes"]) + 1
    stage_save["completeTimes"] = int(stage_save["completeTimes"]) + 1
    stage_save["state"] = max(prev_state, new_state)

    scale = 1.2 if new_state >= 3 else 1.0
    exp_gain = int(int(stage_meta["expGain"]) * scale)
    gold_gain = int(int(stage_meta["goldGain"]) * scale)

    add_player_exp(player_data, exp_gain)
    if gold_gain > 0:
        player_data["status"]["gold"] = int(player_data["status"]["gold"]) + gold_gain

    # Increase trust for deployed squad members
    if ap_cost > 0 and squad_id in player_data["troop"]["squads"]:
        for _, slot in player_data["troop"]["squads"][squad_id]["slots"]:
            if slot is None:
                continue
            cid = str(slot["charInstId"])
            if cid in player_data["troop"]["chars"]:
                c_obj = player_data["troop"]["chars"][cid]
                c_obj["favorPoint"] = int(c_obj["favorPoint"]) + ap_cost

    first_rewards = []
    rewards = []
    additional_rewards = []

    if gold_gain > 0:
        rewards.append({"id": "4001", "count": gold_gain, "type": "GOLD"})

    drop_info = stage_meta["stageDropInfo"]
    detail_rewards = drop_info["displayDetailRewards"]

    claimed_first = player_data.extra_save.save_obj.setdefault("claimed_first_stages", [])
    if new_state >= 3 and stage_id not in claimed_first:
        claimed_first.append(stage_id)
        for _, entry in detail_rewards:
            if entry["dropType"] == "ONCE":
                first_rewards.append(
                    _grant_reward_item(player_data, entry["id"], 1, entry["type"])
                )

    for _, entry in detail_rewards:
        d_type = entry["dropType"]
        if d_type not in ("NORMAL", "ADDITIONAL", "SPECIAL"):
            continue
        rate = DROP_RATES.get(entry["occPercent"], 0.0)
        if rate >= 1.0 or random.random() < rate:
            granted = _grant_reward_item(player_data, entry["id"], 1, entry["type"])
            if d_type == "NORMAL":
                rewards.append(granted)
            else:
                additional_rewards.append(granted)

    unlock_stages = unlock_next_stages(player_data)

    from .mission import on_stage_cleared

    kill_cnt = int(battle_log.get("killCnt", 20)) if isinstance(battle_log, dict) else 20
    is_assist = bool(player_data.extra_save.save_obj.get("cur_has_assist", False))
    on_stage_cleared(player_data, stage_id, kill_cnt=kill_cnt, is_assist=is_assist)

    return {
        "result": 0,
        "apFailReturn": 0,
        "expScale": scale,
        "goldScale": scale,
        "rewards": rewards,
        "firstRewards": first_rewards,
        "unlockStages": unlock_stages,
        "unusualRewards": [],
        "additionalRewards": additional_rewards,
        "furnitureRewards": [],
        "overrideRewards": [],
        "alert": [],
        "suggestFriend": False,
        "pryResult": [],
        "itemReturn": [],
    }


@router.post("/quest/finishStoryStage")
@player_data_decorator
async def quest_finishStoryStage(player_data, request: Request):
    request_json = await request.json()
    stage_id = request_json["stageId"]
    stage_table = const_json_loader[STAGE_TABLE]
    stages_save = player_data["dungeon"]["stages"]

    if stage_id not in stages_save:
        stages_save[stage_id] = {
            "stageId": stage_id,
            "completeTimes": 0,
            "startTimes": 0,
            "practiceTimes": 0,
            "state": 0,
            "hasBattleReplay": 0,
            "noCostCnt": 0,
        }

    stage_save = stages_save[stage_id]
    stage_save["startTimes"] = int(stage_save["startTimes"]) + 1
    stage_save["completeTimes"] = int(stage_save["completeTimes"]) + 1
    stage_save["state"] = 3

    first_rewards = []
    claimed_first = player_data.extra_save.save_obj.setdefault("claimed_first_stages", [])
    if stage_id in stage_table["stages"] and stage_id not in claimed_first:
        claimed_first.append(stage_id)
        for _, entry in stage_table["stages"][stage_id]["stageDropInfo"]["displayDetailRewards"]:
            if entry["dropType"] == "ONCE":
                first_rewards.append(
                    _grant_reward_item(player_data, entry["id"], 1, entry["type"])
                )

    unlock_stages = unlock_next_stages(player_data)
    return {
        "result": 0,
        "rewards": first_rewards,
        "unlockStages": unlock_stages,
    }


@router.post("/user/buyAp")
@player_data_decorator
async def user_buyAp(player_data, request: Request):
    status = player_data["status"]
    android_d = int(status["androidDiamond"])
    ios_d = int(status["iosDiamond"])
    if android_d + ios_d < 1:
        return {"result": 1}

    if android_d >= 1:
        status["androidDiamond"] = android_d - 1
    else:
        status["androidDiamond"] = 0
        status["iosDiamond"] = ios_d - 1

    refresh_ap(player_data)
    status["ap"] = int(status["ap"]) + int(status["maxAp"])
    return {"result": 0}
