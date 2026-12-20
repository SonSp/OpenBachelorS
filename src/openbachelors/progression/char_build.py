"""Character progression endpoints: level up, evolve, skill up, potential, module, specialization."""

from fastapi import APIRouter, Request

from ..const.filepath import (
    CHARACTER_TABLE,
    CHAR_PATCH_TABLE,
    GAMEDATA_CONST,
    ITEM_TABLE,
    SKIN_TABLE,
    UNIEQUIP_TABLE,
)
from ..util.const_json_loader import const_json_loader
from ..util.faketime import faketime
from ..util.player_data import player_data_decorator
from .config import get_progression_config

router = APIRouter()

PHASE_STR_TO_INT = {
    "PHASE_0": 0,
    "PHASE_1": 1,
    "PHASE_2": 2,
}


def _rarity_to_idx(rarity_str: str) -> int:
    return int(rarity_str.split("_")[1]) - 1


def _get_inventory_count(player_data, item_id: str) -> int:
    inventory = player_data["inventory"]
    if item_id in inventory:
        return int(inventory[item_id])
    return 0


def _consume_costs(player_data, cost_list: list[dict]) -> bool:
    """Validate and deduct a list of {id, count, type} costs from player_data."""
    gold_needed = 0
    item_needed: dict[str, int] = {}

    for entry in cost_list:
        item_id = entry["id"]
        count = int(entry["count"])
        item_type = entry.get("type", "MATERIAL")
        if count <= 0:
            continue
        if item_type == "GOLD" or item_id == "4001":
            gold_needed += count
        else:
            item_needed[item_id] = item_needed.get(item_id, 0) + count

    if int(player_data["status"]["gold"]) < gold_needed:
        return False

    for item_id, count in item_needed.items():
        if _get_inventory_count(player_data, item_id) < count:
            return False

    if gold_needed > 0:
        player_data["status"]["gold"] = int(player_data["status"]["gold"]) - gold_needed

    for item_id, count in item_needed.items():
        remain = _get_inventory_count(player_data, item_id) - count
        if remain <= 0:
            if item_id in player_data["inventory"]:
                del player_data["inventory"][item_id]
        else:
            player_data["inventory"][item_id] = remain

    return True


def _get_active_tmpl_node(char_obj):
    """Return (node, tmpl_id) where node holds skills/equip/skin for normal or Amiya tmpl."""
    if "currentTmpl" in char_obj and char_obj["currentTmpl"] is not None:
        tmpl_id = char_obj["currentTmpl"]
        return char_obj["tmpl"][tmpl_id], tmpl_id
    return char_obj, None


@router.post("/charBuild/upgradeChar")
@player_data_decorator
async def charBuild_upgradeChar(player_data, request: Request):
    request_json = await request.json()
    char_inst_id = str(request_json["charInstId"])
    exp_mats = request_json.get("expMats", [])

    if char_inst_id not in player_data["troop"]["chars"]:
        return {"result": 1}

    char_obj = player_data["troop"]["chars"][char_inst_id]
    char_id = char_obj["charId"]

    character_table = const_json_loader[CHARACTER_TABLE]
    gamedata_const = const_json_loader[GAMEDATA_CONST]
    item_table = const_json_loader[ITEM_TABLE]

    char_meta = character_table[char_id]
    rarity_idx = _rarity_to_idx(char_meta["rarity"])
    phase = int(char_obj["evolvePhase"])
    max_lv = int(gamedata_const["maxLevel"][rarity_idx][phase])

    cur_lv = int(char_obj["level"])
    cur_exp = int(char_obj["exp"])
    if cur_lv >= max_lv:
        return {"result": 1}

    exp_items = item_table["expItems"]
    total_gain_exp = 0
    mat_costs = []
    for mat in exp_mats:
        mat_id = mat["id"]
        count = int(mat["count"])
        if count <= 0 or mat_id not in exp_items:
            continue
        total_gain_exp += int(exp_items[mat_id]["gainExp"]) * count
        mat_costs.append({"id": mat_id, "count": count, "type": "CARD_EXP"})

    if total_gain_exp <= 0 or not mat_costs:
        return {"result": 1}

    exp_map = gamedata_const["characterExpMap"][phase]
    cost_map = gamedata_const["characterUpgradeCostMap"][phase]

    sim_lv = cur_lv
    sim_exp = cur_exp + total_gain_exp
    gold_cost = 0

    while sim_lv < max_lv:
        need_exp = int(exp_map[sim_lv - 1])
        lv_gold = int(cost_map[sim_lv - 1])
        if sim_exp >= need_exp:
            # Pay remaining ratio if we started mid-level, else full level cost
            if sim_lv == cur_lv and cur_exp > 0:
                used = need_exp - cur_exp
                gold_cost += int(lv_gold * used / need_exp)
            else:
                gold_cost += lv_gold
            sim_exp -= need_exp
            sim_lv += 1
        else:
            added_this_lv = sim_exp - (cur_exp if sim_lv == cur_lv else 0)
            if added_this_lv > 0:
                gold_cost += int(lv_gold * added_this_lv / need_exp)
            break

    if sim_lv >= max_lv:
        sim_lv = max_lv
        sim_exp = 0

    mat_costs.append({"id": "4001", "count": gold_cost, "type": "GOLD"})
    if not _consume_costs(player_data, mat_costs):
        return {"result": 1}

    char_obj["level"] = sim_lv
    char_obj["exp"] = sim_exp

    from .mission import on_upgrade_char

    on_upgrade_char(player_data)
    return {"result": 0}


