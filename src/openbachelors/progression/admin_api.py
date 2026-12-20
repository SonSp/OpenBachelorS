"""Loopback-only GM admin API for ArkTools."""

from __future__ import annotations

import csv
import json
import os
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Request

from ..const.filepath import (
    ACTIVITY_TABLE,
    CHAR_PATCH_TABLE,
    CHARACTER_TABLE,
    GACHA_DATA,
    GACHA_TABLE,
    GAMEDATA_CONST,
    ITEM_TABLE,
    MULTI_USER_SAV_DIRPATH,
    SKIN_TABLE,
    UNIEQUIP_TABLE,
)
from ..util.const_json_loader import LazyLoadedConstJson, const_json_loader
from ..util.faketime import faketime, get_faketime, set_faketime
from ..util.helper import get_char_num_id
from ..util.player_data import PlayerData
from .gacha_service import grant_gacha_character

router = APIRouter()

_LOOPBACK_HOSTS = {"127.0.0.1", "::1", "localhost", "testclient"}
_SKILL_TABLE_PATH = Path(__file__).resolve().parents[3] / "res" / "excel" / "skill_table.json"
_SKILL_NAMES_CACHE: dict[str, str] | None = None

_RARITY_STR_TO_NUM = {
    "TIER_1": 1,
    "TIER_2": 2,
    "TIER_3": 3,
    "TIER_4": 4,
    "TIER_5": 5,
    "TIER_6": 6,
}

_STATUS_CURRENCY_FIELDS = {
    "androidDiamond",
    "diamondShard",
    "gold",
    "lggShard",
    "hggShard",
    "classicShard",
    "gachaTicket",
    "tenGachaTicket",
    "classicGachaTicket",
    "classicTenGachaTicket",
    "recruitLicense",
    "instantFinishTicket",
    "ap",
    "level",
}

_INV_CURRENCY_IDS = {"4006", "REP_COIN", "EPGS_COIN"}


def _get_skill_names() -> dict[str, str]:
    global _SKILL_NAMES_CACHE
    if _SKILL_NAMES_CACHE is None:
        if _SKILL_TABLE_PATH.is_file():
            raw = json.loads(_SKILL_TABLE_PATH.read_text(encoding="utf-8"))
            _SKILL_NAMES_CACHE = {
                sid: (s.get("levels", [{}])[0].get("name") or sid)
                for sid, s in raw.items()
            }
        else:
            _SKILL_NAMES_CACHE = {}
    return _SKILL_NAMES_CACHE


def _get_pool_name_map() -> dict[str, str]:
    gt = const_json_loader[GACHA_TABLE]
    pmap: dict[str, str] = {}
    for key in ("gachaPoolClient", "newbeeGachaPoolClient"):
        if key in gt:
            for _, p in gt[key]:
                pmap[str(p["gachaPoolId"])] = str(p["gachaPoolName"])
    return pmap


def _require_loopback(request: Request) -> None:
    host = request.client.host if request.client else ""
    if host not in _LOOPBACK_HOSTS:
        raise HTTPException(status_code=403, detail="Admin API restricted to loopback")


def _validate_uid(uid: str) -> str:
    if not uid or "/" in uid or "\\" in uid or ".." in uid or uid.endswith(".bak") or uid == "_backups":
        raise HTTPException(status_code=400, detail="Invalid uid")
    return uid


def _read_gacha_jsonl(uid: str) -> list[dict]:
    hist_path = Path(MULTI_USER_SAV_DIRPATH) / uid / "gacha_history.jsonl"
    if not hist_path.is_file():
        return []
    records = []
    for line in hist_path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            records.append(json.loads(line))
    return records


@router.get("/admin/users", dependencies=[Depends(_require_loopback)])
async def admin_list_users():
    base = Path(MULTI_USER_SAV_DIRPATH)
    if not base.is_dir():
        return {"users": []}
    users = []
    for p in sorted(base.iterdir()):
        if not p.is_dir():
            continue
        name = p.name
        if name.endswith(".bak") or name.startswith("_") or name.startswith("__pytest_"):
            continue
        if (p / "delta.json").is_file():
            users.append(name)
    return {"users": users}


@router.get("/admin/user/{uid}/overview", dependencies=[Depends(_require_loopback)])
async def admin_user_overview(uid: str):
    _validate_uid(uid)
    pd = await PlayerData.create(player_id=uid)
    st = pd["status"]
    inv = pd["inventory"]
    records = _read_gacha_jsonl(uid)
    six_cnt = sum(1 for r in records if r.get("rarity") == "TIER_6")
    return {
        "uid": uid,
        "status": {
            "nickName": str(st["nickName"]),
            "nickNumber": str(st["nickNumber"]),
            "inGameUid": str(st["uid"]) if "uid" in st else "1",
            "level": int(st["level"]),
            "ap": int(st["ap"]),
            "maxAp": int(st["maxAp"]),
            "secretary": str(st["secretary"]),
            "secretarySkinId": str(st["secretarySkinId"]),
            "androidDiamond": int(st["androidDiamond"]),
            "diamondShard": int(st["diamondShard"]),
            "gold": int(st["gold"]),
            "lggShard": int(st["lggShard"]),
            "hggShard": int(st["hggShard"]),
            "classicShard": int(st["classicShard"]),
            "gachaTicket": int(st["gachaTicket"]),
            "tenGachaTicket": int(st["tenGachaTicket"]),
            "classicGachaTicket": int(st["classicGachaTicket"]),
            "classicTenGachaTicket": int(st["classicTenGachaTicket"]),
            "recruitLicense": int(st["recruitLicense"]),
            "instantFinishTicket": int(st["instantFinishTicket"]),
            "4006": int(inv["4006"]) if "4006" in inv else 0,
            "REP_COIN": int(inv["REP_COIN"]) if "REP_COIN" in inv else 0,
            "EPGS_COIN": int(inv["EPGS_COIN"]) if "EPGS_COIN" in inv else 0,
        },
        "counts": {
            "chars": len(pd["troop"]["chars"]),
            "skins": len(pd["skin"]["characterSkins"]),
            "stages": len(pd["dungeon"]["stages"]),
            "gachaTotal": len(records),
            "gachaSix": six_cnt,
        },
    }


