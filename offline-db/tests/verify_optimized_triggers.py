"""Check optimized trigger instances using the original V16 and V20 FB declarations."""

import argparse
from contextlib import closing
from pathlib import Path
from shutil import copyfile
import sqlite3
import struct
import subprocess
from tempfile import TemporaryDirectory
from xml.etree import ElementTree as ET

from verify_v20_compiler_db_visibility import offsets, u32


# DB number, active library interface, CPU-local FB, FB number, names from parent Usage records.
REFERENCES = {
    "MyProject.1.ap16": [
        (6, 0x50F6, 0x51A6, 1002, ["F_TRIG_Instance", "F_TRIG_Instance_1", "F_TRIG_Instance_2"]),
        (6, 0x545F, 0x5461, 1001, ["R_TRIG_Instance"]),
        (8, 0x50F6, 0x51A6, 1002, ["F_TRIG_Last", "F_TRIG_Instance", "F_TRIG_MovingX", "F_TRIG_MovingZ"]),
    ],
    "Smart_Warehouse.ap20": [
        (4, 0x34DA, 0x34DD, 1002, ["Exit_Right_Fall", "Exit_Straight_Fall", "Exit_Left_Fall"]),
    ],
    "Lagerregal_1.ap20": [
        (1, 0x2607, 0x260C, 1002, ["NTRIG_MDB_1B2", "NTRIG_MDB_2B2"]),
    ],
}


def verify(engine, project, work):
    system = work / "System"
    system.mkdir()
    source = project.parent / "System"
    local = copyfile(project, work / project.name)
    index = offsets(copyfile(source / "PEData.idx", system / "PEData.idx").read_bytes())
    store = copyfile(source / "PEData.plf", system / "PEData.plf")
    raw = store.read_bytes()
    for db_number, interface, alias, fb_number, names in REFERENCES[project.name]:
        start = index[0x22160C, interface]
        record = raw[start:start + u32(raw, start)]
        root = ET.fromstring(record[record.index(b"<Root"):record.index(b"</Root>") + 7])
        fields = [(m.get("Name"), m.get("RID")) for m in root.findall("Member/Member")]
        assert fields == [(field, "0x02000001") for field in ("CLK", "Q", "Stat_Bit")]
        expected = {(f"{prefix}.{field}", "Static", "Bool", None, None, "symbolic-only")
                    for prefix in names for field, _ in fields}
        key = f"{db_number}-{fb_number}"
        snapshot, exported = work / f"{key}.sqlite", work / f"{key}-export.sqlite"
        store.write_bytes(raw)
        subprocess.run([engine, "read", local, snapshot, "--db", str(db_number)], check=True)
        subprocess.run([engine, "export", snapshot, exported], check=True)
        for path in (snapshot, exported):
            with closing(sqlite3.connect(path)) as db:
                assert db.execute("SELECT plc,db_number,optimized FROM blocks").fetchall() == [("PLC_1", db_number, 1)]
                rows = db.execute("SELECT path,section,data_type,layout_bit,absolute_address,address_status FROM members")
                assert {row for row in rows if row[0].split(".", 1)[0] in names} == expected

        # Change only the active library revision or only the CPU-local FB number.
        revision = start + record.index(b"/1.0.") + 5
        fb = index[0x221001, alias]
        number = fb + u32(raw, fb + 104) + 33
        assert u32(raw, number) == fb_number and raw[revision] in b"345"
        for position, change in ((revision, b"9"), (number, struct.pack("<I", 1003))):
            store.write_bytes(raw[:position] + change + raw[position + len(change):])
            rejected = work / "rejected.sqlite"
            run = subprocess.run([engine, "read", local, rejected, "--db", str(db_number)], capture_output=True)
            assert run.returncode and not rejected.exists(), run.stderr
        print(f"{project.name} DB{db_number} FB{fb_number}: {len(expected)} fields, export and rejection checks passed.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--engine", required=True, type=Path)
    parser.add_argument("--project", required=True, type=Path, action="append")
    args = parser.parse_args()
    for project in args.project:
        with TemporaryDirectory() as folder:
            verify(args.engine.resolve(), project.resolve(), Path(folder))
