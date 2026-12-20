"""Unit tests for Phase 2 stage progression: AP, battleStart/Finish, drops, and unlocks."""

import json
import shutil
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from openbachelors.app import app
from openbachelors.const.filepath import MULTI_USER_SAV_DIRPATH
from openbachelors.util.player_data import player_data_template

TEST_USER = "__pytest_quest_user__"
HEADERS = {"secret": TEST_USER}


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


def test_initial_stages_only_open_unconditional():
    stages = player_data_template["dungeon"]["stages"]
    assert "main_00-01" in stages
    assert stages["main_00-01"]["state"] == 0
    assert "main_00-02" not in stages
    assert "main_01-07" not in stages


def test_battle_clear_rewards_levelup_and_unlock():
    with TestClient(app) as client:
        user0 = _sync(client)
        ap0 = user0["status"]["ap"]
        gold0 = user0["status"]["gold"]
        exp_card_0 = user0["inventory"]["2001"]

        # 1. Practice mode on main_00-01 does not cost AP
        r_prac = client.post(
            "/quest/battleStart",
            headers=HEADERS,
            json={"stageId": "main_00-01", "usePracticeTicket": 1, "squadId": "0"},
        )
        assert r_prac.status_code == 200
        assert r_prac.json()["result"] == 0
        r_prac_fin = client.post(
            "/quest/battleFinish",
            headers=HEADERS,
            json={"data": json.dumps({"completeState": 3})},
        )
        assert r_prac_fin.status_code == 200
        assert r_prac_fin.json()["rewards"] == []
        assert _sync(client)["status"]["ap"] == ap0

        # 2. Failed battle on main_00-01 (apCost=6, apFailReturn=6 -> 0 net AP)
        assert client.post("/quest/battleStart", headers=HEADERS, json={"stageId": "main_00-01", "usePracticeTicket": 0}).json()["result"] == 0
        r_fail = client.post("/quest/battleFinish", headers=HEADERS, json={"data": json.dumps({"completeState": 1})})
        assert r_fail.status_code == 200
        assert _sync(client)["status"]["ap"] == ap0

        # 3. Clear main_00-01 with 3 stars -> deducts 6 AP, grants gold/exp/firstRewards, unlocks tr_01
        assert client.post("/quest/battleStart", headers=HEADERS, json={"stageId": "main_00-01", "usePracticeTicket": 0}).json()["result"] == 0
        r_win = client.post(
            "/quest/battleFinish",
            headers=HEADERS,
            json={"data": json.dumps({"completeState": 3})},
        )
        assert r_win.status_code == 200
        win_data = r_win.json()
        assert win_data["result"] == 0
        assert len(win_data["firstRewards"]) > 0
        assert len(win_data["rewards"]) > 0

        user1 = _sync(client)
        assert user1["dungeon"]["stages"]["main_00-01"]["state"] == 3
        assert user1["dungeon"]["stages"]["main_00-01"]["completeTimes"] == 1
        assert user1["status"]["gold"] == gold0 + 72
        assert user1["status"]["exp"] == 72
        assert user1["status"]["ap"] == ap0 - 6
        assert user1["inventory"]["2001"] >= exp_card_0 + 2

        # 4. Finish story/tutorial stage tr_01 -> unlocks main_00-02
        if "tr_01" in user1["dungeon"]["stages"]:
            r_tr = client.post("/quest/finishStoryStage", headers=HEADERS, json={"stageId": "tr_01"})
            assert r_tr.status_code == 200
            assert "main_00-02" in r_tr.json()["unlockStages"]
            user2 = _sync(client)
            assert "main_00-02" in user2["dungeon"]["stages"]


def test_buy_ap_and_doctor_level_up():
    with TestClient(app) as client:
        user0 = _sync(client)
        d0 = user0["status"]["androidDiamond"]
        ap0 = user0["status"]["ap"]

        # Buy AP with 1 Originite Prime
        r_ap = client.post("/user/buyAp", headers=HEADERS, json={})
        assert r_ap.status_code == 200
        assert r_ap.json()["result"] == 0
        user1 = _sync(client)
        assert user1["status"]["androidDiamond"] == d0 - 1
        assert user1["status"]["ap"] == ap0 + user1["status"]["maxAp"]

        # Clear main_00-01 enough times (8 * 72 = 576 >= 500) to level up Lv1 -> Lv2 (maxAp 82 -> 84)
        for _ in range(8):
            assert client.post("/quest/battleStart", headers=HEADERS, json={"stageId": "main_00-01"}).json()["result"] == 0
            assert client.post("/quest/battleFinish", headers=HEADERS, json={"data": json.dumps({"completeState": 3})}).json()["result"] == 0

        user2 = _sync(client)
        assert user2["status"]["level"] == 2
        assert user2["status"]["maxAp"] == 84
