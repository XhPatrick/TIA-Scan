"""Check Generation DB22 of masruk/Water-Plant-Control-and-SCADA-Mirpur-MNF-Phase-2
at commit 47dcf71d88bc20a75607931e44eae8f34a633053, including contradictory temporary copies.
"""

import argparse
import hashlib
import json
from pathlib import Path
import shutil
import struct
import subprocess
from tempfile import TemporaryDirectory
import zlib

from compare_tia import cli


BLOCK = "InputMappingLayer_DB"
PLF_SHA = "736378fd1a3475303184ea54827888668a13805ec3c45a5af9b22072fdee1ee8"
# Current IDB and parent FB SearchIndex documents 19126 and 19122 each list these
# 41 instances and seven visible members per instance in this order.
GROUPS = """
ROPCS2033 EDICS2054 ROCF2032 ROPF2038 ROCDF2041 EDIPF2048 EDICDF2050 PHS2016 MFPS2013
ROPPS2042 EDIPPS2046 EDITS2052 ROPTS2036 UV2051C UV2051L RPWCS3027 RPWF3023 DTPWLS3009
RPWPS3026 DTPWTS3008 AVTS3005 AVTS4005 RPWCS4027 RPWF4023 DTPWLS4009 RPWPS4026 DTPWTS4008
UV4024C UV4024L ROPF1052 ROCDF1054 ROCF1056 ROCF1057 SWTLS1064 SWTTS1061 RWPS1011 BMFPS1037
AMFPS1039 HPPS1044 ROPPS1049 ROCCPS1050
""".split()
FIELDS = {name: "Int" for name in ("plcChannel", "alarmHH", "alarmH", "alarmL", "alarmLL", "alarmOOR")}
FIELDS["assetData"] = '"UDTAnalogInputDevice"'


def check_rows(engine, snapshot, request):
    rows = [json.loads(line) for line in cli(engine, "list", snapshot).splitlines()]
    expected = {f"Map_{group}.{field}": dtype for group in GROUPS for field, dtype in FIELDS.items()}
    if len(rows) != 287 or {r["path"] for r in rows} != set(expected):
        raise AssertionError("Unexpected members in DB22 or an expanded IN_OUT reference")
    for row in rows:
        path = row["path"]
        actual = tuple(row[k] for k in ("plc", "db_number", "section", "symbol", "data_type",
                                       "layout_bit", "absolute_address", "address_status"))
        assert actual == ("Generation", 22, "Static", f'"{BLOCK}".{path}', expected[path],
                          None, None, "symbolic-only"), (path, actual)
    for query, paths in [("Map_EDICS2054.assetData", [f'"{BLOCK}".Map_EDICS2054.assetData']), ("DB22.DBW18", [])]:
        request.write_text(json.dumps({"action": "page", "query": query}), encoding="utf8")
        result = json.loads(cli(engine, "review", snapshot, request))
        assert [r["symbol"] for r in result["rows"]] == paths, (query, result)


def u32(data, at):
    return struct.unpack_from("<I", data, at)[0]


def first_compressed_page(store, record, pointer, declaration):
    segment = record + u32(store, record + pointer)
    packet = segment + u32(store, segment + 4)
    if declaration:
        packet += 46
    else:
        while store[packet] >= 128:
            packet += 1
        packet += 1
    pages = u32(store, packet + 15)
    assert store[packet] == 1 and pages == 2
    cursor = packet + 24 + 4 * (pages - 1)
    length, shift = 0, 0
    while True:
        octet = store[cursor]
        cursor += 1
        length |= (octet & 127) << shift
        if octet < 128:
            break
        shift += 7
    page = zlib.decompress(store[cursor:cursor + length])
    assert len(page) == 4096
    return cursor, length, page


def rewrite_page(store, record, field, declaration, edit):
    cursor, size, page = first_compressed_page(store, record, field, declaration)
    updated = edit(page)
    assert updated != page and len(updated) == len(page)
    compressed = zlib.compress(updated, 9)
    assert len(compressed) <= size
    # Keep the original packet framing. Bytes between the zlib end marker and
    # the end of this length-delimited page are padding.
    store[cursor:cursor + size] = compressed.ljust(size, b"\x00")


