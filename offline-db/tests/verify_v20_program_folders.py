"""Verify the V20 program tree against the original PLC and bidirectional folder records."""

import argparse
from contextlib import closing
import hashlib
import json
from pathlib import Path
import sqlite3
import subprocess
from tempfile import TemporaryDirectory


# Expected inventories were reconstructed independently from the saved records.
# Each entry covers the PLC, block count, standard count and all names and full group paths.
PROJECTS = {
    "ACITURRI_V12": ("PLC_1", 46, 0, "87777d275400fb39f9d1ba49e00b7b361ce786df46a5c67d389862576d484171"),
    "HEAT-1-CADIZ-V30": ("PLC_1", 85, 0, "99d7ac0b7a8f05654adb90435ec3dc36b97cfd8af9a662c5dd4c7c8697167731"),
    "modbus_example_rev0": ("PLC", 7, 2, "e48a5b6abd8eb52d28529f3f377399c2e98e55ec4e9a1f668cd5b5747371b308"),
}

def digest_rows(rows):
    return hashlib.sha256(json.dumps(rows, separators=(",", ":"), ensure_ascii=True).encode()).hexdigest()


def verify_db402(engine, project):
    with TemporaryDirectory() as directory:
        snapshot = Path(directory) / "DB402.sqlite"
        subprocess.run([engine, "read", project, snapshot, "--plc", "PLC", "--db", "402"], check=True)
        with closing(sqlite3.connect(snapshot)) as db:
            rows = db.execute("select path,data_type,layout_bit,absolute_address from leaves order by path").fetchall()
        # Original declaration, array bounds/strides and the DB/UDT compiled descriptors.
        assert len(rows) == 496 and digest_rows(rows) == "642edb7b3900cc1ad659fe5233551b206013a9b5ffd0371c9f33d437a48adc85"
        print("DB402: all 496 member types, bit locations and addresses match the original.")


def verify(engine, project):
    catalog = json.loads(subprocess.check_output([engine, "scope", project], timeout=120))
    plc, total, standard, digest = PROJECTS[catalog["project_name"]]
    blocks = catalog["blocks"]
    assert catalog["project_version"] == "20.0.0.0" and {b["plc"] for b in blocks} == {plc}
    assert len(blocks) == total and sum(not b["optimized"] for b in blocks) == standard
    rows = sorted((b["db_number"], b["db_name"], b["optimized"], b["folder"]) for b in blocks)
    assert digest_rows(rows) == digest
    print(f"{catalog['project_name']}: {total} blocks match the original CPU, names, access flags and program groups.")
    if catalog["project_name"] == "modbus_example_rev0":
        verify_db402(engine, project)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--engine", type=Path, required=True)
    parser.add_argument("--project", type=Path, action="append", required=True)
    args = parser.parse_args()
    for project in args.project:
        verify(args.engine.resolve(), project.resolve())
