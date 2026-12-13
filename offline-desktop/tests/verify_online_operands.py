"""Check every native snapshot operand against the desktop S7 driver without a PLC."""

import argparse
from contextlib import closing
import json
from pathlib import Path
import sqlite3

from snap7 import PLC4XTag

from scan_ui.online_s7 import _operand, _tag, _wire_tag


def check(directory):
    projects = total = headers = 0
    for line in (directory / "results.jsonl").read_text(encoding="utf-8").splitlines():
        result = json.loads(line)
        if result["status"] == "regression":
            raise ValueError(f"Unverified snapshot for {result['project']}")
        expected = result.get("counts", {}).get("absolute", 0)
        if not expected:
            continue
        path = directory / f"{result['index']}.sqlite"
        with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
            count = 0
            for number, bit, address, kind in db.execute(
                "SELECT db_number,layout_bit,absolute_address,data_type FROM members "
                "WHERE absolute_address IS NOT NULL"
            ):
                operand, dtype = _operand(address, kind)
                if dtype in ("STRING", "WSTRING"):
                    # Only the header address is known before reading the PLC.
                    tag = PLC4XTag.parse(f"{operand}:{dtype}[0]")
                    headers += 1
                else:
                    tag = _tag(None, operand, dtype)
                wire = _wire_tag(tag)
                if (wire.db_number, wire.byte_offset * 8 + wire.bit, wire.size) != (number, bit, tag.size):
                    raise ValueError(f"{path}: {address} ({kind}) differs from {wire!r}")
                count += 1
            if count != expected:
                raise ValueError(f"{path}: expected {expected} addresses, got {count}")
            projects += 1
            total += count
    if not total:
        raise ValueError("No S7 addresses in the supplied corpus")
    print(f"{projects} projects, {total} addresses verified, including {headers} string headers")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path, help="Output of verify_native_corpus.py")
    check(parser.parse_args().directory)
