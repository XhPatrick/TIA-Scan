"""Check DB/address/offset/type agreement in scanner-produced snapshots.

This detects internal contradictions. A consistently wrong position requires
separate evidence from the matching project revision.
"""

import argparse
from collections import Counter
from contextlib import closing
from pathlib import Path
import re
import sqlite3


OPERAND = re.compile(r"DB([1-9][0-9]*)\.DB(?:X([0-9]+)\.([0-7])|([BWD])([0-9]+))")
UNITS = {
    "X": "BOOL DATE_AND_TIME DT",
    "B": "BYTE CHAR SINT USINT LINT ULINT LWORD LREAL LTIME LTOD LTIME_OF_DAY LDT LDATE_AND_TIME DTL",
    "W": "INT UINT WORD S5TIME DATE WCHAR HW_ANY HW_IO HW_IOSYSTEM HW_INTERFACE HW_SUBMODULE CONN_OUC",
    "D": "DWORD DINT UDINT REAL TIME TIME_OF_DAY TOD C_ALARM_S",
}
EXPECT = {kind: unit for unit, names in UNITS.items() for kind in names.split()}


def check(path):
    counts = Counter()
    table = """
        SELECT b.plc, b.db_number, b.optimized, l.path, l.section, l.data_type,
               l.layout_bit, l.absolute_address, l.address_status
        FROM blocks AS b JOIN leaves AS l ON l.block_id=b.id
    """
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        for plc, number, optimized, member, section, kind, bit, address, status in db.execute(table):
            counts[status] += 1
            actual_status = "absolute" if address is not None else "layout-only" if bit is not None else "symbolic-only"
            valid = status == actual_status and (bit is None or type(bit) is int and bit >= 0 and not optimized)
            if address is not None:
                operand = OPERAND.fullmatch(address)
                dtype = kind.upper()
                unit = "B" if re.fullmatch(r"W?STRING(?:\[[0-9]+\])?", dtype) else EXPECT.get(dtype)
                valid = valid and operand and bit is not None
                if valid:
                    block, byte_x, sub_bit, width, byte = operand.groups()
                    valid = ((int(block) == number or number == 0 and section == "Global")
                             and (width or "X") == unit
                             and bit == int(byte_x or byte) * 8 + int(sub_bit or 0)
                             and (dtype == "BOOL" or bit % 8 == 0))
            if not valid:
                raise ValueError(f"{path}: {plc} DB{number} {member} ({kind}): {address}, layout_bit={bit}, {status}")
    return counts


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("sources", nargs="+", type=Path, help="Snapshots or directories of *.sqlite files")
    args = parser.parse_args()
    snapshots = set()
    for source in args.sources:
        if source.is_dir():
            files = list(source.glob("*.sqlite"))
            if not files:
                parser.error(f"No snapshots in {source}")
            snapshots.update(path.resolve() for path in files)
        else:
            snapshots.add(source.resolve())
    totals = Counter()
    for snapshot in sorted(snapshots):
        totals.update(check(snapshot))
    print(f"{len(snapshots)} snapshots, {totals.total()} rows: {dict(totals)}")
