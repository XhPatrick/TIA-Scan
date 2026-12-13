"""Check S7-1200 socket aliases, reference slots and the V20 Modbus RTU memory map."""

import argparse
from contextlib import closing
import json
from pathlib import Path
from shutil import copyfile
import sqlite3
import struct
import subprocess
from tempfile import TemporaryDirectory

from verify_system_type_registration import TCP, edit_declaration
from verify_v20_compiler_db_visibility import offsets, u32


def symbolic(db, number, count):
    rows = db.execute("SELECT path,data_type,layout_bit,absolute_address,address_status FROM members WHERE db_number=?",
                      (number,)).fetchall()
    assert len(rows) == count
    assert all((bit, address, status) == (None, None, "symbolic-only") for _, _, bit, address, status in rows)
    return {key: kind for key, kind, *_ in rows}


def check_sql(db):
    for number, count in ((1, 10479), (2, 26)):
        fields = symbolic(db, number, count)
        prefix = "connectionSettings.interfaceSettings."
        assert {k[len(prefix):]: v for k, v in fields.items() if k.startswith(prefix)} == TCP
        if number == 1:
            assert fields["data"] == '"typeUseCaseSpecificData"'
            assert not any(k.startswith("data.") for k in fields)
            for instance in ("instTcon", "instTrcv", "instTsend", "instTdiscon"):
                assert fields[instance + ".ID"] == "CONN_OUC"


def check_http(db):
    fields = symbolic(db, 2, 3599)
    assert fields["Http.instTRcv.ID"] == fields["Http.instTSendC.s_TUSEND.ID"] == "CONN_OUC"
    assert fields["Http.data"] == "Variant" and fields["Http.responseData"] == "Array[*] of Char"
    assert fields["Http.statParam.paramQDN.ConnPara.RemoteQDN"] == "String[254]"
    prefix = "Http.statParam.paramIP.ConnPara."
    assert {k[len(prefix):]: v for k, v in fields.items() if k.startswith(prefix)} == TCP


def check_modbus(db):
    load = symbolic(db, 1, 280)
    assert load["MB_DB"] == "P2P_MB_BASE" and load["Send_Config.PORT"] == "PORT"
    assert load["Receive_Config.Receive_Conditions"] == load["WRREC.RECORD"] == "Variant"
    assert load["Receive_Conditions.START.SEQ[4].STR[5]"] == "Char"
    drives = symbolic(db, 401, 299)
    assert drives["HW_ID"] == "PORT" and drives["RST_TIMER.PT"] == "Time"
    for i in range(33):
        assert drives[f"DRIVE[{i}].CURRENT"] == "Int"
        assert drives[f"DRIVE[{i}].STW_IN_internal"] == "Word"
    fields = {k: (kind, bit, address, status) for k, kind, bit, address, status in db.execute(
        "SELECT path,data_type,layout_bit,absolute_address,address_status FROM members WHERE db_number=451")}
    assert len(fields) == 2468 and sum(v[2] is not None for v in fields.values()) == 2349
    assert fields["DATA_PTR"] == ("Variant", None, None, "symbolic-only")
    assert not any(k.startswith(("FC", "MB_Header.", "Send_P2P.mySrcVAREF", "Send_P2P.myDstVAREF")) for k in fields)
    for key in ("Send_P2P.REQ", "Receive_P2P.NDR", "Receive_Reset.DONE"):
        assert fields[key] == ("Bool", None, None, "symbolic-only")
    for prefix, lower, upper, start in (("Send_P2P.SendBuffer", 0, 1026, 34),
                                        ("Receive_P2P.ReceiveBuffer", 0, 1027, 1062),
                                        ("INTERNAL_CDATA", 1, 257, 2118)):
        for index in range(lower, upper + 1):
            byte = start + index - lower
            assert fields[f"{prefix}[{index}]"] == ("Byte", byte * 8, f"DB451.DBB{byte}", "absolute")
    assert fields["S_PORT"] == ("Word", 16720, "DB451.DBW2090", "absolute")
    assert fields["mb_timer.PT"] == ("Time", 19040, "DB451.DBD2380", "absolute")
    assert fields["TimeElapsed"] == ("Bool", 19136, "DB451.DBX2392.0", "absolute")


