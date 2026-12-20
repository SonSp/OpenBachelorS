"""Unit tests for Phase 1 gacha currency consumption and character grant/duplicate settlement."""

import shutil
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from openbachelors.app import app
from openbachelors.const.filepath import MULTI_USER_SAV_DIRPATH

TEST_USER = "__pytest_gacha_user__"
HEADERS = {"secret": TEST_USER}
POOL_ID = "NORM_0_1_1"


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


def test_gacha_costs_and_new_char_grant():
    with TestClient(app) as client:
        user0 = _sync(client)
        assert user0["status"]["diamondShard"] == 60000
        assert user0["status"]["gachaTicket"] == 20
        assert user0["status"]["tenGachaTicket"] == 5
        init_char_count = len(user0["troop"]["chars"])

        # 1. Single pull using diamondShard (600)
        r = client.post(
            "/gacha/advancedGacha",
            headers=HEADERS,
            json={"poolId": POOL_ID, "useTkt": 0},
        )
        assert r.status_code == 200
        res = r.json()
        assert res["result"] == 0
        pulled = res["charGet"]

        user1 = _sync(client)
        assert user1["status"]["diamondShard"] == 59400
        assert str(pulled["charInstId"]) in user1["troop"]["chars"]
        assert str(pulled["charInstId"]) in user1["building"]["chars"]

        # 2. Single pull using gachaTicket (useTkt=1)
        r = client.post(
            "/gacha/advancedGacha",
            headers=HEADERS,
            json={"poolId": POOL_ID, "useTkt": 1},
        )
        assert r.status_code == 200
        assert r.json()["result"] == 0
        user2 = _sync(client)
        assert user2["status"]["gachaTicket"] == 19

        # 3. Ten pull using tenGachaTicket (useTkt=2)
        r = client.post(
            "/gacha/tenAdvancedGacha",
            headers=HEADERS,
            json={"poolId": POOL_ID, "useTkt": 2},
        )
        assert r.status_code == 200
        ten_res = r.json()
        assert ten_res["result"] == 0
        assert len(ten_res["gachaResultList"]) == 10

        user3 = _sync(client)
        assert user3["status"]["tenGachaTicket"] == 4
        assert len(user3["troop"]["chars"]) >= init_char_count

        # Verify any newly pulled char is Lv1 and can be upgraded immediately
        new_items = [x for x in ten_res["gachaResultList"] if x["isNew"] == 1]
        if new_items:
            new_inst_id = new_items[0]["charInstId"]
            assert user3["troop"]["chars"][str(new_inst_id)]["level"] == 1
            up = client.post(
                "/charBuild/upgradeChar",
                headers=HEADERS,
                json={"charInstId": new_inst_id, "expMats": [{"id": "2001", "count": 2}]},
            )
            assert up.status_code == 200
            assert up.json()["result"] == 0

        # 4. Ten pull using diamondShard (6000)
        r = client.post(
            "/gacha/tenAdvancedGacha",
            headers=HEADERS,
            json={"poolId": POOL_ID, "useTkt": 0},
        )
        assert r.status_code == 200
        assert r.json()["result"] == 0
        user4 = _sync(client)
        assert user4["status"]["diamondShard"] == 53400


def test_gacha_insufficient_currency_rejected():
    with TestClient(app) as client:
        # Exhaust tenGachaTicket (5), gachaTicket (20 -> 2x10), and diamondShard (60000 -> 10x6000)
        for _ in range(17):
            r = client.post(
                "/gacha/tenAdvancedGacha",
                headers=HEADERS,
                json={"poolId": POOL_ID, "useTkt": 2},
            )
            assert r.json()["result"] == 0

        # 18th ten pull must fail when all tickets & Orundum are exhausted
        r = client.post(
            "/gacha/tenAdvancedGacha",
            headers=HEADERS,
            json={"poolId": POOL_ID, "useTkt": 2},
        )
        assert r.status_code == 200
        assert r.json()["result"] == 1