def fixed_compiled_position(page):
    marker = b"<TypeInfo>"
    start = page.index(marker) + len(marker)
    raw = bytes.fromhex(page[start:start + 2000].decode("ascii"))
    field = raw.index(b"\xab", 85) + 3 + 4
    assert raw[field + 8:field + 12] == bytes.fromhex("11FAC000")
    at = start + 2 * (field + 16)
    assert page[at:at + 8] == b"00000000"
    return page[:at] + b"01000000" + page[at + 8:]


def check_contradictions(engine, project, work, original):
    # The native PLF digest pins the following two current records. The first
    # mutation adds a standard position to the compiled parent row, the second
    # adds the same position to its declaration as well. Both must refuse DB22.
    system = work / "System"
    system.mkdir()
    copy = work / project.name
    shutil.copyfile(project, copy)
    shutil.copyfile(project.parent / "System" / "PEData.idx", system / "PEData.idx")
    for mode in ("compiled standard position", "declared and compiled standard position",
                 "incorrect child Int offset", "child marked standard with volatile-only records"):
        store = bytearray(original)
        if mode.startswith("child marked standard"):
            # FB3 (0x221001:dcc6) keeps its optimized compiled layout. Changing only the access
            # flag must not convert any of the 41 communication offsets to a standard DB address.
            fb = 3412099
            at = fb + u32(store, fb + 104) + 37
            assert store[at] == 1
            store[at] = 0
            reason = "V20 标准区与易失区尚未核验"
        elif mode == "incorrect child Int offset":
            child = 5343217  # current FB3 input part 0x22160b:dd2d, stored uncompressed
            at = store.index(b'StdO="16"', child, child + u32(store, child))
            store[at:at + 9] = b'StdO="24"'
            reason = "与当前编译输入表不符"
        else:
            rewrite_page(store, 24630463, 72, False, fixed_compiled_position)
            if mode.startswith("declared"):
                rewrite_page(store, 5420514, 60, True, lambda page: page.replace(b'StdO="0"', b'StdO="8"', 1))
            reason = "与 V20 父块编译操作数不符"
        (system / "PEData.plf").write_bytes(store)
        output = work / "refused.sqlite"
        run = subprocess.run([engine, "read", copy, output, "--db", "22"], capture_output=True, timeout=90)
        stderr = run.stderr.decode("utf8")
        assert run.returncode and BLOCK in stderr and reason in stderr and not output.exists(), (mode, stderr)


def verify(engine, project, work):
    store = (project.parent / "System" / "PEData.plf").read_bytes()
    assert hashlib.sha256(store).hexdigest() == PLF_SHA, "Expected the pinned WaterPlant V20 project"
    scope = json.loads(cli(engine, "scope", project))
    assert scope["project_version"].startswith("20.") and project.suffix.lower() == ".ap20"
    matched = [b for b in scope["blocks"] if (b["plc"], b["db_number"], b["db_name"]) == ("Generation", 22, BLOCK)]
    assert len(matched) == 1 and not matched[0]["optimized"], matched
    request = work / "request.json"
    request.write_text(json.dumps({"blocks": matched, "standard_only": True}), encoding="utf8")
    snapshot, exported, reopened = (work / n for n in ("review.sqlite", "export.sqlite", "reopened.sqlite"))
    cli(engine, "review-project", project, snapshot, request)
    cli(engine, "review-export", snapshot, exported)
    cli(engine, "review-init", exported, reopened)
    for path in (snapshot, reopened):
        check_rows(engine, path, request)
    check_contradictions(engine, project, work, store)
    print("Generation DB22: 41 optimized children in a standard parent, 246 Ints, 41 IN_OUT references, "
          "search and reopened export verified. Four contradictory native records rejected without a snapshot.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--engine", required=True, type=Path)
    parser.add_argument("--project", required=True, type=Path)
    args = parser.parse_args()
    with TemporaryDirectory() as temp:
        verify(args.engine.resolve(), args.project.resolve(), Path(temp))
