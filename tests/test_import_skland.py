"""Unit tests for the Skland official account importer."""

import json
import shutil
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

_REPO_ROOT = Path(__file__).resolve().parents[1]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from openbachelors.app import app
from openbachelors.const.filepath import MULTI_USER_SAV_DIRPATH
from tools.import_skland import import_skland_to_delta

TEST_USER = "__pytest_skland_import_user__"
HEADERS = {"secret": TEST_USER}


@pytest.fixture(autouse=True)
def clean_test_user():
    user_dir = Path(MULTI_USER_SAV_DIRPATH) / TEST_USER
    if user_dir.exists():
        shutil.rmtree(user_dir)
    yield
    if user_dir.exists():
        shutil.rmtree(user_dir)


def test_import_skland_synthetic_roundtrip():
    pi = {
        "status": {
            "name": "测试博士#1234",
            "level": 120,
            "registerTs": 1584000000,
            "mainStageProgress": "",
            "secretary": {"charId": "char_103_angel", "skinId": "char_103_angel#2"},
            "avatar": {"type": "ICON", "id": "avatar_def_01"},
        },
        "chars": [
            {
                "charId": "char_002_amiya",
                "skinId": "char_002_amiya#2",
                "level": 80,
                "evolvePhase": 2,
                "potentialRank": 5,
                "mainSkillLvl": 7,
                "skills": [{"id": "skchr_amiya_3", "specializeLevel": 3}],
                "equip": [{"id": "uniequip_001_amiya", "level": 1, "locked": False}],
                "favorPercent": 200,
                "defaultSkillId": "skchr_amiya_3",
                "defaultEquipId": "uniequip_001_amiya",
                "gainTime": 1584000000,
            },
            {
                "charId": "char_1001_amiya2",
                "skinId": "char_1001_amiya2#2",
                "level": 80,
                "evolvePhase": 2,
                "potentialRank": 5,
                "mainSkillLvl": 7,
                "skills": [{"id": "skchr_amiya2_2", "specializeLevel": 3}],
                "equip": [],
                "favorPercent": 200,
                "defaultSkillId": "skchr_amiya2_2",
                "gainTime": 1584000000,
            },
            {
                "charId": "char_103_angel",
                "skinId": "char_103_angel#2",
                "level": 90,
                "evolvePhase": 2,
                "potentialRank": 3,
                "mainSkillLvl": 7,
                "skills": [{"id": "skchr_angel_3", "specializeLevel": 3}],
                "equip": [{"id": "uniequip_002_angel", "level": 3, "locked": False}],
                "favorPercent": 200,
                "defaultSkillId": "skchr_angel_3",
                "defaultEquipId": "uniequip_002_angel",
                "gainTime": 1584000100,
            },
        ],
        "skins": [
            {"id": "char_103_angel@wild#1", "ts": 1600000000},
        ],
    }
    cu = {
        "items": [
            {"id": "4001", "count": "123456"},
            {"id": "4006", "count": "999"},
            {"id": "30014", "count": "25"},
        ]
    }

    delta_obj = import_skland_to_delta(
        pi,
        cu,
        android_diamond=18,
        diamond_shard=90,
        lgg_shard=4689,
        hgg_shard=20,
        classic_shard=101,
        rep_coin=15545,
    )

    user_dir = Path(MULTI_USER_SAV_DIRPATH) / TEST_USER
    user_dir.mkdir(parents=True, exist_ok=True)
    (user_dir / "delta.json").write_text(
        json.dumps(delta_obj, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    with TestClient(app) as client:
        r = client.post("/account/syncData", headers=HEADERS, json={})
        assert r.status_code == 200
        u = r.json()["user"]
        assert u["status"]["nickName"] == "测试博士"
        assert u["status"]["nickNumber"] == "1234"
        assert u["status"]["level"] == 120
        assert u["status"]["androidDiamond"] == 18
        assert u["status"]["diamondShard"] == 90
        assert u["status"]["gold"] == 123456
        assert u["status"]["lggShard"] == 4689
        assert u["inventory"]["4006"] == 999
        assert u["inventory"]["30014"] == 25
        assert u["inventory"]["REP_COIN"] == 15545

        chars = u["troop"]["chars"]
        assert set(chars.keys()) == {"2", "103"}
        assert all(c["voiceLan"] == "JP" for c in chars.values())
        assert "char_1001_amiya2" in chars["2"]["tmpl"]
        assert chars["103"]["equip"]["uniequip_002_angel"] == {"hide": 0, "locked": 0, "level": 3}
        for _, eo in chars["103"]["equip"].items():
            assert not (eo["locked"] == 0 and eo["level"] == 0)
        assert set(u["skin"]["characterSkins"].keys()) == {"char_103_angel@wild#1"}
