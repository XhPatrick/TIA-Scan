"""Check optimized trigger, long timer and double-word counter DBs against their library interfaces."""

import argparse
from contextlib import closing
from pathlib import Path
from shutil import copyfile
import sqlite3
import subprocess
from tempfile import TemporaryDirectory

from verify_v20_compiler_db_visibility import offsets, u32


EDGE = {"CLK": "Bool", "Q": "Bool", "Stat_Bit": "Bool"}
TIMER = {"PT": "LTime", "ET": "LTime", "IN": "Bool", "Q": "Bool"}
COUNTER = {**dict.fromkeys(("CU", "CD", "R", "LD", "QU", "QD"), "Bool"), "PV": "DInt", "CV": "DInt"}
COUNTERS = {f"IEC_Zaehler[{i}].{field}": kind for i in range(3) for field, kind in COUNTER.items()}
# DB number and active library interface from the original DB's part vector.
CASES = {
    "Product Count.ap16": [(4, 0x9E5, EDGE)],
    "门壳冲压.ap20": [(1, 0x3485, EDGE), (3, 0x3892, EDGE)],
    "Lagerbereich_0.ap20": [(3, 0x1CE2, EDGE), (5, 0x1B21, EDGE)],
    "Paketband_mit_Hoehe_2.ap20": [(1, 0x1557, TIMER)],
    "Sortier_Station_0.ap20": [(1, 0x1CEF, COUNTER)],
    "Biegewerkzeug_2.ap20": [(6, 0x1917, COUNTERS)],
}


def verify(engine, project, work):
    system = work / "System"
    system.mkdir()
    local = copyfile(project, work / project.name)
    original = project.parent / "System"
    index = offsets(copyfile(original / "PEData.idx", system / "PEData.idx").read_bytes())
    store = copyfile(original / "PEData.plf", system / "PEData.plf")
    raw = store.read_bytes()
    rejected = work / "invalid.sqlite"
    for number, interface, expected in CASES[project.name]:
        snapshot = work / f"db{number}.sqlite"
        exported = work / f"export{number}.sqlite"
        store.write_bytes(raw)
        read = [engine, "read", local, snapshot, "--db", str(number)]
        subprocess.run(read, check=True)
        subprocess.run([engine, "export", snapshot, exported], check=True)
        for path in (snapshot, exported):
            with closing(sqlite3.connect(path)) as db:
                assert db.execute("SELECT db_number,optimized FROM blocks").fetchall() == [(number, 1)]
                fields = db.execute("SELECT path,data_type,layout_bit,absolute_address,address_status FROM members")
                assert sorted(fields) == sorted((k, v, None, None, "symbolic-only") for k, v in expected.items())

        start = index[0x22160C, interface]
        end = start + u32(raw, start)
        revision = raw.index(b"/1.0.", start, end) + 5
        member = next(iter(expected)).split(".")[-1].encode()
        field = raw.index(b'Name="' + member + b'"', start, end) + len(b'Name="')
        for pos, byte in ((revision, b"9"), (field, b"Z")):
            store.write_bytes(raw[:pos] + byte + raw[pos + 1:])
            result = subprocess.run([engine, "read", local, rejected, "--db", str(number)], capture_output=True)
            assert result.returncode and not rejected.exists(), result.stderr
        print(f"{project.name} DB{number}: {len(expected)} fields, export and rejection checks passed.")

    if project.name == "Biegewerkzeug_2.ap20":
        # DB1 takes a reference to a counter. Only the array in DB6 owns its storage.
        store.write_bytes(raw)
        instance = work / "instance.sqlite"
        read = [engine, "read", local, instance, "--db", "1"]
        subprocess.run(read, check=True)
        with closing(sqlite3.connect(instance)) as db:
            assert db.execute("SELECT path,data_type,layout_bit,absolute_address FROM members "
                              "WHERE path LIKE 'Schritt_Zaehler%'").fetchall() == [
                                  ("Schritt_Zaehler", "IEC_DCOUNTER", None, None)]
        for kind, key, token, replacement in (
            (0x22160C, 0x20C4, b'Section="InOut"', b'Section="Input"'),
            (0x22160B, 0x20BD, b'SlotNo="0"', b'SlotNo="1"'),
        ):
            start = index[kind, key]
            pos = raw.index(token, start, start + u32(raw, start))
            store.write_bytes(raw[:pos] + replacement + raw[pos + len(token):])
            result = subprocess.run([engine, "read", local, rejected, "--db", "1"], capture_output=True)
            assert result.returncode and not rejected.exists(), token


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--engine", required=True, type=Path)
    parser.add_argument("--project", required=True, type=Path, action="append")
    args = parser.parse_args()
    for project in args.project:
        with TemporaryDirectory() as folder:
            verify(args.engine.resolve(), project.resolve(), Path(folder))
