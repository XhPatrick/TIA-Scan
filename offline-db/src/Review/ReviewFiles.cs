using System.Globalization;
using System.IO.Compression;
using System.Text;
using System.Text.Encodings.Web;
using System.Text.Json;
using System.Xml;
using Microsoft.Data.Sqlite;

namespace Ss.OfflineDb;

internal static class ReviewFiles
{
    private const string Deadband = "deadband";
    private static readonly string[] Headers =
    [
        "plcName", "symbolicAddress", "absoluteAddress", "dbNo", "ioOffset", "bitOffset", "dataType",
        "alarm", "trend", "addressState", "addressSource", "addressConfidence", Deadband
    ];

    internal static void Export(string input, string output, string? view = null)
    {
        string path = Path.GetFullPath(output);
        string extension = Path.GetExtension(path).ToLowerInvariant();
        if (extension is not (".csv" or ".json" or ".xlsx"))
            throw new ArgumentException("表格导出支持 .xlsx、.csv 和 .json。");
        if (File.Exists(path) || Directory.Exists(path)) throw new IOException("输出路径已存在，请选择新文件名。");
        string temporary = Path.Combine(Path.GetDirectoryName(path)!, ".ssdb-" + Guid.NewGuid().ToString("N") + ".tmp");
        try
        {
            using (var file = new FileStream(temporary, FileMode.CreateNew, FileAccess.Write, FileShare.None, 65536))
            {
                switch (extension)
                {
                    case ".xlsx": WriteExcel(input, file, view); break;
                    case ".json": WriteJson(input, file, view, Path.GetDirectoryName(path)!); break;
                    case ".csv": WriteCsv(input, file, view); break;
                }
            }
            File.Move(temporary, path);
        }
        finally { File.Delete(temporary); }
    }

    private static string[] WithNotice(string[] fields, string? notice) =>
        notice == null ? fields : [.. fields, notice];

    private static string[] Fields(SqliteDataReader row)
    {
        string type = row.GetString(6);
        long? bit = row.IsDBNull(7) ? null : row.GetInt64(7);
        string address = row.IsDBNull(8) ? "" : row.GetString(8);
        int db = row.GetInt32(1);
        // A global symbol table has no block number. Its operand identifies the target DB.
        string dbNo = db > 0 ? "DB" + db.ToString(CultureInfo.InvariantCulture) : "";
        if (db == 0 && address.Length > 0) dbNo = address[..address.IndexOf('.')];
        long? bitOffset = type.Equals("Bool", StringComparison.OrdinalIgnoreCase) || bit % 8 > 0 ? bit % 8 : null;
        return
        [
            row.GetString(0), row.GetString(5), address, dbNo,
            (bit / 8)?.ToString(CultureInfo.InvariantCulture) ?? "",
            bitOffset?.ToString(CultureInfo.InvariantCulture) ?? "",
            type, row.GetBoolean(12) ? "T" : "F", row.GetBoolean(13) ? "T" : "F",
            row.GetString(9), "", "", row.GetDouble(14).ToString("R", CultureInfo.InvariantCulture)
        ];
    }

    private static void WriteCsv(string input, Stream stream, string? view)
    {
        using var writer = new StreamWriter(stream, new UTF8Encoding(true), 65536, leaveOpen: true) { NewLine = "\r\n" };
        void WriteLine(string[] fields)
        {
            for (int i = 0; i < fields.Length; i++)
            {
                if (i != 0) writer.Write(',');
                string value = fields[i];
                if (value.IndexOfAny([',','"','\n','\r']) < 0) writer.Write(value);
                else
                {
                    writer.Write('"');
                    writer.Write(value.Replace("\"", "\"\""));
                    writer.Write('"');
                }
            }
            writer.WriteLine();
        }
        string? notice = Snapshot.SourceNotice(input);
        WriteLine(WithNotice(Headers, notice == null ? null : "sourceNotice"));
        Snapshot.VisitReviewRows(input, view, row => WriteLine(WithNotice(Fields(row), notice)));
    }

    private static void WriteJson(string input, Stream stream, string? view, string directory)
    {
        using var json = new Utf8JsonWriter(stream, new() { Encoder = JavaScriptEncoder.UnsafeRelaxedJsonEscaping });
        json.WriteStartObject();
        json.WriteString("exportedAt", DateTime.Now.ToString("yyyy-MM-dd HH:mm:ss", CultureInfo.InvariantCulture));
        json.WriteString("projectPath", "");
        if (Snapshot.SourceNotice(input) is { } notice) json.WriteString("sourceNotice", notice);
        json.WriteString("outputDir", directory);
        json.WriteStartArray("rows");
        long count = 0, alarms = 0, trends = 0;
        Snapshot.VisitReviewRows(input, view, row =>
        {
            string[] fields = Fields(row);
            json.WriteStartObject();
            for (int i = 0; i < fields.Length; i++)
                if (Headers[i] == Deadband) json.WriteNumber(Deadband, row.GetDouble(14));
                else json.WriteString(Headers[i], fields[i]);
            json.WriteEndObject();
            count++;
            if (row.GetBoolean(12)) alarms++;
            if (row.GetBoolean(13)) trends++;
            if (json.BytesPending >= 65536) json.Flush();
        });
        json.WriteEndArray();
        json.WriteNumber("tagCount", count);
        json.WriteNumber("alarmCount", alarms);
        json.WriteNumber("trendCount", trends);
        json.WriteEndObject();
    }

    private const string SpreadsheetNs = "http://schemas.openxmlformats.org/spreadsheetml/2006/main";
    private const string OfficeRel = "http://schemas.openxmlformats.org/officeDocument/2006/relationships";
    private const string PackageRel = "http://schemas.openxmlformats.org/package/2006/relationships";
    private const string ContentTypes = "http://schemas.openxmlformats.org/package/2006/content-types";
    private const string SheetType = "application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml";
    private const string BookType = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml";

