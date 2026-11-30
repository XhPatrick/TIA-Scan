"""Check V15.1 stand_v1 and V17 CPU 416 TIA Alarms instances against their saved MC7 layouts."""

import argparse
from contextlib import closing
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sqlite3
from tempfile import TemporaryDirectory


def reference(project):
    revision = sha256((project.parent / "System/PEData.idx").read_bytes()).hexdigest()
    if revision == "1d5d955283a9c39c82714f9e210b7a2e5d505eaa2968135e7907ce337b0b728a":
        # DB10 and FB6 both contain the same 39 MC7 (storage type, section) pairs.
        # Static BOOLs are interrupted by an INT on the next word boundary.
        groups = (
            ("Input", "Bool", 0, ["G_Auto", '"G_Safety.X50"', "S5", "Operation", "B11", "B12", "B1", "B2", "B31", "B21", "P2"]),
            ("Output", "Bool", 16, ["P6", "P32", "P33", "M11", "M12", "M31", "M32", "M21", "M22", "P5"]),
            ("Static", "Bool", 32, ["X60", "X61", "X62", "X63", "X64", "X64A", "X65", "X66", "X67", "X68", "X69", "Phoi co"]),
            ("Static", "Int", 48, ["Variable"]),
            ("Static", "Bool", 64, ["MWP", "MP6", "MP32", "MP33", "P"]),
        )
        totals = (22, 238)
    elif revision == "dfa394977856a237c5b1886f5ae498e6a76a50175d01ee9f347bf13bb00f3991":
        # DB10 and FB10's MC7 descriptors are 0103 0103 0503 0604 0604 0504 0504.
        # The two DWORDs (06) are declared as C_Alarm_s in the project type dictionary.
        groups = (
            ("InOut", "Bool", 0, ["High", "Low"]), ("InOut", "Int", 16, ["Tank_Inhalt"]),
            ("Static", "C_Alarm_s", 32, ["HighLevel", "LowLevel"]), ("Static", "Int", 96, ["Status", "Tank_Pegel"]),
        )
        totals = (2, 10)
    else:
        raise ValueError(f"Unrecognized MC7 reference project revision: {project}")
    rows = set()
    for section, dtype, start, names in groups:
        width, unit = {"Bool": (1, "X"), "Int": (16, "W"), "C_Alarm_s": (32, "D")}[dtype]
        for i, name in enumerate(names):
            bit = start + i * width
            operand = f"DB10.DB{unit}{bit // 8}" + (f".{bit % 8}" if width == 1 else "")
            rows.add((name, section, dtype, bit, operand, "absolute"))
    return rows, totals


def check(engine, project, work):
    def run(*args):
        return subprocess.check_output([engine, *args], encoding="utf-8", timeout=120)

    def rows(file):
        keys = ("path", "section", "data_type", "layout_bit", "absolute_address", "address_status")
        result = map(json.loads, run("list", file, "--db", "10").splitlines())
        return {tuple(row[key] for key in keys) for row in result}

    expected, totals = reference(project)
    full, selected, exported = (work / (name + ".sqlite") for name in ("full", "selected", "exported"))
    run("read", project, full)
    blocks = json.loads(run("catalog", full))["blocks"]
    assert (len(blocks), sum(block["member_count"] for block in blocks)) == totals
    run("read", project, selected, "--db", "10")
    run("export", full, exported, "--db", "10")
    assert rows(full) == rows(selected) == rows(exported) == expected
    if project.suffix.lower() == ".ap17":
        with closing(sqlite3.connect(selected)) as db, db:
            db.execute("UPDATE db_operand_policy_v1 SET version=2")
            assert db.execute("UPDATE leaves SET absolute_address='DB10.DBW4' WHERE path='HighLevel'").rowcount == 1
        repaired = work / "repaired.sqlite"
        run("export", selected, repaired)
        for old in (selected, repaired):
            assert not run("list", old, "--address", "DB10.DBW4").strip()
            assert json.loads(run("list", old, "--address", "DB10.DBD8"))["path"] == "LowLevel"
    print(f"{project.name}: {len(expected)} MC7 positions and operands passed in full scan, selected scan and export.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--engine", required=True, type=Path)
    parser.add_argument("--project", required=True, type=Path, action="append")
    args = parser.parse_args()
    for project in args.project:
        with TemporaryDirectory() as folder:
            check(args.engine.resolve(), project.resolve(), Path(folder))
