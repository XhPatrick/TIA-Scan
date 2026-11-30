"""Exercise V20 standard FB classification using local copies of Automatizare_Imbuteliere.ap20."""

import argparse
from contextlib import closing
from hashlib import sha256
import json
from pathlib import Path
import shutil
import sqlite3
import struct
import subprocess
from tempfile import TemporaryDirectory
import xml.etree.ElementTree as ET

from compare_tia import cli


# Active index entries and native object IDs in this exact project.
PARENT = (0x22160C, 0x2CFC)       # FB3, standard, instantiated by DB6
CHILD = (0x22160C, 0x2D55)        # FB2, standard, 46 bytes
STATIC = (0x22160B, 0xFA001)      # New Static part in the disposable copy
CHILD_STATIC = (0x22160B, 0x2D56)
INDEX_ENTRIES = {PARENT: 30004, CHILD: 30232, CHILD_STATIC: 29624}
CHILD_NAME = "Secventa_Imbuteliere"


def u32(data, offset):
    return struct.unpack_from("<I", data, offset)[0]


def set_u32(data, offset, value):
    struct.pack_into("<I", data, offset, value)


def segment(record, field):
    start = u32(record, field)
    return record[start:start + u32(record, start)]


def set_segment(record, field, data):
    set_u32(record, field, len(record))
    record.extend(data)
    set_u32(record, 0, len(record))


def relations(record, field):
    data = segment(record, field)
    count, = struct.unpack_from("<H", data, 2)
    return list(struct.iter_unpack("<IIQ", data[4:4 + 16 * count]))


def set_relations(record, field, links):
    data = struct.pack("<HH", 4 + 16 * len(links), len(links))
    set_segment(record, field, data + b"".join(struct.pack("<IIQ", *link) for link in links))


def xml_segment(record, field):
    data = segment(record, field)
    packet = u32(data, 4) + 46
    assert data[packet] == 0 and len(data) - packet - 24 == u32(data, packet + 1)
    return data, packet


def read_xml(record, field):
    data, packet = xml_segment(record, field)
    return ET.fromstring(data[packet + 24:])


def set_xml(record, field, root):
    data, packet = xml_segment(record, field)
    xml = ET.tostring(root, encoding="utf-8")
    data[packet + 24:] = xml
    set_u32(data, packet + 1, len(xml))
    set_u32(data, 0, len(data))
    set_segment(record, field, data)


def write_control(project, directory, native_index, native_store, case):
    index = bytearray(native_index)
    store = bytearray(native_store)

    def record(key):
        entry = INDEX_ENTRIES[key]
        start = u32(index, entry + 29)
        assert struct.unpack_from("<IQ", index, entry) == struct.unpack_from("<IQ", store, start + 4) == key
        return store[start:start + u32(store, start)]

    def save(key, data, donor=None):
        if donor is None:
            entry = INDEX_ENTRIES[key]
        else:
            entry = len(index)
            original = INDEX_ENTRIES[donor]
            index.extend(index[original:original + 38])
            struct.pack_into("<IQ", index, entry, *key)
            struct.pack_into("<IQ", data, 4, *key)
            index[entry + 12] ^= 0x5A
            data[28] ^= 0x5A
        set_u32(index, entry + 29, len(store) - 32)
        store[-32:-32] = data

    parent, child = record(PARENT), record(CHILD)
    declaration = read_xml(parent, 64)
    child_layout = read_xml(child, 64).find("Offsets")
    assert child_layout.get("stdSize") == "368"
    assert declaration.find("Offsets").get("stdSize") is None
    declaration.find("Offsets").attrib.update(stdSize="800", Flags="0x497")
    slots = [(0x22260F, 0, 0)] * 3 + [(0x22260F, *STATIC)] + [(0x22260F, 0, 0)] * 2
    names = ["Before", "FirstChild", "SecondChild", "AfterSecond"]
    positions = [0, 32, 400, 768]
    chosen = {"scalar": (), "second": (2,)}.get(case, (1, 2))
    misclassified = case in {"wrong-class", "wrong-class-and-offsets"}
    if chosen:
        types = ET.Element("Externals")
        declaration.insert(0, types)
        external = ET.SubElement(types, "ExternalType", SubPartIndex="6", Name=CHILD_NAME,
                                 BlockClass="UDT" if misclassified else "FB", OffsetCRC=child_layout.get("CRC"))
        for ordinal in chosen:
            ET.SubElement(external, "Usage", Path=str(65 + ordinal), Name=names[ordinal])
        slots.append((0x22260F, *CHILD))
        set_relations(child, 76, relations(child, 76) + [(0x222610, *PARENT)])
        save(CHILD, child)
    set_relations(parent, 76, slots + relations(parent, 76))
    set_xml(parent, 64, declaration)
    save(PARENT, parent)

    static = ET.Element("Member")
    for ordinal, (name, position) in enumerate(zip(names, positions)):
        # Contradict the section's separate offset table for the second instance and its successor.
        if case == "wrong-class-and-offsets" and ordinal in (2, 3):
            position = positions[1]
        member = ET.SubElement(static, "Member", ID=str(65 + ordinal), LID=str(20 + ordinal),
                               Name=name, StdO=str(position), RID="0x02000006")
        if ordinal in chosen:
            member.attrib.update(RID="0x91000000" if misclassified else "0x93000002",
                                 Type='"' + CHILD_NAME + '"', SubPartIndex="6")
    offsets = ET.SubElement(static, "Offsets", stdSize="800", Flags="0x497")
    for position in positions:
        ET.SubElement(offsets, "o", o=str(position))
    part = record(CHILD_STATIC)
    assert relations(part, 68) == [(0x222610, *CHILD)]
    set_relations(part, 68, [(0x222610, *PARENT)])
    set_xml(part, 60, static)
    save(STATIC, part, donor=CHILD_STATIC)

    system = directory / "System"
    system.mkdir()
    (system / "PEData.idx").write_bytes(index)
    (system / "PEData.plf").write_bytes(store)
    return Path(shutil.copyfile(project, directory / project.name))


