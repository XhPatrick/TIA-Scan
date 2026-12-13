"""Verify direct and split system registrations in the original V16 and V20 projects."""

import argparse
from collections import Counter
from contextlib import closing
import json
from pathlib import Path
import re
from shutil import copyfile
import sqlite3
import struct
import subprocess
from tempfile import TemporaryDirectory
import zlib

from verify_v20_compiler_db_visibility import offsets, u32


def edit_declaration(raw, start, before, after):
    """Keep the native page and record extents while editing one XML declaration."""
    record = raw[start:start + u32(raw, start)]
    for match in re.finditer(rb"\x78[\x01\x5e\x9c\xda]", record):
        decoder = zlib.decompressobj()
        try:
            page = decoder.decompress(record[match.start():])
        except zlib.error:
            continue
        if not decoder.eof or before not in page:
            continue
        size = len(record) - match.start() - len(decoder.unused_data)
        assert len(after) <= len(before)
        changed = zlib.compress(page.replace(before, after.ljust(len(before)), 1), 9)
        assert len(changed) <= size
        return start + match.start(), changed.ljust(size, b"\0")
    raise AssertionError(before)


TIMER = {"PT": "Time", "ET": "Time", "IN": "Bool", "Q": "Bool"}
TCP = {"InterfaceId": "HW_ANY", "ID": "CONN_OUC", "ConnectionType": "Byte", "ActiveEstablished": "Bool",
       **{f"RemoteAddress.ADDR[{i}]": "Byte" for i in range(1, 5)}, "RemotePort": "UInt", "LocalPort": "UInt"}
V16_DBS = {122, 123, 124, 125, 126, 130, 131, 132, 133, 134, 135, 136, 140, 141, 142, 143, 144, 145,
           148, 150, 151, 152, 153, 154, 160, 161, 180, 187}
G2 = {"LGS_NONTHAVEJ.ap20": (33, 386), "LGS_BANPONG.ap20": (4, 32)}
DLDS = {
    "0.数据管理单元": [2, 4, 5],
    "1.自动供料单元": [10, 14, 16, 19, 21, *range(23, 33), 35, *range(38, 47)],
    "2.智能分拣单元": [3, 4, 5, *range(7, 15), *range(16, 19), *range(20, 24), 25, 26, 27],
    "3.智能仓储单元": [7, 9, *range(13, 17), 18, 19, *range(28, 34), 35, *range(37, 43), *range(45, 62)],
}
HYDRO = {3, *range(15, 40), 43, *range(46, 58), 71, 75, 76, 80, 81, 85, 86, 90}


def check_g2(name, fields, inputs):
    if name == "TCP":
        assert fields == TCP
    elif name == "MB":
        for prefix in ("WRITE.", "READ.", "SERVER."):
            assert {k.removeprefix(prefix): v for k, v in fields.items() if k.startswith(prefix)} == TCP
    elif name == "Control_Panel_DB":
        assert inputs == ["TCON_IP_v4"] * 3
    elif name in ("MB_CLIENT_WRITE_DB", "MB_CLIENT_READ_DB"):
        assert len(fields) == 361 and fields["TEMP_DATA[263]"] == "Byte"
        for timer in ("rcv_timer.", "wd_timer."):
            assert {k.removeprefix(timer): v for k, v in fields.items() if k.startswith(timer)} == TIMER
        assert fields["Func_Code_23_saved.mb_data_addr_read"] == "Word"
    elif name == "MB_SERVER_DB":
        assert len(fields) == 638 and fields["TEMP_DATA[0]"] == fields["TEMP_DATA[262]"] == "Byte"
        for i in range(1, 9):
            for field in ("data_type", "db", "start", "length"):
                assert fields[f"Data_Area_Array[{i}].{field}"] == "UInt"
    elif name == "TSEND_C_DB":
        assert len(fields) == 70 and fields["s_ConID"] == "CONN_OUC"
        assert fields["s_TSEND.ID"] == fields["s_TUSEND.ID"] == "CONN_OUC"
    elif name != "STAT":
        assert fields == TIMER
        return "timer"
    return name


