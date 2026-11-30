"""Check both V20 pump instance DBs against the current compiled FB name/type table."""

import argparse
from contextlib import closing
from hashlib import sha256
from pathlib import Path
from shutil import copyfile
import sqlite3
import struct
import subprocess
from tempfile import TemporaryDirectory
import xml.etree.ElementTree as ET


def u32(buf, at):
    return struct.unpack_from("<I", buf, at)[0]


def entries(index):
    assert sha256(index).hexdigest() == "c1deefbb4033d349b9740b4e38b1a2d9c7b14327332a8dc4536f7a26bfd3855e"
    records = {}
    at = 98
    while at < len(index):
        if u32(index, at) == 421:
            at += 421
            continue
        records[struct.unpack_from("<IQ", index, at)] = u32(index, at + 29)
        at += 38
    return records


def compiled_fields(data, start):
    # This revision stores TypeInfo XML uncompressed in the current FB binary.
    offset = start + u32(data, start + 72)
    span = data[offset:offset + u32(data, offset)]
    begin = span.index(b"<TypeInfoContainer")
    xml = ET.fromstring(span[begin:])
    table, = [bytes.fromhex(e.text) for e in xml.findall("TypeInfo")]
    at = table.index(0xAB, 85)
    sections = []
    for tag in (0xAB, 0xAC):
        assert table[at] == tag
        size = int.from_bytes(table[at + 1:at + 3], "big")
        sections.append(table[at + 3:at + 3 + size])
        at += 3 + size
        assert table[at:at + 2] == b"\0\0"
        at += 2
    assert table[at:] == b"\xa2"
    fields, names = sections
    assert u32(fields, 0) == 0x80000004
    rows = []
    for i, name in enumerate(names[:-1].split(b"\0")):
        assert len(name) == name[0] + 1
        kind, shape, group = fields[12 + 16 * i:15 + 16 * i]
        assert shape == 0x8a
        rows.append(({0x90: "Input", 0xa0: "Output"}[group], name[1:].decode(),
                     {0x28: "Bool", 8: "Real", 5: "Int"}[kind], None, None, "symbolic-only"))
    assert len(fields) == 4 + 16 * len(rows) and len(rows) == 8
    return rows


def verify(engine, project, work):
    index = (project.parent / "System/PEData.idx").read_bytes()
    data = (project.parent / "System/PEData.plf").read_bytes()
    records = entries(index)
    expected = compiled_fields(data, records[0x221010, 0x6ea])

    def check(output, numbers):
        with closing(sqlite3.connect(output.resolve().as_uri() + "?mode=ro", uri=True)) as db:
            for n in numbers:
                rows = db.execute("SELECT section,path,data_type,layout_bit,absolute_address,address_status "
                                  "FROM leaves JOIN blocks ON id=block_id WHERE db_number=? ORDER BY leaves.rowid", (n,))
                assert list(rows) == expected, (n, output)

    full, export = work / "full.sqlite", work / "export.sqlite"
    subprocess.run([engine, "read", project, full], check=True)
    subprocess.run([engine, "export", full, export], check=True)
    for output in (full, export):
        check(output, (3, 4))

    system = work / "System"
    system.mkdir()
    clone = work / project.name
    copyfile(project, clone)
    (system / "PEData.idx").write_bytes(index)
    root = records[0x22160c, 0xf17]
    segment = root + u32(data, root + 64)
    xml_start = segment + u32(data, segment + 4) + 46 + 24
    xml = data[xml_start:segment + u32(data, segment)]
    # Declare an InOut member but leave its part absent. Reclaim insignificant
    # XML whitespace to keep the original container and record sizes intact.
    nonempty = xml.replace(b'Name="InOut"', b'Name="InOut" n="1"').replace(b" />", b"/>", 6)
    assert len(nonempty) == len(xml) and ET.fromstring(nonempty).find("Member[@Name='InOut']").get("n") == "1"
    input_start = records[0x22160b, 0xf1c]
    name_pos = data.index(b'Name="RunCmd"', input_start, input_start + u32(data, input_start)) + 6
    links = root + u32(data, root + 76)
    key_pos = data.index(struct.pack("<IIQ", 0x222610, 0x22160c, 0x6f5), links) + 8
    for i, (pos, change) in enumerate(((xml_start, nonempty), (name_pos, b"FunCmd"), (key_pos, struct.pack("<Q", 0x6fb)))):
        copy = bytearray(data)
        copy[pos:pos + len(change)] = change
        (system / "PEData.plf").write_bytes(copy)
        bad = work / f"rejected-{i}.sqlite"
        p = subprocess.run([engine, "read", clone, bad, "--db", "3"], capture_output=True, encoding="utf8")
        assert p.returncode != 0 and not bad.exists(), p.stderr
        control = work / f"control-{i}.sqlite"
        subprocess.run([engine, "read", clone, control, "--db", "4" if i == 2 else "1"], check=True)
        if i == 2:
            check(control, (4,))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--engine", required=True, type=Path)
    parser.add_argument("--project", required=True, type=Path)
    args = parser.parse_args()
    with TemporaryDirectory() as folder:
        verify(args.engine.resolve(), args.project.resolve(), Path(folder))
    print("Both V20 optimized instances, all eight compiled operands, and all three rejection controls passed.")