def verify(engine, project):
    native_index, native_store = [(project.parent / "System" / f).read_bytes() for f in ("PEData.idx", "PEData.plf")]
    assert sha256(native_index).hexdigest() == "ee64af8330a6c435df50a918c22d6590890bb67a7674c3acd3c19e2e7545ed57"
    assert sha256(native_store).hexdigest() == "9c2772abce88704d7ce51755a5f65aa1413ce1cca0f4c1e436b053d06f61aeee"
    with TemporaryDirectory() as work:
        db1 = Path(work) / "db1.sqlite"
        cli(engine, "read", project, db1, "--db", "1")
        with closing(sqlite3.connect(db1)) as db:
            actual = dict(db.execute("SELECT path,absolute_address FROM members"))
        assert [actual[p] for p in ("Motor.Pornit", "Temp_Motor.Valoare_GradC", "Ventil_Deschis")] == [
            "DB1.DBX0.0", "DB1.DBD22", "DB1.DBX44.0"]

    for case in ("scalar", "both", "second", "wrong-class", "wrong-class-and-offsets"):
        with TemporaryDirectory() as work:
            directory = Path(work)
            control = write_control(project, directory, native_index, native_store, case)
            catalog = json.loads(cli(engine, "scope", control))
            block, = [b for b in catalog["blocks"] if (b["plc"], b["db_number"]) == ("PLC_1", 6)]
            assert block["db_name"] == "FB3_Alarme" and not block["optimized"]
            request = directory / "scope.json"
            request.write_text(json.dumps({"blocks": [block], "standard_only": True}), encoding="utf-8")
            for command, args in (("read", ("--db", "6")), ("review-project", (request,))):
                output = directory / (command + ".sqlite")
                run = subprocess.run([engine, command, control, output, *args], capture_output=True,
                                     encoding="utf-8", timeout=60)
                if case == "scalar":
                    assert run.returncode == 0, run.stderr
                    with closing(sqlite3.connect(output)) as db:
                        rows = db.execute("SELECT path,absolute_address FROM members ORDER BY layout_bit").fetchall()
                    assert rows == [("Before", "DB6.DBD0"), ("FirstChild", "DB6.DBD4"),
                                    ("SecondChild", "DB6.DBD50"), ("AfterSecond", "DB6.DBD96")]
                else:
                    reason = {"both": "FirstChild", "second": "SecondChild"}.get(case, "当前所有者不是 PLC 数据类型")
                    assert run.returncode and "FB3_Alarme [DB6]" in run.stderr and reason in run.stderr, (case, run.stderr)
                    assert not output.exists(), (case, command, output)
    print("V20 standard UDTs and following member verified. FB and misclassified FB controls rejected without a snapshot.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--engine", required=True, type=Path)
    parser.add_argument("--project", required=True, type=Path)
    arguments = parser.parse_args()
    verify(arguments.engine.resolve(), arguments.project.resolve())