def check_fields(db, project):
    totals = Counter()
    selected = None
    if project == "Hydroelectric Power Plant.ap20":
        selected = HYDRO | {58}
    elif project.endswith(".ap16") and project != "DLDS-532_V16.ap16":
        selected = V16_DBS | ({14, 15, 18} if project.startswith("pro_") else set())
    for block, plc, number, name, optimized in db.execute("SELECT id,plc,db_number,db_name,optimized FROM blocks"):
        if selected is not None and number not in selected:
            continue
        assert optimized
        fields, inputs = {}, []
        rows = db.execute("SELECT section,path,data_type,layout_bit,absolute_address,address_status "
                          "FROM leaves WHERE block_id=?", (block,))
        for section, path, kind, bit, address, status in rows:
            assert (bit, address, status) == (None, None, "symbolic-only")
            if section == "InOut":
                inputs.append(kind)
            fields[path] = kind
        if project in G2:
            totals[check_g2(name, fields, inputs)] += 1
        elif project == "DLDS-532_V16.ap16" and (plc, number) == ("0.数据管理单元", 4):
            assert fields == {"MES下单请求": "Bool", "一站可接收": "Int", "三站已完成": "Int",
                              "产线可接收订单": "Bool", "订单下发步骤": "Int", "沿": "Bool"}
            totals["compact"] += 1
        elif project == "DLDS-532_V16.ap16" and (plc[0], number) in (("1", 38), ("2", 16), ("3", 35), ("3", 41)):
            assert fields == TCP
            totals["connection"] += 1
        elif project == "Hydroelectric Power Plant.ap20" and number == 58:
            assert sum(key.endswith(".TV") for key in fields) == 5
            assert sum(key.endswith(".S1") for key in fields) == 5
            assert not any(key.startswith(("Base.", "HMI_INFO")) for key in fields)
            totals["graph"] += 1
        else:
            assert fields == TIMER, (plc, number, name)
            totals["timer"] += 1
    if project in G2:
        plcs, timers = G2[project]
        assert totals == {"timer": timers, **{name: plcs for name in (
            "MB_CLIENT_WRITE_DB", "MB_CLIENT_READ_DB", "MB_SERVER_DB", "TSEND_C_DB", "MB", "TCP", "STAT", "Control_Panel_DB")}}
    elif project == "Hydroelectric Power Plant.ap20":
        assert totals == {"timer": 47, "graph": 1}
    elif project == "DLDS-532_V16.ap16":
        assert totals == {"timer": 82, "connection": 4, "compact": 1}
    else:
        assert totals == {"timer": 31 if project.startswith("pro_") else 28}


