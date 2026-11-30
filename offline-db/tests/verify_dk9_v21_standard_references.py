"""Check fixed and volatile storage in the DK9 V21 standard user DBs."""

import argparse
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import subprocess
from tempfile import TemporaryDirectory


PN = range(1041, 1049)
RFID = (1113, 1144, 1203, 1254, 1313, 1373)


def panel_fields():
    # DB_PANEL_DEV_REL: 80-bit header, then UDT_PANEL_DEV_REL with 1001
    # standard 80-bit structures. The optimized stride would be 528 bits.
    for i, name in enumerate(("iMaxNrOfElements", "iMaxNrOfOPs", "iSpare")):
        yield name, "Int", i * 16
    for i in range(32):
        yield f"axDeselectAll[{i + 1}]", "Bool", 48 + i
    for index in range(1001):
        prefix = f"astDevs.astDevRef[{index}]"
        origin = 80 + index * 80
        for field, offset in (("axOPRel", 0), ("axOPSel", 32)):
            for i in range(32):
                yield f"{prefix}.{field}[{i + 1}]", "Bool", origin + offset + i
        yield prefix + ".iMultiSelType", "Int", origin + 64


def check(db):
    panel = {}
    for path, typ, bit in panel_fields():
        address = f"DB75.DBX{bit // 8}.{bit % 8}" if typ == "Bool" else f"DB75.DBW{bit // 8}"
        panel[path] = (typ, bit, address, "absolute")
    actual = {path: tuple(values) for path, *values in db.execute(
        "SELECT path,data_type,layout_bit,absolute_address,address_status FROM members WHERE db_number=75")}
    assert actual == panel, "DB75 standard array extents or leaf addresses differ"

    def field(number, path, typ, bit, address, status="absolute"):
        rows = db.execute("SELECT data_type,layout_bit,absolute_address,address_status FROM members "
                          "WHERE db_number=? AND path=?", (number, path)).fetchall()
        assert rows == [(typ, bit, address, status)], (number, path, rows)

    # All eight DBs are separate instances of the same checked user UDT.
    # Its metadata begins at 1216 bits and its last two flags at 1264 bits.
    for n in PN:
        assert db.execute("SELECT count(*),count(absolute_address) FROM members WHERE db_number=?",
                          (n,)).fetchone() == (198, 198)
        field(n, "udtSM1.b0x0_Auto", "Bool", 0, f"DB{n}.DBX0.0")
        field(n, "udtMetaData.iDbNumber", "Int", 1232, f"DB{n}.DBW154")
        field(n, "udtMetaData.xIsNewDB", "Bool", 1265, f"DB{n}.DBX158.1")

    # Named TypeInfo entries with LIDs 102 and 16 respectively store the
    # independent 16-bit byte positions twice: C8 05 C8 05 and A8 00 A8 00.
    field(1040, "IwHW_IOSYSTEM", "HW_IOSYSTEM", 11840, "DB1040.DBW1480")
    for n in RFID:
        field(n, "HardWareID", "HW_IO", 1344, f"DB{n}.DBW168")
        field(n, "Skid_No", "String[4]", 4960, f"DB{n}.DBB620")
        # Controller is an instance of IC-KP2-1H_SingleFrame. Its compiled
        # layout has 3680 volatile bits and no standard extent.
        assert db.execute("SELECT count(*),count(layout_bit),count(absolute_address),min(address_status),"
                          "max(address_status) FROM members WHERE db_number=? AND path LIKE 'Controller.%'",
                          (n,)).fetchone() == (449, 0, 0, "symbolic-only", "symbolic-only")


def verify(engine, project, work):
    scope = work / "scope.json"
    scope.write_text(json.dumps({"standard_only": True, "blocks": [
        {"plc": "630TJH3-DK9", "db_number": n} for n in (75, 1040, *PN, *RFID)]}), encoding="utf-8")
    scan, exported = work / "read.sqlite", work / "export.sqlite"
    subprocess.run([engine, "review-project", project, scan, scope], check=True)
    subprocess.run([engine, "review-export", scan, exported], check=True)
    for file in (scan, exported):
        with closing(sqlite3.connect(file)) as db:
            check(db)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--engine", required=True, type=Path)
    parser.add_argument("--project", required=True, type=Path)
    args = parser.parse_args()
    with TemporaryDirectory() as tmp:
        verify(args.engine.resolve(), args.project.resolve(), Path(tmp))
    print("16 DK9 V21 standard blocks verified on scan and reopened export.")
