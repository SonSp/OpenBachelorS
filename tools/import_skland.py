"""Import official Skland player_info & cultivate JSONs into an OpenBachelorS save."""

from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[1]
if str(_REPO_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT / "src"))

from openbachelors.const.filepath import (
    CHAR_PATCH_TABLE,
    CHARACTER_TABLE,
    GAMEDATA_CONST,
    MULTI_USER_SAV_DIRPATH,
    SKIN_TABLE,
    STAGE_TABLE,
    UNIEQUIP_TABLE,
)
from openbachelors.progression.template_builder import get_char_num_id
from openbachelors.util.const_json_loader import const_json_loader
from openbachelors.util.player_data import DeltaJson, PlayerData, player_data_template

_EXCEL_DIR = _REPO_ROOT / "res" / "excel"


def _load_favor_map() -> dict[int, int]:
    ft = json.loads((_EXCEL_DIR / "favor_table.json").read_text(encoding="utf-8"))
    pct_to_pts: dict[int, int] = {}
    for frame in ft.get("favorFrames", []):
        data = frame.get("data", {})
        pct = int(data.get("percent", 0))
        pts = int(data.get("favorPoint", 0))
        pct_to_pts[pct] = pts
    return pct_to_pts


def _build_single_char_node(
    char_id: str,
    sk_char: dict,
    char_skills_meta: list,
    char_equip_ids: list[str],
    default_skin_id: str | None,
    valid_skins: dict,
) -> tuple[str | None, int, list[dict], str | None, dict]:
    evolve_phase = int(sk_char.get("evolvePhase", 0))
    skin_id = sk_char.get("skinId")
    if not skin_id or skin_id not in valid_skins:
        skin_id = default_skin_id

    sk_skill_map = {
        s["id"]: int(s.get("specializeLevel", 0))
        for s in sk_char.get("skills", [])
        if isinstance(s, dict) and "id" in s
    }
    skills: list[dict] = []
    default_skill_id = sk_char.get("defaultSkillId")
    default_skill_idx = -1
    for idx, s_meta in enumerate(char_skills_meta):
        sid = s_meta["skillId"]
        if sid == default_skill_id:
            default_skill_idx = idx
        skills.append(
            {
                "skillId": sid,
                "unlock": 1 if idx <= evolve_phase else 0,
                "state": 0,
                "specializeLevel": sk_skill_map.get(sid, 0),
                "completeUpgradeTime": -1,
            }
        )
    if default_skill_idx < 0 and skills:
        default_skill_idx = 0

    sk_eq_map = {
        e["id"]: e
        for e in sk_char.get("equip", [])
        if isinstance(e, dict) and "id" in e
    }
    equip_dict: dict[str, dict] = {}
    for eid in char_equip_ids:
        sk_eq = sk_eq_map.get(eid)
        if sk_eq and not sk_eq.get("locked", True) and int(sk_eq.get("level", 0)) >= 1:
            equip_dict[eid] = {"hide": 0, "locked": 0, "level": int(sk_eq["level"])}
        elif eid.startswith("uniequip_001_") and evolve_phase >= 2:
            equip_dict[eid] = {"hide": 0, "locked": 0, "level": 1}
        else:
            equip_dict[eid] = {"hide": 0, "locked": 1, "level": 0}

    default_eq = sk_char.get("defaultEquipId")
    if default_eq and default_eq in equip_dict and equip_dict[default_eq]["locked"] == 0:
        cur_equip = default_eq
    else:
        cur_equip = next(
            (eid for eid, eo in equip_dict.items() if eo["locked"] == 0),
            None,
        )

    return skin_id, default_skill_idx, skills, cur_equip, equip_dict