@router.post("/charBuild/evolveChar")
@player_data_decorator
async def charBuild_evolveChar(player_data, request: Request):
    request_json = await request.json()
    char_inst_id = str(request_json["charInstId"])
    dest_phase = int(request_json["destEvolvePhase"])

    if char_inst_id not in player_data["troop"]["chars"]:
        return {"result": 1}

    char_obj = player_data["troop"]["chars"][char_inst_id]
    char_id = char_obj["charId"]

    character_table = const_json_loader[CHARACTER_TABLE]
    gamedata_const = const_json_loader[GAMEDATA_CONST]
    skin_table = const_json_loader[SKIN_TABLE]

    char_meta = character_table[char_id]
    cur_phase = int(char_obj["evolvePhase"])
    if dest_phase != cur_phase + 1 or dest_phase >= len(char_meta["phases"]):
        return {"result": 1}

    rarity_idx = _rarity_to_idx(char_meta["rarity"])
    max_lv = int(gamedata_const["maxLevel"][rarity_idx][cur_phase])
    if int(char_obj["level"]) < max_lv:
        return {"result": 1}

    gold_cost = int(gamedata_const["evolveGoldCost"][rarity_idx][cur_phase])
    if gold_cost < 0:
        return {"result": 1}

    cost_list = [{"id": "4001", "count": gold_cost, "type": "GOLD"}]
    raw_evolve_cost = char_meta["phases"][dest_phase]["evolveCost"]
    if raw_evolve_cost:
        for _, entry in raw_evolve_cost:
            cost_list.append(
                {
                    "id": entry["id"],
                    "count": int(entry["count"]),
                    "type": entry["type"],
                }
            )

    if not _consume_costs(player_data, cost_list):
        return {"result": 1}

    char_obj["evolvePhase"] = dest_phase
    char_obj["level"] = 1
    char_obj["exp"] = 0

    # Unlock skills up to dest_phase across normal or tmpl nodes
    if "tmpl" in char_obj:
        for tmpl_id_k, tmpl_node in char_obj["tmpl"]:
            skills_list = tmpl_node["skills"].copy() if hasattr(tmpl_node["skills"], "copy") else list(tmpl_node["skills"])
            for idx, skill in enumerate(skills_list):
                if idx <= dest_phase:
                    skill["unlock"] = 1
            tmpl_node["skills"] = skills_list
    else:
        skills_list = char_obj["skills"].copy() if hasattr(char_obj["skills"], "copy") else list(char_obj["skills"])
        for idx, skill in enumerate(skills_list):
            if idx <= dest_phase:
                skill["unlock"] = 1
        char_obj["skills"] = skills_list

    # Unlock E2 art skin, module system, and Amiya class-change tmpls
    if dest_phase == 2:
        if char_id in skin_table["buildinEvolveMap"]:
            evolve_map = skin_table["buildinEvolveMap"][char_id]
            if "2" in evolve_map:
                e2_skin = evolve_map["2"]
                if "tmpl" in char_obj:
                    char_obj["tmpl"][char_id]["skinId"] = e2_skin
                else:
                    char_obj["skin"] = e2_skin

        char_patch_table = const_json_loader[CHAR_PATCH_TABLE]
        uniequip_table = const_json_loader[UNIEQUIP_TABLE]

        def _unlock_e2_equips(node):
            init_eq = None
            for eid, eq_obj in node["equip"]:
                if eid.startswith("uniequip_001_"):
                    eq_obj["locked"] = 0
                    eq_obj["level"] = 1
                    init_eq = eid
            if init_eq is not None and node["currentEquip"] is None:
                node["currentEquip"] = init_eq

        if char_id in char_patch_table["infos"] and "tmpl" not in char_obj:
            _unlock_e2_equips(char_obj)
            char_obj["currentTmpl"] = char_id
            char_obj["tmpl"] = {}
            char_obj["tmpl"][char_id] = {
                "skinId": char_obj["skin"],
                "defaultSkillIndex": char_obj["defaultSkillIndex"],
                "skills": char_obj["skills"].copy() if hasattr(char_obj["skills"], "copy") else list(char_obj["skills"]),
                "currentEquip": char_obj["currentEquip"],
                "equip": char_obj["equip"].copy() if hasattr(char_obj["equip"], "copy") else dict(char_obj["equip"]),
            }
            char_obj["skin"] = None
            char_obj["defaultSkillIndex"] = -1
            char_obj["skills"] = []
            char_obj["currentEquip"] = None
            char_obj["equip"] = {}

            for _, tmpl_id in char_patch_table["infos"][char_id]["tmplIds"]:
                if tmpl_id in char_obj["tmpl"]:
                    continue
                tmpl_skin_id = skin_table["buildinPatchMap"][char_id][tmpl_id]
                tmpl_skills = []
                for _, s_obj in char_patch_table["patchChars"][tmpl_id]["skills"]:
                    tmpl_skills.append(
                        {
                            "skillId": s_obj["skillId"],
                            "unlock": 1,
                            "state": 0,
                            "specializeLevel": 0,
                            "completeUpgradeTime": -1,
                        }
                    )
                tmpl_equip = {}
                init_tmpl_eq = None
                if tmpl_id in uniequip_table["charEquip"]:
                    for _, eid in uniequip_table["charEquip"][tmpl_id]:
                        if eid.startswith("uniequip_001_"):
                            tmpl_equip[eid] = {"hide": 0, "locked": 0, "level": 1}
                            init_tmpl_eq = eid
                        else:
                            tmpl_equip[eid] = {"hide": 0, "locked": 1, "level": 0}
                char_obj["tmpl"][tmpl_id] = {
                    "skinId": tmpl_skin_id,
                    "defaultSkillIndex": 0 if tmpl_skills else -1,
                    "skills": tmpl_skills,
                    "currentEquip": init_tmpl_eq,
                    "equip": tmpl_equip,
                }
        elif "tmpl" in char_obj:
            for _, tmpl_node in char_obj["tmpl"]:
                _unlock_e2_equips(tmpl_node)
        else:
            _unlock_e2_equips(char_obj)

    from .mission import on_char_updated

    on_char_updated(player_data)
    return {"result": 0}


