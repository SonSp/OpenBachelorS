"""Daily check-in (using checkin_table.json) and monthly card daily supply rewards."""

from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Request

from ..const.filepath import CHECKIN_TABLE
from ..util.const_json_loader import const_json_loader
from ..util.faketime import faketime
from ..util.player_data import player_data_decorator
from .cert_shop import _grant_shop_item

router = APIRouter()

CN_TZ = timezone(timedelta(hours=8))


def _get_arknights_day_str() -> str:
    """Return YYYY-MM-DD for the current Arknights reset day (04:00 UTC+8)."""
    dt = datetime.fromtimestamp(int(faketime()), tz=CN_TZ) - timedelta(hours=4)
    return dt.strftime("%Y-%m-%d")


def _get_latest_checkin_group():
    checkin_table = const_json_loader[CHECKIN_TABLE]
    groups = checkin_table["groups"]
    latest_gid = None
    for gid, _ in groups:
        latest_gid = gid
    return latest_gid, groups[latest_gid]


def sync_daily_checkin_state(player_data) -> None:
    """Sync checkInGroupId, checkInHistory, checkInRewardIndex, and canCheckIn."""
    latest_gid, _ = _get_latest_checkin_group()
    check_in = player_data["checkIn"]
    check_in["checkInGroupId"] = latest_gid

    if "checkInHistory" not in check_in:
        check_in["checkInHistory"] = []

    raw_hist = check_in["checkInHistory"]
    hist_len = len(raw_hist) if raw_hist is not None else 0
    check_in["checkInRewardIndex"] = hist_len

    day_str = _get_arknights_day_str()
    last_day = player_data.extra_save.save_obj.get("last_checkin_date", "")
    check_in["canCheckIn"] = 1 if last_day != day_str else 0


@router.post("/user/checkIn")
@player_data_decorator
async def user_checkIn(player_data, request: Request):
    sync_daily_checkin_state(player_data)
    check_in = player_data["checkIn"]
    if int(check_in["canCheckIn"]) != 1:
        return {"signInRewards": [], "subscriptionRewards": []}

    t = int(faketime())
    day_str = _get_arknights_day_str()
    player_data.extra_save.save_obj["last_checkin_date"] = day_str
    check_in["canCheckIn"] = 0

    _, group_obj = _get_latest_checkin_group()
    items = group_obj["items"]
    raw_hist = check_in["checkInHistory"]
    hist_list = raw_hist.copy() if hasattr(raw_hist, "copy") else list(raw_hist)
    day_idx = len(hist_list) % len(items)
    today_item = items[day_idx]

    sign_in_rewards = _grant_shop_item(
        player_data,
        {"id": today_item["itemId"], "count": int(today_item["count"]), "type": today_item["itemType"]},
        1,
    )
    hist_list.append(1)
    check_in["checkInHistory"] = hist_list
    check_in["checkInRewardIndex"] = len(hist_list)

    status = player_data["status"]
    subscription_rewards = []
    sub_end = (
        int(status["monthlySubscriptionEndTime"] or 0)
        if "monthlySubscriptionEndTime" in status
        else 0
    )
    if sub_end > t:
        status["diamondShard"] = int(status["diamondShard"]) + 200
        status["ap"] = int(status["ap"]) + 60
        subscription_rewards = [
            {"id": "4003", "count": 200, "type": "DIAMOND_SHD"},
            {"id": "ap_supply_lt_60", "count": 1, "type": "AP_SUPPLY"},
        ]

    return {
        "signInRewards": sign_in_rewards,
        "subscriptionRewards": subscription_rewards,
    }
