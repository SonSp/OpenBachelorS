"""Generic CHECKIN_ONLY limited-time activity check-in sync and reward claiming."""

from __future__ import annotations

from fastapi import APIRouter, Request

from ..const.filepath import ACTIVITY_TABLE
from ..util.const_json_loader import const_json_loader
from ..util.faketime import faketime
from ..util.player_data import player_data_decorator
from .mission import _grant_mission_rewards

router = APIRouter()


def sync_activity_checkin_state(player_data) -> None:
    """Populate player_data['activity']['CHECKIN_ONLY'] for active CHECKIN_ONLY events."""
    now_ts = int(faketime())
    at = const_json_loader[ACTIVITY_TABLE]
    if "CHECKIN_ONLY" not in at["activity"]:
        return
    co_defs = at["activity"]["CHECKIN_ONLY"]
    basic_info = at["basicInfo"]
    claimed_map = player_data.extra_save.save_obj.get("act_checkin_claimed", {})

    if "CHECKIN_ONLY" not in player_data["activity"]:
        player_data["activity"]["CHECKIN_ONLY"] = {}
    co_save = player_data["activity"]["CHECKIN_ONLY"]

    for aid, meta in basic_info:
        if str(meta["type"]) != "CHECKIN_ONLY" or aid not in co_defs:
            continue
        if not (int(meta["startTime"]) <= now_ts <= int(meta["endTime"])):
            continue
        n_days = len(co_defs[aid]["checkInList"])
        claimed_set = set(int(x) for x in claimed_map.get(aid, []))
        history = [0 if i in claimed_set else 1 for i in range(n_days)]
        co_save[aid] = {
            "history": history,
            "dynOpt": [],
            "extraHistory": [],
        }


@router.post("/activity/getActivityCheckInReward")
@player_data_decorator
async def activity_getActivityCheckInReward(player_data, request: Request):
    req = await request.json()
    aid = str(req.get("activityId", ""))
    idx = int(req.get("index", -1))

    at = const_json_loader[ACTIVITY_TABLE]
    if "CHECKIN_ONLY" not in at["activity"] or aid not in at["activity"]["CHECKIN_ONLY"]:
        return {"items": []}

    checkin_list = at["activity"]["CHECKIN_ONLY"][aid]["checkInList"]
    idx_key = str(idx)
    if idx < 0 or idx_key not in checkin_list:
        return {"items": []}

    claimed_map = player_data.extra_save.save_obj.setdefault("act_checkin_claimed", {})
    claimed_list = claimed_map.setdefault(aid, [])
    if idx in claimed_list:
        return {"items": []}

    claimed_list.append(idx)
    sync_activity_checkin_state(player_data)

    raw_items = checkin_list[idx_key]["itemList"].copy()
    items = _grant_mission_rewards(player_data, raw_items)
    return {"items": items}