def import_skland_to_delta(
    player_info_data: dict,
    cultivate_data: dict | None = None,
    *,
    android_diamond: int = 18,
    diamond_shard: int = 90,
    lgg_shard: int = 4689,
    hgg_shard: int = 20,
    classic_shard: int = 101,
    rep_coin: int = 15545,
    epgs_coin: int = 0,
    gacha_ticket: int = 0,
    ten_gacha_ticket: int = 0,
    classic_gacha_ticket: int = 0,
    classic_ten_gacha_ticket: int = 0,
    recruit_license: int = 10,
    instant_finish_ticket: int = 5,
) -> dict:
    """Build an OpenBachelorS delta.json dict from Skland player_info & cultivate payloads."""
    pi = player_info_data.get("data", player_info_data)
    cu = (cultivate_data or {}).get("data", cultivate_data or {})

    character_table = const_json_loader[CHARACTER_TABLE]
    char_patch_table = const_json_loader[CHAR_PATCH_TABLE]
    skin_table = const_json_loader[SKIN_TABLE]
    uniequip_table = const_json_loader[UNIEQUIP_TABLE]
    gamedata_const = const_json_loader[GAMEDATA_CONST]
    stage_table = const_json_loader[STAGE_TABLE]
    favor_map = _load_favor_map()

    delta_json = DeltaJson(modified_dict={}, deleted_dict={})
    pd = PlayerData(player_data_template, delta_json)

    # 1. Doctor status
    sk_status = pi.get("status", {})
    raw_name = str(sk_status.get("name", "Doctor"))
    if "#" in raw_name:
        nick_name, nick_num = raw_name.split("#", 1)
    else:
        nick_name, nick_num = raw_name, "0001"
    lv = max(1, min(120, int(sk_status.get("level", 120))))
    ap_map = gamedata_const["playerApMap"]
    max_ap = int(ap_map[lv - 1]) if lv - 1 < len(ap_map) else 135

    status = pd["status"]
    status["nickName"] = nick_name
    status["nickNumber"] = nick_num
    status["level"] = lv
    status["exp"] = 0
    status["maxAp"] = max_ap
    status["ap"] = max_ap
    status["registerTs"] = int(sk_status.get("registerTs", status["registerTs"]))
    status["resume"] = str(sk_status.get("resume", ""))
    if isinstance(sk_status.get("avatar"), dict):
        av = sk_status["avatar"]
        status["avatar"] = {"type": av.get("type", "ICON"), "id": av.get("id", "avatar_def_01")}
    sec = sk_status.get("secretary") or {}
    if isinstance(sec, dict) and sec.get("charId"):
        status["secretary"] = sec["charId"]
        if sec.get("skinId"):
            status["secretarySkinId"] = sec["skinId"]

    status["androidDiamond"] = int(android_diamond)
    status["diamondShard"] = int(diamond_shard)
    status["lggShard"] = int(lgg_shard)
    status["hggShard"] = int(hgg_shard)
    status["classicShard"] = int(classic_shard)
    status["gachaTicket"] = int(gacha_ticket)
    status["tenGachaTicket"] = int(ten_gacha_ticket)
    status["classicGachaTicket"] = int(classic_gacha_ticket)
    status["classicTenGachaTicket"] = int(classic_ten_gacha_ticket)
    status["recruitLicense"] = int(recruit_license)
    status["instantFinishTicket"] = int(instant_finish_ticket)

    # 2. Characters (index Amiya patch forms separately to fold into charInstId=2)
    sk_chars = pi.get("chars", [])
    amiya_forms: dict[str, dict] = {}
    normal_chars: list[dict] = []
    for c in sk_chars:
        cid = c.get("charId", "")
        if cid in ("char_002_amiya", "char_1001_amiya2", "char_1037_amiya3"):
            amiya_forms[cid] = c
        elif cid in character_table:
            normal_chars.append(c)

    # Clear template starter chars/dex/building chars
    for k in [k for k, _ in pd["troop"]["chars"]]:
        del pd["troop"]["chars"][k]
    for k in [k for k, _ in pd["dexNav"]["character"]]:
        del pd["dexNav"]["character"][k]
    for k in [k for k, _ in pd["building"]["chars"]]:
        del pd["building"]["chars"][k]

    valid_skins = skin_table["charSkins"]
    char_equip_map = uniequip_table["charEquip"]
    buildin_evolve = skin_table["buildinEvolveMap"]
    buildin_patch = skin_table["buildinPatchMap"]
    patch_chars = char_patch_table["patchChars"]

    max_inst_id = 2
    squad_candidates: list[tuple[int, int, int, dict]] = []

    for c in normal_chars:
        cid = c["charId"]
        c_meta = character_table[cid]
        inst_id = get_char_num_id(cid)
        inst_key = str(inst_id)
        max_inst_id = max(max_inst_id, inst_id)

        phase = int(c.get("evolvePhase", 0))
        level = int(c.get("level", 1))
        pot_rank = int(c.get("potentialRank", 0))
        main_skill_lvl = int(c.get("mainSkillLvl", 1))
        favor_pct = int(c.get("favorPercent", 0))
        favor_pt = favor_map.get(favor_pct, favor_pct * 128)
        gain_time = int(c.get("gainTime", 1700000000))

        def_skin = None
        if cid in buildin_evolve:
            em = buildin_evolve[cid]
            def_skin = em["2"] if phase >= 2 and "2" in em else em["0"]
        eq_ids = [eid for _, eid in char_equip_map[cid]] if cid in char_equip_map else []
        sk_meta = [s for _, s in c_meta["skills"]]

        skin_id, def_sk_idx, skills, cur_eq, eq_dict = _build_single_char_node(
            cid, c, sk_meta, eq_ids, def_skin, valid_skins
        )

        pd["troop"]["chars"][inst_key] = {
            "instId": inst_id,
            "charId": cid,
            "favorPoint": favor_pt,
            "potentialRank": pot_rank,
            "mainSkillLvl": main_skill_lvl,
            "skin": skin_id,
            "level": level,
            "exp": 0,
            "evolvePhase": phase,
            "defaultSkillIndex": def_sk_idx,
            "gainTime": gain_time,
            "skills": skills,
            "voiceLan": "JP",
            "currentEquip": cur_eq,
            "equip": eq_dict,
            "starMark": 0,
        }
        pd["troop"]["charGroup"][cid] = {"favorPoint": favor_pt}
        pd["dexNav"]["character"][cid] = {"charInstId": inst_id, "count": 1, "classicCount": 0}
        if not c_meta["isNotObtainable"]:
            pd["building"]["chars"][inst_key] = {
                "charId": cid,
                "lastApAddTime": gain_time,
                "ap": 8640000,
                "roomSlotId": "",
                "index": -1,
                "changeScale": 0,
                "bubble": {
                    "normal": {"add": -1, "ts": 0},
                    "assist": {"add": -1, "ts": 0},
                    "private": {"add": -1, "ts": 0},
                },
                "workTime": 0,
                "privateRooms": [],
            }
        squad_candidates.append((phase, level, inst_id, {"charInstId": inst_id, "skillIndex": max(0, def_sk_idx), "currentEquip": cur_eq}))

    # Fold Amiya (2) with tmpl forms if E2+ or multiple forms exist
    if "char_002_amiya" in amiya_forms:
        base_am = amiya_forms["char_002_amiya"]
        am_phase = int(base_am.get("evolvePhase", 0))
        am_lv = int(base_am.get("level", 1))
        am_pot = int(base_am.get("potentialRank", 0))
        am_msl = int(base_am.get("mainSkillLvl", 1))
        am_favor = favor_map.get(int(base_am.get("favorPercent", 0)), 0)
        am_gain = int(base_am.get("gainTime", 1700000000))

        c_meta = character_table["char_002_amiya"]
        def_skin = buildin_evolve["char_002_amiya"]["2" if am_phase >= 2 else "0"]
        eq_ids = [eid for _, eid in char_equip_map["char_002_amiya"]] if "char_002_amiya" in char_equip_map else []
        sk_meta = [s for _, s in c_meta["skills"]]
        b_skin, b_sk_idx, b_skills, b_cur_eq, b_eq = _build_single_char_node(
            "char_002_amiya", base_am, sk_meta, eq_ids, def_skin, valid_skins
        )

        if am_phase >= 2 or len(amiya_forms) > 1:
            tmpl_dict = {
                "char_002_amiya": {
                    "skinId": b_skin,
                    "defaultSkillIndex": b_sk_idx,
                    "skills": b_skills,
                    "currentEquip": b_cur_eq,
                    "equip": b_eq,
                }
            }
            for tmpl_id in ("char_1001_amiya2", "char_1037_amiya3"):
                if tmpl_id not in patch_chars:
                    continue
                sk_tmpl = amiya_forms.get(tmpl_id, {"evolvePhase": am_phase})
                t_def_skin = buildin_patch["char_002_amiya"][tmpl_id]
                t_eq_ids = [eid for _, eid in char_equip_map[tmpl_id]] if tmpl_id in char_equip_map else []
                t_sk_meta = [s for _, s in patch_chars[tmpl_id]["skills"]]
                t_skin, t_sk_idx, t_skills, t_cur_eq, t_eq = _build_single_char_node(
                    tmpl_id, sk_tmpl, t_sk_meta, t_eq_ids, t_def_skin, valid_skins
                )
                tmpl_dict[tmpl_id] = {
                    "skinId": t_skin,
                    "defaultSkillIndex": t_sk_idx,
                    "skills": t_skills,
                    "currentEquip": t_cur_eq,
                    "equip": t_eq,
                }

            pd["troop"]["chars"]["2"] = {
                "instId": 2,
                "charId": "char_002_amiya",
                "favorPoint": am_favor,
                "potentialRank": am_pot,
                "mainSkillLvl": am_msl,
                "skin": None,
                "level": am_lv,
                "exp": 0,
                "evolvePhase": am_phase,
                "defaultSkillIndex": -1,
                "gainTime": am_gain,
                "skills": [],
                "voiceLan": "JP",
                "currentEquip": None,
                "equip": {},
                "starMark": 0,
                "currentTmpl": "char_002_amiya",
                "tmpl": tmpl_dict,
            }
            squad_candidates.append(
                (am_phase, am_lv, 2, {"charInstId": 2, "skillIndex": max(0, b_sk_idx), "currentEquip": b_cur_eq, "currentTmpl": "char_002_amiya"})
            )
        else:
            pd["troop"]["chars"]["2"] = {
                "instId": 2,
                "charId": "char_002_amiya",
                "favorPoint": am_favor,
                "potentialRank": am_pot,
                "mainSkillLvl": am_msl,
                "skin": b_skin,
                "level": am_lv,
                "exp": 0,
                "evolvePhase": am_phase,
                "defaultSkillIndex": b_sk_idx,
                "gainTime": am_gain,
                "skills": b_skills,
                "voiceLan": "JP",
                "currentEquip": b_cur_eq,
                "equip": b_eq,
                "starMark": 0,
            }
            squad_candidates.append((am_phase, am_lv, 2, {"charInstId": 2, "skillIndex": max(0, b_sk_idx), "currentEquip": b_cur_eq}))

        pd["troop"]["charGroup"]["char_002_amiya"] = {"favorPoint": am_favor}
        pd["dexNav"]["character"]["char_002_amiya"] = {"charInstId": 2, "count": 1, "classicCount": 0}
        pd["building"]["chars"]["2"] = {
            "charId": "char_002_amiya",
            "lastApAddTime": am_gain,
            "ap": 8640000,
            "roomSlotId": "",
            "index": -1,
            "changeScale": 0,
            "bubble": {
                "normal": {"add": -1, "ts": 0},
                "assist": {"add": -1, "ts": 0},
                "private": {"add": -1, "ts": 0},
            },
            "workTime": 0,
            "privateRooms": [],
        }

    pd["troop"]["curCharInstId"] = max(1000, max_inst_id + 1)

    if isinstance(sec, dict) and sec.get("charId"):
        sec_cid = sec["charId"]
        sec_skin = sec.get("skinId") or f"{sec_cid}#1"
        sec_inst = 2 if sec_cid == "char_002_amiya" else get_char_num_id(sec_cid)
        if str(sec_inst) in pd["troop"]["chars"]:
            preset1 = pd["charRotation"]["preset"]["1"]
            preset1["profile"] = sec_skin
            preset1["profileInst"] = sec_inst
            preset1["slots"] = [{"charId": sec_cid, "skinId": sec_skin, "skinSp": False}]

    # 3. Squads: populate squad "0" with top 12 operators; clear other squads
    squad_candidates.sort(key=lambda x: (x[0], x[1], -x[2]), reverse=True)
    top_slots = [item[3] for item in squad_candidates[:12]]
    while len(top_slots) < 12:
        top_slots.append(None)
    if "0" in pd["troop"]["squads"]:
        pd["troop"]["squads"]["0"]["slots"] = top_slots
    for sq_id, _ in pd["troop"]["squads"]:
        if sq_id != "0":
            pd["troop"]["squads"][sq_id]["slots"] = [None] * 12

    # 4. Skins
    for k in [k for k, _ in pd["skin"]["characterSkins"]]:
        del pd["skin"]["characterSkins"][k]
    for k in [k for k, _ in pd["skin"]["skinTs"]]:
        del pd["skin"]["skinTs"][k]
    for s in pi.get("skins", []):
        sid = s.get("id")
        if sid and sid in valid_skins:
            pd["skin"]["characterSkins"][sid] = 1
            pd["skin"]["skinTs"][sid] = int(s.get("ts", 1700000000))

    # 5. Inventory & Gold
    for k in [k for k, _ in pd["inventory"]]:
        del pd["inventory"][k]
    for it in cu.get("items", []):
        iid = str(it.get("id", ""))
        cnt = int(it.get("count", 0))
        if cnt <= 0 or not iid:
            continue
        if iid == "4001":
            status["gold"] = cnt
        else:
            pd["inventory"][iid] = cnt
    if int(rep_coin) > 0:
        pd["inventory"]["REP_COIN"] = int(rep_coin)
    if int(epgs_coin) > 0:
        pd["inventory"]["EPGS_COIN"] = int(epgs_coin)

    # 6. Stages (full clear main/sub/guide/weekly when mainStageProgress == "")
    main_progress = sk_status.get("mainStageProgress")
    full_main = main_progress == ""
    stages_node = pd["dungeon"]["stages"]
    for sid, st_meta in stage_table["stages"]:
        s_type = str(st_meta["stageType"])
        if full_main and s_type in ("MAIN", "SUB", "GUIDE", "DAILY"):
            stages_node[sid] = {
                "stageId": sid,
                "completeTimes": 1,
                "startTimes": 1,
                "practiceTimes": 0,
                "state": 3,
                "hasBattleReplay": 0,
                "noCostCnt": 0,
            }
        elif sid.startswith("guide_") and sid in stages_node:
            stages_node[sid]["state"] = 3
            stages_node[sid]["completeTimes"] = 1

    return {"modified": delta_json.modified_dict, "deleted": delta_json.deleted_dict}


