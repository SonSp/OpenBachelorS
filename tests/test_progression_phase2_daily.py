"""Unit tests for Phase 2 cert shops, daily check-in, and recruitment tag refresh."""

import shutil
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from openbachelors.app import app
from openbachelors.const.filepath import MULTI_USER_SAV_DIRPATH

TEST_USER = "__pytest_phase2_daily_user__"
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


def test_cert_shops_list_and_buy():
    with TestClient(app) as client:
        user0 = _sync(client)
        lgg0 = user0["status"]["lggShard"]
        hgg0 = user0["status"]["hggShard"]
        classic0 = user0["status"]["classicShard"]
        red0 = user0["inventory"]["4006"]
        tkt0 = user0["status"]["gachaTicket"]
        classic_tkt0 = user0["status"]["classicGachaTicket"]
        shd0 = user0["status"]["diamondShard"]

        # 1. Low (Green) shop 3-tier groups, Tier 2 lock, & buy
        low_res = client.post("/shop/getLowGoodList", headers=HEADERS, json={}).json()
        assert len(low_res["goodList"]) == 37
        assert low_res["type"] == 1
        assert [g["lggThreshold"] for g in low_res["groupsInfo"]] == [0, 1490, 11990]
        # Tier 2 locked before 1490 spent
        r_low_locked = client.post("/shop/buyLowGood", headers=HEADERS, json={"goodId": "LS_lggShdShopnumber92_8", "count": 1})
        assert r_low_locked.json()["result"] == 1

        r_low = client.post("/shop/buyLowGood", headers=HEADERS, json={"goodId": "LS_lggShdShopnumber92_1", "count": 2})
        assert r_low.status_code == 200
        assert r_low.json()["result"] == 0
        # 3rd purchase exceeds availCount=2 -> rejected
        r_low_over = client.post("/shop/buyLowGood", headers=HEADERS, json={"goodId": "LS_lggShdShopnumber92_1", "count": 1})
        assert r_low_over.json()["result"] == 1

        # 2. High (Yellow) shop buy char_4082_qiubai (180 hggShard) + PROGRESS ticket chain (HS_3092 / AAA91)
        high_res = client.post("/shop/getHighGoodList", headers=HEADERS, json={}).json()
        assert len(high_res["goodList"]) == 55
        assert "AAA91" in high_res["progressGoodList"]
        r_high = client.post("/shop/buyHighGood", headers=HEADERS, json={"goodId": "HS_1199", "count": 1})
        assert r_high.status_code == 200
        assert r_high.json()["result"] == 0
        # Step 1 (10 hgg) -> 1x 7003, Step 2 (18 hgg) -> 2x 7003
        assert client.post("/shop/buyHighGood", headers=HEADERS, json={"goodId": "HS_3092", "count": 1}).json()["result"] == 0
        assert client.post("/shop/buyHighGood", headers=HEADERS, json={"goodId": "HS_3092", "count": 1}).json()["result"] == 0

        # 3. Extra (Red) shop buy char_355_ethan (150 red certs) -> must include charGet
        extra_list = client.post("/shop/getExtraGoodList", headers=HEADERS, json={}).json()["goodList"]
        assert len(extra_list) == 25
        r_ext = client.post("/shop/buyExtraGood", headers=HEADERS, json={"goodId": "ES_xShdShopnumber2_1", "count": 1})
        assert r_ext.status_code == 200
        ext_body = r_ext.json()
        assert ext_body["result"] == 0
        assert ext_body["items"][0]["charGet"]["charId"] == "char_355_ethan"
        assert ext_body["items"][0]["charGet"]["isNew"] == 1

        # 4. Classic shop buy PROGRESS ticket chain (KS_3045 / AAA45)
        cl_res = client.post("/shop/getClassicGoodList", headers=HEADERS, json={}).json()
        assert len(cl_res["goodList"]) == 39
        assert "AAA45" in cl_res["progressGoodList"]
        r_cl = client.post("/shop/buyClassicGood", headers=HEADERS, json={"goodId": "KS_3045", "count": 1})
        assert r_cl.status_code == 200
        assert r_cl.json()["result"] == 0

        # 5. EPGS and REP shops
        epgs_list = client.post("/shop/getEPGSGoodList", headers=HEADERS, json={}).json()["goodList"]
        assert len(epgs_list) == 54
        assert client.post("/shop/buyEPGSGood", headers=HEADERS, json={"goodId": "good_EPGS_52", "count": 1}).json()["result"] == 0

        rep_list = client.post("/shop/getRepGoodList", headers=HEADERS, json={}).json()["goodList"]
        assert len(rep_list) == 24
        assert client.post("/shop/buyRepGood", headers=HEADERS, json={"goodId": "good_REP_1", "count": 1}).json()["result"] == 0

        user1 = _sync(client)
        assert user1["status"]["lggShard"] == lgg0 - 480
        assert user1["status"]["hggShard"] == hgg0 - 180 - 10 - 18 + 2  # +1 first-get bonus each for qiubai and ethan
        assert user1["status"]["classicShard"] == classic0 - 100
        assert user1["inventory"]["4006"] == red0 - 150
        assert user1["status"]["gachaTicket"] == tkt0 + 5  # 2 (LS) + 1+2 (HS progress)
        assert user1["status"]["classicGachaTicket"] == classic_tkt0 + 1
        assert user1["status"]["diamondShard"] == shd0 + 100
        assert "4082" in user1["troop"]["chars"]
        assert "355" in user1["troop"]["chars"]
        assert user1["shop"]["LS"]["lggCostTotal"] == 480
        assert user1["shop"]["LS"]["curGroupId"] == "lggShdShopnumber92_Group_1"
        assert any(x["id"] == "LS_lggShdShopnumber92_1" and x["count"] == 2 for x in user1["shop"]["LS"]["info"])
        assert user1["shop"]["HS"]["progressInfo"]["AAA91"] == {"count": 0, "order": 3}
        assert user1["shop"]["CLASSIC"]["progressInfo"]["AAA45"] == {"count": 0, "order": 2}
        assert "ES" in user1["shop"] and "EPGS" in user1["shop"] and "REP" in user1["shop"]


