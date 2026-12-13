import csv
import unittest
from io import StringIO

from scan_ui.clipboard_tags import parse_clipboard
from scan_ui.online_addresses import node_identity


class ClipboardTags(unittest.TestCase):
    def test_real_scan_tsv_layout_preserves_source_and_type(self):
        text = StringIO(newline="")
        writer = csv.writer(text, dialect="excel-tab")
        symbol = '"Line 1".Motor\t"Enable"'
        fields = [symbol, "DB8.DBX0.2", "0.2", "Bool", "T", "F"]
        writer.writerow(["PLC_A", *fields])
        writer.writerow(["PLC_B", *fields])
        writer.writerow(["PLC_A", *fields])
        writer.writerow(['"Clock".Start', "P#DB1.DBX8.0", "8.0", "DT", "F", "F"])
        writer.writerow(['"Shapes".Position', "DB5.DBB4", "4.0", "CustomType", "F", "T"])
        writer.writerow(['"DB1.DBW0".WithoutAddress', "", "", "Int", "F", "F"])
        tags = parse_clipboard(text.getvalue())
        self.assertEqual([item["target"] for item in tags[0]],
                         ["DB8.DBX0.2", "DB8.DBX0.2", "P#DB1.DBX8.0", "DB5.DBB4"])
        self.assertEqual([item["source"]["plc"] for item in tags[0]], ["PLC_A", "PLC_B", "", ""])
        self.assertEqual(tags[0][0]["source"]["symbol"], symbol)
        self.assertEqual(tags[0][2]["source"]["absolute_address"], "DB1.DBX8.0")
        self.assertEqual(tags[0][-1]["kind"], "CustomType")
        self.assertFalse(tags[1])

    def test_bare_addresses_are_ordered_and_not_given_ambiguous_types(self):
        text = "读数: DB1.DBX2.3, db7.dbd12; %db1.dbx2.3\nP#DB2.DBX4.0\nDB7.DBW12\n%DB007.DBD0012"
        self.assertEqual(parse_clipboard(text)[0], [
            dict(target="DB1.DBX2.3", kind="Bool", source=None),
            dict(target="DB7.DBD12", kind="", source=None),
            dict(target="P#DB2.DBX4.0", kind="", source=None),
            dict(target="DB7.DBW12", kind="", source=None),
        ])

    def test_nodeid_string_keeps_spaces_and_semicolons(self):
        node = 'ns=2;s="Speed setpoint";Valve A, DB1.DBD4'
        guid = "ns=1;g=a2352020-dff4-4683-b87a-437744f8619f"
        text = f"{node}\nns=0;i=84 i=84\n{guid}\nns=2;b=AQID\ts=Current speed"
        tags = parse_clipboard(text)
        self.assertEqual([item["target"] for item in tags[1]], [node, "ns=0;i=84", guid, "ns=2;b=AQID", "s=Current speed"])
        self.assertFalse(tags[0])

    def test_incomplete_operands_and_non_addresses_are_ignored(self):
        text = ("192.168.0.7 1234 speed 10.2 DB1.DBX0 DB9.DBX4.9 DB1.DBD2.0 DB7.DBW4tail DB0.DBW0 DB65536.DBD4\n"
                "Unit.DB5.DBB1 ns=2;i=bad i=-1 ns=2;g=000000 ns=2;b=! ns=65536;i=4 s=")
        self.assertEqual(parse_clipboard(text), {0: [], 1: []})

    def test_node_identity_requires_a_complete_valid_nodeid(self):
        for query in ("Speed", "ns=2;", "ns=2;i=x", "g=123", "b=!", "DB8.DBD4", "Use i=84"):
            with self.subTest(query=query):
                self.assertIsNone(node_identity(query))

    def test_large_non_tsv_text_falls_back_without_losing_adjacent_addresses(self):
        text = "DB2.DBW4\tDB2.DBW6\n" + "x" * (csv.field_size_limit() + 1) + "\tDB3.DBX8.1\nns=4;s=Level"
        tags = parse_clipboard(text)
        self.assertEqual([item["target"] for item in tags[0]], ["DB2.DBW4", "DB2.DBW6", "DB3.DBX8.1"])
        self.assertEqual([item["target"] for item in tags[1]], ["ns=4;s=Level"])
