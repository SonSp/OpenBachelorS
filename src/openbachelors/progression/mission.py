"""Daily, weekly, main, and sub mission tracking and reward claiming."""

import json
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi import APIRouter, Request

from ..util.player_data import player_data_decorator
from .gacha_service import grant_gacha_character

router = APIRouter()

_MISSION_TABLE_PATH = Path(__file__).resolve().parents[3] / "res" / "excel" / "mission_table.json"
_CHARACTER_TABLE_PATH = Path(__file__).resolve().parents[3] / "res" / "excel" / "character_table.json"

_MISSION_TABLE: dict | None = None
_CHAR_RARITY_MAP: dict[str, int] | None = None
_CN_TZ = timezone(timedelta(hours=8))
STATE_ACTIVE = 2
STATE_CLAIMED = 3

_RARITY_STR_TO_NUM = {
    "TIER_1": 1,
    "TIER_2": 2,
    "TIER_3": 3,
    "TIER_4": 4,
    "TIER_5": 5,
    "TIER_6": 6,
}


def _get_mission_table() -> dict:
    global _MISSION_TABLE
    if _MISSION_TABLE is None:
        _MISSION_TABLE = json.loads(_MISSION_TABLE_PATH.read_text(encoding="utf-8"))
    return _MISSION_TABLE


def _get_char_rarity_map() -> dict[str, int]:
    global _CHAR_RARITY_MAP
    if _CHAR_RARITY_MAP is None:
        ct = json.loads(_CHARACTER_TABLE_PATH.read_text(encoding="utf-8"))
        _CHAR_RARITY_MAP = {
            cid: _RARITY_STR_TO_NUM.get(c.get("rarity", "TIER_1"), 1)
            for cid, c in ct.items()
        }
    return _CHAR_RARITY_MAP


def _get_cn_reset_keys(now_ts: float | None = None) -> tuple[str, int, str, int]:
    """Return (day_key, weekday_1_to_7, week_key, unix_ts) in CN 04:00 UTC+8 cycle."""
    ts = time.time() if now_ts is None else now_ts
    dt = datetime.fromtimestamp(ts, tz=_CN_TZ) - timedelta(hours=4)
    day_key = dt.strftime("%Y-%m-%d")
    weekday = dt.isoweekday()
    iso_y, iso_w, _ = dt.isocalendar()
    week_key = f"{iso_y}-W{iso_w:02d}"
    return day_key, weekday, week_key, int(ts)


def _get_active_daily_groups(mt: dict, now_ts: int, weekday: int) -> tuple[str, str]:
    periods = mt.get("dailyMissionPeriodInfo", [])
    chosen = periods[-1] if periods else None
    for p in periods:
        if int(p.get("startTime", 0)) <= now_ts <= int(p.get("endTime", 0)):
            chosen = p
            break
    if chosen:
        for entry in chosen.get("periodList", []):
            if weekday in entry.get("period", []):
                return entry["missionGroupId"], entry["rewardGroupId"]
        plist = chosen.get("periodList", [])
        if plist:
            return plist[0]["missionGroupId"], plist[0]["rewardGroupId"]
    return "daily_g_70", "reward_daily_g_70"


def _get_active_weekly_groups(mt: dict, now_ts: int) -> tuple[str, str]:
    mgs = mt.get("missionGroups", {})
    w_mg = "weekly_g_7"
    for gid, g in mgs.items():
        if g.get("type") == "WEEKLY" and int(g.get("startTs", 0)) <= now_ts <= int(g.get("endTs", 4102343999)):
            w_mg = gid
    wr = mt.get("weeklyRewards", {})
    w_rg = "reward_weekly_g_4"
    for r in wr.values():
        if int(r.get("beginTime", 0)) <= now_ts <= int(r.get("endTime", 4102343999)):
            w_rg = r["groupId"]
    return w_mg, w_rg