@router.post("/charBuild/upgradeSkill")
@player_data_decorator
async def charBuild_upgradeSkill(player_data, request: Request):
    request_json = await request.json()
    char_inst_id = str(request_json["charInstId"])
    target_level = int(request_json["targetLevel"])

    if char_inst_id not in player_data["troop"]["chars"]:
        return {"result": 1}

    char_obj = player_data["troop"]["chars"][char_inst_id]
    char_id = char_obj["charId"]
    cur_skill_lv = int(char_obj["mainSkillLvl"])

    if target_level != cur_skill_lv + 1 or target_level < 2 or target_level > 7:
        return {"result": 1}

    character_table = const_json_loader[CHARACTER_TABLE]
    char_meta = character_table[char_id]
    lvlup_entry = char_meta["allSkillLvlup"][cur_skill_lv - 1]
    unlock_cond = lvlup_entry["unlockCond"]
    req_phase = PHASE_STR_TO_INT[unlock_cond["phase"]]
    req_level = int(unlock_cond["level"])

    if int(char_obj["evolvePhase"]) < req_phase:
        return {"result": 1}
    if int(char_obj["evolvePhase"]) == req_phase and int(char_obj["level"]) < req_level:
        return {"result": 1}

    cost_list = []
    for _, entry in lvlup_entry["lvlUpCost"]:
        cost_list.append(
            {
                "id": entry["id"],
                "count": int(entry["count"]),
                "type": entry["type"],
            }
        )

    if not _consume_costs(player_data, cost_list):
        return {"result": 1}

    char_obj["mainSkillLvl"] = target_level
    return {"result": 0}


