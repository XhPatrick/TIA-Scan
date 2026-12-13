"""Small synthetic contract tests. Live acceptance still requires TIA Portal exports."""

import json
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from xml.etree import ElementTree as ET


class CaptureComparison(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.folder = Path(work.name).resolve()
        self.project = self.folder / "copy.ap20"
        self.project.write_text('<Data Type="Project" Name="Archived" ProjectCompatibilityVersion="20.0.0.0"/>')
        self.snapshot = self.folder / "result.sqlite"
        with sqlite3.connect(self.snapshot) as db:
            db.executescript("""
                CREATE TABLE origin AS SELECT 'Bench' project_name, '20.0.0.0' project_version, 0 is_subset;
                CREATE TABLE source_difference AS SELECT 'Archived' entry_name;
                CREATE TABLE blocks AS SELECT 'PLC_1' plc, 5 db_number, 'Signals' db_name, 0 optimized;
                CREATE TABLE members AS SELECT 'PLC_1' plc, 5 db_number, 'Static' section, 'Speed' path,
                    'Real' data_type, 32 layout_bit, 'DB5.DBD4' absolute_address, 'absolute' address_status;
            """)
        db.close()
        self.manifest = ET.Element("Project", mode="Secondary", name="Bench", path=str(self.project),
                                   version="20.0.0.0", api="20.0.0.0")
        plc = ET.SubElement(self.manifest, "PLC", name="PLC_1")
        ET.SubElement(plc, "DB", number="5", name="Signals", file="000001.xml")
        self.xml = ET.fromstring("""
            <Document><Engineering version="V20"/><SW.Blocks.GlobalDB><AttributeList>
            <Name>Signals</Name><Number>5</Number><MemoryLayout>Standard</MemoryLayout>
            <Interface><Sections xmlns="urn:test"><Section Name="Static">
            <Member Name="Speed" Datatype="Real"><AttributeList>
              <IntegerAttribute Name="Offset">32</IntegerAttribute>
            </AttributeList></Member></Section></Sections></Interface>
            </AttributeList></SW.Blocks.GlobalDB></Document>""")

    def compare(self, code):
        ET.ElementTree(self.manifest).write(self.folder / "openness.xml")
        ET.ElementTree(self.xml).write(self.folder / "000001.xml")
        run = subprocess.run([sys.executable, Path(__file__).with_name("verify_openness.py"),
                              "--project", self.project, "--snapshot", self.snapshot,
                              "--capture", self.folder], capture_output=True, text=True)
        self.assertEqual(run.returncode, code, run.stdout + run.stderr)
        return json.loads(run.stdout)

    def test_confirmed_name_difference_keeps_both_names(self):
        report = self.compare(0)
        self.assertEqual((report["entry_name"], report["snapshot_name"]), ("Archived", "Bench"))
        self.assertEqual(report["counts"]["operands"], 1)

    def test_other_copy_with_identical_name_is_not_this_project(self):
        self.manifest.set("path", str(self.folder / "other" / self.project.name))
        self.assertTrue(self.compare(1)["differences"])

    def test_different_member_offset_is_not_accepted(self):
        self.xml.find(".//{*}IntegerAttribute").text = "64"
        self.assertTrue(self.compare(1)["differences"])

    def test_export_without_offsets_has_limited_coverage(self):
        self.xml.find(".//{*}AttributeList/{*}IntegerAttribute").set("Name", "Other")
        report = self.compare(2)
        self.assertEqual(report["counts"]["no_xml_offset"], 1)
        self.assertNotIn("operands", report["counts"])

    def test_api_version_must_match_the_project_copy(self):
        self.manifest.set("api", "19.0.0.0")
        self.assertTrue(self.compare(1)["differences"])

    def add_dtl(self):
        member = self.xml.find(".//{*}Member")
        member.set("Name", "Stamp")
        member.set("Datatype", "DTL")
        member.find(".//{*}IntegerAttribute").text = "208"
        with sqlite3.connect(self.snapshot) as db:
            db.execute("DELETE FROM members")
            db.executemany("INSERT INTO members VALUES ('PLC_1',5,'Static',?,?,?,?,'absolute')", [
                ("Stamp", "DTL", 208, "DB5.DBB26"),
                ("Stamp.YEAR", "UInt", 208, "DB5.DBW26"),
                ("Stamp.MONTH", "USInt", 224, "DB5.DBB28"),
                ("Stamp.DAY", "USInt", 232, "DB5.DBB29"),
                ("Stamp.WEEKDAY", "USInt", 240, "DB5.DBB30"),
                ("Stamp.HOUR", "USInt", 248, "DB5.DBB31"),
                ("Stamp.MINUTE", "USInt", 256, "DB5.DBB32"),
                ("Stamp.SECOND", "USInt", 264, "DB5.DBB33"),
                ("Stamp.NANOSECOND", "UDInt", 272, "DB5.DBD34"),
            ])
        db.close()

    def test_dtl_expansion_is_counted_separately_from_exported_offsets(self):
        self.add_dtl()
        counts = self.compare(0)["counts"]
        self.assertEqual(counts["paths_and_types"], 1)
        self.assertEqual(counts["operands"], 1)
        self.assertEqual(counts["dtl_components"], 8)

    def test_dtl_detects_missing_field_wrong_type_shift_and_wrong_operand(self):
        self.add_dtl()
        with sqlite3.connect(self.snapshot) as db:
            db.executescript("""
                DELETE FROM members WHERE path='Stamp.WEEKDAY';
                UPDATE members SET data_type='Int' WHERE path='Stamp.YEAR';
                UPDATE members SET layout_bit=232 WHERE path='Stamp.MONTH';
                UPDATE members SET absolute_address='DB5.DBD38' WHERE path='Stamp.NANOSECOND';
            """)
        db.close()
        report = self.compare(1)
        self.assertEqual(report["counts"]["dtl_components"], 4)
        self.assertEqual(len(report["differences"]), 4)
        for field in ("WEEKDAY", "YEAR", "MONTH", "NANOSECOND"):
            self.assertTrue(any("Stamp." + field in error for error in report["differences"]))

    def test_dtl_without_exported_offset_keeps_evidence_gap(self):
        self.add_dtl()
        self.xml.find(".//{*}IntegerAttribute").set("Name", "Other")
        report = self.compare(2)
        self.assertNotIn("dtl_components", report["counts"])
        self.assertEqual(report["counts"]["snapshot_only_members"], 8)

    def test_dtl_array_cannot_have_overlapping_elements(self):
        self.add_dtl()
        member = self.xml.find(".//{*}Member")
        member.set("Datatype", "Array[0..1] of DTL")
        ET.SubElement(member.find("{*}AttributeList"), "{urn:test}IntegerAttribute", Name="PaddedSize").text = "88"
        with sqlite3.connect(self.snapshot) as db:
            db.executescript("""
                DELETE FROM members WHERE path <> 'Stamp';
                UPDATE members SET path='Stamp[0]';
                INSERT INTO members VALUES ('PLC_1',5,'Static','Stamp[1]','DTL',296,'DB5.DBB37','absolute');
            """)
        db.close()
        report = self.compare(1)
        self.assertIn("PaddedSize", report["differences"][0])


if __name__ == "__main__":
    unittest.main()
