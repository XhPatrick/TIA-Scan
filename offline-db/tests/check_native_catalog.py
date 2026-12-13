"""Compare V14–V20 project DB headers to an existing verify_native_corpus run.

Use the latest index entries directly, independent of the engine's folder walk.
A DB in a rejected project is counted separately, never added to its results.
"""

import argparse
from collections import Counter
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import struct


def word(data, pos):
    return struct.unpack_from("<I", data, pos)[0]


def name(record, field, offset):
    base = word(record, field)
    start = base + word(record, base + offset)
    return record[start + 1:start + record[start]].decode("utf-8")


def native_inventory(project):
    system = project.parent / "System"
    raw = (system / "PEData.idx").read_bytes()
    entries = {}
    pos = 98
    while pos < len(raw):
        if struct.unpack_from("<II", raw, pos) == (421, 0x70014):
            pos += 421
            continue
        key = struct.unpack_from("<IQ", raw, pos)
        if key[0] in (0x221002, 0x221014, 0x10101C):
            entries[key] = word(raw, pos + 29), raw[pos + 37]
        pos += 38
    if pos != len(raw):
        raise ValueError(f"Invalid index extent in {project}")

    with (system / "PEData.plf").open("rb") as stream:
        def load(key):
            offset, flags = entries[key]
            if flags & 4:
                raise ValueError(f"Deleted object {key} in {project}")
            stream.seek(offset)
            length = int.from_bytes(stream.read(4), "little")
            stream.seek(offset)
            data = stream.read(length)
            if struct.unpack_from("<IQ", data, 4) != key:
                raise ValueError(f"Index mismatch for {key} in {project}")
            return data

        for key, (_, flags) in entries.items():
            if key[0] == 0x10101C or flags & 4:
                continue
            data = load(key)
            info = word(data, 108)
            if not info and flags == 0x20:  # Reference placeholder
                continue
            links = word(data, 132)
            count = struct.unpack_from("<H", data, links + 2)[0]
            relations = [struct.unpack_from("<IIQ", data, links + 4 + n * 16) for n in range(count)]
            owner, = [kind for relation, kind, _ in relations if relation == 0x1200C]
            if owner == 0x21016:  # Master copy in a library
                continue
            if owner != 0x21028 or not info:
                raise ValueError(f"Unclassified data block {key} in {project}")
            cpu, = [(kind, obj) for relation, kind, obj in relations if relation == 0x12003]
            yield key[0], (name(load(cpu), 64, 34), word(data, info + 33), name(data, 84, 31), data[info + 37])


def check(root, output):
    totals = Counter()
    for line in (output / "results.jsonl").read_text(encoding="utf-8").splitlines():
        row = json.loads(line)
        project = root / row["project"]
        raw = list(native_inventory(project))
        snapshot = output / f"{row['index']}.sqlite"
        if row["status"] == "inventory-error":
            if snapshot.exists():
                raise ValueError(f"Rejected inventory produced a snapshot for {project}")
            totals["rejected projects"] += 1
            totals["unbound DBs"] += len(raw)
            continue
        with closing(sqlite3.connect(snapshot.resolve().as_uri() + "?mode=ro", uri=True)) as db:
            columns = "plc,db_number,db_name,optimized"
            actual = db.execute(f"SELECT {columns} FROM blocks").fetchall()
            if db.execute("SELECT 1 FROM sqlite_master WHERE name='scan_failures'").fetchone():
                actual.extend(db.execute(f"SELECT {columns} FROM scan_failures"))
        if sorted(item for _, item in raw) != sorted(actual):
            raise ValueError(f"Saved catalog differs from active DB headers in {project}")
        totals["matched projects"] += 1
        totals["matched DBs"] += len(raw)
        totals["including technology DBs"] += sum(t == 0x221014 for t, _ in raw)
    return dict(totals)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    print(check(args.root, args.output))
