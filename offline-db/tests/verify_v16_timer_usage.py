"""Check V16 MyProject.1.ap16 DB7, whose IEC_TIMER reference omits BlockClass."""

import argparse
from contextlib import closing
from pathlib import Path
from shutil import copyfile
import sqlite3
import struct
import subprocess
from tempfile import TemporaryDirectory

from verify_v20_compiler_db_visibility import offsets, u32


def verify(engine, project, work):
    local = copyfile(project, work / project.name)
    system = work / "System"
    system.mkdir()
    source = project.parent / "System"
    index = offsets(copyfile(source / "PEData.idx", system / "PEData.idx").read_bytes())
    store = copyfile(source / "PEData.plf", system / "PEData.plf")
    raw = store.read_bytes()

    # FB7's current interface 50DA links Static at slot 3 and IEC_TIMER 1.0.6 at slot 6.
    # The latter's ST and RU fields are private, and DB7 is optimized.
    external = b'<ExternalType SubPartIndex="6" Name="IEC_TIMER">'
    usage = b'<Usage Path="51" Name="TON_PalletFull" />'
    parent = index[0x22160C, 0x50DA]
    assert external + usage in raw[parent:parent + u32(raw, parent)]
    expected = {("TON_PalletFull." + name, kind, "Static", None, None, "symbolic-only")
                for name, kind in (("PT", "Time"), ("ET", "Time"), ("IN", "Bool"), ("Q", "Bool"))}
    selected, exported, full = work / "selected.sqlite", work / "exported.sqlite", work / "full.sqlite"
    subprocess.run([engine, "read", local, selected, "--db", "7"], check=True)
    subprocess.run([engine, "export", selected, exported], check=True)
    subprocess.run([engine, "read", local, full], check=True)
    for path in (selected, exported, full):
        with closing(sqlite3.connect(path)) as db:
            assert db.execute("SELECT db_name,optimized FROM blocks WHERE db_number=7").fetchall() == [
                ("TransportPallets_2_DB", 1)]
            rows = db.execute("SELECT path,data_type,section,layout_bit,absolute_address,address_status "
                              "FROM members WHERE db_number=7")
            assert set(rows) == expected

    reverse = struct.pack("<IIQ", 0x222610, 0x22160C, 0x50DA)
    timer = index[0x22160C, 0x50F4]
    for start, old, new in (
        (parent, usage, b" " * len(usage)),
        (parent, usage, usage.replace(b"51", b"52")),
        (parent, external, external.replace(b'"6"', b'"3"')),
        (timer, b"_BIVE:IEC_TIMER/1.0.6/", b"_BIVE:IEC_TIMER/1.0.9/"),
        (timer, reverse, struct.pack("<IIQ", 0x222610, 0x22160C, 0x6126)),
    ):
        assert len(old) == len(new)
        pos = raw.index(old, start, start + u32(raw, start))
        store.write_bytes(raw[:pos] + new + raw[pos + len(old):])
        rejected = work / "rejected.sqlite"
        run = subprocess.run([engine, "read", local, rejected, "--db", "7"], capture_output=True)
        assert run.returncode and not rejected.exists(), run.stderr
    print(f"{project.name} DB7: four symbolic timer fields, export and rejection checks passed.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--engine", required=True, type=Path)
    parser.add_argument("--project", required=True, type=Path)
    args = parser.parse_args()
    with TemporaryDirectory() as folder:
        verify(args.engine.resolve(), args.project.resolve(), Path(folder))