@router.post("/admin/user/{uid}/currencies", dependencies=[Depends(_require_loopback)])
async def admin_update_currencies(uid: str, request: Request):
    _validate_uid(uid)
    req = await request.json()
    mode = req.get("mode", "set")
    values = req.get("values", {})
    pd = await PlayerData.create(player_id=uid)
    st = pd["status"]
    inv = pd["inventory"]

    for field, raw_val in values.items():
        val = int(raw_val)
        if field in _STATUS_CURRENCY_FIELDS:
            cur = int(st[field])
            new_val = max(0, cur + val if mode == "add" else val)
            if field == "level":
                new_val = max(1, min(120, new_val))
            st[field] = new_val
        elif field in _INV_CURRENCY_IDS:
            cur = int(inv[field]) if field in inv else 0
            new_val = max(0, cur + val if mode == "add" else val)
            if new_val <= 0:
                if field in inv:
                    del inv[field]
            else:
                inv[field] = new_val

    await pd.save()
    return {"result": 0}


_CORE_CURRENCY_IDS = {
    "4001", "4002", "4003", "4004", "4005", "4006",
    "7001", "7002", "7003", "7004",
    "classic_gacha", "classic_gacha_10",
    "REP_COIN", "EPGS_COIN",
}

_STATUS_ITEM_MAP = {
    "4001": "gold",
    "4002": "androidDiamond",
    "4003": "diamondShard",
    "4004": "hggShard",
    "4005": "lggShard",
    "7001": "recruitLicense",
    "7002": "instantFinishTicket",
    "7003": "gachaTicket",
    "7004": "tenGachaTicket",
    "classic_gacha": "classicGachaTicket",
    "classic_gacha_10": "classicTenGachaTicket",
}


def _is_core_upgrade_material(iid: str, itype: str) -> bool:
    if itype != "MATERIAL":
        return False
    if iid in ("mod_unlock_token", "mod_update_token_1", "mod_update_token_2"):
        return True
    if iid.isdigit() and len(iid) in (4, 5):
        if iid in ("3003", "3401"):
            return True
        if iid.startswith(("330", "300", "301", "310", "311", "320", "321", "322", "323", "324", "325", "326", "327", "328", "329")):
            return True
    return False


@router.get("/admin/catalog/items", dependencies=[Depends(_require_loopback)])
async def admin_catalog_items(uid: str, q: str = "", category: str = ""):
    _validate_uid(uid)
    pd = await PlayerData.create(player_id=uid)
    inv = pd["inventory"]
    st = pd["status"]
    item_table = const_json_loader[ITEM_TABLE]
    ct = const_json_loader[CHARACTER_TABLE]
    q_low = q.strip().lower()
    cat_up = category.strip().upper()

    is_token_cat = cat_up.startswith("TOKEN_")
    results = []
    for iid, meta in item_table["items"]:
        itype = str(meta["itemType"])
        is_token = iid.startswith("p_char_")
        group_prio = 2
        if is_token_cat:
            if not is_token:
                continue
            cid = iid[2:]
            t_rar = _RARITY_STR_TO_NUM.get(str(ct[cid]["rarity"]), 0) if cid in ct else 0
            if cat_up == "TOKEN_1_3" and not (1 <= t_rar <= 3):
                continue
            if cat_up == "TOKEN_4" and t_rar != 4:
                continue
            if cat_up == "TOKEN_5" and t_rar != 5:
                continue
            if cat_up == "TOKEN_6" and t_rar != 6:
                continue
        else:
            if is_token or iid.startswith("classic_p_char_") or "token" in iid.lower() and iid not in ("mod_unlock_token", "mod_update_token_1", "mod_update_token_2"):
                continue
            if cat_up == "MATERIAL":
                if not _is_core_upgrade_material(iid, itype):
                    continue
            elif cat_up == "CARD_EXP":
                if itype != "CARD_EXP":
                    continue
            elif cat_up == "VOUCHER_PICK":
                if itype != "VOUCHER_PICK":
                    continue
            elif cat_up == "AP_SUPPLY":
                if itype != "AP_SUPPLY":
                    continue
            elif cat_up:
                if itype != cat_up:
                    continue
            else:
                if iid in _CORE_CURRENCY_IDS:
                    group_prio = 0
                elif itype == "CARD_EXP":
                    group_prio = 1
                elif _is_core_upgrade_material(iid, itype):
                    group_prio = 2
                else:
                    continue

        name = str(meta["name"])
        if q_low and q_low not in name.lower() and q_low not in iid.lower():
            continue

        if iid in _STATUS_ITEM_MAP:
            owned = int(st[_STATUS_ITEM_MAP[iid]])
        else:
            owned = int(inv[iid]) if iid in inv else 0

        icon_id = str(meta["iconId"]) if "iconId" in meta and meta["iconId"] else iid
        sort_id = int(meta["sortId"]) if "sortId" in meta else 999999
        results.append(
            {
                "id": iid,
                "iconId": icon_id,
                "name": name,
                "itemType": itype,
                "rarity": str(meta["rarity"]),
                "owned": owned,
                "isToken": is_token,
                "_prio": group_prio,
                "_sort": sort_id,
            }
        )

    results.sort(key=lambda x: (x["_prio"], x["_sort"], x["id"]))
    for r in results:
        r.pop("_prio", None)
        r.pop("_sort", None)
    return {"items": results[:350]}