def test_decompose_potential_items_and_progress_completion():
    with TestClient(app) as client:
        user0 = _sync(client)
        hgg0 = user0["status"]["hggShard"]
        # Starter kit gives Amiya (charInstId=2) at potentialRank=0 and 6x p_char_002_amiya
        for target_rank in range(1, 6):
            r_pot = client.post(
                "/charBuild/boostPotential",
                headers=HEADERS,
                json={"charInstId": 2, "targetRank": target_rank, "itemId": "p_char_002_amiya"},
            )
            assert r_pot.status_code == 200
            assert r_pot.json()["result"] == 1

        # Now Amiya is max potential (5) with 1 excess p_char_002_amiya token
        r_dec = client.post(
            "/shop/decomposePotentialItem",
            headers=HEADERS,
            json={"charInstIdList": [2]},
        )
        assert r_dec.status_code == 200
        dec_body = r_dec.json()
        assert dec_body["items"] == [{"id": "4004", "count": 5, "type": "HGG_SHD"}]

        user_after = _sync(client)
        assert "p_char_002_amiya" not in user_after["inventory"]
        assert user_after["status"]["hggShard"] == hgg0 + 5  # 300 + 5 (TIER_5)

        # Complete all 5 steps of HS_3092 (AAA91, total cost 258 <= 305)
        for _ in range(5):
            assert client.post("/shop/buyHighGood", headers=HEADERS, json={"goodId": "HS_3092", "count": 1}).json()["result"] == 0
        # 6th purchase rejected
        assert client.post("/shop/buyHighGood", headers=HEADERS, json={"goodId": "HS_3092", "count": 1}).json()["result"] == 1
        user_done = _sync(client)
        assert user_done["shop"]["HS"]["progressInfo"]["AAA91"] == {"count": 1, "order": 5}


def test_daily_checkin_and_monthly_card_supply():
    with TestClient(app) as client:
        # Activate monthly card first
        r_ord = client.post("/pay/createOrder", headers=HEADERS, json={"goodId": "GP_mCard_1"}).json()
        client.post("/pay/confirmOrder", headers=HEADERS, json={"orderId": r_ord["orderId"]})

        user0 = _sync(client)
        assert user0["checkIn"]["canCheckIn"] == 1
        assert user0["checkIn"]["checkInGroupId"].startswith("signin")
        gold0 = user0["status"]["gold"]
        shard0 = user0["status"]["diamondShard"]
        ap0 = user0["status"]["ap"]

        r_ci = client.post("/user/checkIn", headers=HEADERS, json={})
        assert r_ci.status_code == 200
        ci_data = r_ci.json()
        assert len(ci_data["signInRewards"]) == 1
        assert len(ci_data["subscriptionRewards"]) == 2

        user1 = _sync(client)
        assert user1["checkIn"]["canCheckIn"] == 0
        assert len(user1["checkIn"]["checkInHistory"]) == 1
        assert user1["status"]["gold"] == gold0 + 2000
        assert user1["status"]["diamondShard"] == shard0 + 200
        assert user1["status"]["ap"] == ap0 + 60

        # Second checkIn on same day returns empty rewards
        r_ci2 = client.post("/user/checkIn", headers=HEADERS, json={})
        assert r_ci2.json()["signInRewards"] == []


def test_recruitment_refresh_tags_and_license():
    with TestClient(app) as client:
        user0 = _sync(client)
        lic0 = user0["status"]["recruitLicense"]
        ref0 = user0["building"]["rooms"]["HIRE"]["slot_23"]["refreshCount"]
        assert ref0 == 3

        r_ref = client.post("/gacha/refreshTags", headers=HEADERS, json={"slotId": 0})
        assert r_ref.status_code == 200
        assert r_ref.json()["result"] == 0

        user1 = _sync(client)
        assert user1["building"]["rooms"]["HIRE"]["slot_23"]["refreshCount"] == 2
        tags1 = user1["recruit"]["normal"]["slots"]["0"]["tags"]
        assert len(tags1) == 5

        r_start = client.post(
            "/gacha/normalGacha",
            headers=HEADERS,
            json={"slotId": 0, "duration": 32400, "tagList": tags1[:1], "specialTagId": -1},
        )
        assert r_start.status_code == 200
        user2 = _sync(client)
        assert user2["status"]["recruitLicense"] == lic0 - 1