def _extract_target(m: dict) -> int:
    tmpl = m.get("template", "")
    param = m.get("param") or []
    try:
        if tmpl in (
            "CompleteStageAnyType",
            "StageWithEnemyKill",
            "EnemyKillInAnyStage",
            "UpgradeChar",
            "ReceiveSocialPoint",
            "BuyShopItem",
            "GainIntimacy",
            "ManufactureItem",
            "DeliveryOrder",
            "RecoverCharBaseAp",
            "VisitBuilding",
        ):
            return max(1, int(param[1]))
        if tmpl in ("StageWithAssistChar", "NormalGacha", "CompleteStage", "BattleWithEnemyKill"):
            return max(1, int(param[2]))
        if tmpl in ("HasChar", "EvolveChar"):
            return max(1, int(param[1]))
        if tmpl in ("CompleteMainStage", "CompleteAnyStage"):
            return 1
        if tmpl == "DiyComfort":
            return max(1, int(param[1]))
    except (IndexError, ValueError, TypeError):
        pass
    return 1


def _eval_mission_value(player_data, m: dict, cur_val: int) -> int:
    tmpl = m.get("template", "")
    param = m.get("param") or []
    target = _extract_target(m)
    stages = player_data["dungeon"]["stages"]

    if tmpl == "CompleteMainStage" and len(param) >= 2:
        sid = param[1]
        if sid in stages and (int(stages[sid]["state"]) >= 2 or int(stages[sid]["completeTimes"]) >= 1):
            return target
        return cur_val

    if tmpl == "CompleteStage" and len(param) >= 2:
        sid = param[1]
        if sid in stages:
            times = int(stages[sid]["completeTimes"])
            if times == 0 and int(stages[sid]["state"]) >= 2:
                times = 1
            return min(target, max(cur_val, times))
        return cur_val

    if tmpl == "CompleteAnyStage" and len(param) >= 3:
        min_state = int(param[2]) if param[2].isdigit() else 2
        for sid in param[1].split("^"):
            if sid in stages and (int(stages[sid]["state"]) >= min_state or int(stages[sid]["completeTimes"]) >= 1):
                return target
        return cur_val

    if tmpl == "HasChar" and len(param) >= 4:
        req_phase = int(param[2]) if param[2].lstrip("-").isdigit() else 0
        req_lv = int(param[3]) if param[3].lstrip("-").isdigit() else 1
        req_rarity = int(param[4]) if len(param) >= 5 and param[4].isdigit() else 0
        rarity_map = _get_char_rarity_map()
        cnt = 0
        for _, c_obj in player_data["troop"]["chars"]:
            if int(c_obj["evolvePhase"]) < req_phase:
                continue
            if int(c_obj["level"]) < req_lv:
                continue
            if req_rarity > 0 and rarity_map.get(str(c_obj["charId"]), 0) != req_rarity:
                continue
            cnt += 1
        return min(target, max(cur_val, cnt))

    if tmpl == "EvolveChar" and len(param) >= 3:
        req_phase = int(param[2]) if param[2].lstrip("-").isdigit() else 1
        cnt = 0
        for _, c_obj in player_data["troop"]["chars"]:
            if int(c_obj["evolvePhase"]) >= req_phase:
                cnt += 1
        return min(target, max(cur_val, cnt))

    return min(target, cur_val)


def _is_mission_claimed(missions_node, missions_all: dict, pid: str) -> bool:
    pm = missions_all.get(pid)
    if not pm:
        return False
    p_map = missions_node[pm["type"]]
    return pid in p_map and int(p_map[pid]["state"]) == STATE_CLAIMED


def _unlock_and_refresh_type(player_data, mt: dict, mtype: str) -> None:
    missions_all = mt.get("missions", {})
    mission_groups = mt.get("missionGroups", {})
    missions_node = player_data["mission"]["missions"]
    cat_map = missions_node[mtype]

    # Iteratively unlock any MAIN/SUB mission whose preMissionIds and preMissionGroup are all claimed (STATE_CLAIMED)
    changed = True
    while changed:
        changed = False
        for mid, m in missions_all.items():
            if m.get("type") != mtype:
                continue
            if mid in cat_map:
                continue
            pre_ids = m.get("preMissionIds") or []
            if not all(_is_mission_claimed(missions_node, missions_all, pid) for pid in pre_ids):
                continue
            mg_id = m.get("missionGroup") or ""
            pre_group = mission_groups.get(mg_id, {}).get("preMissionGroup")
            if pre_group:
                pre_group_mids = mission_groups.get(pre_group, {}).get("missionIds", [])
                if not all(_is_mission_claimed(missions_node, missions_all, pid) for pid in pre_group_mids):
                    continue
            target = _extract_target(m)
            val = _eval_mission_value(player_data, m, 0)
            cat_map[mid] = {"state": STATE_ACTIVE, "progress": [{"target": target, "value": val}]}
            changed = True

    # Refresh active (STATE_ACTIVE) entries
    for mid, m_state in cat_map:
        if int(m_state["state"]) != STATE_ACTIVE or mid not in missions_all:
            continue
        m = missions_all[mid]
        target = _extract_target(m)
        cur_val = int(m_state["progress"][0]["value"]) if len(m_state["progress"]) > 0 else 0
        new_val = _eval_mission_value(player_data, m, cur_val)
        if new_val != cur_val:
            m_state["progress"] = [{"target": target, "value": new_val}]