def test_gacha_classic_boot_and_non_zero_usetkt_enum():
    with TestClient(app) as client:
        # Classic single with useTkt=3 and ten with useTkt=4
        r = client.post(
            "/gacha/advancedGacha",
            headers=HEADERS,
            json={"poolId": "CLASSIC_37_0_1", "useTkt": 3},
        )
        assert r.status_code == 200
        assert r.json()["result"] == 0

        r = client.post(
            "/gacha/tenAdvancedGacha",
            headers=HEADERS,
            json={"poolId": "CLASSIC_37_0_1", "useTkt": 4},
        )
        assert r.status_code == 200
        assert r.json()["result"] == 0

        # Normal ten with useTkt=5
        r = client.post(
            "/gacha/tenAdvancedGacha",
            headers=HEADERS,
            json={"poolId": POOL_ID, "useTkt": 5},
        )
        assert r.status_code == 200
        assert r.json()["result"] == 0

        # Boot ten (3800 Orundum)
        user_before = _sync(client)
        r = client.post(
            "/gacha/tenAdvancedGacha",
            headers=HEADERS,
            json={"poolId": "BOOT_0_1_1", "useTkt": 0},
        )
        assert r.status_code == 200
        assert r.json()["result"] == 0
        user_after = _sync(client)
        assert user_after["status"]["diamondShard"] == user_before["status"]["diamondShard"] - 3800


def test_gacha_mixed_ticket_shard_exchange_and_history():
    with TestClient(app) as client:
        # Exhaust 5 ten-tickets + 12 single-tickets -> leaves 8 single-tickets
        for _ in range(5):
            assert client.post("/gacha/tenAdvancedGacha", headers=HEADERS, json={"poolId": POOL_ID, "useTkt": 2}).json()["result"] == 0
        for _ in range(12):
            assert client.post("/gacha/advancedGacha", headers=HEADERS, json={"poolId": POOL_ID, "useTkt": 1}).json()["result"] == 0

        user_mid = _sync(client)
        assert user_mid["status"]["tenGachaTicket"] == 0
        assert user_mid["status"]["gachaTicket"] == 8
        shard_before = user_mid["status"]["diamondShard"]

        # Mixed ten-pull: consumes 8 gachaTicket + 1200 diamondShard
        r = client.post(
            "/gacha/tenAdvancedGacha",
            headers=HEADERS,
            json={"poolId": POOL_ID, "useTkt": 3},
        )
        assert r.status_code == 200
        assert r.json()["result"] == 0
        user_after = _sync(client)
        assert user_after["status"]["gachaTicket"] == 0
        assert user_after["status"]["diamondShard"] == shard_before - 1200

        # Exchange 10 Originite Prime -> 1800 Orundum
        r = client.post("/user/exchangeDiamondShard", headers=HEADERS, json={"count": 10})
        assert r.status_code == 200
        assert "playerDataDelta" in r.json()
        user_ex = _sync(client)
        assert user_ex["status"]["androidDiamond"] == 90
        assert user_ex["status"]["diamondShard"] == (shard_before - 1200) + 1800

        # Insufficient Originite Prime rejected
        r = client.post("/user/exchangeDiamondShard", headers=HEADERS, json={"count": 9999})
        assert r.status_code == 200
        assert r.json()["result"] == 1

        # Poll unconfirmed orders returns empty list (no 404)
        r = client.post("/pay/pollUnconfirmedOrders", headers=HEADERS, json={})
        assert r.status_code == 200
        assert r.json()["orderList"] == []

        # Verify gacha_history.jsonl persisted in user save dir (unlimited)
        import json
        hist_path = Path(MULTI_USER_SAV_DIRPATH) / TEST_USER / "gacha_history.jsonl"
        assert hist_path.is_file()
        lines = [json.loads(line) for line in hist_path.read_text(encoding="utf-8").splitlines() if line.strip()]
        assert len(lines) >= 72
        assert "charId" in lines[-1] and "rarity" in lines[-1]


def test_single_80_0_1_pity_and_history_view():
    with TestClient(app) as client:
        _sync(client)
        r = client.post(
            "/gacha/advancedGacha",
            headers=HEADERS,
            json={"poolId": "SINGLE_80_0_1", "useTkt": 0},
        )
        assert r.status_code == 200
        res = r.json()
        assert res["result"] == 0
        pulled_cid = res["charGet"]["charId"]

        user1 = _sync(client)
        single_info = user1["gacha"]["single"]["SINGLE_80_0_1"]
        assert single_info["singleEnsureChar"] == "char_4152_morphs"
        if pulled_cid == "char_4152_morphs":
            assert single_info["singleEnsureCnt"] == 0
        else:
            assert single_info["singleEnsureCnt"] == 1

        r_view = client.get(f"/gacha/history/view?uid={TEST_USER}")
        assert r_view.status_code == 200
        assert "SINGLE_80_0_1" in r_view.text
        assert "寻访记录" in r_view.text
