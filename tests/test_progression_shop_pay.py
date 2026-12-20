"""Unit tests for Phase 1 cash shop, gift packs, skin shop, and simulated payment."""

import shutil
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from openbachelors.app import app
from openbachelors.const.filepath import MULTI_USER_SAV_DIRPATH

TEST_USER = "__pytest_shop_user__"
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


def test_shop_lists_and_u8_products():
    with TestClient(app) as client:
        r = client.post("/shop/getCashGoodList", headers=HEADERS, json={})
        assert r.status_code == 200
        cash = r.json()["goodList"]
        assert len(cash) == 6
        assert cash[0]["firstDiamond"] is True

        r = client.post("/shop/getGPGoodList", headers=HEADERS, json={})
        assert r.status_code == 200
        gp = r.json()
        assert len(gp["monthlySub"]) == 1
        assert len(gp["oneTimeGP"]) >= 10

        r = client.post("/u8/pay/getAllProductList", headers=HEADERS, json={})
        assert r.status_code == 200
        assert len(r.json()["productList"]) >= 9

        r = client.post("/shop/getSkinGoodList", headers=HEADERS, json={})
        assert r.status_code == 200
        assert len(r.json()["goodList"]) > 50


def test_cash_first_double_monthly_card_and_skin_buy():
    with TestClient(app) as client:
        user0 = _sync(client)
        init_diamond = user0["status"]["androidDiamond"]

        # 1. Buy CS_6 (648 first-time double -> +260 Originite Prime)
        r = client.post("/pay/createOrder", headers=HEADERS, json={"goodId": "CS_6"})
        assert r.status_code == 200
        order1 = r.json()["orderId"]

        # U8 confirmOrderState returns payState == 3 (PayConfirmStatus.SUCCEED)
        rs = client.post("/u8/pay/confirmOrderState", headers=HEADERS, json={"orderId": order1})
        assert rs.status_code == 200
        assert rs.json()["payState"] == 3

        # pollUnconfirmedOrders returns orderList containing order1
        rp = client.post("/pay/pollUnconfirmedOrders", headers=HEADERS, json={})
        assert rp.status_code == 200
        assert rp.json()["orderList"] == [{"id": order1, "type": "UNREDEEMED"}]

        # Confirm order twice idempotently (should not double grant)
        rc = client.post("/pay/confirmOrder", headers=HEADERS, json={"orderId": order1})
        assert rc.status_code == 200
        assert rc.json()["result"] == 0
        assert rc.json()["goodId"] == "CS_6"
        assert rc.json()["shopType"] == "CASH"
        assert rc.json()["receiveItems"]["items"][0]["count"] == 260
        rc2 = client.post("/pay/confirmOrder", headers=HEADERS, json={"orderId": order1})
        assert rc2.status_code == 200

        # pollUnconfirmedOrders is now empty
        rp2 = client.post("/pay/pollUnconfirmedOrders", headers=HEADERS, json={})
        assert rp2.json()["orderList"] == []

        user1 = _sync(client)
        assert user1["status"]["androidDiamond"] == init_diamond + 260
        assert any(x["id"] == "CS_6" and x["count"] == 1 for x in user1["shop"]["CASH"]["info"])

        # Second CS_6 purchase grants normal 130 + 55 = 185
        r2 = client.post("/pay/createOrder", headers=HEADERS, json={"goodId": "CS_6"})
        assert r2.status_code == 200
        client.post("/pay/confirmOrder", headers=HEADERS, json={"orderId": r2.json()["orderId"]})
        user2 = _sync(client)
        assert user2["status"]["androidDiamond"] == init_diamond + 260 + 185

        # 2. Buy monthly card GP_mCard_1 (+6 diamond, +200 shard, 30 days) - remains in monthlySub
        shard_before = user2["status"]["diamondShard"]
        r3 = client.post("/pay/createOrder", headers=HEADERS, json={"goodId": "GP_mCard_1"})
        assert r3.status_code == 200
        client.post("/pay/confirmOrder", headers=HEADERS, json={"orderId": r3.json()["orderId"]})
        assert r3.status_code == 200
        user3 = _sync(client)
        assert user3["status"]["androidDiamond"] == init_diamond + 260 + 185 + 6
        assert user3["status"]["diamondShard"] == shard_before + 200
        assert user3["status"]["monthlySubscriptionEndTime"] > user3["status"]["monthlySubscriptionStartTime"]
        gp_after_m = client.post("/shop/getGPGoodList", headers=HEADERS, json={}).json()
        assert len(gp_after_m["monthlySub"]) == 1

        # 2b. Buy one-time pack GP_Once_1 -> disappears from oneTimeGP
        r_once = client.post("/pay/createOrder", headers=HEADERS, json={"goodId": "GP_Once_1"})
        client.post("/pay/confirmOrder", headers=HEADERS, json={"orderId": r_once.json()["orderId"]})
        gp_after_once = client.post("/shop/getGPGoodList", headers=HEADERS, json={}).json()
        assert all(p["goodId"] != "GP_Once_1" for p in gp_after_once["oneTimeGP"])

        # 3. Buy a skin from skin shop (costs 18 diamond)
        skins = client.post("/shop/getSkinGoodList", headers=HEADERS, json={}).json()["goodList"]
        first_skin = skins[0]
        r4 = client.post(
            "/shop/buySkinGood",
            headers=HEADERS,
            json={"goodId": first_skin["goodId"]},
        )
        assert r4.status_code == 200
        assert r4.json()["result"] == 0
        user4 = _sync(client)
        assert first_skin["skinId"] in user4["skin"]["characterSkins"]
        assert user4["status"]["androidDiamond"] == init_diamond + 260 + 185 + 6 + 1 - 18