@router.post("/admin/user/{uid}/give_items", dependencies=[Depends(_require_loopback)])
async def admin_give_items(uid: str, request: Request):
    _validate_uid(uid)
    req = await request.json()
    items = req.get("items", [])
    pd = await PlayerData.create(player_id=uid)
    st = pd["status"]
    inv = pd["inventory"]

    granted = 0
    for entry in items:
        iid = str(entry.get("id", ""))
        cnt = int(entry.get("count", 0))
        if not iid or cnt <= 0:
            continue
        if iid in _STATUS_ITEM_MAP:
            sk = _STATUS_ITEM_MAP[iid]
            st[sk] = int(st[sk]) + cnt
        else:
            cur = int(inv[iid]) if iid in inv else 0
            inv[iid] = cur + cnt
        granted += 1

    await pd.save()
    return {"result": 0, "granted": granted}


@router.get("/admin/catalog/chars", dependencies=[Depends(_require_loopback)])
async def admin_catalog_chars(
    uid: str,
    q: str = "",
    rarity: int = 0,
    profession: str = "",
    unowned_only: int = 0,
):
    _validate_uid(uid)
    pd = await PlayerData.create(player_id=uid)
    owned_chars = pd["troop"]["chars"]
    ct = const_json_loader[CHARACTER_TABLE]
    q_low = q.strip().lower()
    prof_up = profession.strip().upper()

    results = []
    for cid, meta in ct:
        if not cid.startswith("char_"):
            continue
        prof = str(meta["profession"])
        if prof in ("TOKEN", "TRAP"):
            continue
        r_num = _RARITY_STR_TO_NUM.get(str(meta["rarity"]), 1)
        if rarity and r_num != rarity:
            continue
        if prof_up and prof != prof_up:
            continue

        inst_key = str(get_char_num_id(cid))
        owned = inst_key in owned_chars
        if unowned_only and owned:
            continue

        name = str(meta["name"])
        appellation = str(meta["appellation"])
        if q_low and q_low not in name.lower() and q_low not in appellation.lower() and q_low not in cid.lower():
            continue

        c_save = owned_chars[inst_key] if owned else None
        results.append(
            {
                "charId": cid,
                "name": name,
                "appellation": appellation,
                "rarity": r_num,
                "profession": prof,
                "owned": owned,
                "evolvePhase": int(c_save["evolvePhase"]) if c_save else 0,
                "level": int(c_save["level"]) if c_save else 0,
                "potentialRank": int(c_save["potentialRank"]) if c_save else 0,
            }
        )

    results.sort(key=lambda x: (-x["rarity"], -x["evolvePhase"], -x["level"], x["charId"]))
    return {"chars": results}


def _get_active_node(char_obj):
    if "currentTmpl" in char_obj and char_obj["currentTmpl"] is not None:
        return char_obj["tmpl"][str(char_obj["currentTmpl"])]
    return char_obj


@router.get("/admin/user/{uid}/char/{char_id}", dependencies=[Depends(_require_loopback)])
async def admin_get_char_detail(uid: str, char_id: str):
    _validate_uid(uid)
    ct = const_json_loader[CHARACTER_TABLE]
    if char_id not in ct:
        raise HTTPException(status_code=404, detail="Unknown charId")
    char_meta = ct[char_id]
    gamedata_const = const_json_loader[GAMEDATA_CONST]
    uniequip_table = const_json_loader[UNIEQUIP_TABLE]
    skill_names = _get_skill_names()

    r_idx = _RARITY_STR_TO_NUM.get(str(char_meta["rarity"]), 1) - 1
    max_phase = len(char_meta["phases"]) - 1
    max_levels_by_phase = [int(gamedata_const["maxLevel"][r_idx][p]) for p in range(max_phase + 1)]
    max_pot = int(char_meta["maxPotentialLevel"])

    pd = await PlayerData.create(player_id=uid)
    inst_key = str(get_char_num_id(char_id))
    if inst_key not in pd["troop"]["chars"]:
        return {
            "owned": False,
            "charId": char_id,
            "name": str(char_meta["name"]),
            "rarity": r_idx + 1,
            "maxPhase": max_phase,
            "maxLevelsByPhase": max_levels_by_phase,
            "maxPotentialLevel": max_pot,
        }

    c_obj = pd["troop"]["chars"][inst_key]
    node = _get_active_node(c_obj)
    skills = []
    for _, sk in node["skills"]:
        sid = str(sk["skillId"])
        skills.append(
            {
                "skillId": sid,
                "name": skill_names.get(sid, sid),
                "unlock": int(sk["unlock"]),
                "specializeLevel": int(sk["specializeLevel"]),
            }
        )

    equips = []
    eq_dict = uniequip_table["equipDict"]
    for eid, eo in node["equip"]:
        eq_name = str(eq_dict[eid]["uniEquipName"]) if eid in eq_dict else eid
        equips.append(
            {
                "id": eid,
                "name": eq_name,
                "locked": int(eo["locked"]),
                "level": int(eo["level"]),
                "isDefault": eid.startswith("uniequip_001_"),
            }
        )

    return {
        "owned": True,
        "charId": char_id,
        "instId": int(inst_key),
        "name": str(char_meta["name"]),
        "rarity": r_idx + 1,
        "evolvePhase": int(c_obj["evolvePhase"]),
        "maxPhase": max_phase,
        "level": int(c_obj["level"]),
        "maxLevelsByPhase": max_levels_by_phase,
        "potentialRank": int(c_obj["potentialRank"]),
        "maxPotentialLevel": max_pot,
        "mainSkillLvl": int(c_obj["mainSkillLvl"]),
        "favorPoint": int(c_obj["favorPoint"]),
        "skills": skills,
        "equips": equips,
    }