def _needs_state_migration(cat_map) -> bool:
    for _, m_state in cat_map:
        if int(m_state["state"]) == 1:
            return True
    return False


def sync_mission_state(player_data) -> None:
    """Initialize/reset daily & weekly missions and sync active MAIN/SUB missions."""
    mt = _get_mission_table()
    day_key, weekday, week_key, now_ts = _get_cn_reset_keys()
    extra = player_data.extra_save.save_obj

    mission_root = player_data["mission"]
    missions_node = mission_root["missions"]
    rewards_node = mission_root["missionRewards"]

    # Daily reset / init (or migrate legacy state=1)
    if (
        extra.get("mission_daily_key") != day_key
        or len(missions_node["DAILY"]) == 0
        or _needs_state_migration(missions_node["DAILY"])
    ):
        d_mg, d_rg = _get_active_daily_groups(mt, now_ts, weekday)
        mids = mt.get("missionGroups", {}).get(d_mg, {}).get("missionIds", [])
        daily_dict = {}
        for mid in mids:
            m = mt["missions"].get(mid)
            if m:
                daily_dict[mid] = {"state": STATE_ACTIVE, "progress": [{"target": _extract_target(m), "value": 0}]}
        missions_node["DAILY"] = daily_dict
        rewards_node["dailyPoint"] = 0
        rewards_node["rewards"]["DAILY"] = {
            rid: 0
            for rid, r in mt.get("periodicalRewards", {}).items()
            if r.get("groupId") == d_rg
        }
        extra["mission_daily_key"] = day_key
        extra["mission_daily_reward_group"] = d_rg

    # Weekly reset / init (or migrate legacy state=1)
    if (
        extra.get("mission_weekly_key") != week_key
        or len(missions_node["WEEKLY"]) == 0
        or _needs_state_migration(missions_node["WEEKLY"])
    ):
        w_mg, w_rg = _get_active_weekly_groups(mt, now_ts)
        mids = mt.get("missionGroups", {}).get(w_mg, {}).get("missionIds", [])
        weekly_dict = {}
        for mid in mids:
            m = mt["missions"].get(mid)
            if m:
                weekly_dict[mid] = {"state": STATE_ACTIVE, "progress": [{"target": _extract_target(m), "value": 0}]}
        missions_node["WEEKLY"] = weekly_dict
        rewards_node["weeklyPoint"] = 0
        rewards_node["rewards"]["WEEKLY"] = {
            rid: 0
            for rid, r in mt.get("weeklyRewards", {}).items()
            if r.get("groupId") == w_rg
        }
        extra["mission_weekly_key"] = week_key
        extra["mission_weekly_reward_group"] = w_rg

    _unlock_and_refresh_type(player_data, mt, "MAIN")
    _unlock_and_refresh_type(player_data, mt, "SUB")


def _increment_template_missions(player_data, templates: set[str], delta: int) -> None:
    if delta <= 0:
        return
    mt = _get_mission_table()
    missions_all = mt.get("missions", {})
    missions_node = player_data["mission"]["missions"]
    for mtype in ("DAILY", "WEEKLY", "MAIN", "SUB"):
        cat_map = missions_node[mtype]
        for mid, m_state in cat_map:
            if int(m_state["state"]) != STATE_ACTIVE or mid not in missions_all:
                continue
            m = missions_all[mid]
            if m.get("template") not in templates:
                continue
            target = _extract_target(m)
            cur_val = int(m_state["progress"][0]["value"]) if len(m_state["progress"]) > 0 else 0
            new_val = min(target, cur_val + delta)
            if new_val != cur_val:
                m_state["progress"] = [{"target": target, "value": new_val}]


