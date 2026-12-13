import struct
import unittest
from unittest.mock import patch

from snap7 import Client
from snap7.error import S7ConnectionError, S7ProtocolError, S7TimeoutError
from snap7.type import Area

from scan_ui.online_s7 import is_readable_s7, read_s7, read_s7_batch


class AbsoluteTagTests(unittest.TestCase):
    def test_nanoseconds_survive_an_adjacent_read_with_other_types(self):
        targets = [("DB7.DBB0", "LTime"), ("DB7.DBB8", "LTime_Of_Day"), ("DB7.DBB16", "LDate_And_Time"),
                   ("DB7.DBB24", "DTL"), ("DB7.DBW36", "Int")]
        raw = bytearray(struct.pack(">qQQ", 999, 86_399_999_999_999, 123_456_999))
        raw += bytes.fromhex("07ea0c0a050a0b0c") + struct.pack(">Ih", 12, -37)
        with patch.object(Client, "connect"), patch.object(Client, "read_area", return_value=raw) as read:
            result = read_s7_batch("127.0.0.1", 0, 1, targets, stopped=lambda: False)
        read.assert_called_once_with(Area.DB, 7, 0, len(raw))
        self.assertEqual(result, [(True, "0:00:00.000000999"), (True, "23:59:59.999999999"),
                                  (True, "1970-01-01 00:00:00.123456999"),
                                  (True, "2026-12-10 10:11:12.000000012"), (True, "-37")])

    def test_ltime_preserves_negative_submicroseconds_and_second_boundaries(self):
        cases = [
            (0, "0:00:00"),
            (-999, "-1 day, 23:59:59.999999001"),
            (-1001, "-1 day, 23:59:59.999998999"),
            (-999_999_999, "-1 day, 23:59:59.000000001"),
            (-1_000_000_000, "-1 day, 23:59:59"),
            (-1_000_000_001, "-1 day, 23:59:58.999999999"),
        ]
        for ns, expected in cases:
            raw = bytearray(struct.pack(">q", ns))
            with self.subTest(ns=ns), patch.object(Client, "connect"), \
                    patch.object(Client, "read_area", return_value=raw) as read:
                self.assertEqual(read_s7("127.0.0.1", 0, 1, "DB7.DBB8", "LTime"), expected)
                read.assert_called_once_with(Area.DB, 7, 8, 8)

    def test_invalid_long_times_cannot_hide_a_good_value_or_trigger_extra_reads(self):
        targets = [("DB7.DBB0", "LTOD"), ("DB7.DBB8", "LDT"), ("DB7.DBB16", "DTL")]
        raw = bytearray(struct.pack(">QQ", 86_400_000_000_000, 1))
        raw += bytes.fromhex("07ea0c0a050a0b0c") + struct.pack(">I", 1_000_000_000)
        with patch.object(Client, "connect"), patch.object(Client, "read_area", return_value=raw) as read:
            result = read_s7_batch("127.0.0.1", 0, 1, targets, stopped=lambda: False)
        read.assert_called_once_with(Area.DB, 7, 0, len(raw))
        self.assertEqual([ok for ok, value in result], [False, True, False])
        self.assertEqual(result[1][1], "1970-01-01 00:00:00.000000001")

    def test_stored_identifiers_use_unsigned_words_and_alarm_dwords(self):
        identifiers = ("HW_ANY", "HW_IO", "HW_IOSYSTEM", "HW_INTERFACE", "HW_SUBMODULE", "CONN_OUC")
        targets = [(f"DB7.DBW{i * 2}", kind) for i, kind in enumerate(identifiers)]
        targets.append(("DB7.DBD12", "C_Alarm_s"))
        raw = struct.pack(">6HI", 0, 1, 32767, 32768, 65534, 65535, 0xFEDCBA98)

        def read_area(area, db, offset, size):
            self.assertEqual((area, db), (Area.DB, 7))
            return bytearray(raw[offset:offset + size])

        with patch.object(Client, "connect"), patch.object(Client, "read_area", side_effect=read_area):
            values = read_s7_batch("127.0.0.1", 0, 1, targets, stopped=lambda: False)
        self.assertEqual(values, [(True, str(x)) for x in (0, 1, 32767, 32768, 65534, 65535, 0xFEDCBA98)])
        self.assertFalse(is_readable_s7("DB7.DBD0", "HW_ANY"))
        self.assertFalse(is_readable_s7("DB7.DBW0", "C_Alarm_s"))
        self.assertFalse(is_readable_s7("DB7.DBW0", "HW_DEVICE"))

    def test_batch_shares_a_session_and_reports_individual_results(self):
        targets = [("DB8.DBD8", "Real"), ("DB8.DBW4", "Int"), ("DB8.DBX0.1", "Bool")]
        with patch.object(Client, "connect") as connect, patch.object(
                Client, "read_tags", side_effect=S7ProtocolError("partial read")) as batch, patch.object(
                Client, "read_tag", side_effect=[12.5, RuntimeError("unavailable"), False]) as read:
            result = read_s7_batch("127.0.0.1", 0, 1, targets, port=1102, stopped=lambda: False)
        connect.assert_called_once_with("127.0.0.1", 0, 1, tcp_port=1102)
        batch.assert_called_once()
        self.assertEqual(read.call_count, 3)
        self.assertEqual(result, [(True, "12.5"), (False, "unavailable"), (True, "False")])
        with patch.object(Client, "connect"), patch.object(Client, "read_tags", side_effect=S7ProtocolError("partial read")), \
                patch.object(Client, "read_tag", return_value=12.5) as read:
            result = read_s7_batch("127.0.0.1", 0, 1, targets, stopped=lambda: read.called)
            self.assertEqual(result, [(True, "12.5")])
            read.assert_called_once()

    def test_adjacent_tags_share_one_read_and_a_timeout_does_not_replay_it(self):
        targets = [("DB1.DBX0.1", "Bool"), ("DB1.DBX0.0", "Bool"), ("DB1.DBB1", "Byte")]
        with patch.object(Client, "connect"), patch.object(Client, "read_area", return_value=bytearray([1, 4])) as read:
            result = read_s7_batch("127.0.0.1", 0, 1, targets, stopped=lambda: False)
            read.assert_called_once_with(Area.DB, 1, 0, 2)
            self.assertEqual(result, [(True, "False"), (True, "True"), (True, "4")])
        with patch.object(Client, "connect"), patch.object(Client, "read_area", side_effect=S7TimeoutError("timeout")) as read:
            with self.assertRaisesRegex(S7TimeoutError, "timeout"):
                read_s7_batch("127.0.0.1", 0, 1, targets, stopped=lambda: False)
            read.assert_called_once()

    def test_disconnect_during_individual_retry_aborts_the_batch(self):
        targets = [(f"DB{i}.DBB0", "Byte") for i in range(1, 4)]
        with patch.object(Client, "connect"), patch.object(
                Client, "read_tags", side_effect=S7ProtocolError("partial read")), patch.object(
                Client, "read_tag", side_effect=[5, S7ConnectionError("lost"), 9]) as read:
            with self.assertRaisesRegex(S7ConnectionError, "lost"):
                read_s7_batch("127.0.0.1", 0, 1, targets, stopped=lambda: False)
            self.assertEqual(read.call_count, 2)

    def test_cancelling_during_a_large_string_stops_at_the_current_request(self):
        targets = [(f"DB{i}.DBB0", "WString[800]") for i in range(1, 33)]
        data = bytearray.fromhex("0320 0002") + "泵站".encode("utf-16-be") + bytes(1596)
        for limit in (1, 3):
            with self.subTest(limit=limit), patch.object(Client, "connect"), \
                    patch.object(Client, "get_pdu_length", return_value=480), \
                    patch.object(Client, "read_area", side_effect=lambda a, d, o, n: data[o:o + n]) as read:
                results = read_s7_batch("127.0.0.1", 0, 1, targets, stopped=lambda: read.call_count >= limit)
                self.assertEqual(results, [])
                self.assertEqual([call.args for call in read.call_args_list],
                                 [(Area.DB, 1, offset * 462, 462) for offset in range(limit)])

    def test_large_string_in_a_batch_preserves_header_and_decodes_only_after_the_last_request(self):
        plain = "Café" * 63 + "OK"
        wide = "泵站" * 400
        for kind, text, raw in (("String[254]", plain, b"\xfe\xfe" + plain.encode("latin-1")),
                                ("WString", wide, struct.pack(">HH", 800, 800) + wide.encode("utf-16-be"))):
            data = bytes([9]) + raw + bytes([11])
            targets = [("DB7.DBB0", "Byte"), ("DB7.DBB1", kind), (f"DB7.DBB{len(raw) + 1}", "USInt")]

            def read_area(area, db, offset, size):
                self.assertEqual((area, db), (Area.DB, 7))
                self.assertLessEqual(size, 222)
                self.assertLessEqual(offset + size, len(data))
                return bytearray(data[offset:offset + size])

            with self.subTest(kind=kind), patch.object(Client, "connect"), \
                    patch.object(Client, "get_pdu_length", return_value=240), \
                    patch.object(Client, "read_area", side_effect=read_area) as read:
                result = read_s7_batch("127.0.0.1", 0, 1, targets, stopped=lambda: False)
                self.assertEqual(result, [(True, "9"), (True, text), (True, "11")])
                self.assertEqual(sum(call.args[-1] for call in read.call_args_list),
                                 len(data) + (2 if kind == "WString" else 0))

    def test_large_string_errors_do_not_replay_earlier_requests(self):
        targets = [("DB1.DBB0", "WString[800]"), ("DB2.DBB0", "Byte")]
        for error in (S7TimeoutError("timeout"), S7ProtocolError("unavailable")):
            with self.subTest(error=error), patch.object(Client, "connect"), \
                    patch.object(Client, "read_area", side_effect=[bytearray(462), error, bytearray([13])]) as read:
                if isinstance(error, S7TimeoutError):
                    with self.assertRaises(S7TimeoutError):
                        read_s7_batch("127.0.0.1", 0, 1, targets, stopped=lambda: False)
                    self.assertEqual(read.call_count, 2)
                else:
                    result = read_s7_batch("127.0.0.1", 0, 1, targets, stopped=lambda: False)
                    self.assertEqual(result, [(False, str(error)), (True, "13")])
                    self.assertEqual(read.call_count, 3)

    def test_later_group_failure_retries_only_that_group(self):
        targets = [(f"DB{i}.DBB0", "String[100]") for i in range(1, 5)]
        with patch.object(Client, "connect"), patch.object(Client, "get_pdu_length", return_value=240), patch.object(
                Client, "read_tags", side_effect=[["A", "B"], S7ProtocolError("partial read")]) as batch, patch.object(
                Client, "read_tag", side_effect=[RuntimeError("unavailable"), "D"]) as read:
            result = read_s7_batch("127.0.0.1", 0, 1, targets, stopped=lambda: False)
        self.assertEqual([[tag.db_number for tag in call.args[0]] for call in batch.call_args_list], [[1, 2], [3, 4]])
        self.assertEqual([call.args[0].db_number for call in read.call_args_list], [3, 4])
        self.assertEqual(result, [(True, "A"), (True, "B"), (False, "unavailable"), (True, "D")])

    def test_connection_test_negotiates_session_without_reading(self):
        with patch.object(Client, "connect") as connect, patch.object(Client, "read_tag") as read:
            self.assertEqual(read_s7("127.0.0.1", 0, 2, None, "", port=1102), "S7")
        connect.assert_called_once_with("127.0.0.1", 0, 2, tcp_port=1102)
        read.assert_not_called()

    def test_reads_requested_offset_width_and_type(self):
        cases = [
            ("%db12.dbx8.6", "Bool", b"\x40", "True"),
            ("DB12.DBX8.1", "Bool", b"\x40", "False"),
            ("DB12.DBB8", "USInt", b"\0", "0"),
            ("DB12.DBW8", "Int", struct.pack(">h", -31), "-31"),
            ("DB12.DBW8", "UInt", b"\xff\xff", "65535"),
            ("DB12.DBD8", "Real", struct.pack(">f", 12.5), "12.5"),
            ("DB12.DBB8", "LReal", struct.pack(">d", -6.25), "-6.25"),
            ("P#DB12.DBX8.0", "Date_And_Time", bytes.fromhex("24 06 07 10 11 12 00 01"),
             "2024-06-07T10:11:12.000000"),
            ("DB12.DBB8", "String[20]", bytes([20, 5]) + b"Line1" + bytes(15), "Line1"),
            ("DB12.DBB8", "WString[4]", bytes.fromhex("00040002") + "泵站".encode("utf-16-be") + bytes(4), "泵站"),
            ("DB12.DBB8", "String[254]", bytes([254, 0]) + bytes(254), ""),
            ("DB12.DBB8", "LTime", struct.pack(">q", -1000), "-1 day, 23:59:59.999999"),
            ("DB12.DBB8", "LTime_Of_Day", struct.pack(">Q", 3_600_000_000_000), "1:00:00"),
            ("DB12.DBB8", "LDate_And_Time", struct.pack(">Q", 123_456_000), "1970-01-01 00:00:00.123456"),
            ("DB12.DBB8", "DTL", bytes.fromhex("07ea0c0a050a0b0c075bca00"), "2026-12-10 10:11:12.123456"),
        ]
        for address, kind, raw, expected in cases:
            with self.subTest(address=address, kind=kind), patch.object(Client, "connect"), \
                    patch.object(Client, "read_area", return_value=bytearray(raw)) as read:
                self.assertEqual(read_s7("127.0.0.1", 0, 1, address, kind), expected)
                read.assert_called_once_with(Area.DB, 12, 8, len(raw))

    def test_manual_strings_at_end_of_db_use_the_capacity_in_the_header(self):
        plain = bytes([5, 3]) + b"ABC" + bytes(2)
        wide = bytes.fromhex("0004 0002") + "泵站".encode("utf-16-be") + bytes(4)
        data = bytes([7]) + plain + wide
        targets = [("DB7.DBB0", "Byte"), ("DB7.DBB1", "String"), ("DB7.DBB8", "WString")]

        def read_area(area, db, offset, size):
            self.assertEqual((area, db), (Area.DB, 7))
            self.assertLessEqual(offset + size, len(data))
            return bytearray(data[offset:offset + size])

        with patch.object(Client, "connect"), patch.object(Client, "read_area", side_effect=read_area):
            for (address, kind), value in zip(targets, ("7", "ABC", "泵站")):
                self.assertEqual(read_s7("127.0.0.1", 0, 1, address, kind), value)
            result = read_s7_batch("127.0.0.1", 0, 1, targets, stopped=lambda: False)
            self.assertEqual(result, [(True, "7"), (True, "ABC"), (True, "泵站")])

    def test_cancelling_during_string_header_read_stops_further_requests(self):
        for count in (1, 32):
            targets = [(f"DB7.DBB{i * 7}", "String") for i in range(count)]
            with self.subTest(count=count), patch.object(Client, "connect"), \
                    patch.object(Client, "read_area", return_value=bytearray([5])) as read:
                result = read_s7_batch("127.0.0.1", 0, 1, targets, stopped=lambda: read.called)
                self.assertEqual(result, [])
                read.assert_called_once_with(Area.DB, 7, 0, 1)

    def test_rejects_incompatible_operands_before_connecting(self):
        cases = [
            ("DB12.DBX0", "Bool"), ("DB12.DBB0", "Int"), ("DB1.DBW0", "Real"),
            ("M0.1", "Bool"), ("DB1.DBX0.8", "Bool"), ("DB1.DBX0.2", "DT"),
            ("DB65536.DBB0", "Byte"), ("DB1.DBD2097151", "DInt"), ("DB1.DBB0", "Struct"),
            ("DB1.DBB28", "String[255]"), ("DB1.DBB28", "WString[16383]"),
            ("DB1.DBW28", "WString[8]"), ("DB1.DBB2097132", "String[20]"),
            ("DB1.DBB2097141", "DTL"),
        ]
        with patch.object(Client, "connect") as connect:
            for address, kind in cases:
                with self.subTest(address=address, kind=kind), self.assertRaises(ValueError):
                    self.assertFalse(is_readable_s7(address, kind))
                    read_s7("127.0.0.1", 0, 1, address, kind)
        connect.assert_not_called()