@router.post("/charBuild/boostPotential")
@player_data_decorator
async def charBuild_boostPotential(player_data, request: Request):
    request_json = await request.json()
    char_inst_id = str(request_json["charInstId"])
    target_rank = int(request_json["targetRank"])
    item_id = request_json["itemId"]

    if char_inst_id not in player_data["troop"]["chars"]:
        return {"result": 0}

    char_obj = player_data["troop"]["chars"][char_inst_id]
    char_id = char_obj["charId"]
    cur_rank = int(char_obj["potentialRank"])

    character_table = const_json_loader[CHARACTER_TABLE]
    char_meta = character_table[char_id]
    max_rank = int(char_meta["maxPotentialLevel"])

    if target_rank != cur_rank + 1 or target_rank > max_rank:
        return {"result": 0}

    if item_id == char_meta["potentialItemId"]:
        cost_count = 1
    else:
        # Generic royal/profession tokens cost 4
        cost_count = 4

    if not _consume_costs(
        player_data, [{"id": item_id, "count": cost_count, "type": "MATERIAL"}]
    ):
        return {"result": 0}

    char_obj["potentialRank"] = target_rank
    return {"result": 1}


@router.post("/charBuild/unlockEquipment")
@player_data_decorator
async def charBuild_unlockEquipment(player_data, request: Request):
    request_json = await request.json()
    char_inst_id = str(request_json["charInstId"])
    equip_id = request_json["equipId"]

    if char_inst_id not in player_data["troop"]["chars"]:
        return {"result": 1}

    char_obj = player_data["troop"]["chars"][char_inst_id]
    uniequip_table = const_json_loader[UNIEQUIP_TABLE]
    if equip_id not in uniequip_table["equipDict"]:
        return {"result": 1}

    equip_meta = uniequip_table["equipDict"][equip_id]
    req_phase = PHASE_STR_TO_INT[equip_meta["unlockEvolvePhase"]]
    req_level = int(equip_meta["unlockLevel"])
    if int(char_obj["evolvePhase"]) < req_phase or (
        int(char_obj["evolvePhase"]) == req_phase and int(char_obj["level"]) < req_level
    ):
        return {"result": 1}

    prog_cfg = get_progression_config()
    if not prog_cfg.get("skip_equip_mission", True):
        char_id = equip_meta["charId"]
        char_missions = player_data["troop"]["charMission"]
        for _, m_id in equip_meta["missionList"]:
            if char_id not in char_missions or m_id not in char_missions[char_id]:
                return {"result": 1}

    cost_list = []
    if "1" in equip_meta["itemCost"]:
        for _, entry in equip_meta["itemCost"]["1"]:
            cost_list.append(
                {
                    "id": entry["id"],
                    "count": int(entry["count"]),
                    "type": entry["type"],
                }
            )

    if not _consume_costs(player_data, cost_list):
        return {"result": 1}

    active_node, tmpl_id = _get_active_tmpl_node(char_obj)
    if equip_meta["tmplId"] is not None and "tmpl" in char_obj:
        active_node = char_obj["tmpl"][equip_meta["tmplId"]]

    active_node["equip"][equip_id] = {"hide": 0, "locked": 0, "level": 1}
    active_node["currentEquip"] = equip_id
    return {"result": 0}


@router.post("/charBuild/upgradeEquipment")
@player_data_decorator
async def charBuild_upgradeEquipment(player_data, request: Request):
    request_json = await request.json()
    char_inst_id = str(request_json["charInstId"])
    equip_id = request_json["equipId"]
    target_level = int(request_json["targetLevel"])

    if char_inst_id not in player_data["troop"]["chars"]:
        return {"result": 1}

    char_obj = player_data["troop"]["chars"][char_inst_id]
    uniequip_table = const_json_loader[UNIEQUIP_TABLE]
    if equip_id not in uniequip_table["equipDict"]:
        return {"result": 1}

    equip_meta = uniequip_table["equipDict"][equip_id]
    active_node, _ = _get_active_tmpl_node(char_obj)
    if equip_meta["tmplId"] is not None and "tmpl" in char_obj:
        active_node = char_obj["tmpl"][equip_meta["tmplId"]]

    if equip_id not in active_node["equip"]:
        return {"result": 1}

    cur_equip = active_node["equip"][equip_id]
    if int(cur_equip["locked"]) != 0 or target_level != int(cur_equip["level"]) + 1:
        return {"result": 1}

    if str(target_level) not in equip_meta["itemCost"]:
        return {"result": 1}

    cost_list = []
    for _, entry in equip_meta["itemCost"][str(target_level)]:
        cost_list.append(
            {
                "id": entry["id"],
                "count": int(entry["count"]),
                "type": entry["type"],
            }
        )

    if not _consume_costs(player_data, cost_list):
        return {"result": 1}

    cur_equip["level"] = target_level
    return {"result": 0}


