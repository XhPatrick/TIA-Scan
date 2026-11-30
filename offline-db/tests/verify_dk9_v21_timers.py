"""Verify IEC timers, edge triggers, descriptors and optimized DTL fields in the DK9 V21 upgrade."""

import argparse
from contextlib import closing
import json
from pathlib import Path
from shutil import copy2
import sqlite3
import subprocess
from tempfile import TemporaryDirectory


def verify(engine, project, work):
    def run(*args):
        return subprocess.check_output([engine, *args], encoding="utf-8", timeout=120)

    counters = (39, 47, 48, 49, 50, 52, 54, 55, 56, 57, 58, 59, 70, 71, 77, 107)
    scope = work / "scope.json"
    scope.write_text(json.dumps({"standard_only": False, "blocks": [
        {"plc": "630TJH3-DK9", "db_number": n} for n in (12, 13, *counters, 98, 110, 111, 112, 113, 1079, 1111, 1114, 1124)
    ]}), encoding="utf-8")
    scan, export = work / "scan.sqlite", work / "export.sqlite"
    run("review-project", project, scan, scope)
    run("review-export", scan, export)
    for snapshot in (scan, export):
        with closing(sqlite3.connect(snapshot.resolve().as_uri() + "?mode=ro", uri=True)) as db:
            def check(number, path, expected):
                result = db.execute("SELECT data_type,layout_bit,absolute_address,address_status FROM members "
                                    "WHERE db_number=? AND path=?", (number, path)).fetchall()
                assert result == [expected], (snapshot, number, path, expected, result)

            # Single-instance DBs reference the PLC's system type. Library StdO
            # values describe the standard layout, even when the actual DB is optimized.
            for number in (*counters, 110):
                fields = ({"PT": "Time", "ET": "Time", "IN": "Bool", "Q": "Bool"} if number == 110
                          else {**dict.fromkeys(("CU", "CD", "R", "LD", "QU", "QD"), "Bool"), "PV": "Int", "CV": "Int"})
                rows = db.execute("SELECT path,data_type,layout_bit,absolute_address,address_status FROM members "
                                  "WHERE plc=? AND db_number=?", ("630TJH3-DK9", number)).fetchall()
                assert sorted(rows) == sorted((field, typ, None, None, "symbolic-only") for field, typ in fields.items())

            # UDT_DRIVE2DEVICE keeps stCS in a part that points back to this declaration.
            check(98, "st075RB1.IudtDrive2Device.stCS.xFeedback_InPos", ("Bool", None, None, "symbolic-only"))
            assert db.execute("SELECT count(*),count(layout_bit),count(absolute_address) FROM members "
                              "WHERE db_number=98").fetchone() == (86, 0, 0)

            # Compiled FB dictionary entries use type 0x97 at 488 and 490 bytes.
            for index in range(2):
                byte = 488 + index * 2
                check(1079, f"IhwModule_SND{index}", ("HW_SUBMODULE", byte * 8, f"DB1079.DBW{byte}", "absolute"))

            # The native IEC_TIMER 1.0.8 record stores PT, ET, IN and Q at bits 32,64,97,98.
            # ST and RU are private. Trailing padding is part of the compiled 128-bit extent.
            for number, timer, origin in ((1111, "fbDelayLaserNotOn", 384), (1124, "tonDel_NotReady", 424)):
                for name, offset, typ, unit in (("PT", 32, "Time", "D"), ("ET", 64, "Time", "D"),
                                                ("IN", 97, "Bool", "X"), ("Q", 98, "Bool", "X")):
                    bit = origin * 8 + offset
                    suffix = f".{bit % 8}" if unit == "X" else ""
                    check(number, f"{timer}.{name}", (typ, bit, f"DB{number}.DB{unit}{bit // 8}{suffix}", "absolute"))
                assert db.execute("SELECT count(*) FROM members WHERE db_number=? AND path LIKE ?",
                                  (number, timer + ".%")).fetchone() == (4,)

            # Ten-byte ANY descriptors begin at 20 and 40 in the FB_DRIVE_G120_SIM TypeInfo.
            # Its instance starts at byte 320. The caller determines the referenced locations.
            for name, byte in (("STATUS", 340), ("CURRENT", 360)):
                check(1114, "fbSimulation.IywSimOut_VFD_" + name, ("Any", byte * 8, None, "layout-only"))

            # Both R_TRIG instances use the volatile-only 80-bit layout.
            for instance in (1, 2):
                for field in ("CLK", "Q", "Stat_Bit"):
                    check(1124, f"R_TRIG_Instance_{instance}.{field}", ("Bool", None, None, "symbolic-only"))

            # The V21 1.0.3 DTL library exposes these eight named members. All five
            # DBs are optimized; neither the scalar nor its children have fixed offsets.
            fields = {"YEAR": "UInt", "MONTH": "USInt", "DAY": "USInt", "WEEKDAY": "USInt",
                      "HOUR": "USInt", "MINUTE": "USInt", "SECOND": "USInt", "NANOSECOND": "UDInt"}
            for number, expected in ((12, 2), (13, 18), (111, 18), (112, 18), (113, 18)):
                assert db.execute("SELECT optimized FROM blocks WHERE db_number=?", (number,)).fetchone() == (1,)
                parents = [row[0] for row in db.execute("SELECT path FROM members WHERE db_number=? AND data_type='DTL'",
                                                       (number,))]
                assert len(parents) == expected, (number, parents)
                for parent in parents:
                    check(number, parent, ("DTL", None, None, "symbolic-only"))
                    for field, typ in fields.items():
                        check(number, f"{parent}.{field}", (typ, None, None, "symbolic-only"))


    # An old session may have saved a descriptor slot as if it were the target.
    # Exercise both the original schema and a session re-exported by policy 2.
    path = "fbSimulation.IywSimOut_VFD_STATUS"
    for version in (0, 2):
        previous, repaired = work / f"old-{version}.sqlite", work / f"fixed-{version}.sqlite"
        copy2(scan, previous)
        with closing(sqlite3.connect(previous)) as db, db:
            if version:
                db.execute("UPDATE db_operand_policy_v1 SET version=?", (version,))
            else:
                db.execute("DROP TABLE db_operand_policy_v1")
            assert db.execute("UPDATE leaves SET absolute_address='DB1114.DBB340', address_status='absolute' "
                              "WHERE path=? AND block_id=(SELECT id FROM blocks WHERE db_number=1114)",
                              (path,)).rowcount == 1
        run("export", previous, repaired, "--db", "1114")
        for file in (previous, repaired):
            bad = run("list", file, "--db", "1114", "--address", "DB1114.DBB340")
            assert not bad.strip(), (version, file, bad)
            row, = map(json.loads, run("list", file, "--db", "1114", "--contains", path).splitlines())
            assert row["absolute_address"] is None, row


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--engine", required=True, type=Path)
    parser.add_argument("--project", required=True, type=Path)
    args = parser.parse_args()
    with TemporaryDirectory() as folder:
        verify(args.engine.resolve(), args.project.resolve(), Path(folder))
    print("DK9 V21 timer and DTL fields, volatile triggers, word IDs and ANY descriptors passed on scan and reopened export.")
