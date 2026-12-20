"""Clean low-level progression template builder (replaces full-max sandbox template)."""

from ..const.filepath import (
    CHARACTER_TABLE,
    CHARWORD_TABLE,
    CHAR_PATCH_TABLE,
    ITEM_TABLE,
    SKIN_TABLE,
    UNIEQUIP_TABLE,
)
from ..util.const_json_loader import ConstJson, const_json_loader
from ..util.helper import get_char_num_id, is_char_id
from .config import get_progression_config

TEST_STARTER_CHAR_IDS = [
    "char_002_amiya",
    "char_123_fang",
    "char_122_beagle",
    "char_124_kroos",
    "char_120_hibisc",
    "char_103_angel",
    "char_172_svrash",
    "char_202_demkni",
    "char_350_surtr",
    "char_1035_wisdel",
]

PURE_STARTER_CHAR_IDS = [
    "char_002_amiya",
]


def _build_char_equip_map(char_id: str, uniequip_table) -> dict:
    """Create initial locked module entries for a character/template."""
    equip_map = {}
    if char_id in uniequip_table["charEquip"]:
        for _, uniequip_id in uniequip_table["charEquip"][char_id]:
            equip_map[uniequip_id] = {
                "hide": 0,
                "locked": 1,
                "level": 0,
            }
    return equip_map


def _build_skills_list(skills_meta) -> list:
    """Create initial Lv1 skills list (only skill 0 unlocked at E0)."""
    skills = []
    for i, skill_obj in skills_meta:
        skills.append(
            {
                "skillId": skill_obj["skillId"],
                "unlock": 1 if i == 0 else 0,
                "state": 0,
                "specializeLevel": 0,
                "completeUpgradeTime": -1,
            }
        )
    return skills


def create_lv1_char_obj(char_id: str, char_num_id: int, favor_point: int = 0) -> dict:
    """Build a level-1 E0 character object matching official player_data structure."""
    character_table = const_json_loader[CHARACTER_TABLE]
    skin_table = const_json_loader[SKIN_TABLE]
    charword_table = const_json_loader[CHARWORD_TABLE]
    uniequip_table = const_json_loader[UNIEQUIP_TABLE]
    char_patch_table = const_json_loader[CHAR_PATCH_TABLE]

    char_obj = character_table[char_id]

    skin_id = None
    if char_id in skin_table["buildinEvolveMap"] and "0" in skin_table["buildinEvolveMap"][char_id]:
        skin_id = skin_table["buildinEvolveMap"][char_id]["0"]

    if char_id in charword_table["charDefaultTypeDict"]:
        voice_lan = charword_table["charDefaultTypeDict"][char_id]
    else:
        voice_lan = "NONE"

    skills = _build_skills_list(char_obj["skills"])
    equip_map = _build_char_equip_map(char_id, uniequip_table)

    player_data_char_obj = {
        "instId": char_num_id,
        "charId": char_id,
        "favorPoint": favor_point,
        "potentialRank": 0,
        "mainSkillLvl": 1,
        "skin": skin_id,
        "level": 1,
        "exp": 0,
        "evolvePhase": 0,
        "defaultSkillIndex": 0 if skills else -1,
        "gainTime": 1700000000,
        "skills": skills,
        "voiceLan": voice_lan,
        "currentEquip": None,
        "equip": equip_map,
        "starMark": 0,
    }

    return player_data_char_obj


def _populate_test_inventory(tmpl_json_obj: dict, starter_char_ids: list[str]) -> None:
    """Grant ample LMD, EXP cards, skill books, chips, materials, module tokens, and test tokens."""
    item_table = const_json_loader[ITEM_TABLE]
    character_table = const_json_loader[CHARACTER_TABLE]

    inventory = tmpl_json_obj["inventory"]

    for item_id, item_obj in item_table["items"]:
        item_type = item_obj["itemType"]
        if item_id in ("2001", "2002", "2003", "2004", "3301", "3302", "3303"):
            inventory[item_id] = 999
        elif item_id in ("mod_unlock_token", "mod_update_token_1", "mod_update_token_2"):
            inventory[item_id] = 200
        elif item_type == "MATERIAL":
            inventory[item_id] = 99

    inventory["4006"] = 2000
    inventory["7002"] = 50
    inventory["EPGS_COIN"] = 500
    inventory["REP_COIN"] = 500

    for char_id in starter_char_ids:
        pot_item_id = character_table[char_id]["potentialItemId"]
        if pot_item_id:
            inventory[pot_item_id] = 6


