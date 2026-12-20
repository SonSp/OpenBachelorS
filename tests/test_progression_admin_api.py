"""Unit tests for loopback-only /admin/* GM endpoints."""

import shutil
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from openbachelors.app import app
from openbachelors.const.filepath import MULTI_USER_SAV_DIRPATH

TEST_USER = "__pytest_admin_api_user__"
HEADERS = {"secret": TEST_USER}


@pytest.fixture(autouse=True)
def clean_test_user():
    user_dir = Path(MULTI_USER_SAV_DIRPATH) / TEST_USER
    if user_dir.exists():
        shutil.rmtree(user_dir)
    yield
    if user_dir.exists():
        shutil.rmtree(user_dir)


def test_admin_overview_currencies_items_chars_skins_and_history():
    with TestClient(app) as client:
        # Initialize user
        assert client.post("/account/syncData", headers=HEADERS, json={}).status_code == 200

        # Overview
        ov = client.get(f"/admin/user/{TEST_USER}/overview").json()
        assert ov["uid"] == TEST_USER
        assert ov["counts"]["chars"] == 10

        # Currencies add & set
        r_cur = client.post(
            f"/admin/user/{TEST_USER}/currencies",
            json={"mode": "set", "values": {"androidDiamond": 99, "lggShard": 5000, "REP_COIN": 1200}},
        )
        assert r_cur.status_code == 200
        ov2 = client.get(f"/admin/user/{TEST_USER}/overview").json()
        assert ov2["status"]["androidDiamond"] == 99
        assert ov2["status"]["lggShard"] == 5000
        assert ov2["status"]["REP_COIN"] == 1200

        # Give items
        r_items = client.post(
            f"/admin/user/{TEST_USER}/give_items",
            json={"items": [{"id": "30014", "count": 20}, {"id": "7003", "count": 5}]},
        )
        assert r_items.status_code == 200
        cat_items = client.get(f"/admin/catalog/items?uid={TEST_USER}&q=30014").json()["items"]
        assert cat_items[0]["owned"] >= 20

        # Give char Lv1 & E2 max (including Amiya tmpl check) + edit_char
        assert client.post(f"/admin/user/{TEST_USER}/give_char", json={"charId": "char_4152_morphs", "mode": "e2_max"}).status_code == 200
        assert client.post(f"/admin/user/{TEST_USER}/give_char", json={"charId": "char_002_amiya", "mode": "e2_max"}).status_code == 200
        det = client.get(f"/admin/user/{TEST_USER}/char/char_4152_morphs").json()
        assert det["owned"] is True and det["evolvePhase"] == 2
        assert client.post(
            f"/admin/user/{TEST_USER}/edit_char",
            json={"charId": "char_4152_morphs", "level": 60, "potentialRank": 2, "mainSkillLvl": 7},
        ).status_code == 200

        # Token category separation & no renamingCard / tokens in default or MATERIAL
        default_items = client.get(f"/admin/catalog/items?uid={TEST_USER}").json()["items"]
        assert not any("renaming" in it["id"].lower() or it["isToken"] for it in default_items)
        mat_items = client.get(f"/admin/catalog/items?uid={TEST_USER}&category=MATERIAL").json()["items"]
        assert not any(it["isToken"] or "token" in it["id"] and it["id"] not in ("mod_unlock_token", "mod_update_token_1", "mod_update_token_2") for it in mat_items)
        tok6 = client.get(f"/admin/catalog/items?uid={TEST_USER}&category=TOKEN_6").json()["items"]
        assert any(it["isToken"] and it["id"].startswith("p_char_") for it in tok6)

        u = client.post("/account/syncData", headers=HEADERS, json={}).json()["user"]
        assert "4152" in u["troop"]["chars"]
        assert u["troop"]["chars"]["4152"]["evolvePhase"] == 2
        assert u["troop"]["chars"]["4152"]["level"] == 60
        assert u["troop"]["chars"]["4152"]["potentialRank"] == 2
        assert u["troop"]["chars"]["2"]["evolvePhase"] == 2
        assert "char_1001_amiya2" in u["troop"]["chars"]["2"]["tmpl"]

        # Give skin + filter owned/rarity
        skins_res = client.get(f"/admin/catalog/skins?uid={TEST_USER}&q=char_103_angel&rarity=6").json()
        skins = skins_res["skins"]
        assert len(skins) > 0 and len(skins_res["groups"]) > 0
        sid = skins[0]["skinId"]
        assert client.post(f"/admin/user/{TEST_USER}/give_skins", json={"skinIds": [sid]}).status_code == 200
        owned_only = client.get(f"/admin/catalog/skins?uid={TEST_USER}&owned_filter=owned").json()["skins"]
        assert any(s["skinId"] == sid for s in owned_only)
        u2 = client.post("/account/syncData", headers=HEADERS, json={}).json()["user"]
        assert sid in u2["skin"]["characterSkins"]

        # Gacha history endpoint with poolName
        assert client.post("/gacha/advancedGacha", headers=HEADERS, json={"poolId": "SINGLE_80_0_1", "useTkt": 0}).json()["result"] == 0
        gh = client.get(f"/admin/user/{TEST_USER}/gacha_history").json()
        assert gh["summary"]["total"] == 2
        assert gh["summary"]["poolMap"]["SINGLE_80_0_1"] == "惊奇幻想夜"
        assert gh["records"][0]["poolName"] == "惊奇幻想夜"