@router.post("/admin/user/{uid}/edit_char", dependencies=[Depends(_require_loopback)])
async def admin_edit_char(uid: str, request: Request):
    _validate_uid(uid)
    req = await request.json()
    char_id = str(req.get("charId", ""))
    ct = const_json_loader[CHARACTER_TABLE]
    if char_id not in ct:
        raise HTTPException(status_code=404, detail="Unknown charId")

    pd = await PlayerData.create(player_id=uid)
    inst_key = str(get_char_num_id(char_id))
    if inst_key not in pd["troop"]["chars"]:
        raise HTTPException(status_code=400, detail="Character not owned")

    char_meta = ct[char_id]
    gamedata_const = const_json_loader[GAMEDATA_CONST]
    r_idx = _RARITY_STR_TO_NUM.get(str(char_meta["rarity"]), 1) - 1
    max_phase = len(char_meta["phases"]) - 1

    c_obj = pd["troop"]["chars"][inst_key]
    new_phase = max(0, min(max_phase, int(req.get("evolvePhase", c_obj["evolvePhase"]))))
    max_lv = int(gamedata_const["maxLevel"][r_idx][new_phase])
    new_lv = max(1, min(max_lv, int(req.get("level", c_obj["level"]))))
    new_pot = max(0, min(int(char_meta["maxPotentialLevel"]), int(req.get("potentialRank", c_obj["potentialRank"]))))
    new_msl = max(1, min(7, int(req.get("mainSkillLvl", c_obj["mainSkillLvl"]))))

    c_obj["evolvePhase"] = new_phase
    c_obj["level"] = new_lv
    c_obj["exp"] = 0
    c_obj["potentialRank"] = new_pot
    c_obj["mainSkillLvl"] = new_msl
    if "favorPoint" in req:
        c_obj["favorPoint"] = max(0, min(25570, int(req["favorPoint"])))

    node = _get_active_node(c_obj)
    spec_req = {str(s["skillId"]): max(0, min(3, int(s["specializeLevel"]))) for s in req.get("skills", []) if "skillId" in s}
    skills_list = node["skills"].copy() if hasattr(node["skills"], "copy") else list(node["skills"])
    for idx, sk in enumerate(skills_list):
        sk["unlock"] = 1 if idx <= new_phase else 0
        sid = str(sk["skillId"])
        if sid in spec_req:
            sk["specializeLevel"] = spec_req[sid] if new_phase >= 2 else 0
    node["skills"] = skills_list

    eq_req = req.get("equip", {})
    for eid, eo in node["equip"]:
        if eid in eq_req:
            lv = max(0, min(3, int(eq_req[eid])))
            if lv == 0:
                eo["locked"] = 1
                eo["level"] = 0
            else:
                eo["locked"] = 0
                eo["level"] = lv
        elif new_phase >= 2 and eid.startswith("uniequip_001_") and int(eo["locked"]) == 1:
            eo["locked"] = 0
            eo["level"] = 1

    await pd.save()
    return {"result": 0}


def _max_char_node_equip_and_skills(node, max_phase: int, unlock_all_mod: bool = True) -> None:
    skills_list = node["skills"].copy() if hasattr(node["skills"], "copy") else list(node["skills"])
    for idx, sk in enumerate(skills_list):
        if idx <= max_phase:
            sk["unlock"] = 1
            if max_phase >= 2:
                sk["specializeLevel"] = 3
    node["skills"] = skills_list

    if max_phase >= 2 and "equip" in node:
        init_eq = None
        for eid, eq_obj in node["equip"]:
            if eid.startswith("uniequip_001_"):
                eq_obj["locked"] = 0
                eq_obj["level"] = 1
                if init_eq is None:
                    init_eq = eid
            elif unlock_all_mod:
                eq_obj["locked"] = 0
                eq_obj["level"] = 3
                init_eq = eid
        if init_eq is not None and node["currentEquip"] is None:
            node["currentEquip"] = init_eq


