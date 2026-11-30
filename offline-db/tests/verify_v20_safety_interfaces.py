"""Verify V20 safety declarations against both projects' active TIA interface indexes."""

import argparse
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import subprocess
from tempfile import TemporaryDirectory


def reference(elevator):
    runtime = {"MODE": "Bool", "MODE_REMAINING_TIME": "Time", "MODE_VPLC_TIME_SERVICE": "Bool",
               "F_SYSINFO.MODE": "Bool", "F_SYSINFO.VERS_S7SAF": "DWord"}
    for field in ("TCYC_CURR", "TCYC_LONG", "TRTG_CURR", "TRTG_LONG", "T1RTG_CURR", "T1RTG_LONG"):
        runtime["F_SYSINFO." + field] = "DInt"
    for field in ("F_PROG", "F_RTG"):
        runtime[f"F_SYSINFO.{field}_SIG"] = "DWord"
        stamp = f"F_SYSINFO.{field}_DAT"
        runtime[stamp] = "DTL"
        runtime[stamp + ".YEAR"] = "UInt"
        runtime[stamp + ".NANOSECOND"] = "UDInt"
        for part in ("MONTH", "DAY", "WEEKDAY", "HOUR", "MINUTE", "SECOND"):
            runtime[f"{stamp}.{part}"] = "USInt"
    if not elevator:
        return {1: {}, 30000: runtime, 30002: {}, 30003: {"lnD": "LInt"}, 30004: {}, 30005: {}, 30006: {},
                30007: {}, 30008: {}}

    # The interface index includes the names of both nested library instances,
    # followed by their public members. Only the leaves appear in the snapshot.
    main = dict.fromkeys(("EStopRelease", "EStopAckRequired", "DoorRelease", "ResetEdgeMem",
                          "instEStop.E_STOP", "instEStop.ACK_NEC", "instEStop.ACK", "instEStop.Q",
                          "instEStop.Q_DELAY", "instEStop.ACK_REQ", "instAckGlobal.ACK_GLOB"), "Bool")
    main.update({"instEStop.TIME_DEL": "Time", "instEStop.DIAG": "Byte"})
    io = dict.fromkeys(("PASS_ON", "ACK_NEC", "ACK_REI", "IPAR_EN", "DISABLE", "PASS_OUT",
                        "QBAD", "ACK_REQ", "IPAR_OK", "DISABLED"), "Bool")
    io["DIAG"] = "Byte"
    return {7: main, 30000: runtime, 30002: io, 30003: {}, 30004: {"lnD": "LInt"}, 30005: {}, 30006: {},
            30007: {}, 30008: {}, 30009: {}, 30010: io, 30011: {}, 30012: {}, 30013: {}}


def verify(engine, project, work):
    if project.name.startswith("Elevator_TIA_V20_Safety"):
        expected = reference(True)
    elif project.name == "Tank_Level_Control_TIA_V20.ap20":
        expected = reference(False)
    else:
        raise ValueError(f"Unknown V20 reference project {project.name}")
    scope = work / "scope.json"
    scope.write_text(json.dumps({"standard_only": False, "blocks": [
        {"plc": "PLC_2", "db_number": n} for n in expected]}), encoding="utf-8")
    scanned, exported = work / "scanned.sqlite", work / "exported.sqlite"
    subprocess.run([engine, "review-project", project, scanned, scope], check=True)
    subprocess.run([engine, "review-export", scanned, exported], check=True)
    for file in (scanned, exported):
        with closing(sqlite3.connect(file)) as db:
            assert db.execute("SELECT db_number,optimized FROM blocks ORDER BY db_number").fetchall() == [
                (n, 1) for n in sorted(expected)]
            for n, fields in expected.items():
                rows = db.execute("SELECT path,data_type,layout_bit,absolute_address,address_status "
                                  "FROM members WHERE db_number=? ORDER BY path", (n,)).fetchall()
                assert rows == [(path, fields[path], None, None, "symbolic-only") for path in sorted(fields)], (file, n, rows)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--engine", required=True, type=Path)
    parser.add_argument("--project", required=True, type=Path)
    args = parser.parse_args()
    with TemporaryDirectory() as tmp:
        verify(args.engine.resolve(), args.project.resolve(), Path(tmp))
    print(f"Verified {args.project.name} safety interfaces in the scan and reopened export.")
