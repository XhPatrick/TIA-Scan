"""Check the two stored TCON_IP_v4 identifiers in the KKD V16 and Modbus V18 projects."""

import argparse
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import subprocess
from tempfile import TemporaryDirectory
from xml.etree import ElementTree as ET


def connection_structs(project):
    name = ET.parse(project).getroot().get("Name")
    if name == "997CS100_KKD" and project.suffix.lower() == ".ap16":
        # KKD's compiled frame dictionary starts at bytes 0, 52, 104, 156, 208.
        # Each frame's standard CONNECT member starts two bytes into the frame.
        return [(number, f"Frame{i + 1}.CONNECT", i * 52 + 2)
                for number in (27, 28, 31) for i in range(5)]
    if project.suffix.lower() == ".ap18":
        if name == "LVTN":
            return [(1, "SERVER", 0), (14, "CLIENT_write", 0)]
        if name in ("TripleAdd", "MachineJob", "CrossLamp"):
            return [(3, "MBServer" if name == "CrossLamp" else "MB_Server", 0)]
    raise ValueError(f"Unrecognized connection parameter reference project: {project}")


def verify(engine, project, work):
    # Standard TCON_IP_v4 1.0.9 stores InterfaceId and ID at bits 0 and 16.
    fields = (("InterfaceId", "HW_ANY", 0), ("ID", "CONN_OUC", 2))
    expected = {(number, f"{prefix}.{member}", dtype, (byte + delta) * 8,
                 f"DB{number}.DBW{byte + delta}", "absolute")
                for number, prefix, byte in connection_structs(project) for member, dtype, delta in fields}

    def run(*args):
        return subprocess.check_output([engine, *args], encoding="utf-8", timeout=120)

    source = work / "source.sqlite"
    run("read", project, source)
    with closing(sqlite3.connect(source)) as db:
        actual = db.execute("""SELECT db_number,path,data_type,layout_bit,absolute_address,address_status
                               FROM members WHERE data_type IN ('HW_ANY','CONN_OUC') AND layout_bit IS NOT NULL""")
        assert set(actual) == expected
        symbolic = db.execute("""SELECT layout_bit,absolute_address,address_status FROM leaves
                                 JOIN blocks ON blocks.id=leaves.block_id
                                 WHERE data_type IN ('HW_ANY','CONN_OUC') AND optimized=1""")
        assert set(symbolic) == {(None, None, "symbolic-only")}

    number, path, dtype, bit, address, status = sorted(expected)[-1]
    selected = work / "selected.sqlite"
    run("export", source, selected, "--address", address)
    row, = [json.loads(line) for line in run("list", selected).splitlines()]
    assert tuple(row[key] for key in ("db_number", "path", "data_type", "layout_bit", "absolute_address",
                                      "address_status")) == (number, path, dtype, bit, address, status)
    print(f"{project.name}: verified {len(expected)} stored identifiers, optimized identifiers and exact-address export.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--engine", required=True, type=Path)
    parser.add_argument("--project", required=True, type=Path, action="append")
    args = parser.parse_args()
    for project in args.project:
        with TemporaryDirectory() as folder:
            verify(args.engine.resolve(), project.resolve(), Path(folder))
