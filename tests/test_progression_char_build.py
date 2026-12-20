"""Unit tests for Phase 1 character progression endpoints and clean template."""

import shutil
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from openbachelors.app import app
from openbachelors.const.filepath import MULTI_USER_SAV_DIRPATH
from openbachelors.util.player_data import player_data_template

TEST_USER = "__pytest_prog_user__"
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


def test_template_is_low_level_with_test_resources():
    assert len(player_data_template["troop"]["chars"]) == 10
    amiya = player_data_template["troop"]["chars"]["2"]
    assert amiya["level"] == 1
    assert amiya["evolvePhase"] == 0
    assert amiya["potentialRank"] == 0
    assert amiya["mainSkillLvl"] == 1
    assert "tmpl" not in amiya
    assert player_data_template["status"]["gold"] == 5000000
    assert int(player_data_template["inventory"]["2004"]) == 999
    assert int(player_data_template["inventory"]["mod_unlock_token"]) == 200

    # Squad 0 slots must only reference existing chars or None
    for _, slot in player_data_template["troop"]["squads"]["0"]["slots"]:
        if slot is not None:
            assert str(slot["charInstId"]) in player_data_template["troop"]["chars"]


def test_upgrade_evolve_skill_potential_module_and_spec():
    with TestClient(app) as client:
        # 1. Upgrade SilverAsh (char_172_svrash -> instId 172) from Lv1 to Lv50 (E0 max)
        r = client.post(
            "/charBuild/upgradeChar",
            headers=HEADERS,
            json={"charInstId": 172, "expMats": [{"id": "2004", "count": 50}]},
        )
        assert r.status_code == 200
        assert r.json()["result"] == 0
        user = _sync(client)
        assert user["troop"]["chars"]["172"]["level"] == 50
        assert user["status"]["gold"] < 5000000
        assert user["inventory"]["2004"] == 949

        # 2. Evolve E0 -> E1
        r = client.post(
            "/charBuild/evolveChar",
            headers=HEADERS,
            json={"charInstId": 172, "destEvolvePhase": 1},
        )
        assert r.status_code == 200
        assert r.json()["result"] == 0
        user = _sync(client)
        sa = user["troop"]["chars"]["172"]
        assert sa["evolvePhase"] == 1
        assert sa["level"] == 1
        assert sa["skills"][1]["unlock"] == 1

        # 3. Upgrade skill 1 -> 7
        for target_lv in range(2, 8):
            r = client.post(
                "/charBuild/upgradeSkill",
                headers=HEADERS,
                json={"charInstId": 172, "targetLevel": target_lv},
            )
            assert r.status_code == 200
            assert r.json()["result"] == 0
        user = _sync(client)
        assert user["troop"]["chars"]["172"]["mainSkillLvl"] == 7

        # 4. Upgrade E1 Lv1 -> Lv80, then Evolve E1 -> E2
        r = client.post(
            "/charBuild/upgradeChar",
            headers=HEADERS,
            json={"charInstId": 172, "expMats": [{"id": "2004", "count": 300}]},
        )
        assert r.status_code == 200
        assert r.json()["result"] == 0

        r = client.post(
            "/charBuild/evolveChar",
            headers=HEADERS,
            json={"charInstId": 172, "destEvolvePhase": 2},
        )
        assert r.status_code == 200
        assert r.json()["result"] == 0
        user = _sync(client)
        sa = user["troop"]["chars"]["172"]
        assert sa["evolvePhase"] == 2
        assert sa["level"] == 1
        assert sa["skills"][2]["unlock"] == 1
        init_eq = next(eid for eid in sa["equip"].keys() if eid.startswith("uniequip_001_"))
        adv_eq = next(eid for eid in sa["equip"].keys() if not eid.startswith("uniequip_001_"))
        assert sa["equip"][init_eq]["locked"] == 0
        assert sa["equip"][init_eq]["level"] == 1
        assert sa["equip"][adv_eq]["locked"] == 1
        assert sa["equip"][adv_eq]["level"] == 0
        assert sa["currentEquip"] == init_eq

        # 5. Boost potential 0 -> 1 using p_char_172_svrash
        r = client.post(
            "/charBuild/boostPotential",
            headers=HEADERS,
            json={"charInstId": 172, "targetRank": 1, "itemId": "p_char_172_svrash"},
        )
        assert r.status_code == 200
        assert r.json()["result"] == 1
        user = _sync(client)
        assert user["troop"]["chars"]["172"]["potentialRank"] == 1
        assert user["inventory"]["p_char_172_svrash"] == 5

        # 6. Unlock & upgrade module (requires E2 Lv60 for 6-star)
        r = client.post(
            "/charBuild/upgradeChar",
            headers=HEADERS,
            json={"charInstId": 172, "expMats": [{"id": "2004", "count": 300}]},
        )
        assert r.status_code == 200
        assert r.json()["result"] == 0

        equip_id = next(
            eid for eid in sa["equip"].keys() if not eid.startswith("uniequip_001_")
        )
        r = client.post(
            "/charBuild/unlockEquipment",
            headers=HEADERS,
            json={"charInstId": 172, "equipId": equip_id},
        )
        assert r.status_code == 200
        assert r.json()["result"] == 0

        for lv in (2, 3):
            r = client.post(
                "/charBuild/upgradeEquipment",
                headers=HEADERS,
                json={"charInstId": 172, "equipId": equip_id, "targetLevel": lv},
            )
            assert r.status_code == 200
            assert r.json()["result"] == 0

        user = _sync(client)
        assert user["troop"]["chars"]["172"]["equip"][equip_id]["locked"] == 0
        assert user["troop"]["chars"]["172"]["equip"][equip_id]["level"] == 3
        assert user["troop"]["chars"]["172"]["currentEquip"] == equip_id

        # 7. Assign to TRAINING room (slot_13) & upgradeSpecialization
        r = client.post(
            "/building/assignChar",
            headers=HEADERS,
            json={"roomSlotId": "slot_13", "charInstIdList": [2, 172]},
        )
        assert r.status_code == 200
        user = _sync(client)
        assert user["building"]["rooms"]["TRAINING"]["slot_13"]["trainer"]["charInstId"] == 2
        assert user["building"]["rooms"]["TRAINING"]["slot_13"]["trainee"]["charInstId"] == 172

        r = client.post(
            "/building/upgradeSpecialization",
            headers=HEADERS,
            json={"roomSlotId": "slot_13", "skillIndex": 2},
        )
        assert r.status_code == 200
        user = _sync(client)
        assert user["troop"]["chars"]["172"]["skills"][2]["specializeLevel"] == 1


