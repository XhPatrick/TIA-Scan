"""Check standard STRUCT arrays against the original DK9 DB TypeInfo records."""

import argparse
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import subprocess
from tempfile import TemporaryDirectory


PLC = "630TJH3-DK9"
BLOCKS = {2: "DB_SKIDDATA_1PLACE", 4: "DB_SKIDDATA_2PLACE", 5: "DB_SKIDDATA_NPLACE",
          6: "DB_SKIDNR_LOCATION", 29: "DB_DATA_POINTERS", 31: "DB_PCS_FIFO_OCC"}


def reference():
    rows = {}
    units = {"Bool": "X", "Date_And_Time": "X", "Int": "W", "DInt": "D", "String[20]": "B"}

    def add(db, path, dtype, byte):
        unit = units[dtype]
        address = f"DB{db}.DB{unit}{byte}" + (".0" if unit == "X" else "")
        rows[db, path] = (PLC, f'"{BLOCKS[db]}".{path}', dtype, byte * 8, address, "absolute")

    # DB4 and DB5 have an outer array of one STRUCT with a nested array.
    # The compiler stores a standard stride of 10 and an optimized stride of 12.
    for db, count in ((2, 80), (4, 2), (5, 40)):
        for i in range(1, count + 1):
            path = f"astSkidData[{i}]" if db == 2 else f"astSkidData[1].astPlace[{i}]"
            byte = (i - 1) * 10
            add(db, path + ".iSkidNr", "Int", byte)
            add(db, path + ".udtCtrlData.diSource", "DInt", byte + 2)
            add(db, path + ".udtCtrlData.diTarget", "DInt", byte + 6)

    # DB6 TypeInfo gives lower bound 1000, count 7000, and six bytes per element.
    for i in range(1000, 8000):
        byte = (i - 1000) * 6
        add(6, f"astSkid[{i}].udtLocation.iDeviceID", "Int", byte)
        add(6, f"astSkid[{i}].udtLocation.iPlace", "Int", byte + 2)
        add(6, f"astSkid[{i}].udtDataSet.xToBeDefined", "Bool", byte + 4)

    for name, offset in (("iLastPointer", 0), ("iNumberOfFreePoint", 2), ("iMaxPointer", 4)):
        add(29, name, "Int", offset)
    add(29, "diRes", "DInt", 6)
    for i in range(1, 301):
        byte = 10 + (i - 1) * 32
        add(29, f"astPointer[{i}].xOccupied", "Bool", byte)
        add(29, f"astPointer[{i}].dtCreated", "Date_And_Time", byte + 2)
        add(29, f"astPointer[{i}].astrUniqueRecognition", "String[20]", byte + 10)

    for i, name in enumerate(("iEle_Max", "iEle_InUse", "iEle_NextOccur", "iEle_NextEmpty")):
        add(31, name, "Int", i * 2)
    for name, base in (("OccurStack", 8), ("EmptyStack", 1008)):
        for i in range(1, 501):
            add(31, f"{name}[{i}].BufferNum", "Int", base + 2 * (i - 1))
    return rows


def verify_search(tool, source, folder):
    request = folder / "search.json"
    address = "DB29.DBB20"
    path = "astPointer[1].astrUniqueRecognition"

    def review(action, **filters):
        request.write_text(json.dumps(dict(action=action, take=100, **filters)), encoding="utf-8")
        return json.loads(subprocess.check_output([tool, "review", source, request]))

    for query in (address, "%db29.dbb20", "DB0029.DBB020"):
        page = review("page", query=query)
        row, = page["rows"]
        assert page["total"] == 1 and (row["path"], row["absolute_address"]) == (path, address)
        result, = map(json.loads, subprocess.check_output([tool, "list", source, "--address", query]).splitlines())
        assert result["path"] == path

    wildcard = review("page", query=address + "%")
    assert {r["absolute_address"] for r in wildcard["rows"]} == {
        address, "DB29.DBB2004", "DB29.DBB2036", "DB29.DBB2068"}
    pointer, = review("page", query="P#DB29.DBX12.0")["rows"]
    assert pointer["path"] == "astPointer[1].dtCreated"
    assert review("check_all", query=address)["checked_count"] == 1
    for name, spec in (("view", {"query": address}), ("picked", {"only_checked": True})):
        request.write_text(json.dumps(spec), encoding="utf-8")
        exported = folder / (name + ".sqlite")
        subprocess.run([tool, "review-export", source, exported, request], check=True)
        row, = map(json.loads, subprocess.check_output([tool, "list", exported]).splitlines())
        assert (row["path"], row["absolute_address"], row["layout_bit"], row["data_type"]) == (
            path, address, 160, "String[20]")


def verify(tool, project, folder):
    request = folder / "blocks.json"
    request.write_text(json.dumps({"standard_only": True, "blocks": [
        {"plc": PLC, "db_number": n} for n in BLOCKS]}), encoding="utf-8")
    source, exported = folder / "source.sqlite", folder / "export.sqlite"
    subprocess.run([tool, "review-project", project, source, request], check=True)
    subprocess.run([tool, "review-export", source, exported], check=True)
    for snapshot in (source, exported):
        expected = reference()
        with closing(sqlite3.connect(snapshot)) as db:
            for n, path, *row in db.execute("SELECT db_number,path,plc,symbol,data_type,layout_bit,"
                                            "absolute_address,address_status FROM members"):
                want = expected.pop((n, path))
                if tuple(row) != want:
                    raise ValueError((snapshot, n, path, row, want))
        if expected:
            raise ValueError(f"{len(expected)} missing rows, e.g. {next(iter(expected))}")
    verify_search(tool, source, folder)
    print(f"{project.name}: {len(reference()):,} original compiled operands, including reopened export.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--engine", type=Path, required=True)
    parser.add_argument("--project", type=Path, required=True)
    args = parser.parse_args()
    with TemporaryDirectory() as tmp:
        verify(args.engine.resolve(), args.project.resolve(), Path(tmp))