def main() -> None:
    parser = argparse.ArgumentParser(description="Import Skland official account data into OpenBachelorS save.")
    parser.add_argument("--player-info", required=True, help="Path to skland_player_info_*.json")
    parser.add_argument("--cultivate", required=False, default="", help="Path to skland_cultivate_*.json")
    parser.add_argument("--target-user", required=True, help="Target OpenBachelorS user ID in multi_sav/")
    parser.add_argument("--diamond", type=int, default=18)
    parser.add_argument("--diamond-shard", type=int, default=90)
    parser.add_argument("--lgg", type=int, default=4689)
    parser.add_argument("--hgg", type=int, default=20)
    parser.add_argument("--classic", type=int, default=101)
    parser.add_argument("--rep-coin", type=int, default=15545)
    parser.add_argument("--epgs-coin", type=int, default=0)
    parser.add_argument("--gacha-ticket", type=int, default=0)
    parser.add_argument("--ten-gacha-ticket", type=int, default=0)
    parser.add_argument("--classic-ticket", type=int, default=0)
    parser.add_argument("--classic-ten-ticket", type=int, default=0)
    parser.add_argument("--recruit-license", type=int, default=10)
    parser.add_argument("--instant-ticket", type=int, default=5)
    parser.add_argument("--no-backup", action="store_true")
    args = parser.parse_args()

    pi_data = json.loads(Path(args.player_info).read_text(encoding="utf-8"))
    cu_data = json.loads(Path(args.cultivate).read_text(encoding="utf-8")) if args.cultivate else {}

    delta_obj = import_skland_to_delta(
        pi_data,
        cu_data,
        android_diamond=args.diamond,
        diamond_shard=args.diamond_shard,
        lgg_shard=args.lgg,
        hgg_shard=args.hgg,
        classic_shard=args.classic,
        rep_coin=args.rep_coin,
        epgs_coin=args.epgs_coin,
        gacha_ticket=args.gacha_ticket,
        ten_gacha_ticket=args.ten_gacha_ticket,
        classic_gacha_ticket=args.classic_ticket,
        classic_ten_gacha_ticket=args.classic_ten_ticket,
        recruit_license=args.recruit_license,
        instant_finish_ticket=args.instant_ticket,
    )

    sav_dir = Path(MULTI_USER_SAV_DIRPATH) / args.target_user
    if sav_dir.exists() and not args.no_backup:
        bak_dir = Path(MULTI_USER_SAV_DIRPATH) / f"{args.target_user}.pre_import.bak"
        if bak_dir.exists():
            shutil.rmtree(bak_dir)
        shutil.copytree(sav_dir, bak_dir)
        print(f"Backed up existing save to {bak_dir}")

    sav_dir.mkdir(parents=True, exist_ok=True)
    (sav_dir / "delta.json").write_text(json.dumps(delta_obj, ensure_ascii=False, indent=2), encoding="utf-8")
    (sav_dir / "extra.json").unlink(missing_ok=True)
    print(f"Imported official account into {sav_dir}")


if __name__ == "__main__":
    main()