def on_stage_cleared(
    player_data, stage_id: str, kill_cnt: int = 20, is_assist: bool = False
) -> None:
    sync_mission_state(player_data)
    _increment_template_missions(player_data, {"CompleteStageAnyType"}, 1)
    _increment_template_missions(player_data, {"EnemyKillInAnyStage"}, max(1, int(kill_cnt)))
    if is_assist:
        _increment_template_missions(player_data, {"StageWithAssistChar"}, 1)
    mt = _get_mission_table()
    _unlock_and_refresh_type(player_data, mt, "MAIN")
    _unlock_and_refresh_type(player_data, mt, "SUB")


def on_upgrade_char(player_data) -> None:
    sync_mission_state(player_data)
    _increment_template_missions(player_data, {"UpgradeChar"}, 1)
    mt = _get_mission_table()
    _unlock_and_refresh_type(player_data, mt, "SUB")


def on_char_updated(player_data) -> None:
    sync_mission_state(player_data)


def on_normal_gacha(player_data) -> None:
    sync_mission_state(player_data)
    _increment_template_missions(player_data, {"NormalGacha"}, 1)


def _grant_mission_rewards(player_data, rewards_list: list[dict] | None) -> list[dict]:
    if not rewards_list:
        return []
    status = player_data["status"]
    granted: list[dict] = []
    for entry in rewards_list:
        item_id = entry["id"]
        item_type = entry["type"]
        cnt = int(entry["count"])
        if cnt <= 0:
            continue

        if item_type == "CHAR":
            for _ in range(cnt):
                cg = grant_gacha_character(player_data, item_id)
                granted.append({"id": item_id, "count": 1, "type": "CHAR", "charGet": cg})
            continue
        if item_type == "CHAR_SKIN":
            player_data["skin"]["characterSkins"][item_id] = 1
            player_data["skin"]["skinTs"][item_id] = int(time.time())
        elif item_type == "GOLD" or item_id == "4001":
            status["gold"] = int(status["gold"]) + cnt
        elif item_type == "DIAMOND" or item_id == "4002":
            status["androidDiamond"] = int(status["androidDiamond"]) + cnt
        elif item_type == "DIAMOND_SHD" or item_id == "4003":
            status["diamondShard"] = int(status["diamondShard"]) + cnt
        elif item_type == "HGG_SHD" or item_id == "4004":
            status["hggShard"] = int(status["hggShard"]) + cnt
        elif item_type == "LGG_SHD" or item_id == "4005":
            status["lggShard"] = int(status["lggShard"]) + cnt
        elif item_type == "SOCIAL_PT":
            status["socialPoint"] = int(status["socialPoint"]) + cnt
        elif item_type == "TKT_RECRUIT" or item_id == "7001":
            status["recruitLicense"] = int(status["recruitLicense"]) + cnt
        elif item_type == "TKT_INST_FIN" or item_id == "7002":
            status["instantFinishTicket"] = int(status["instantFinishTicket"]) + cnt
        elif item_type == "TKT_GACHA" or item_id == "7003":
            status["gachaTicket"] = int(status["gachaTicket"]) + cnt
        elif item_type == "TKT_GACHA_10" or item_id == "7004":
            status["tenGachaTicket"] = int(status["tenGachaTicket"]) + cnt
        elif item_type == "AP_GAMEPLAY":
            status["ap"] = int(status["ap"]) + cnt
        else:
            cur = int(player_data["inventory"][item_id]) if item_id in player_data["inventory"] else 0
            player_data["inventory"][item_id] = cur + cnt
        granted.append({"id": item_id, "count": cnt, "type": item_type})
    return granted


def _claim_single_mission(player_data, mt: dict, mid: str) -> list[dict]:
    m = mt.get("missions", {}).get(mid)
    if not m:
        return []
    mtype = m["type"]
    cat_map = player_data["mission"]["missions"][mtype]
    if mid not in cat_map:
        return []
    m_state = cat_map[mid]
    if int(m_state["state"]) != STATE_ACTIVE:
        return []
    prog = m_state["progress"]
    if len(prog) == 0 or int(prog[0]["value"]) < int(prog[0]["target"]):
        return []

    m_state["state"] = STATE_CLAIMED
    pts = int(m.get("periodicalPoint") or 0)
    rewards_node = player_data["mission"]["missionRewards"]
    if pts > 0:
        if mtype == "DAILY":
            rewards_node["dailyPoint"] = int(rewards_node["dailyPoint"]) + pts
        elif mtype == "WEEKLY":
            rewards_node["weeklyPoint"] = int(rewards_node["weeklyPoint"]) + pts

    items = _grant_mission_rewards(player_data, m.get("rewards"))
    if mtype == "MAIN":
        _unlock_and_refresh_type(player_data, mt, "MAIN")
        _unlock_and_refresh_type(player_data, mt, "SUB")
    elif mtype == "SUB":
        _unlock_and_refresh_type(player_data, mt, "SUB")
    return items