def build_progression_template(tmpl_json_obj: dict) -> tuple[dict, ConstJson]:
    """Populate tmpl_json_obj with a clean low-level progression state.

    Returns (tmpl_json_obj, char_id_lst) where char_id_lst still contains all valid
    character IDs for gacha/assist/handbook compatibility.
    """
    prog_cfg = get_progression_config()
    character_table = const_json_loader[CHARACTER_TABLE]
    uniequip_table = const_json_loader[UNIEQUIP_TABLE]

    all_char_id_lst = []
    max_char_num_id = 0

    for char_id, _ in character_table:
        if not is_char_id(char_id) or char_id == "char_512_aprot":
            continue
        all_char_id_lst.append(char_id)
        max_char_num_id = max(max_char_num_id, get_char_num_id(char_id))

    # Clear any pre-existing full-roster data from base template
    tmpl_json_obj["troop"]["chars"] = {}
    tmpl_json_obj["troop"]["charGroup"] = {}
    tmpl_json_obj["dexNav"]["character"] = {}
    tmpl_json_obj["skin"]["characterSkins"] = {}
    tmpl_json_obj["skin"]["skinTs"] = {}

    is_test_kit = bool(prog_cfg.get("test_starter_kit", True))
    starter_ids = TEST_STARTER_CHAR_IDS if is_test_kit else PURE_STARTER_CHAR_IDS
    favor_point = 25570 if is_test_kit else 0

    squad_slots = []
    for char_id in starter_ids:
        if char_id not in character_table:
            continue
        char_num_id = get_char_num_id(char_id)
        char_obj = create_lv1_char_obj(char_id, char_num_id, favor_point=favor_point)
        tmpl_json_obj["troop"]["chars"][str(char_num_id)] = char_obj
        tmpl_json_obj["troop"]["charGroup"][char_id] = {"favorPoint": favor_point}
        tmpl_json_obj["dexNav"]["character"][char_id] = {
            "charInstId": char_num_id,
            "count": 1,
            "classicCount": 0,
        }
        if len(squad_slots) < 12:
            squad_slots.append({"charInstId": char_num_id, "skillIndex": 0, "currentEquip": None})

    while len(squad_slots) < 12:
        squad_slots.append(None)

    tmpl_json_obj["troop"]["squads"]["0"]["slots"] = squad_slots
    tmpl_json_obj["troop"]["curCharInstId"] = max_char_num_id + 1

    # Status baseline
    tmpl_json_obj["status"]["level"] = 1
    tmpl_json_obj["status"]["exp"] = 0
    tmpl_json_obj["status"]["ap"] = 82
    tmpl_json_obj["status"]["maxAp"] = 82
    tmpl_json_obj["status"]["lastApAddTime"] = 1700000000

    if is_test_kit:
        tmpl_json_obj["status"]["gold"] = 5000000
        tmpl_json_obj["status"]["diamondShard"] = 60000
        tmpl_json_obj["status"]["androidDiamond"] = 100
        tmpl_json_obj["status"]["iosDiamond"] = 100
        tmpl_json_obj["status"]["gachaTicket"] = 20
        tmpl_json_obj["status"]["tenGachaTicket"] = 5
        tmpl_json_obj["status"]["classicGachaTicket"] = 10
        tmpl_json_obj["status"]["classicTenGachaTicket"] = 2
        tmpl_json_obj["status"]["lggShard"] = 2000
        tmpl_json_obj["status"]["hggShard"] = 300
        tmpl_json_obj["status"]["classicShard"] = 500
        _populate_test_inventory(tmpl_json_obj, starter_ids)
    else:
        tmpl_json_obj["status"]["gold"] = 0
        tmpl_json_obj["status"]["diamondShard"] = 0
        tmpl_json_obj["status"]["androidDiamond"] = 0
        tmpl_json_obj["status"]["iosDiamond"] = 0
        tmpl_json_obj["status"]["gachaTicket"] = 0
        tmpl_json_obj["status"]["tenGachaTicket"] = 0
        tmpl_json_obj["status"]["classicGachaTicket"] = 0
        tmpl_json_obj["status"]["classicTenGachaTicket"] = 0

    if prog_cfg.get("skip_equip_mission", True):
        char_mission = tmpl_json_obj["troop"].setdefault("charMission", {})
        for _, equip_obj in uniequip_table["equipDict"]:
            m_char_id = equip_obj["charId"]
            if m_char_id not in char_mission:
                char_mission[m_char_id] = {}
            for _, mission_id in equip_obj["missionList"]:
                char_mission[m_char_id][mission_id] = 1

    return tmpl_json_obj, ConstJson(all_char_id_lst)
