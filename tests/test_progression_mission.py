"""Unit tests for Phase 2 daily, weekly, main, and sub mission tracking and claiming."""

import json
import shutil
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from openbachelors.app import app
from openbachelors.const.filepath import MULTI_USER_SAV_DIRPATH

TEST_USER = "__pytest_phase2_mission_user__"
HEADERS = {"secret": TEST_USER}
_MISSION_TABLE_PATH = Path(__file__).resolve().parents[1] / "res" / "excel" / "mission_table.json"


@pytest.fixture(autouse=True)
def clean_test_user():
    user_dir = Path(MULTI_USER_SAV_DIRPATH) / TEST_USER
    if user_dir.exists():
        shutil.rmtree(user_dir)
    yield
    if user_dir.exists():
        shutil.rmtree(user_dir)


def _sync(client: TestClient) -> dict:
    r = client.post("/account/syncData", headers=HEADERS, json={})
    assert r.status_code == 200
    return r.json()["user"]


def test_mission_init_progress_and_claim():
    mt = json.loads(_MISSION_TABLE_PATH.read_text(encoding="utf-8"))
    with TestClient(app) as client:
        user0 = _sync(client)
        missions0 = user0["mission"]["missions"]
        rewards0 = user0["mission"]["missionRewards"]
        assert len(missions0["DAILY"]) == 29
        assert len(missions0["WEEKLY"]) == 32
        assert "main_1" in missions0["MAIN"]
        assert len(missions0["SUB"]) == 0
        assert len(rewards0["rewards"]["DAILY"]) == 10
        assert len(rewards0["rewards"]["WEEKLY"]) == 13

        # Clear main_00-01 to trigger CompleteMainStage + DAILY CompleteStageAnyType & EnemyKillInAnyStage
        r_start = client.post(
            "/quest/battleStart",
            headers=HEADERS,
            json={"stageId": "main_00-01", "squad": {"squadId": "0"}, "isPractice": 0},
        )
        assert r_start.status_code == 200
        r_fin = client.post(
            "/quest/battleFinish",
            headers=HEADERS,
            json={"data": ""},
        )
        assert r_fin.status_code == 200

        # Upgrade Amiya (charInstId=2) to trigger UpgradeChar
        r_upg = client.post(
            "/charBuild/upgradeChar",
            headers=HEADERS,
            json={"charInstId": 2, "expMats": [{"id": "2001", "count": 1}]},
        )
        assert r_upg.status_code == 200
        assert r_upg.json()["result"] == 0

        user1 = _sync(client)
        m1 = user1["mission"]["missions"]
        assert m1["MAIN"]["main_1"]["state"] == 2
        assert m1["MAIN"]["main_1"]["progress"][0]["value"] == 1
        assert "main_2" not in m1["MAIN"]

        # Find a claimable CompleteStageAnyType daily mission and an UpgradeChar daily mission
        stage_daily_id = next(
            mid
            for mid, st in m1["DAILY"].items()
            if mt["missions"][mid]["template"] == "CompleteStageAnyType"
            and st["progress"][0]["value"] >= st["progress"][0]["target"]
        )
        upg_daily_id = next(
            mid
            for mid, st in m1["DAILY"].items()
            if mt["missions"][mid]["template"] == "UpgradeChar"
            and st["progress"][0]["value"] >= st["progress"][0]["target"]
        )

        # Claim main_1 via confirmMission -> state == 2, main_2 unlocked
        assert client.post("/mission/confirmMission", headers=HEADERS, json={"missionId": "main_1"}).status_code == 200
        # Claim stage_daily_id via confirmMission -> adds dailyPoint
        assert client.post("/mission/confirmMission", headers=HEADERS, json={"missionId": stage_daily_id}).status_code == 200

        user2 = _sync(client)
        assert user2["mission"]["missions"]["MAIN"]["main_1"]["state"] == 3
        assert "main_2" in user2["mission"]["missions"]["MAIN"]
        assert user2["mission"]["missions"]["MAIN"]["main_2"]["state"] == 2
        assert len(user2["mission"]["missions"]["SUB"]) > 0
        pts_after_one = user2["mission"]["missionRewards"]["dailyPoint"]
        assert pts_after_one >= 1

        # Exchange dailyPoint=1 milestone reward
        gold_before = user2["status"]["gold"]
        r1_id = next(
            rid
            for rid, val in user2["mission"]["missionRewards"]["rewards"]["DAILY"].items()
            if val == 0 and mt["periodicalRewards"][rid]["periodicalPointCost"] <= pts_after_one
        )
        assert client.post("/mission/exchangeMissionRewards", headers=HEADERS, json={"targetRewardsId": r1_id}).status_code == 200

        user3 = _sync(client)
        assert user3["mission"]["missionRewards"]["rewards"]["DAILY"][r1_id] == 1
        assert user3["status"]["gold"] > gold_before

        # Auto-confirm remaining claimable DAILY missions (including upg_daily_id) and unlocked milestones
        r_auto = client.post("/mission/autoConfirmMissions", headers=HEADERS, json={"type": "DAILY"})
        assert r_auto.status_code == 200
        auto_data = r_auto.json()
        assert len(auto_data["items"]) > 0

        user4 = _sync(client)
        assert user4["mission"]["missions"]["DAILY"][upg_daily_id]["state"] == 3
        assert user4["mission"]["missionRewards"]["dailyPoint"] > pts_after_one