@router.post("/building/assignChar")
@player_data_decorator
async def building_assignChar(player_data, request: Request):
    request_json = await request.json()
    room_id = request_json["roomSlotId"]
    char_num_id_lst = request_json["charInstIdList"]

    old_char_num_id_lst = player_data["building"]["roomSlots"][room_id][
        "charInstIds"
    ].copy()

    for char_num_id in old_char_num_id_lst:
        if char_num_id == -1:
            continue
        if str(char_num_id) in player_data["building"]["chars"]:
            player_data["building"]["chars"][str(char_num_id)]["roomSlotId"] = ""
            player_data["building"]["chars"][str(char_num_id)]["index"] = -1

    for char_idx, char_num_id in enumerate(char_num_id_lst):
        if char_num_id == -1:
            continue
        if str(char_num_id) not in player_data["building"]["chars"]:
            continue
        src_room_id = player_data["building"]["chars"][str(char_num_id)]["roomSlotId"]
        if src_room_id:
            src_char_idx = player_data["building"]["chars"][str(char_num_id)]["index"]
            src_char_num_id_lst = player_data["building"]["roomSlots"][src_room_id][
                "charInstIds"
            ].copy()
            if 0 <= src_char_idx < len(src_char_num_id_lst):
                src_char_num_id_lst[src_char_idx] = -1
            player_data["building"]["roomSlots"][src_room_id]["charInstIds"] = (
                src_char_num_id_lst
            )
            if (
                player_data["building"]["roomSlots"][src_room_id]["roomId"] == "TRAINING"
                and "TRAINING" in player_data["building"]["rooms"]
                and src_room_id in player_data["building"]["rooms"]["TRAINING"]
            ):
                t_room = player_data["building"]["rooms"]["TRAINING"][src_room_id]
                if src_char_idx == 0:
                    t_room["trainer"]["charInstId"] = -1
                    t_room["trainer"]["state"] = 0
                elif src_char_idx == 1:
                    t_room["trainee"]["charInstId"] = -1
                    t_room["trainee"]["state"] = 0
                    t_room["trainee"]["targetSkill"] = -1
        player_data["building"]["chars"][str(char_num_id)]["roomSlotId"] = room_id
        player_data["building"]["chars"][str(char_num_id)]["index"] = char_idx

    player_data["building"]["roomSlots"][room_id]["charInstIds"] = char_num_id_lst

    if (
        player_data["building"]["roomSlots"][room_id]["roomId"] == "TRAINING"
        and "TRAINING" in player_data["building"]["rooms"]
        and room_id in player_data["building"]["rooms"]["TRAINING"]
    ):
        t_room = player_data["building"]["rooms"]["TRAINING"][room_id]
        trainer_id = char_num_id_lst[0] if len(char_num_id_lst) > 0 else -1
        trainee_id = char_num_id_lst[1] if len(char_num_id_lst) > 1 else -1
        t_room["trainer"]["charInstId"] = trainer_id
        t_room["trainer"]["state"] = 0
        t_room["trainee"]["charInstId"] = trainee_id
        t_room["trainee"]["state"] = 0
        if trainee_id == -1:
            t_room["trainee"]["targetSkill"] = -1

    return {}


