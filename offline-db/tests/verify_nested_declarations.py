"""Check user FB ownership, nested UDTs, and indexed struct fields on original projects."""

import argparse
from contextlib import closing
from pathlib import Path
from shutil import copyfile
import sqlite3
import struct
import subprocess
from tempfile import TemporaryDirectory

from verify_v20_compiler_db_visibility import offsets, u32


# Representative leaves include both CPU families in S7-1200_19 and the last
# element of each array. Part IDs refer to the active index, not retired records.
CASES = {
    "PLCII_Pro10.ap15_1": (3, 65, [(1, 2, "HOA_Control_Instance_1.Off_PB", "Bool")]),
    "LearningFactory_4_0_24V_V14_TP.ap16": (46, 2051, [
        (0, 17, "Rack_Pos[3,3].di_PosRack_Horizontal", "DInt"),
        (0, 9, "lfb_vertical_Axis.lfb_TON_Wait.PT", "Time"),
        (0, 325, "obNbr", "OB_ANY"),
    ]),
    "S7-1200_19.ap18": (4, 664, [
        (cpu, 1, "Belt1.Dir[1].Interface.Input.Start", "Bool") for cpu in (1, 2)
    ]),
    "Factory IO Linha Completa_20250129_0958.ap18": (
        8, 1353, [(1, 2, "Manipulator 1.Coordinates[10].Axis X", "Int")]),
    "Log Control.ap20": (5, 418, [
        (1, 1, "LogData.Prescription[101].Value", "Real"),
        (1, 1, "LogData.Worning Control[10].Text", "String[20]"),
    ]),
}


def mutations(name, raw, index):
    def locate(kind, key, pattern):
        start = index[kind, key]
        return raw.index(pattern, start, start + u32(raw, start))

    if name == "PLCII_Pro10.ap15_1":
        fb = index[0x221001, 0xC7B]
        yield fb + u32(raw, fb + 104) + 33  # FB number in the current template
        yield locate(0x22160C, 0xD72, b'Name="Constant"') + 6
    elif name == "LearningFactory_4_0_24V_V14_TP.ap16":
        yield locate(0x221003, 0x1DC5F, struct.pack("<IIQ", 0x222017, 0x221002, 0x1DC68)) + 8
        yield locate(0x22160C, 0x1DD21, struct.pack("<IIQ", 0x222610, 0x22160C, 0x1D9C6)) + 8
        yield locate(0x22160C, 0x4D27, struct.pack("<IIQ", 0x222610, 0x22160C, 0x1DD24)) + 8
    else:
        parts = {"S7-1200_19.ap18": [0x18EC3, 0x19A80],
                 "Factory IO Linha Completa_20250129_0958.ap18": [0x1CF3],
                 "Log Control.ap20": [0x1CB2]}
        for part in parts[name]:
            yield locate(0x22160B, part, b'ParentId="') + 10


def verify(engine, project, folder):
    blocks, count, leaves = CASES[project.name]
    snapshot = folder / "native.sqlite"
    subprocess.run([engine, "read", project, snapshot], check=True, capture_output=True)
    with closing(sqlite3.connect(snapshot)) as db:
        assert db.execute("SELECT count(*) FROM blocks").fetchone() == (blocks,)
        assert db.execute("SELECT count(*),count(absolute_address) FROM members").fetchone() == (count, 0)
        for cpu, number, path, dtype in leaves:
            plc = f"PLC_{cpu}" if cpu else "PLC"
            assert db.execute("SELECT data_type FROM members WHERE plc=? AND db_number=? AND path=?",
                              (plc, number, path)).fetchall() == [(dtype,)], path

    system = folder / "System"
    system.mkdir()
    source = project.parent / "System"
    local = copyfile(project, folder / project.name)
    raw = (source / "PEData.plf").read_bytes()
    index = offsets(copyfile(source / "PEData.idx", system / "PEData.idx").read_bytes())
    changes = list(mutations(project.name, raw, index))
    for pos in changes:
        damaged = bytearray(raw)
        damaged[pos] ^= 1
        (system / "PEData.plf").write_bytes(damaged)
        target = folder / f"damaged-{pos}.sqlite"
        result = subprocess.run([engine, "read", local, target], capture_output=True)
        assert result.returncode == 1 and not target.exists(), (pos, result.stderr)
    print(f"{project.name}: {blocks} DBs, {count} symbolic members, rejected {len(changes)} invalid bindings")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--engine", required=True, type=Path)
    parser.add_argument("--project", required=True, action="append", type=Path)
    args = parser.parse_args()
    for project in args.project:
        with TemporaryDirectory() as folder:
            verify(args.engine.resolve(), project.resolve(), Path(folder))