@router.post("/admin/user/{uid}/give_char", dependencies=[Depends(_require_loopback)])
async def admin_give_char(uid: str, request: Request):
    _validate_uid(uid)
    req = await request.json()
    char_id = str(req.get("charId", ""))
    mode = str(req.get("mode", "lv1"))

    ct = const_json_loader[CHARACTER_TABLE]
    if char_id not in ct:
        raise HTTPException(status_code=404, detail="Unknown charId")

    pd = await PlayerData.create(player_id=uid)
    inst_key = str(get_char_num_id(char_id))
    if inst_key not in pd["troop"]["chars"] or mode == "lv1":
        grant_gacha_character(pd, char_id)

    if mode == "e2_max":
        char_meta = ct[char_id]
        gamedata_const = const_json_loader[GAMEDATA_CONST]
        skin_table = const_json_loader[SKIN_TABLE]
        char_obj = pd["troop"]["chars"][inst_key]

        r_idx = _RARITY_STR_TO_NUM.get(str(char_meta["rarity"]), 1) - 1
        max_phase = len(char_meta["phases"]) - 1
        max_lv = int(gamedata_const["maxLevel"][r_idx][max_phase])

        char_obj["potentialRank"] = int(char_meta["maxPotentialLevel"])
        char_obj["evolvePhase"] = max_phase
        char_obj["level"] = max_lv
        char_obj["exp"] = 0
        char_obj["mainSkillLvl"] = 7 if max_phase >= 1 else 4

        if max_phase >= 2 and char_id in skin_table["buildinEvolveMap"]:
            em = skin_table["buildinEvolveMap"][char_id]
            if "2" in em:
                e2_skin = str(em["2"])
                if "tmpl" in char_obj:
                    char_obj["tmpl"][char_id]["skinId"] = e2_skin
                else:
                    char_obj["skin"] = e2_skin

        char_patch_table = const_json_loader[CHAR_PATCH_TABLE]
        uniequip_table = const_json_loader[UNIEQUIP_TABLE]
        if max_phase >= 2 and char_id in char_patch_table["infos"] and "tmpl" not in char_obj:
            _max_char_node_equip_and_skills(char_obj, max_phase)
            char_obj["currentTmpl"] = char_id
            char_obj["tmpl"] = {
                char_id: {
                    "skinId": char_obj["skin"],
                    "defaultSkillIndex": char_obj["defaultSkillIndex"],
                    "skills": char_obj["skills"].copy() if hasattr(char_obj["skills"], "copy") else list(char_obj["skills"]),
                    "currentEquip": char_obj["currentEquip"],
                    "equip": char_obj["equip"].copy() if hasattr(char_obj["equip"], "copy") else dict(char_obj["equip"]),
                }
            }
            char_obj["skin"] = None
            char_obj["defaultSkillIndex"] = -1
            char_obj["skills"] = []
            char_obj["currentEquip"] = None
            char_obj["equip"] = {}
            for _, tmpl_id in char_patch_table["infos"][char_id]["tmplIds"]:
                if tmpl_id in char_obj["tmpl"]:
                    continue
                tmpl_skin = str(skin_table["buildinPatchMap"][char_id][tmpl_id])
                tmpl_skills = [
                    {
                        "skillId": s_obj["skillId"],
                        "unlock": 1,
                        "state": 0,
                        "specializeLevel": 3,
                        "completeUpgradeTime": -1,
                    }
                    for _, s_obj in char_patch_table["patchChars"][tmpl_id]["skills"]
                ]
                tmpl_equip = {}
                init_tmpl_eq = None
                if tmpl_id in uniequip_table["charEquip"]:
                    for _, eid in uniequip_table["charEquip"][tmpl_id]:
                        if eid.startswith("uniequip_001_"):
                            tmpl_equip[eid] = {"hide": 0, "locked": 0, "level": 1}
                            if init_tmpl_eq is None:
                                init_tmpl_eq = eid
                        else:
                            tmpl_equip[eid] = {"hide": 0, "locked": 0, "level": 3}
                            init_tmpl_eq = eid
                char_obj["tmpl"][tmpl_id] = {
                    "skinId": tmpl_skin,
                    "defaultSkillIndex": 0 if tmpl_skills else -1,
                    "skills": tmpl_skills,
                    "currentEquip": init_tmpl_eq,
                    "equip": tmpl_equip,
                }
        elif "tmpl" in char_obj:
            for _, tmpl_node in char_obj["tmpl"]:
                _max_char_node_equip_and_skills(tmpl_node, max_phase)
        else:
            _max_char_node_equip_and_skills(char_obj, max_phase)

    await pd.save()
    return {"result": 0}


@router.get("/admin/catalog/skins", dependencies=[Depends(_require_loopback)])
async def admin_catalog_skins(
    uid: str,
    q: str = "",
    owned_filter: str = "all",
    rarity: int = 0,
    group: str = "",
):
    _validate_uid(uid)
    pd = await PlayerData.create(player_id=uid)
    owned_skins = pd["skin"]["characterSkins"]
    skin_table = const_json_loader[SKIN_TABLE]
    ct = const_json_loader[CHARACTER_TABLE]
    q_low = q.strip().lower()
    grp_filter = group.strip()

    groups_set: set[str] = set()
    results = []
    for sid, meta in skin_table["charSkins"]:
        if sid.endswith("#1") or sid.endswith("#2") or sid.endswith("#1+"):
            continue
        cid = str(meta["charId"])
        cname = str(ct[cid]["name"]) if cid in ct else cid
        c_rar = _RARITY_STR_TO_NUM.get(str(ct[cid]["rarity"]), 1) if cid in ct else 1
        disp = meta["displaySkin"]
        sname = str(disp["skinName"]) if "skinName" in disp and disp["skinName"] else sid
        sgroup = str(disp["skinGroupName"]) if "skinGroupName" in disp and disp["skinGroupName"] else ""
        if sgroup:
            groups_set.add(sgroup)

        owned = sid in owned_skins
        if owned_filter == "owned" and not owned:
            continue
        if owned_filter == "unowned" and owned:
            continue
        if rarity and c_rar != rarity:
            continue
        if grp_filter and sgroup != grp_filter:
            continue
        if q_low and q_low not in sname.lower() and q_low not in cname.lower() and q_low not in sid.lower():
            continue
        results.append(
            {
                "skinId": sid,
                "skinName": sname,
                "charId": cid,
                "charName": cname,
                "charRarity": c_rar,
                "skinGroupName": sgroup,
                "owned": owned,
            }
        )

    results.sort(key=lambda x: (-int(x["owned"]), -x["charRarity"], x["charId"], x["skinId"]))
    return {"skins": results, "groups": sorted(groups_set)}


