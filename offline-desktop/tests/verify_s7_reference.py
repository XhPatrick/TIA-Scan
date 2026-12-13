"""Read the independent address CSV against simulated, read-only S7 data blocks."""

import argparse
from collections import defaultdict
from contextlib import closing
import csv
import json
from pathlib import Path
import sqlite3
import struct

from snap7 import Server, SrvArea

from scan_ui.online_s7 import read_s7_batch


def sample(kind, index):
    if kind == "Date_And_Time":
        return bytes.fromhex("24 06 07 10 11 12 00 06"), "2024-06-07T10:11:12.000000"
    if kind == "DTL":
        return bytes.fromhex("07ea0c0a050a0b0c075bcd15"), "2026-12-10 10:11:12.123456789"
    if kind == "Time":
        ms = 1 + index % 999
        return struct.pack(">i", -ms), f"-0:0:0:0.{ms:03d}"
    if kind == "Time_Of_Day":
        return struct.pack(">I", 3723000), "1:02:03"
    if kind in ("String", "String[16]"):
        text = f"PLC{index}"
        return bytes([16, len(text)]) + text.encode("ascii").ljust(16, b"\0"), text
    code, value = {
        "Byte": ("B", index % 256), "USInt": ("B", 255 - index % 256),
        "SInt": ("b", -1 - index % 128), "Int": ("h", -index),
        "Word": ("H", 65535 - index), "UInt": ("H", 32768 + index),
        "DWord": ("I", 0xffffffff - index), "UDInt": ("I", 0x80000000 + index),
        "DInt": ("i", -70000 - index), "Real": ("f", index + 0.25),
    }[kind]
    return struct.pack(">" + code, value), str(value)


def check_plc(rows, db, plc):
    # Place values using only the reference bits. The driver must find them
    # independently using the actual address strings emitted by the scan.
    blocks = defaultdict(bytearray)
    actual = {(number, block, path): (kind, bit, address)
              for number, block, path, kind, bit, address in db.execute(
                  "SELECT db_number,db_name,path,data_type,layout_bit,absolute_address "
                  "FROM members WHERE plc=? AND absolute_address IS NOT NULL", (plc,))}
    targets, expected = [], []
    for i, row in enumerate(rows, 1):
        number, offset = int(row["DB 号"]), int(row["原生声明起始位"])
        key = number, row["块名"], row["成员"]
        scanned = actual.get(key)
        if scanned != (row["类型"], offset, row["扫描绝对地址"]):
            raise AssertionError((plc, key, row, scanned))
        kind, _, address = scanned
        data = blocks[number]
        byte, bit = divmod(offset, 8)
        if kind == "Bool":
            data.extend(bytes(max(0, byte + 1 - len(data))))
            value = bool(i % 2)
            data[byte] |= int(value) << bit
            text = str(value)
        else:
            assert bit == 0, row
            raw, text = sample(kind, i)
            data.extend(bytes(max(0, byte + len(raw) - len(data))))
            data[byte:byte + len(raw)] = raw
        targets.append((address, kind))
        expected.append((True, text))
    with Server(log=False) as server:
        for number, data in blocks.items():
            server.register_area(SrvArea.DB, number, data, read_only=True)
        server.start_to("127.0.0.1", 0)
        port = server.server_socket.getsockname()[1]
        for start in range(0, len(targets), 32):
            batch = targets[start:start + 32]
            reads = read_s7_batch("127.0.0.1", 0, 1, batch, port=port, stopped=lambda: False)
            for i, actual in enumerate(reads, start):
                if actual != expected[i]:
                    raise AssertionError((rows[i], expected[i], actual))
            if len(reads) != len(batch):
                raise AssertionError(f"Received {len(reads)} values for {len(batch)} addresses")
    return len(blocks)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("reference", type=Path)
    parser.add_argument("directory", type=Path, help="Output of verify_native_corpus.py")
    args = parser.parse_args()
    plcs = defaultdict(list)
    kinds = set()
    with args.reference.open(encoding="utf-8-sig", newline="") as stream:
        for row in csv.DictReader(stream):
            plcs[row["工程路径（相对 sc）"], row["PLC"]].append(row)
            kinds.add(row["类型"])
    if not plcs:
        parser.error("Empty address reference")
    results = (args.directory / "results.jsonl").read_text(encoding="utf-8").splitlines()
    snapshots = {r["project"]: args.directory / f"{r['index']}.sqlite"
                 for r in map(json.loads, results) if r["status"] == "full"}
    blocks = 0
    for (project, plc), rows in plcs.items():
        with closing(sqlite3.connect(snapshots[project].resolve().as_uri() + "?mode=ro", uri=True)) as db:
            blocks += check_plc(rows, db, plc)
    print(f"{len(plcs)} PLCs, {blocks} DBs, {len(kinds)} types, {sum(map(len, plcs.values()))} values matched")


if __name__ == "__main__":
    main()
