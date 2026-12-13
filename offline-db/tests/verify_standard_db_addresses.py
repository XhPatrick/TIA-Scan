"""Compare 69 DB operands with the original V16/V20 declarations after a whole-project read."""

import argparse
from contextlib import closing
from pathlib import Path
import sqlite3
import subprocess
from tempfile import TemporaryDirectory
from xml.etree import ElementTree as ET
import zlib

from verify_v20_compiler_db_visibility import offsets, u32


# DB number, interface ID, and address count in each original project.
CASES = {
    "Palitizer.ap16": (12, 0x4847, 19),
    "FactoryIO_Template_S7-1200_V20.ap20": (5, 0x34FC, 22),
    "门壳冲压.ap20": (2, 0x3498, 19),
    "物料分拣2.ap20": (2, 0x3492, 9),
}
TYPES = {
    "0x02000001": ("Bool", "X"),
    "0x02000004": ("Word", "W"),
    "0x02000005": ("Int", "W"),
    "0x02000007": ("DInt", "D"),
}


def interface_xml(store, record):
    segment = record + u32(store, record + 64)
    packet = segment + u32(store, segment + 4) + 46
    size = u32(store, packet + 1)
    assert u32(store, packet + 15) == 1
    start = packet + 24
    if store[packet] == 1:
        # These fixtures use a two-byte page length for compressed declarations.
        assert store[start] >= 128 and store[start + 1] < 128
        length = (store[start] & 127) + (store[start + 1] << 7)
        data = zlib.decompress(store[start + 2:start + 2 + length])[:size]
    else:
        assert store[packet] == 0
        data = store[start:start + size]
    assert len(data) == size
    return ET.fromstring(data)


def expected_addresses(project, number, interface):
    system = project.parent / "System"
    index = offsets((system / "PEData.idx").read_bytes())
    store = (system / "PEData.plf").read_bytes()

    def declaration(key):
        return interface_xml(store, index[0x22160C, key]).findall("Member")

    def scalar(field, prefix="", base=0):
        kind, unit = TYPES[field.attrib["RID"]]
        bit = base + int(field.attrib["StdO"])
        assert unit == "X" or bit % 8 == 0
        suffix = f".{bit % 8}" if unit == "X" else ""
        return (number, prefix + field.attrib["Name"], kind, bit, f"DB{number}.DB{unit}{bit // 8}{suffix}")

    for field in declaration(interface):
        if project.name == "Palitizer.ap16":
            name = field.attrib["Name"]
            key = {"Cmd": 0x4CDA, "Sts": 0x4C99}[name]
            for child in declaration(key):
                yield scalar(child, name + ".", int(field.attrib["StdO"]))
        else:
            yield scalar(field)


def verify(engine, project):
    number, interface, count = CASES[project.name]
    expected = sorted(expected_addresses(project, number, interface))
    assert len(expected) == count
    with TemporaryDirectory() as folder:
        snapshot = Path(folder) / "full.sqlite"
        subprocess.run([engine, "read", project, snapshot], check=True)
        with closing(sqlite3.connect(snapshot)) as db:
            actual = db.execute("SELECT db_number,path,data_type,layout_bit,absolute_address "
                                "FROM members WHERE absolute_address IS NOT NULL")
            assert sorted(actual) == expected, project.name
    print(f"{project.name} DB{number}: {count} addresses match the original declarations.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--engine", required=True, type=Path)
    parser.add_argument("--project", required=True, type=Path, action="append")
    args = parser.parse_args()
    for project in args.project:
        verify(args.engine.resolve(), project.resolve())
