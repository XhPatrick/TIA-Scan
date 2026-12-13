"""Verify V16/V18 S7-1200 symbolic hardware IDs, project library ownership and IEC timers."""

import argparse
from contextlib import closing
import json
from pathlib import Path
from shutil import copyfile
import sqlite3
import struct
import subprocess
from tempfile import TemporaryDirectory
from xml.etree import ElementTree as ET

from verify_v20_compiler_db_visibility import offsets, u32


# DB scopes, timer instances, library interface and referring FB interface.
TIMERS = {
    "Pompa_Air_LAD_V16.ap16": ((1, 2), ("OffTimer", "RunTimer", "StartFeedbackTimer", "StopFeedbackTimer"),
                              0x647, 0x6C4),
    "Palitizer.ap16": ((5,), ("stat_Retract_Timer", "stat_Push_Timeout", "stat_Plate_Timeout",
                             "stat_Eject_Timeout", "push", "EjectTimeout"), 0x4054, 0x4CDF),
    "Soda botlling.ap18": (range(2, 8), ("TIMER",), 0x1F22F, 0x1B758),
}


def check_palitizer_inputs(engine, project, work, index, store, raw):
    # The cylinder FB input 58 and motor FB input 55 denote i_xInterlock.
    # Motor FB input 56 denotes i_xThermalFault. Two motors have both, in opposite order.
    values = {13: (0x488A, ("58",)), 16: (0x48B5, ("56",)), 17: (0x48B8, ("56",)),
              18: (0x48BB, ("56",)), 19: (0x48C6, ("55", "56")), 20: (0x48CA, ("56", "55"))}
    full = work / "full.sqlite"
    subprocess.run([engine, "read", project, full], check=True)
    with closing(sqlite3.connect(full)) as db:
        for number, (interface, params) in values.items():
            pos = index[0x22160C, interface]
            record = raw[pos:pos + u32(raw, pos)]
            node = ET.fromstring(record[record.index(b"<Values"):record.index(b"</Values>") + 9])
            assert [(v.get("p"), v.get("v").lower()) for v in node] == [(p, "true") for p in params]
            for param in params:
                name = "i_xThermalFault" if param == "56" else "i_xInterlock"
                rows = db.execute("SELECT section,data_type,layout_bit,absolute_address,address_status "
                                  "FROM members WHERE db_number=? AND path=?", (number, name))
                assert rows.fetchall() == [("Input", "Bool", None, None, "symbolic-only")]

    # ID 51 is a structured input, so it cannot take a Boolean preset.
    start = index[0x22160C, 0x488A]
    for old, new in ((b'p="58"', b'p="51"'), (b'v="true"', b'v="xxxx"')):
        pos = raw.index(old, start, start + u32(raw, start))
        store.write_bytes(raw[:pos] + new + raw[pos + len(old):])
        rejected = work / "wrong_input.sqlite"
        run = subprocess.run([engine, "read", project, rejected, "--db", "13"], capture_output=True)
        assert run.returncode and not rejected.exists(), run.stderr


def verify(engine, project, work):
    local = copyfile(project, work / project.name)
    system = work / "System"
    system.mkdir()
    source = project.parent / "System"
    index = offsets(copyfile(source / "PEData.idx", system / "PEData.idx").read_bytes())
    store = copyfile(source / "PEData.plf", system / "PEData.plf")
    raw = store.read_bytes()
    scope = json.loads(subprocess.check_output([engine, "scope", local]))["blocks"]
    if project.name == "Palitizer.ap16":
        check_palitizer_inputs(engine, local, work, index, store, raw)
        store.write_bytes(raw)
    if project.name in TIMERS:
        numbers, names, library, parent = TIMERS[project.name]
        timer_fields = {f"{prefix}.{field}": kind for prefix in names
                        for field, kind in (("PT", "Time"), ("ET", "Time"), ("IN", "Bool"), ("Q", "Bool"))}
        expected = dict.fromkeys(numbers, timer_fields)
    else:
        names = ()
        assert project.name.startswith(("MCS500 V10_2 ", "Meca500 V10_2 ", "Meca500 V9_2_2 "))
        assert sorted((b["plc"], b["db_number"]) for b in scope) == [("PLC_1", n) for n in range(1, 4)]
        # FB4 input IDs 84 and 58 carry RIDs 0x02000093 and 0x0200009B at bits 16 and 32.
        # The Robot UDT's ID 51 has RID 0x0200009B. The DBs use optimized access.
        expected = {1: {"HW_DEVICE": "HW_DEVICE", "HW_INTERFACE": "HW_INTERFACE"},
                    2: {"Robot.Robot_HWID": "HW_INTERFACE", "Robot.IOInitialized": "Bool"}}
    for number, fields in expected.items():
        selected, exported = work / f"db{number}.sqlite", work / f"export{number}.sqlite"
        subprocess.run([engine, "read", local, selected, "--db", str(number)], check=True)
        subprocess.run([engine, "export", selected, exported], check=True)
        for path in (selected, exported):
            with closing(sqlite3.connect(path)) as db:
                assert db.execute("SELECT db_number,optimized FROM blocks").fetchall() == [(number, 1)]
                rows = db.execute("SELECT path,data_type,layout_bit,absolute_address,address_status FROM members")
                found = {p: (t, bit, address, status) for p, t, bit, address, status in rows
                         if p in fields or p.split(".", 1)[0] in names}
                assert found == {p: (t, None, None, "symbolic-only") for p, t in fields.items()}, found

    if project.name in TIMERS:
        start = index[0x22160C, library]
        edge = struct.pack("<IIQ", 0x222610, 0x22160C, parent)
        rejected = work / "rejected.sqlite"
        cmd = [engine, "read", local, rejected, "--db", str(numbers[0])]
    elif "V10_2" in project.name:
        # The extra DB2 in both V10_2 projects must have a reciprocal ProjectLib link.
        container, copy = (0x3C11, 0x3C13) if project.name.startswith("MCS") else (0x3421, 0x3423)
        start = index[0x21016, container]
        edge = struct.pack("<IIQ", 0x12030, 0x221002, copy)
        cmd = [engine, "scope", local]
    else:
        return
    pos = raw.index(edge, start, start + u32(raw, start))
    store.write_bytes(raw[:pos + 8] + bytes(8) + raw[pos + 16:])
    run = subprocess.run(cmd, capture_output=True)
    assert run.returncode and not (work / "rejected.sqlite").exists(), run.stderr


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--engine", required=True, type=Path)
    parser.add_argument("--project", required=True, type=Path, action="append")
    args = parser.parse_args()
    for project in args.project:
        with TemporaryDirectory() as folder:
            verify(args.engine.resolve(), project.resolve(), Path(folder))
            print(f"{project.name}: S7-1200 optimized members and export passed.")