@router.post("/admin/user/{uid}/give_skins", dependencies=[Depends(_require_loopback)])
async def admin_give_skins(uid: str, request: Request):
    _validate_uid(uid)
    req = await request.json()
    unlock_all = bool(req.get("all", False))
    skin_ids = req.get("skinIds", [])
    pd = await PlayerData.create(player_id=uid)
    skin_table = const_json_loader[SKIN_TABLE]
    now = int(time.time())

    if unlock_all:
        targets = [
            sid
            for sid, _ in skin_table["charSkins"]
            if not (sid.endswith("#1") or sid.endswith("#2") or sid.endswith("#1+"))
        ]
    else:
        targets = [str(s) for s in skin_ids if str(s) in skin_table["charSkins"]]

    for sid in targets:
        pd["skin"]["characterSkins"][sid] = 1
        if sid not in pd["skin"]["skinTs"]:
            pd["skin"]["skinTs"][sid] = now

    await pd.save()
    return {"result": 0, "unlocked": len(targets)}


@router.get("/admin/user/{uid}/gacha_history", dependencies=[Depends(_require_loopback)])
async def admin_gacha_history(uid: str, pool: str = "", rarity: str = "", limit: int = 500):
    _validate_uid(uid)
    records = _read_gacha_jsonl(uid)
    ct = const_json_loader[CHARACTER_TABLE]
    pool_name_map = _get_pool_name_map()

    total = len(records)
    six_cnt = sum(1 for r in records if r.get("rarity") == "TIER_6")
    current_pity = 0
    for r in reversed(records):
        if r.get("rarity") == "TIER_6":
            break
        current_pity += 1

    pools = sorted({str(r.get("poolId", "")) for r in records if r.get("poolId")})
    pool_map = {pid: pool_name_map.get(pid, pid) for pid in pools}

    filtered = []
    for r in reversed(records):
        pid = str(r.get("poolId", ""))
        if pool and pid != pool:
            continue
        if rarity and str(r.get("rarity", "")) != rarity:
            continue
        cid = str(r.get("charId", ""))
        filtered.append(
            {
                "ts": int(r.get("ts", 0)),
                "poolId": pid,
                "poolName": pool_name_map.get(pid, pid),
                "charId": cid,
                "charName": str(ct[cid]["name"]) if cid in ct else cid,
                "rarity": str(r.get("rarity", "")),
                "isNew": int(r.get("isNew", 0)),
            }
        )
        if len(filtered) >= max(1, min(limit, 2000)):
            break

    return {
        "summary": {
            "total": total,
            "sixCount": six_cnt,
            "sixRate": round((six_cnt / total * 100), 2) if total else 0.0,
            "currentPity": current_pity,
            "pools": pools,
            "poolMap": pool_map,
        },
        "records": filtered,
    }


_POOL_CSV_ENV = os.environ.get("OPENBACHELORS_POOL_CSV", "").strip()
_ARKDATA_POOL_CSV = Path(_POOL_CSV_ENV) if _POOL_CSV_ENV else (Path("data") / "pool_summary.csv")
_POOL_CSV_CACHE: dict[str, dict] | None = None
_CN_TZ = timezone(timedelta(hours=8))


def _get_pool_csv_map() -> dict[str, dict]:
    global _POOL_CSV_CACHE
    if _POOL_CSV_CACHE is not None:
        return _POOL_CSV_CACHE
    pmap: dict[str, dict] = {}
    if _ARKDATA_POOL_CSV.is_file():
        with _ARKDATA_POOL_CSV.open("r", encoding="utf-8-sig", newline="") as f:
            for row in csv.DictReader(f):
                pid = (row.get("卡池ID") or "").strip()
                if pid:
                    pmap[pid] = {
                        "enName": "" if (row.get("英文名") or "").strip() in ("", "—") else row["英文名"].strip(),
                        "up6Names": "" if (row.get("UP 6★") or "").strip() in ("", "—") else row["UP 6★"].strip(),
                        "up5Names": "" if (row.get("UP 5★") or "").strip() in ("", "—") else row["UP 5★"].strip(),
                    }
    _POOL_CSV_CACHE = pmap
    return pmap


def _build_world_status() -> dict:
    eff_ts = int(faketime())
    ft = get_faketime()
    gt = const_json_loader[GACHA_TABLE]
    active_pools = []
    for _, p in gt["gachaPoolClient"]:
        if int(p["openTime"]) <= eff_ts <= int(p["endTime"]):
            active_pools.append(
                {
                    "poolId": str(p["gachaPoolId"]),
                    "name": str(p["gachaPoolName"]),
                    "ruleType": str(p["gachaRuleType"]),
                }
            )
    at = const_json_loader[ACTIVITY_TABLE]
    active_acts = []
    for aid, a in at["basicInfo"]:
        if int(a["startTime"]) <= eff_ts <= int(a["endTime"]):
            active_acts.append(
                {
                    "id": str(aid),
                    "name": str(a["name"]),
                    "type": str(a["type"]),
                }
            )
    return {
        "faketime": ft,
        "effectiveTs": eff_ts,
        "activePools": active_pools,
        "activeActivities": active_acts,
    }


@router.get("/admin/world/status", dependencies=[Depends(_require_loopback)])
async def admin_world_status():
    return _build_world_status()