    private static void WriteExcel(string input, Stream stream, string? view)
    {
        string? notice = Snapshot.SourceNotice(input);
        var headers = WithNotice(Headers, notice == null ? null : "sourceNotice");
        using var archive = new ZipArchive(stream, ZipArchiveMode.Create, leaveOpen: true);
        XmlWriter Part(string path) => XmlWriter.Create(archive.CreateEntry(path, CompressionLevel.Fastest).Open(),
            new XmlWriterSettings { Encoding = new UTF8Encoding(false), CloseOutput = true });
        int count = 0, line = 0;
        XmlWriter? sheet = null;

        void CloseSheet()
        {
            if (sheet == null) return;
            sheet.WriteEndElement();
            sheet.WriteEndElement();
            sheet.Dispose();
            sheet = null;
        }
        void NewSheet()
        {
            CloseSheet();
            count++;
            sheet = Part($"xl/worksheets/sheet{count}.xml");
            sheet.WriteStartElement("worksheet", SpreadsheetNs);
            sheet.WriteStartElement("cols", SpreadsheetNs);
            for (int i = 0; i < headers.Length; i++)
            {
                sheet.WriteStartElement("col", SpreadsheetNs);
                sheet.WriteAttributeString("min", (i + 1).ToString(CultureInfo.InvariantCulture));
                sheet.WriteAttributeString("max", (i + 1).ToString(CultureInfo.InvariantCulture));
                int width = i switch { 0 => 20, 1 => 56, 2 => 26, _ => 18 };
                sheet.WriteAttributeString("width", width.ToString(CultureInfo.InvariantCulture));
                sheet.WriteAttributeString("customWidth", "1");
                sheet.WriteEndElement();
            }
            sheet.WriteEndElement();
            sheet.WriteStartElement("sheetData", SpreadsheetNs);
            line = 1;
            WriteExcelRow(sheet, line, headers);
        }
        try
        {
            NewSheet();
            Snapshot.VisitReviewRows(input, view, row =>
            {
                if (line >= 1048576) NewSheet();
                WriteExcelRow(sheet!, ++line, WithNotice(Fields(row), notice));
            });
        }
        finally { CloseSheet(); }

        using (var xml = Part("[Content_Types].xml"))
        {
            xml.WriteStartElement("Types", ContentTypes);
            void Type(string element, string key, string value, string type)
            {
                xml.WriteStartElement(element, ContentTypes);
                xml.WriteAttributeString(key, value);
                xml.WriteAttributeString("ContentType", type);
                xml.WriteEndElement();
            }
            Type("Default", "Extension", "rels", "application/vnd.openxmlformats-package.relationships+xml");
            Type("Override", "PartName", "/xl/workbook.xml", BookType);
            for (int i = 1; i <= count; i++) Type("Override", "PartName", $"/xl/worksheets/sheet{i}.xml", SheetType);
            xml.WriteEndElement();
        }
        void Relationships(string path, string kind, int n, Func<int,string> target)
        {
            using var xml = Part(path);
            xml.WriteStartElement("Relationships", PackageRel);
            for (int i = 1; i <= n; i++)
            {
                xml.WriteStartElement("Relationship", PackageRel);
                xml.WriteAttributeString("Id", $"rId{i}");
                xml.WriteAttributeString("Type", OfficeRel + "/" + kind);
                xml.WriteAttributeString("Target", target(i));
                xml.WriteEndElement();
            }
            xml.WriteEndElement();
        }
        Relationships("_rels/.rels", "officeDocument", 1, _ => "xl/workbook.xml");
        Relationships("xl/_rels/workbook.xml.rels", "worksheet", count, i => $"worksheets/sheet{i}.xml");
        using (var xml = Part("xl/workbook.xml"))
        {
            xml.WriteStartElement("workbook", SpreadsheetNs);
            xml.WriteStartElement("sheets", SpreadsheetNs);
            for (int i = 1; i <= count; i++)
            {
                xml.WriteStartElement("sheet", SpreadsheetNs);
                xml.WriteAttributeString("name", i == 1 ? "Reviewed Tags" : $"Reviewed Tags {i}");
                xml.WriteAttributeString("sheetId", i.ToString(CultureInfo.InvariantCulture));
                xml.WriteAttributeString("r", "id", OfficeRel, $"rId{i}");
                xml.WriteEndElement();
            }
            xml.WriteEndElement();
            xml.WriteEndElement();
        }
    }

    private static void WriteExcelRow(XmlWriter xml, int line, string[] fields)
    {
        xml.WriteStartElement("row", SpreadsheetNs);
        xml.WriteAttributeString("r", line.ToString(CultureInfo.InvariantCulture));
        for (int i = 0; i < fields.Length; i++)
        {
            xml.WriteStartElement("c", SpreadsheetNs);
            xml.WriteAttributeString("r", ((char)('A' + i)).ToString() + line.ToString(CultureInfo.InvariantCulture));
            if (line > 1 && i < Headers.Length && Headers[i] == Deadband)
            {
                xml.WriteElementString("v", SpreadsheetNs, fields[i]);
                xml.WriteEndElement();
                continue;
            }
            xml.WriteAttributeString("t", "inlineStr");
            xml.WriteStartElement("is", SpreadsheetNs);
            xml.WriteStartElement("t", SpreadsheetNs);
            xml.WriteAttributeString("xml", "space", null, "preserve");
            xml.WriteString(fields[i]);
            xml.WriteEndElement();
            xml.WriteEndElement();
            xml.WriteEndElement();
        }
        xml.WriteEndElement();
    }
}
