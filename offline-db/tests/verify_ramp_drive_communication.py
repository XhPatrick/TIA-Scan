"""Check V17/V18 RampFunction and V20 drive, PWM and two-PLC communication instances."""

import argparse
from contextlib import closing
from pathlib import Path
from shutil import copyfile
import sqlite3
import struct
import subprocess
from tempfile import TemporaryDirectory

from verify_system_type_registration import TCP
from verify_v20_compiler_db_visibility import offsets, u32


LIMITS = ("PositiveRisingSlewRate", "NegativeRisingSlewRate", "PositiveFallingSlewRate",
          "NegativeFallingSlewRate", "UpperLimit", "LowerLimit")
RAMP = {"Input": "Real", "SubstituteOutput": "Real", "ErrorAck": "Bool", "Reset": "Bool",
        "Output": "Real", "ErrorBits": "DWord", "Error": "Bool", "ErrorMode": "Int", "StartMode": "Int",
        "CycleTime.Value": "Real", "CycleTime.EnableMeasurement": "Bool",
        **{name: "Real" for name in LIMITS}, **{name + "_Active": "Bool" for name in LIMITS}}
SPEED = {"EnableAxis": "Bool", "AckError": "Bool", "SpeedSp": "Real", "RefSpeed": "Real", "ConfigAxis": "Word",
         "HWIDSTW": "HW_IO", "HWIDZSW": "HW_IO", "AxisEnabled": "Bool", "Lockout": "Bool", "ActVelocity": "Real",
         "Error": "Bool", "Status": "Word", "DiagId": "Word", "STW1": "Word", "VelocitySP": "Word",
         "ZSW1": "Word", "VelocityAV": "Word"}
PWM = {"PWM": "HW_PWM", "ENABLE": "Bool", "BUSY": "Bool", "STATUS": "Word"}
INSTANCES = {
    "VirtualPLCCodeHMIRIAI.ap17": [(1, 4, RAMP, 0x4904, 0x4918, 0x490E, 1135)],
    "ThreeTank_TIA_V2_FINAL_2026-08-29_20260829_1901.ap20": [(1, 12, SPEED, 0x2986, 0x2994, 0x298C, 301)],
    "TP2 [A2182].ap20": [(1, 2, SPEED, 0x1C46, 0x1C61, 0x1C5A, 301)],
    "S7-12001.ap20": [(1, 1, TCP, 0x877, 0x1042, 0x87D, None), (2, 1, TCP, 0x877, 0x890, 0x88A, None),
                       (1, 2, "SEND", 0x7FC, 0x86F, 0x854, 1030), (2, 5, "RCV", 0x8AB, 0x8E3, 0x8C3, 1031),
                       (2, 2, PWM, 0x1445, 0x144B, 0x1447, 122)],
}


def check(db, plc, number, expected):
    rows = db.execute("SELECT path,data_type,layout_bit,absolute_address,address_status FROM members "
                      "WHERE plc=? AND db_number=?", (f"PLC_{plc}", number)).fetchall()
    assert all((bit, address, status) == (None, None, "symbolic-only") for _, _, bit, address, status in rows)
    fields = {path: kind for path, kind, *_ in rows}
    assert len(fields) == len(rows)
    if isinstance(expected, dict):
        assert fields == expected
        return
    assert len(fields) == (70 if expected == "SEND" else 75)
    assert fields["s_ConID"] == fields["s_TCON.ID"] == "CONN_OUC"
    assert fields["s_TDIAG_Status.InterfaceId"] == "HW_ANY"
    for prefix in ("s_T", "s_TU"):
        assert fields[prefix + expected + ".ID"] == "CONN_OUC"
        assert fields[prefix + expected + ".DATA"] == "Variant"
        if expected == "RCV":
            assert fields[prefix + expected + ".RCVD_LEN"] == "UDInt"


def verify(engine, project, work):
    src, export = work / "source.sqlite", work / "export.sqlite"
    if project.name == "Mooring-Winch-Control-System_V0.5.1.ap18":
        subprocess.run([engine, "read", project, src, "--plc", "PLC_1", "--db", "4"], check=True)
        with closing(sqlite3.connect(src)) as db:
            check(db, 1, 4, RAMP)
        return
    cases = INSTANCES[project.name]
    local = copyfile(project, work / project.name)
    system = work / "System"
    system.mkdir()
    source = project.parent / "System"
    index = offsets(copyfile(source / "PEData.idx", system / "PEData.idx").read_bytes())
    store = copyfile(source / "PEData.plf", system / "PEData.plf")
    subprocess.run([engine, "read", local, src], check=True)
    subprocess.run([engine, "export", src, export], check=True)
    for snapshot in (src, export):
        with closing(sqlite3.connect(snapshot)) as db:
            for plc, number, expected, *_ in cases:
                check(db, plc, number, expected)
    raw = store.read_bytes()

    def reject(position, change):
        store.write_bytes(raw[:position] + change + raw[position + len(change):])
        rejected = work / "rejected.sqlite"
        result = subprocess.run([engine, "read", local, rejected, "--plc", f"PLC_{plc}", "--db", str(number)],
                                capture_output=True)
        assert result.returncode and not rejected.exists(), (plc, number, position, result.stderr)

    def break_link(key, relation, kind, target):
        start = index[0x22160C, key]
        position = raw.index(struct.pack("<IIQ", relation, kind, target), start, start + u32(raw, start))
        reject(position + 8, bytes(8))

    for plc, number, expected, library, instance, program, fb_number in cases:
        break_link(library, 0x222610, 0x22160C, instance)
        if fb_number is None:
            break_link(library, 0x22260B, 0x221004, program)
        else:
            start = index[0x221001, program]
            position = start + u32(raw, start + 104) + 33
            assert u32(raw, position) == fb_number
            reject(position, (fb_number + 1).to_bytes(4, "little"))
        if expected in ("SEND", "RCV"):
            break_link(0x7FE if expected == "SEND" else 0x8AC, 0x222610, 0x22160C, library)
        if expected is RAMP:
            break_link(0x4903, 0x222610, 0x22160C, library)
        start = index[0x22160C, library]
        version = raw.index(b"/", start + 96, start + u32(raw, start)) + 1
        reject(version, b"9")
    print(f"{project.name}: {len(cases)} instances, export and mismatched bindings verified.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--engine", type=Path, required=True)
    parser.add_argument("--project", type=Path, required=True, action="append")
    args = parser.parse_args()
    for project in args.project:
        with TemporaryDirectory() as folder:
            verify(args.engine.resolve(), project.resolve(), Path(folder))