@router.post("/admin/world/faketime", dependencies=[Depends(_require_loopback)])
async def admin_set_faketime(request: Request):
    req = await request.json()
    val = int(req.get("faketime", -1))
    set_faketime(val)
    return _build_world_status()


@router.get("/admin/catalog/pools", dependencies=[Depends(_require_loopback)])
async def admin_catalog_pools(q: str = "", year: str = "", rule_type: str = ""):
    eff_ts = int(faketime())
    gt = const_json_loader[GACHA_TABLE]
    gd = const_json_loader[GACHA_DATA]
    ct = const_json_loader[CHARACTER_TABLE]
    csv_map = _get_pool_csv_map()
    up_info = gd["up_char_info"]

    q_low = q.strip().lower()
    yr_filter = year.strip()
    rt_filter = rule_type.strip().upper()

    years_set: set[str] = set()
    rule_types_set: set[str] = set()
    pools = []

    for _, p in gt["gachaPoolClient"]:
        pid = str(p["gachaPoolId"])
        pname = str(p["gachaPoolName"])
        rtype = str(p["gachaRuleType"])
        open_ts = int(p["openTime"])
        end_ts = int(p["endTime"])
        yr = str(datetime.fromtimestamp(open_ts, tz=_CN_TZ).year) if open_ts > 0 else ""
        if yr:
            years_set.add(yr)
        rule_types_set.add(rtype)

        if yr_filter and yr != yr_filter:
            continue
        if rt_filter and rtype != rt_filter:
            continue

        csv_meta = csv_map.get(pid, {})
        en_name = csv_meta.get("enName", "")

        up6 = []
        up5 = []
        up6_pct = 0.5
        has_up = pid in up_info
        if has_up:
            u = up_info[pid]
            if "TIER_6" in u:
                lst6 = [str(cid) for _, cid in u["TIER_6"]["char_id_lst"]]
                up6 = [{"charId": c, "name": str(ct[c]["name"]) if c in ct else c} for c in lst6]
                up6_pct = round(float(u["TIER_6"]["percent"]) * max(1, len(lst6)), 4)
            if "TIER_5" in u:
                lst5 = [str(cid) for _, cid in u["TIER_5"]["char_id_lst"]]
                up5 = [{"charId": c, "name": str(ct[c]["name"]) if c in ct else c} for c in lst5]

        up_names_str = " ".join([x["name"] for x in up6 + up5] + [csv_meta.get("up6Names", ""), csv_meta.get("up5Names", "")])
        display_name = pname
        if pname == "适合多种场合的强力干员":
            up6_labels = [x["name"] for x in up6] or ([csv_meta["up6Names"]] if csv_meta.get("up6Names") else [])
            prefix = "中坚轮换" if "CLASSIC" in rtype else "常驻轮换"
            if up6_labels:
                display_name = f"{prefix} · {' / '.join(up6_labels[:4])}"

        if q_low and q_low not in pname.lower() and q_low not in display_name.lower() and q_low not in pid.lower() and q_low not in en_name.lower() and q_low not in up_names_str.lower():
            continue

        pools.append(
            {
                "poolId": pid,
                "name": pname,
                "displayName": display_name,
                "enName": en_name,
                "ruleType": rtype,
                "openTime": open_ts,
                "endTime": end_ts,
                "year": yr,
                "isOpenNow": open_ts <= eff_ts <= end_ts,
                "hasUpConfig": has_up,
                "up6": up6,
                "up5": up5,
                "up6NamesHint": csv_meta.get("up6Names", ""),
                "up5NamesHint": csv_meta.get("up5Names", ""),
                "up6Percent": up6_pct,
            }
        )

    pools.sort(key=lambda x: (-x["openTime"], x["poolId"]))
    return {
        "pools": pools,
        "years": sorted(years_set, reverse=True),
        "ruleTypes": sorted(rule_types_set),
    }


@router.post("/admin/world/pool_up", dependencies=[Depends(_require_loopback)])
async def admin_update_pool_up(request: Request):
    req = await request.json()
    pool_id = str(req.get("poolId", "")).strip()
    if not pool_id:
        raise HTTPException(status_code=400, detail="Missing poolId")

    up6 = [str(c) for c in req.get("up6", []) if str(c).strip()]
    up5 = [str(c) for c in req.get("up5", []) if str(c).strip()]
    up6_total_pct = max(0.05, min(1.0, float(req.get("up6Percent", 0.5))))
    up5_total_pct = max(0.05, min(1.0, float(req.get("up5Percent", 0.5))))

    ct = const_json_loader[CHARACTER_TABLE]
    for cid in up6 + up5:
        if cid not in ct:
            raise HTTPException(status_code=404, detail=f"Unknown charId: {cid}")

    gd_path = Path(GACHA_DATA)
    gd = json.loads(gd_path.read_text(encoding="utf-8"))

    entry: dict = {}
    if up6:
        entry["TIER_6"] = {"char_id_lst": up6, "percent": round(up6_total_pct / len(up6), 8)}
    if up5:
        entry["TIER_5"] = {"char_id_lst": up5, "percent": round(up5_total_pct / len(up5), 8)}
    gd.setdefault("up_char_info", {})[pool_id] = entry

    avail_key = "classic_avail_char_info" if "CLASSIC" in pool_id.upper() else "normal_avail_char_info"
    avail_node = gd.get(avail_key, {})
    if "TIER_6" in avail_node:
        lst6 = avail_node["TIER_6"].setdefault("char_id_lst", [])
        for cid in up6:
            if cid not in lst6:
                lst6.append(cid)
    if "TIER_5" in avail_node:
        lst5 = avail_node["TIER_5"].setdefault("char_id_lst", [])
        for cid in up5:
            if cid not in lst5:
                lst5.append(cid)

    gd_path.write_text(json.dumps(gd, ensure_ascii=False, indent=2), encoding="utf-8")
    const_json_loader.const_json_dict[GACHA_DATA] = LazyLoadedConstJson(GACHA_DATA)
    return {"result": 0, "poolId": pool_id, "entry": entry}


