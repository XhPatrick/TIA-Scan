"""Check BMC/SMC instances, optimized pointer slots and the V16 communication libraries."""

import argparse
from contextlib import closing
import json
from pathlib import Path
from shutil import copyfile
import sqlite3
import subprocess
from tempfile import TemporaryDirectory

from verify_v20_compiler_db_visibility import offsets, u32


FEED, SORT, STORE = "1.自动供料单元", "2.智能分拣单元", "3.智能仓储单元"
POWER = (9, ("Axis", "TO_Axis", "Input"), ("StopMode", "Int", "Input"))
RESET = (8, ("Axis", "TO_Axis", "Input"), ("Restart", "Bool", "Input"))
HOME = (11, ("Axis", "TO_Axis", "Input"), ("ReferenceMarkPosition", "Real", "Output"))
MOVE = (11, ("Axis", "TO_PositioningAxis", "Input"), ("Velocity", "Real", "Input"))
JOG = (11, ("Axis", "TO_SpeedAxis", "Input"), ("Velocity", "Real", "Input"))
RECEIVE = (75, ("DATA", "Variant", "InOut"), ("RCVD_LEN", "UDInt", "Output"),
           ("s_TURCV.DATA", "Variant", "Static"), ("s_ConID", "CONN_OUC", "Static"))
NESTED = (("Achse", "TO_PositioningAxis", "Input"), ("MDB_MC_RESET.Axis", "TO_Object", "Static"),
          ("MDB_MC_POWER.Axis", "TO_Axis", "Static"), ("MDB_MC_MOVEABSOLUTE.Axis", "TO_PositioningAxis", "Static"))
CASES = {
    "DLDS-532_V16.ap16": {
        FEED: {4: POWER, 5: RESET, 6: HOME, 7: MOVE, 8: RESET, 9: POWER, 11: MOVE, 13: HOME, 15: JOG, 37: RECEIVE},
        SORT: {15: RECEIVE},
        STORE: {10: (122, ("PORT", "PORT", "Input"), ("MB_DB", "MB_BASE", "InOut")),
                11: (67, ("DATA_PTR", "Variant", "InOut"), ("Base.S_PORT", "UInt", "Static")),
                17: POWER, 20: RESET, 21: HOME, 22: POWER, 23: RESET, 24: HOME, 25: MOVE, 26: MOVE,
                34: RECEIVE, 36: RECEIVE},
    },
    "In_OVO.ap18": {
        "plc1": {3: POWER, 4: (5, ("axis", "TO_PositioningAxis", "InOut"), ("motorInput", '"stepperMotorInput"', "InOut")),
                 5: RESET, 6: JOG, 7: (10, ("Axis", "TO_PositioningAxis", "Input"), ("Distance", "Real", "Input")),
                 8: (16, ("axis", "TO_PositioningAxis", "Input"), ("motorInput.actualSpeed", "Real", "Input"))},
    },
    "Portalkran_Greifen_und_Sortieren_0.ap20": {
        "PLC_1": {n: (41, *NESTED, ("ioAchsen_Pos", '"typeAchsen_Pos"', "InOut")) for n in (101, 102, 103)},
    },
    "Servomotor.ap20": {
        "PLC_1": {3: (14, ("Axis", "TO_SpeedAxis", "Input"), ("Velocity", "LReal", "Input")),
                  **{n: (87, *NESTED, ("ioPOS_Axis", '"typePOS_Axis"', "InOut"),
                         ("MDB_MC_STOP.Axis", "TO_SpeedAxis", "Static")) for n in (101, 102)}},
    },
}

CHANGES = {
    "DLDS-532_V16.ap16": [(FEED, 4, 0x1213, b"MC_Power/7.0.1"), (FEED, 37, 0x756F, b"T_RCV/4.0.1"),
                          (STORE, 10, 0x86EE, b"MB_COMM_LOAD/2.1.3"), (STORE, 11, 0x86EF, b"MB_BASE/1.0.2")],
    "In_OVO.ap18": [("plc1", 3, 0xE72, b"MC_Power/8.0.2"), ("plc1", 4, 0x30F9, b'SlotNo="1')],
    "Portalkran_Greifen_und_Sortieren_0.ap20": [("PLC_1", 101, 0xBD8, b"MC_POWER/6.0.0")],
    "Servomotor.ap20": [("PLC_1", 3, 0x1873, b"MC_MOVEVELOCITY/6.0.0"),
                        ("PLC_1", 101, 0xC26, b'SlotNo="0'), ("PLC_1", 101, 0xBFE, b'SlotNo="3')],
}


def verify(engine, project, work):
    expected = {(plc, n): spec for plc, cases in CASES[project.name].items() for n, spec in cases.items()}
    scope = work / "scope.json"
    scope.write_text(json.dumps({"standard_only": False, "blocks": [
        {"plc": plc, "db_number": n} for plc, n in expected]}), encoding="utf8")
    snapshot, exported = work / "selected.sqlite", work / "exported.sqlite"
    subprocess.run([engine, "read-scope", project, snapshot, scope], check=True)
    subprocess.run([engine, "export", snapshot, exported], check=True)
    for path in (snapshot, exported):
        with closing(sqlite3.connect(path)) as db:
            assert set(db.execute("SELECT plc,db_number FROM blocks")) == set(expected)
            for key, (count, *fields) in expected.items():
                rows = db.execute("SELECT path,data_type,section,layout_bit,absolute_address,address_status "
                                  "FROM members WHERE plc=? AND db_number=?", key).fetchall()
                assert len(rows) == count, (key, len(rows), count)
                assert set(fields) <= {row[:3] for row in rows}, (key, fields)
                assert all(row[3:] == (None, None, "symbolic-only") for row in rows)
                assert all(not row[0].endswith(("AxisREF", "FB_ID")) for row in rows)

    source = project.parent / "System"
    system = work / "System"
    system.mkdir()
    local = copyfile(project, work / project.name)
    index = offsets(copyfile(source / "PEData.idx", system / "PEData.idx").read_bytes())
    raw = (source / "PEData.plf").read_bytes()
    for plc, number, key, needle in CHANGES[project.name]:
        start = index[0x22160B if needle.startswith(b"SlotNo") else 0x22160C, key]
        pos = raw.index(needle, start, start + u32(raw, start)) + len(needle) - 1
        (system / "PEData.plf").write_bytes(raw[:pos] + b"9" + raw[pos + 1:])
        rejected = work / "invalid.sqlite"
        result = subprocess.run([engine, "read", local, rejected, "--plc", plc, "--db", str(number)], capture_output=True)
        assert result.returncode == 1 and not rejected.exists(), (plc, number, needle, result.stderr)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--engine", required=True, type=Path)
    parser.add_argument("--project", required=True, type=Path, action="append")
    args = parser.parse_args()
    for project in args.project:
        with TemporaryDirectory() as directory:
            verify(args.engine.resolve(), project.resolve(), Path(directory))