def _claim_milestone_reward(player_data, mt: dict, rid: str) -> list[dict]:
    rewards_node = player_data["mission"]["missionRewards"]
    for rtype, table_key, pt_key in (
        ("DAILY", "periodicalRewards", "dailyPoint"),
        ("WEEKLY", "weeklyRewards", "weeklyPoint"),
    ):
        r_meta = mt.get(table_key, {}).get(rid)
        if not r_meta:
            continue
        r_map = rewards_node["rewards"][rtype]
        if rid not in r_map or int(r_map[rid]) != 0:
            return []
        if int(rewards_node[pt_key]) < int(r_meta.get("periodicalPointCost", 0)):
            return []
        r_map[rid] = 1
        return _grant_mission_rewards(player_data, r_meta.get("rewards"))
    return []


@router.post("/mission/confirmMission")
@player_data_decorator
async def mission_confirmMission(player_data, request: Request):
    req = await request.json()
    sync_mission_state(player_data)
    mt = _get_mission_table()
    _claim_single_mission(player_data, mt, req["missionId"])
    return {}


@router.post("/mission/confirmMissionList")
@player_data_decorator
async def mission_confirmMissionList(player_data, request: Request):
    req = await request.json()
    sync_mission_state(player_data)
    mt = _get_mission_table()
    items: list[dict] = []
    for mid in req.get("missionIds", []):
        items.extend(_claim_single_mission(player_data, mt, mid))
    return {"items": items}


@router.post("/mission/autoConfirmMissions")
@player_data_decorator
async def mission_autoConfirmMissions(player_data, request: Request):
    req = await request.json()
    mtype = req.get("type", "DAILY")
    sync_mission_state(player_data)
    mt = _get_mission_table()

    items: list[dict] = []
    # Loop in case claiming a MAIN/SUB mission unlocks a dependent one that is already satisfied
    claimed_any = True
    while claimed_any:
        claimed_any = False
        cat_map = player_data["mission"]["missions"][mtype]
        mids = [mid for mid, _ in cat_map]
        for mid in mids:
            got = _claim_single_mission(player_data, mt, mid)
            if got or (mid in cat_map and int(cat_map[mid]["state"]) == STATE_CLAIMED and mt["missions"].get(mid, {}).get("periodicalPoint", 0) > 0):
                # Check if _claim_single_mission actually transitioned state 1 -> 2
                if got:
                    items.extend(got)
                    claimed_any = True

    if mtype in ("DAILY", "WEEKLY"):
        r_map = player_data["mission"]["missionRewards"]["rewards"][mtype]
        rids = [rid for rid, val in r_map if int(val) == 0]
        for rid in rids:
            items.extend(_claim_milestone_reward(player_data, mt, rid))

    return {"items": items}


@router.post("/mission/exchangeMissionRewards")
@player_data_decorator
async def mission_exchangeMissionRewards(player_data, request: Request):
    req = await request.json()
    sync_mission_state(player_data)
    mt = _get_mission_table()
    _claim_milestone_reward(player_data, mt, req["targetRewardsId"])
    return {}


@router.post("/mission/confirmMissionGroup")
@player_data_decorator
async def mission_confirmMissionGroup(player_data, request: Request):
    req = await request.json()
    mgid = req["missionGroupId"]
    mt = _get_mission_table()
    groups_node = player_data["mission"]["missionGroups"]
    if mgid in groups_node and int(groups_node[mgid]) == 1:
        return {"items": []}
    groups_node[mgid] = 1
    mg = mt.get("missionGroups", {}).get(mgid, {})
    items = _grant_mission_rewards(player_data, mg.get("rewards"))
    return {"items": items}