def verify(engine, project, work):
    local = copyfile(project, work / project.name)
    system = work / "System"
    system.mkdir()
    source = project.parent / "System"
    index = offsets(copyfile(source / "PEData.idx", system / "PEData.idx").read_bytes())
    store = copyfile(source / "PEData.plf", system / "PEData.plf")
    src, export = work / "source.sqlite", work / "export.sqlite"
    subprocess.run([engine, "read", local, src], check=True)
    subprocess.run([engine, "export", src, export], check=True)
    check = {"1200_SQL.ap16": check_sql, "iolink-http.ap20": check_http,
             "modbus_example_rev0.ap20": check_modbus}[project.name]
    for snapshot in (src, export):
        with closing(sqlite3.connect(snapshot)) as db:
            check(db)
    raw = store.read_bytes()

    def reject(number, position, value, reason):
        store.write_bytes(raw[:position] + value + raw[position + len(value):])
        output = work / "rejected.sqlite"
        result = subprocess.run([engine, "read", local, output, "--db", str(number)], capture_output=True, encoding="utf-8")
        assert result.returncode == 1 and not output.exists() and reason in result.stderr, result.stderr

    def unlink(number, interface, target, reason, kind=0x22160C):
        start = index[0x22160C, interface]
        relation = 0x222610 if kind == 0x22160C else 0x22260B
        at = raw.index(struct.pack("<IIQ", relation, kind, target), start, start + u32(raw, start))
        reject(number, at, bytes(4), reason)

    if check == check_sql:
        unlink(1, 0x2DD0, 0x12D52, "系统库未指回")
        unlink(1, 0x2DB6, 0x12981, "通信块", 0x221001)
        unlink(2, 0x2DA9, 0x12988, "类型注册", 0x221004)
    elif check == check_http:
        unlink(2, 0x88B, 0xFEF, "系统库未指回")
        unlink(2, 0xCF6, 0xCF5, "系统库未指回")
        start = index[0x22160B, 0xFF3]
        pos = raw.index(b'SlotNo="1"', start, start + u32(raw, start))
        reject(2, pos, b'SlotNo="0"', "开放字符数组")
        in_out = b'<Member ID="4" Name="InOut" SubPartIndex="2" StdO="0" />'
        reject(2, *edit_declaration(raw, index[0x22160C, 0xFEF], in_out, b''), "缺少 InOut 分区")
    else:
        unlink(1, 0x29E71, 0x29E70, "系统库未指回")
        unlink(1, 0x29E46, 0x343D9, "串口子类型", 0x221001)
        unlink(451, 0x29D84, 0x343E5, "串口子类型", 0x221001)
        start = index[0x22160B, 0x2EC5B]
        pos = raw.index(b'stdSize="112"', start, start + u32(raw, start))
        reject(401, pos, b'stdSize="110"', "驱动数组")
        reject(401, *edit_declaration(raw, index[0x22160C, 0x33781], b'Name="Constant"', b'Name="Input"'),
               "重复的 Input 分区")
        reject(451, *edit_declaration(raw, index[0x22160C, 0x29D84], b'Name="Static"', b'Name="Stat"'),
               "缺少 Static 分区")
        for before, after, reason in ((b'claStart="272"', b'claStart="273"', "标准范围"),
                                      (b'AtMemberID="229"', b'AtMemberID="227"', "基础成员偏移"),
                                      (b'AtMemberID="229"', b'AtMemberID="259"', "基础成员 259")):
            reject(451, *edit_declaration(raw, index[0x22160C, 0x29DB7], before, after), reason)
        # A dangling alias must not discard the six other DBs, including
        # the empty one. The strict read above still rejects this project.
        scope, partial = work / "scope.json", work / "partial.sqlite"
        scope.write_text('{"standard_only":false,"blocks":null}', encoding="utf-8")
        subprocess.run([engine, "review-project", local, partial, scope], check=True)
        catalog = json.loads(subprocess.check_output([engine, "catalog", partial]))
        assert catalog["is_subset"] and len(catalog["blocks"]) == 7
        failed, = [b for b in catalog["blocks"] if b.get("unsupported_reason")]
        assert failed["db_number"] == 451 and failed["member_count"] == 0
        assert "基础成员 259" in failed["unsupported_reason"]
        with closing(sqlite3.connect(partial)) as db:
            db.execute("ATTACH DATABASE ? AS original", (str(src),))
            assert db.execute("SELECT count(*) FROM members").fetchone() == (1396,)
            assert not db.execute("SELECT * FROM original.members WHERE db_number != 451 "
                                  "EXCEPT SELECT * FROM main.members").fetchall()
    print(f"{project.name}: native bindings, export, offsets and invalid fixtures verified.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--engine", type=Path, required=True)
    parser.add_argument("--project", type=Path, required=True, action="append")
    args = parser.parse_args()
    for project in args.project:
        with TemporaryDirectory() as folder:
            verify(args.engine.resolve(), project.resolve(), Path(folder))