def test_amiya_unlocks_class_change_on_e2():
    with TestClient(app) as client:
        # E0 -> Lv50 -> E1 -> Lv70 -> E2
        client.post("/charBuild/upgradeChar", headers=HEADERS, json={"charInstId": 2, "expMats": [{"id": "2004", "count": 50}]})
        r = client.post("/charBuild/evolveChar", headers=HEADERS, json={"charInstId": 2, "destEvolvePhase": 1})
        assert r.json()["result"] == 0
        client.post("/charBuild/upgradeChar", headers=HEADERS, json={"charInstId": 2, "expMats": [{"id": "2004", "count": 200}]})
        r = client.post("/charBuild/evolveChar", headers=HEADERS, json={"charInstId": 2, "destEvolvePhase": 2})
        assert r.json()["result"] == 0
        user = _sync(client)
        amiya = user["troop"]["chars"]["2"]
        assert amiya["evolvePhase"] == 2
        assert len(amiya["tmpl"]) >= 2


def test_insufficient_material_rejected():
    with TestClient(app) as client:
        # Request 9999 exp cards (only 999 in inventory)
        r = client.post(
            "/charBuild/upgradeChar",
            headers=HEADERS,
            json={"charInstId": 172, "expMats": [{"id": "2004", "count": 9999}]},
        )
        assert r.status_code == 200
        assert r.json()["result"] == 1
        user = _sync(client)
        assert user["troop"]["chars"]["172"]["level"] == 1
        assert user["inventory"]["2004"] == 999
