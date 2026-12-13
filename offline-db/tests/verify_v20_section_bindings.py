"""Match V20 optimized FB sections against their declarations and compiled dictionaries."""

import argparse
from contextlib import closing
from pathlib import Path
from shutil import copyfile
import sqlite3
import subprocess
from tempfile import TemporaryDirectory

from verify_v20_compiler_db_visibility import offsets, u32


def verify(engine, project, folder):
    work = folder / "source.sqlite"
    subprocess.run([engine, "read", project, work], capture_output=True, check=True)
    with closing(sqlite3.connect(work)) as db:
        counts = db.execute("SELECT count(*),count(absolute_address) FROM members").fetchone()
        blocks = db.execute("SELECT count(*) FROM blocks").fetchone()[0]

        def leaves(number):
            return dict(db.execute("SELECT path,data_type FROM members WHERE db_number=?", (number,)))

        assert counts[1] == 0
        assert "F_SYSINFO.F_PROG_DAT.DAY" in leaves(30000)
        if project.name == "Project1.ap20":
            assert (blocks, counts[0]) == (13, 92)
            info = 0x957
        else:
            assert leaves(2) == {f"button{axis}{direction}": "Bool"
                                 for axis in ("X", "Y", "Z", "E1") for direction in ("+", "-")}
            if project.name == "ACITURRI_V12.ap20":
                assert (blocks, counts[0]) == (46, 648)
                info = 0xD80
            elif project.name == "HEAT-1-CADIZ-S71500_V9.ap20":
                assert (blocks, counts[0]) == (25, 370)
                info = 0x1DAF
            else:
                info = 0x7146
                assert leaves(1)["instSafetyDoor.SFDOOR_Instance_1.ACK"] == "Bool"
                assert db.execute("SELECT db_name FROM blocks WHERE db_number=3").fetchone() == ("SafetyRobotDb",)
                assert not leaves(3)
                if project.name == "HEAT-1-CADIZ-V30.ap20":
                    assert (blocks, counts[0]) == (85, 1430)
                    assert leaves(42) == {"emergencia_estop": "Bool"}
                    assert len(leaves(46)) == 3
                else:
                    assert blocks == 39

    system = folder / "System"
    system.mkdir()
    source = project.parent / "System"
    local = copyfile(project, folder / project.name)
    raw = (source / "PEData.plf").read_bytes()
    index = offsets(copyfile(source / "PEData.idx", system / "PEData.idx").read_bytes())

    def locate(key, marker):
        start = index[key]
        return raw.index(marker, start, start + u32(raw, start))

    changes = [locate((0x22160C, info), b"_BIVE:F_CTRL1_") + 12]
    if info == 0x7146:
        changes.extend([locate((0x22160B, 0xBD3A), b"buttonX+"),
                        locate((0x22160C, 0x7E85), b'RIdSlots="0"') + 10,
                        locate((0x22160C, 0x6F51), b"1.3.15/") + 5])
    if info == 0x1DAF:
        changes.append(locate((0x22160B, 0x3356), b"buttonX+"))
    if project.name == "HEAT-1-CADIZ-V30.ap20":
        changes.append(locate((0x22160B, 0x1BA9E), b"emergencia_estop"))
    for pos in changes:
        damaged = bytearray(raw)
        damaged[pos] ^= 1
        (system / "PEData.plf").write_bytes(damaged)
        bad = folder / f"rejected-{pos}.sqlite"
        result = subprocess.run([engine, "read", local, bad], capture_output=True)
        assert result.returncode == 1 and not bad.exists(), (project.name, pos, result.stderr)
    print(f"{project.name}: {blocks} DBs, {counts[0]} symbolic members, {len(changes)} rejected changes")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--engine", type=Path, required=True)
    parser.add_argument("--project", type=Path, action="append", required=True)
    args = parser.parse_args()
    for project in args.project:
        with TemporaryDirectory() as folder:
            verify(args.engine.resolve(), project.resolve(), Path(folder))
