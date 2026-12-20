"""Populate all historical & 2.8.01 gacha pools in data/gacha_data.json from gacha_table + 卡池总表.csv."""

from __future__ import annotations

import argparse
import csv
import json
import os
import re
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[1]
_GACHA_TABLE_PATH = _REPO_ROOT / "res" / "excel" / "gacha_table.json"
_CHAR_TABLE_PATH = _REPO_ROOT / "res" / "excel" / "character_table.json"
_GACHA_DATA_PATH = _REPO_ROOT / "data" / "gacha_data.json"
_POOL_CSV_ENV = os.environ.get("OPENBACHELORS_POOL_CSV", "").strip()
_DEFAULT_CSV_PATH = Path(_POOL_CSV_ENV) if _POOL_CSV_ENV else (_REPO_ROOT / "data" / "pool_summary.csv")

_NAME_ALIASES = {
    "凛冬": "凛冬",
    "W": "W",
    "Mon3tr": "Mon3tr",
    "麒麟X夜刀": "麒麟R夜刀",
}


def _clean_op_name(raw: str) -> tuple[str, bool]:
    s = raw.strip()
    is_limited = "限定" in s
    s = re.sub(r"[（(][^）)]*[）)]", "", s).strip()
    return _NAME_ALIASES.get(s, s), is_limited


def main() -> None:
    parser = argparse.ArgumentParser(description="Sync gacha_data.json from gacha_table.json and optional pool CSV.")
    parser.add_argument("--csv", default=str(_DEFAULT_CSV_PATH), help="Optional path to pool summary CSV file")
    args = parser.parse_args()
    csv_path = Path(args.csv) if args.csv else _DEFAULT_CSV_PATH

    gt = json.loads(_GACHA_TABLE_PATH.read_text(encoding="utf-8"))
    ct = json.loads(_CHAR_TABLE_PATH.read_text(encoding="utf-8"))
    gd = json.loads(_GACHA_DATA_PATH.read_text(encoding="utf-8"))

    name_to_cid: dict[str, str] = {}
    for cid, c in ct.items():
        if cid.startswith("char_") and c.get("profession") not in ("TOKEN", "TRAP"):
            name_to_cid[c["name"].strip()] = cid

    csv_rows: dict[str, dict] = {}
    if csv_path.is_file():
        with csv_path.open("r", encoding="utf-8-sig", newline="") as f:
            for row in csv.DictReader(f):
                pid = (row.get("卡池ID") or "").strip()
                if pid:
                    csv_rows[pid] = row

    up_info = gd.setdefault("up_char_info", {})
    limit_info = gd.setdefault("limit_info", {})
    norm6 = gd["normal_avail_char_info"]["TIER_6"]["char_id_lst"]
    norm5 = gd["normal_avail_char_info"]["TIER_5"]["char_id_lst"]
    cls6 = gd["classic_avail_char_info"]["TIER_6"]["char_id_lst"]
    cls5 = gd["classic_avail_char_info"]["TIER_5"]["char_id_lst"]

    added_pools = 0
    added_limits = 0
    unmapped: list[str] = []

    for p in gt.get("gachaPoolClient", []):
        pid = p["gachaPoolId"]
        rtype = p.get("gachaRuleType", "NORMAL")
        row = csv_rows.get(pid, {})

        up6_ids: list[str] = []
        up5_ids: list[str] = []
        limited_cid: str | None = None

        raw_u6 = (row.get("UP 6★") or "").strip()
        if raw_u6 and raw_u6 != "—":
            for part in re.split(r"[、,，/]+", raw_u6):
                cname, is_lim = _clean_op_name(part)
                if not cname:
                    continue
                cid = name_to_cid.get(cname)
                if cid:
                    if cid not in up6_ids:
                        up6_ids.append(cid)
                    if is_lim and limited_cid is None:
                        limited_cid = cid
                else:
                    unmapped.append(f"{pid}:6:{cname}")

        raw_u5 = (row.get("UP 5★") or "").strip()
        if raw_u5 and raw_u5 != "—":
            for part in re.split(r"[、,，/]+", raw_u5):
                cname, _ = _clean_op_name(part)
                if not cname:
                    continue
                cid = name_to_cid.get(cname)
                if cid:
                    if cid not in up5_ids:
                        up5_ids.append(cid)
                else:
                    unmapped.append(f"{pid}:5:{cname}")

        # Fallback from dynMeta for CLASSIC_DOUBLE / RETURN if CSV had none
        dyn = p.get("dynMeta") or {}
        if not up6_ids:
            for k in ("main6RarityCharId", "sub6RarityCharId"):
                if dyn.get(k):
                    up6_ids.append(dyn[k])
        if not up5_ids and dyn.get("rare5CharList"):
            up5_ids.extend(dyn["rare5CharList"])

        if pid not in up_info and (up6_ids or up5_ids):
            if rtype in ("LIMITED", "LINKAGE"):
                t6_pct, t5_pct = 0.7, 0.5
            elif rtype in ("SPECIAL", "ATTAIN", "GACHAWITHSPECIFIED6"):
                t6_pct, t5_pct = 1.0, 0.6
            else:
                t6_pct, t5_pct = 0.5, 0.5

            entry: dict = {}
            if up6_ids:
                entry["TIER_6"] = {"char_id_lst": up6_ids, "percent": round(t6_pct / len(up6_ids), 8)}
            if up5_ids:
                entry["TIER_5"] = {"char_id_lst": up5_ids, "percent": round(t5_pct / len(up5_ids), 8)}
            up_info[pid] = entry
            added_pools += 1

        if rtype == "LIMITED" and pid not in limit_info and up6_ids:
            lim = limited_cid or up6_ids[0]
            limit_info[pid] = {"limited_char_id": lim, "weight_up_char_info": {}}
            added_limits += 1

        # Ensure standard/classic pools include these chars
        if "CLASSIC" in rtype:
            for cid in up6_ids:
                if cid not in cls6:
                    cls6.append(cid)
            for cid in up5_ids:
                if cid not in cls5:
                    cls5.append(cid)
        elif rtype not in ("LIMITED", "LINKAGE"):
            for cid in up6_ids:
                if cid not in norm6:
                    norm6.append(cid)
            for cid in up5_ids:
                if cid not in norm5:
                    norm5.append(cid)

    _GACHA_DATA_PATH.write_text(json.dumps(gd, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Synced gacha_data.json: added_pools={added_pools}, added_limits={added_limits}, total_up={len(up_info)}, unmapped={len(unmapped)}")
    if unmapped:
        print("Unmapped sample:", unmapped[:15])


if __name__ == "__main__":
    main()