@router.get("/admin/catalog/activities", dependencies=[Depends(_require_loopback)])
async def admin_catalog_activities(q: str = "", act_type: str = ""):
    eff_ts = int(faketime())
    at = const_json_loader[ACTIVITY_TABLE]
    q_low = q.strip().lower()
    type_filter = act_type.strip().upper()

    types_set: set[str] = set()
    acts = []
    for aid, a in at["basicInfo"]:
        atype = str(a["type"])
        aname = str(a["name"])
        start_ts = int(a["startTime"])
        end_ts = int(a["endTime"])
        if start_ts <= 0:
            continue
        types_set.add(atype)
        if type_filter and atype != type_filter:
            continue
        if q_low and q_low not in aname.lower() and q_low not in str(aid).lower():
            continue
        yr = str(datetime.fromtimestamp(start_ts, tz=_CN_TZ).year)
        acts.append(
            {
                "id": str(aid),
                "name": aname,
                "type": atype,
                "startTime": start_ts,
                "endTime": end_ts,
                "year": yr,
                "isOpenNow": start_ts <= eff_ts <= end_ts,
            }
        )

    acts.sort(key=lambda x: (-x["startTime"], x["id"]))
    return {"activities": acts, "types": sorted(types_set)}


@router.get("/admin/catalog/versions", dependencies=[Depends(_require_loopback)])
async def admin_catalog_versions(q: str = "", year: str = ""):
    eff_ts = int(faketime())
    at = const_json_loader[ACTIVITY_TABLE]
    gt = const_json_loader[GACHA_TABLE]
    gd = const_json_loader[GACHA_DATA]
    ct = const_json_loader[CHARACTER_TABLE]
    up_info = gd["up_char_info"]

    q_low = q.strip().lower()
    yr_filter = year.strip()
    years_set: set[str] = set()
    versions = []

    all_pools = list(gt["gachaPoolClient"])
    all_acts = list(at["basicInfo"])

    for aid, a in all_acts:
        atype = str(a["type"])
        if not (
            (atype.startswith("TYPE_ACT") and not atype.endswith("D7"))
            or atype in ("MINISTORY", "TYPE_MAINSS", "YEAR_5_GENERAL", "DEFAULT")
        ):
            continue
        start_ts = int(a["startTime"])
        end_ts = int(a["endTime"])
        if start_ts <= 0 or end_ts <= start_ts:
            continue

        aname = str(a["name"])
        yr = str(datetime.fromtimestamp(start_ts, tz=_CN_TZ).year)
        years_set.add(yr)
        if yr_filter and yr != yr_filter:
            continue

        # Clean target timestamp: Day 2 noon (avoids preview overlap on Day 0-1)
        clean_ts = min(end_ts - 3600, start_ts + 2 * 86400 + 43200)
        if clean_ts < start_ts:
            clean_ts = start_ts + 60
        ex_ts = start_ts + 8 * 86400 + 43200 if (end_ts - start_ts) >= 10 * 86400 else None
        if ex_ts and ex_ts > end_ts - 3600:
            ex_ts = None

        bundled_pools = []
        for _, p in all_pools:
            p_open, p_end = int(p["openTime"]), int(p["endTime"])
            if p_open <= clean_ts <= p_end:
                pid = str(p["gachaPoolId"])
                pname = str(p["gachaPoolName"])
                rtype = str(p["gachaRuleType"])
                up6 = []
                if pid in up_info and "TIER_6" in up_info[pid]:
                    for _, cid in up_info[pid]["TIER_6"]["char_id_lst"]:
                        c_str = str(cid)
                        up6.append({"charId": c_str, "name": str(ct[c_str]["name"]) if c_str in ct else c_str})
                dname = pname
                if pname == "适合多种场合的强力干员" and up6:
                    dname = f"{'中坚轮换' if 'CLASSIC' in rtype else '常驻轮换'} · {' / '.join(u['name'] for u in up6[:4])}"
                bundled_pools.append({"poolId": pid, "displayName": dname, "ruleType": rtype, "up6": up6})

        bundled_acts = []
        for sub_id, sub_a in all_acts:
            s_start, s_end = int(sub_a["startTime"]), int(sub_a["endTime"])
            if s_start > 0 and s_start <= clean_ts <= s_end:
                bundled_acts.append({"id": str(sub_id), "name": str(sub_a["name"]), "type": str(sub_a["type"])})

        pool_names_str = " ".join(p["displayName"] for p in bundled_pools)
        if q_low and q_low not in aname.lower() and q_low not in str(aid).lower() and q_low not in pool_names_str.lower():
            continue

        versions.append(
            {
                "id": str(aid),
                "name": aname,
                "type": atype,
                "year": yr,
                "startTime": start_ts,
                "endTime": end_ts,
                "cleanTs": clean_ts,
                "exTs": ex_ts,
                "isOpenNow": start_ts <= eff_ts <= end_ts,
                "pools": bundled_pools,
                "activities": bundled_acts,
            }
        )

    versions.sort(key=lambda x: (-x["startTime"], x["id"]))
    return {"versions": versions, "years": sorted(years_set, reverse=True)}