def verify(engine, project, work):
    if project.name not in G2 and project.name not in ("Laminadora_Original_20260817_1145.ap16",
            "pro_2EV_N_20260817_1148.ap16", "Hydroelectric Power Plant.ap20", "DLDS-532_V16.ap16"):
        raise ValueError(project)
    local = copyfile(project, work / project.name)
    system = work / "System"
    system.mkdir()
    source = project.parent / "System"
    index = offsets(copyfile(source / "PEData.idx", system / "PEData.idx").read_bytes())
    store = copyfile(source / "PEData.plf", system / "PEData.plf")
    src, export = work / "source.sqlite", work / "export.sqlite"
    if project.name == "DLDS-532_V16.ap16":
        spec = work / "scope.json"
        blocks = [{"plc": plc, "db_number": number} for plc, numbers in DLDS.items() for number in numbers]
        spec.write_text(json.dumps({"blocks": blocks, "standard_only": False}), encoding="utf-8")
        subprocess.run([engine, "read-scope", local, src, spec], check=True)
    else:
        subprocess.run([engine, "read", local, src], check=True)
    subprocess.run([engine, "export", src, export], check=True)
    for path in (src, export):
        with closing(sqlite3.connect(path)) as db:
            check_fields(db, project.name)

    raw = store.read_bytes()
    plc = {"LGS_NONTHAVEJ.ap20": "LGS_01", "LGS_BANPONG.ap20": "LGS_1",
           "DLDS-532_V16.ap16": "1.自动供料单元", "Hydroelectric Power Plant.ap20": "PLC_1"}.get(project.name, "PLC")

    def reject(number, position, change):
        store.write_bytes(raw[:position] + change + raw[position + len(change):])
        output = work / "rejected.sqlite"
        result = subprocess.run([engine, "read", local, output, "--db", str(number), "--plc", plc], capture_output=True)
        assert result.returncode and not output.exists(), result.stderr

    def break_vector(number, declaration, vector, kind, key):
        start = index[0x22160C, declaration]
        pos = start + u32(raw, start + vector)
        entry = struct.pack("<IQ", kind, key)
        which = raw.index(entry, pos + 12, pos + 12 + 12 * u32(raw, pos + 8))
        reject(number, which, struct.pack("<IQ", kind, 0))

    def replace(number, key, old, new):
        start = index[key]
        assert len(old) == len(new)
        reject(number, raw.index(old, start, start + u32(raw, start)), new)

    if project.name == "LGS_NONTHAVEJ.ap20":
        break_vector(9, 0xC3C, 144, 0x22160C, 0xCA6B)
        break_vector(9, 0xC3C, 152, 0x221004, 0xCA52)
        break_vector(1, 0x146C, 144, 0x22160C, 0xC930)
        break_vector(4, 0x146C, 144, 0x22160C, 0xC932)
        break_vector(2, 0x146C, 160, 0x22160C, 0x146D)
        address = index[0x22160C, 0x146D]
        reverse = raw.index(struct.pack("<IIQ", 0x222610, 0x22160C, 0x146C), address, address + u32(raw, address))
        reject(2, reverse + 8, bytes(8))
        break_vector(10, 0x14A0, 144, 0x22160C, 0xCA68)
        break_vector(11, 0x29F3, 152, 0x221001, 0xCA56)
        break_vector(16, 0x552D, 160, 0x22160C, 0x552B)
        replace(10, (0x22160C, 0x14A0), b"6.0.56/", b"6.0.57/")
        replace(1, (0x22160B, 0xC938), b'SlotNo="2"', b'SlotNo="1"')
        replace(4, (0x22160C, 0x146D), b"Array[1..4] of Byte", b"Array[1..5] of Byte")
    elif project.name == "LGS_BANPONG.ap20":
        client = index[0x22160C, 0x14A0]
        reverse = raw.index(struct.pack("<IIQ", 0x222610, 0x22160C, 0x1919), client, client + u32(raw, client))
        reject(7, reverse + 8, bytes(8))
        for key, before, after, reason in (
            (0x6E92, b'Name="Constant"', b'Name="InOut"', "重复的 InOut 分区"),
            (0x552D, b'<Member ID="121" Name="TSEND"', b'<Member ID="120" Name="TSEND"', "重复的成员编号 120"),
        ):
            pos, change = edit_declaration(raw, index[0x22160C, key], before, after)
            store.write_bytes(raw[:pos] + change + raw[pos + len(change):])
            scope, partial = work / "all.json", work / f"{key}.sqlite"
            scope.write_text('{"standard_only":false,"blocks":null}', encoding="utf-8")
            subprocess.run([engine, "review-project", local, partial, scope], check=True)
            catalog = json.loads(subprocess.check_output([engine, "catalog", partial]))
            assert catalog["is_subset"] and len(catalog["blocks"]) == 64
            errors = [b for b in catalog["blocks"] if b.get("unsupported_reason")]
            assert 0 < len(errors) < 64 and all(reason in b["unsupported_reason"] for b in errors), errors
    elif project.name == "Hydroelectric Power Plant.ap20":
        break_vector(17, 0x55B2, 152, 0x22160C, 0x24BD)
        break_vector(17, 0x55B2, 160, 0x221004, 0x55B3)
        break_vector(58, 0x55B2, 152, 0x22160C, 0x85ED)
        replace(58, (0x22160C, 0x8141), b"GRAPH_BASE/1.0.2/", b"GRAPH_BASE/1.0.1/")
    elif project.name == "DLDS-532_V16.ap16":
        break_vector(10, 0x108C, 148, 0x22160C, 0x306E)
        break_vector(10, 0x108C, 156, 0x221004, 0x10AB)
        plc = "0.数据管理单元"
        replace(4, (0x22160C, 0xFAB4), b'SubPartIndex="4" StdO="0"', b'SubPartIndex="4" StdO="8"')
    else:
        break_vector(122, 0x7D6, 144, 0x22160C, 0x7D9)
        break_vector(122, 0x7D6, 152, 0x221004, 0x7D7)
        registration = index[0x221004, 0x7D7]
        reverse = raw.index(struct.pack("<IIQ", 0x222017, 0x221002, 0x726), registration, registration + u32(raw, registration))
        reject(122, reverse + 8, bytes(8))
    print(f"{project.name}: symbolic fields, export and broken vectors verified.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--engine", type=Path, required=True)
    parser.add_argument("--project", type=Path, required=True, action="append")
    args = parser.parse_args()
    for project in args.project:
        with TemporaryDirectory() as folder:
            verify(args.engine.resolve(), project.resolve(), Path(folder))