def test_admin_world_pools_activities_and_faketime():
    from openbachelors.const.filepath import GACHA_DATA
    from openbachelors.util.const_json_loader import LazyLoadedConstJson, const_json_loader
    from openbachelors.util.faketime import get_faketime, set_faketime

    orig_ft = get_faketime()
    gd_path = Path(GACHA_DATA)
    orig_gd_text = gd_path.read_text(encoding="utf-8")

    try:
        with TestClient(app) as client:
            ws = client.get("/admin/world/status").json()
            assert "activePools" in ws and "activeActivities" in ws

            pools_res = client.get("/admin/catalog/pools").json()
            assert len(pools_res["pools"]) > 100
            assert "2026" in pools_res["years"] or len(pools_res["years"]) > 0

            acts_res = client.get("/admin/catalog/activities").json()
            assert len(acts_res["activities"]) > 20

            ver_res = client.get("/admin/catalog/versions").json()
            assert len(ver_res["versions"]) > 30
            assert any("pools" in v and "cleanTs" in v for v in ver_res["versions"])

            # Jump faketime to LIMITED_79_0_1 (将雪投火) and verify 300-pull counter & CHECKIN_ONLY
            r_ft = client.post("/admin/world/faketime", json={"faketime": 1793487600 + 2 * 86400})
            assert r_ft.status_code == 200
            assert any(p["poolId"] == "LIMITED_79_0_1" for p in r_ft.json()["activePools"])

            client.post("/account/syncData", headers=HEADERS, json={})
            r_lim = client.post("/gacha/advancedGacha", headers=HEADERS, json={"poolId": "LIMITED_79_0_1", "useTkt": 0})
            assert r_lim.status_code == 200 and r_lim.json()["result"] == 0
            u_lim = client.post("/account/syncData", headers=HEADERS, json={}).json()["user"]
            assert u_lim["gacha"]["limit"]["LIMITED_79_0_1"]["poolCnt"] >= 1

            # Verify active CHECKIN_ONLY activity claim if any active at that timestamp
            co_map = u_lim["activity"].get("CHECKIN_ONLY", {})
            if co_map:
                aid = next(iter(co_map))
                r_ci = client.post("/activity/getActivityCheckInReward", headers=HEADERS, json={"activityId": aid, "index": 0})
                assert r_ci.status_code == 200 and len(r_ci.json()["items"]) > 0

            # Hot-update pool UP
            r_up = client.post(
                "/admin/world/pool_up",
                json={"poolId": "SINGLE_80_0_1", "up6": ["char_103_angel"], "up6Percent": 0.7, "up5": ["char_102_texas"], "up5Percent": 0.5},
            )
            assert r_up.status_code == 200
            assert r_up.json()["entry"]["TIER_6"]["char_id_lst"] == ["char_103_angel"]
    finally:
        set_faketime(orig_ft)
        gd_path.write_text(orig_gd_text, encoding="utf-8")
        const_json_loader.const_json_dict[GACHA_DATA] = LazyLoadedConstJson(GACHA_DATA)
