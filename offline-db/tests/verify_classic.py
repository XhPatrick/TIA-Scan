"""Exercise the Classic reader through the same CLI and snapshots as the desktop.

Pass an unpacked practice.s7p from github.com/nrasel/SIMATIC-Manager-Practice,
Yyyyyy.s7p from github.com/DearSisi/Automated-Water-Treatment-Program, or Ex9_3.s7p
from the Dogwood Valley Press S7-300 Classic textbook examples. Ex9_3's reference
addresses are from its two original STEP 7 Data View printouts.

    python verify_classic.py --engine path/to/ssdb.exe --water path/to/Yyyyyy.s7p
    python verify_classic.py --engine path/to/ssdb.exe --practice path/to/practice.s7p
    python verify_classic.py --engine path/to/ssdb.exe --drums path/to/Ex9_3.s7p
"""

import argparse
from collections import Counter
from contextlib import closing
import csv
import json
from pathlib import Path
import re
import shutil
import sqlite3
import subprocess
import tempfile


def run(engine, *args):
    result = subprocess.run([engine, *args], capture_output=True, timeout=120)
    if result.returncode:
        raise RuntimeError(result.stderr.decode("utf-8", errors="replace"))
    return result.stdout


def require(condition, message):
    if not condition:
        raise AssertionError(message)


def members(file):
    with closing(sqlite3.connect(file)) as db:
        return db.execute("SELECT db_number,path,data_type,layout_bit,absolute_address "
                          "FROM members ORDER BY db_number,path").fetchall()


def water(rows):
    require(Counter(row[0] for row in rows)[0] == 33, "expected 33 global timers")
    require(sum(row[0] != 0 for row in rows) == 38, "expected 38 DB members")
    points = {path: (kind.upper(), bit, address) for number, path, kind, bit, address in rows if number == 0}
    require("1池出药阀开故障" not in points and "1池出药阀关故障" not in points, "excluded M49.2/M49.3")
    require(points["1池出药阀开故障延时"] == ("TIMER", None, None), "symbolic timer 15")
    data = {(path, kind.upper(), bit) for number, path, kind, bit, _ in rows if number == 1}
    require(("YYC1_YW", "REAL", 0) in data and ("YYC2_YW", "REAL", 32) in data, "DB1 REALs")


def practice(rows):
    counts = Counter(number for number, *_ in rows)
    require((counts[1], counts[2]) == (154, 12), "practice DB1 and DB2 counts")
    fields = {path: (kind.upper(), bit) for number, path, kind, bit, _ in rows if number == 2}
    require(fields["Oven4.Oven_TEmp"] == ("REAL", 16), "first UDT field")
    require(fields["Oven5.Oven_TEmp"] == ("REAL", 80), "second UDT field")


def drums(rows):
    mask = {}
    for db, path, kind, bit, address in rows:
        field = re.search(r"(OUT_VAL|S_MASK)\[(\d+),\s*(\d+)\]$", path, re.I)
        if db in (1, 2) and field:
            key = (db, field[1].upper(), int(field[2]), int(field[3]))
            mask[key] = (kind.upper(), bit, address.lstrip("%").upper())
    reference = {}
    for db in (1, 2):
        for field, start in (("OUT_VAL", 58), ("S_MASK", 90)):
            for row in range(1, 17):
                for column in range(16):
                    byte = start + (row - 1) * 2 + column // 8
                    reference[db, field, row, column] = (
                        "BOOL", 8 * byte + column % 8, f"DB{db}.DBX{byte}.{column % 8}")
    require(mask == reference, f"matrix addresses differ from STEP 7 ({len(mask)}/1024 present)")


def check_short_bool_rows(engine, source, directory):
    # Synthetic guard case: change the bounds in the source AND the compiled
    # descriptors. Fifteen bits still fit two bytes, so block size alone agrees.
    copied = directory / "short-rows"
    shutil.copytree(source.parent, copied)
    memo = copied / "ombstx/offline/00000002/SUBBLK.DBT"
    payload = memo.read_bytes()
    declaration = b"[1 .. 16, 0 .. 15 ] OF BOOL"
    bounds = bytes.fromhex("02 01 00 10 00 00 00 0f 00 01 04")
    require(payload.count(declaration) == 6 and payload.count(bounds) == 6,
            "unexpected Ex9_3 fixture revision")
    payload = payload.replace(declaration, declaration.replace(b"15", b"14"))
    memo.write_bytes(payload.replace(bounds, bounds.replace(b"\x0f", b"\x0e")))
    snapshot = directory / "short-rows.sqlite"
    run(engine, "read", copied / source.name, snapshot)
    require(not any(db in (1, 2) for db, *_ in members(snapshot)),
            "uncertain matrix addresses must not be published")
    with closing(sqlite3.connect(snapshot)) as db:
        warnings = db.execute("SELECT b.db_number, i.warning FROM blocks b JOIN classic_block_info i "
                              "ON i.block_id=b.id WHERE b.db_number IN (1,2) ORDER BY b.db_number").fetchall()
    require([number for number, _ in warnings] == [1, 2] and
            all("BOOL" in warning for _, warning in warnings), "missing specific matrix diagnostic")


def check(engine, source, verify, directory):
    identity = json.loads(run(engine, "identify-project", source))
    require(identity["project_version"] == "STEP 7 Classic" and identity["can_scan"], identity)
    scope = json.loads(run(engine, "scope", source))
    plc, = json.loads(run(engine, "project-plcs", source))
    require(all(b["plc"] == plc for b in scope["blocks"]), "unexpected program association")
    snapshot = directory / "all.sqlite"
    run(engine, "read", source, snapshot)
    rows = members(snapshot)
    verify(rows)
    selected = 0 if verify == water else 1
    selection = {"standard_only": False, "blocks": [{"plc": plc, "db_number": selected}]}
    scope_file = directory / "scope.json"
    scope_file.write_text(json.dumps(selection), encoding="utf-8")
    selected_file = directory / "subset.sqlite"
    run(engine, "read-scope", source, selected_file, scope_file)
    require(members(selected_file) == [row for row in rows if row[0] == selected],
            "selected scope disagrees with the full scan")
    if verify == water:
        work = directory / "review.sqlite"
        output = directory / "tags.csv"
        run(engine, "review-project", source, work, scope_file)
        run(engine, "review-file", work, output)
        with output.open(encoding="utf-8-sig", newline="") as stream:
            exported = list(csv.DictReader(stream))
        require(len(exported) == 33 and all(row["dbNo"] == "" and row["absoluteAddress"] == "" for row in exported),
                "timers have neither a DB number nor a DB address")
        require(any(row["symbolicAddress"] == "1池出药阀开故障延时" for row in exported),
                "missing symbolic timer in scoped export")
    if verify == drums:
        check_short_bool_rows(engine, source, directory)
    print(f"{source.name}: {len(rows)} members verified")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--engine", required=True, type=Path)
    for name in ("water", "practice", "drums"):
        parser.add_argument("--" + name, type=Path)
    args = parser.parse_args()
    if not any((args.water, args.practice, args.drums)):
        parser.error("provide at least one reference project")
    for verify in (water, practice, drums):
        source = getattr(args, verify.__name__)
        if source:
            with tempfile.TemporaryDirectory() as work:
                check(args.engine.resolve(), source.resolve(), verify, Path(work))