@router.post("/building/upgradeSpecialization")
@router.post("/building/changeSkill")
@player_data_decorator
async def building_changeSkill(player_data, request: Request):
    request_json = await request.json()
    char_inst_id = request_json.get("charInstId")
    if char_inst_id is None and "TRAINING" in player_data["building"]["rooms"]:
        room_slot_id = request_json.get("roomSlotId", "slot_13")
        if room_slot_id in player_data["building"]["rooms"]["TRAINING"]:
            char_inst_id = player_data["building"]["rooms"]["TRAINING"][room_slot_id][
                "trainee"
            ]["charInstId"]
    char_inst_id = str(char_inst_id)
    skill_index = int(request_json.get("skillIndex", request_json.get("targetSkill", 0)))

    if char_inst_id not in player_data["troop"]["chars"]:
        return {}

    char_obj = player_data["troop"]["chars"][char_inst_id]
    char_id = char_obj["charId"]
    if int(char_obj["mainSkillLvl"]) < 7 or int(char_obj["evolvePhase"]) < 2:
        return {}

    active_node, tmpl_id = _get_active_tmpl_node(char_obj)
    skills = active_node["skills"]
    if skill_index < 0 or skill_index >= len(skills):
        return {}

    skill_entry = skills[skill_index]
    cur_spec = int(skill_entry["specializeLevel"])
    if cur_spec >= 3:
        return {}

    character_table = const_json_loader[CHARACTER_TABLE]
    char_patch_table = const_json_loader[CHAR_PATCH_TABLE]
    if tmpl_id and tmpl_id != char_id:
        skills_meta = char_patch_table["patchChars"][tmpl_id]["skills"]
    else:
        skills_meta = character_table[char_id]["skills"]

    cond = skills_meta[skill_index]["levelUpCostCond"][cur_spec]
    cost_list = [
        {"id": e["id"], "count": int(e["count"]), "type": e["type"]}
        for _, e in cond["levelUpCost"]
    ]
    if not _consume_costs(player_data, cost_list):
        return {}

    prog_cfg = get_progression_config()
    t = int(faketime())
    skills_list = skills.copy() if hasattr(skills, "copy") else list(skills)
    if prog_cfg.get("instant_specialization", True):
        skills_list[skill_index]["specializeLevel"] = cur_spec + 1
        skills_list[skill_index]["completeUpgradeTime"] = -1
        active_node["skills"] = skills_list
        if "TRAINING" in player_data["building"]["rooms"]:
            for _, slot_obj in player_data["building"]["rooms"]["TRAINING"]:
                slot_obj["trainee"]["charInstId"] = -1
                slot_obj["trainee"]["state"] = 0
                slot_obj["trainee"]["targetSkill"] = -1
    else:
        lvl_up_time = int(cond["lvlUpTime"])
        skills_list[skill_index]["completeUpgradeTime"] = t + lvl_up_time
        active_node["skills"] = skills_list
        if "TRAINING" in player_data["building"]["rooms"]:
            for _, slot_obj in player_data["building"]["rooms"]["TRAINING"]:
                slot_obj["trainee"]["charInstId"] = int(char_inst_id)
                slot_obj["trainee"]["state"] = 1
                slot_obj["trainee"]["targetSkill"] = skill_index
                slot_obj["lastUpdateTime"] = t
                break

    return {}


@router.post("/building/completeUpgradeSpecialization")
@player_data_decorator
async def building_completeUpgradeSpecialization(player_data, request: Request):
    request_json = await request.json()
    char_inst_id = str(request_json.get("charInstId", ""))
    t = int(faketime())

    if char_inst_id and char_inst_id in player_data["troop"]["chars"]:
        char_obj = player_data["troop"]["chars"][char_inst_id]
        active_node, _ = _get_active_tmpl_node(char_obj)
        skills_list = (
            active_node["skills"].copy()
            if hasattr(active_node["skills"], "copy")
            else list(active_node["skills"])
        )
        changed = False
        for skill in skills_list:
            complete_ts = int(skill["completeUpgradeTime"])
            if complete_ts != -1 and t >= complete_ts and int(skill["specializeLevel"]) < 3:
                skill["specializeLevel"] = int(skill["specializeLevel"]) + 1
                skill["completeUpgradeTime"] = -1
                changed = True
        if changed:
            active_node["skills"] = skills_list

    if "TRAINING" in player_data["building"]["rooms"]:
        for _, slot_obj in player_data["building"]["rooms"]["TRAINING"]:
            slot_obj["trainee"]["charInstId"] = -1
            slot_obj["trainee"]["state"] = 0
            slot_obj["trainee"]["targetSkill"] = -1

    return {}


@router.post("/user/exchangeDiamondShard")
@player_data_decorator
async def user_exchangeDiamondShard(player_data, request: Request):
    request_json = await request.json()
    count = int(request_json.get("count", 0))
    if count <= 0:
        return {"result": 1}

    status = player_data["status"]
    android_d = int(status["androidDiamond"])
    ios_d = int(status["iosDiamond"])
    if android_d + ios_d < count:
        return {"result": 1}

    if android_d >= count:
        status["androidDiamond"] = android_d - count
    else:
        status["androidDiamond"] = 0
        status["iosDiamond"] = ios_d - (count - android_d)

    status["diamondShard"] = int(status["diamondShard"]) + count * 180
    return {}
