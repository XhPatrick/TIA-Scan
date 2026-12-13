using System.Buffers;
using System.Globalization;
using System.Text;
using System.Text.Json;
using System.Text.RegularExpressions;
using Microsoft.Data.Sqlite;

namespace Ss.OfflineDb;

internal static partial class Snapshot
{
    private const string ReviewSchema = """
        CREATE TABLE review_rows (
            id INTEGER PRIMARY KEY, active INTEGER NOT NULL DEFAULT 1, picked INTEGER NOT NULL DEFAULT 0,
            alarm INTEGER NOT NULL DEFAULT 0, trend INTEGER NOT NULL DEFAULT 0,
            original_alarm INTEGER NOT NULL DEFAULT 0, original_trend INTEGER NOT NULL DEFAULT 0,
            deadband REAL NOT NULL DEFAULT 0,
            original_deadband REAL NOT NULL DEFAULT 0
        );
        CREATE TABLE review_profile (id INTEGER PRIMARY KEY CHECK(id=1), settings TEXT NOT NULL);
        """;
    // Leaf ids follow the order in which the decoder walks declarations and array elements.
    private const string ReviewRows = " CROSS JOIN review_rows r ON r.id=l.rowid";
    private const string ReviewSource = " FROM blocks b CROSS JOIN leaves l ON l.block_id=b.id" + ReviewRows;
    private const string AddressSource = " FROM leaves l JOIN blocks b ON b.id=l.block_id" + ReviewRows;
    private const string ReviewOrderFields = "b.plc,b.db_number,l.rowid";
    private const string ReviewOrder = " ORDER BY " + ReviewOrderFields;
    private const string ReviewOrderIndex = "CREATE INDEX IF NOT EXISTS leaves_declaration ON leaves(block_id);";
    private const string ReviewColumns = Columns + ",r.id,r.picked,r.alarm,r.trend,r.deadband,";
    private const string Included = " WHERE r.active=1";

    internal sealed class ReviewRequest
    {
        public string Action { get; set; } = "page";
        public string? Query { get; set; }
        public bool AddressPrefix { get; set; }
        public string? Plc { get; set; }
        public string? BlockPlc { get; set; }
        public int? DbNumber { get; set; }
        public bool OnlyChecked { get; set; }
        public string? DataType { get; set; }
        public bool? HasAddress { get; set; }
        public bool AlarmOnly { get; set; }
        public bool TrendOnly { get; set; }
        public int Skip { get; set; }
        public int Take { get; set; } = 200;
        public long Id { get; set; }
        public long[]? Ids { get; set; }
        public int? RangeStart { get; set; }
        public int? RangeEnd { get; set; }
        public bool Picked { get; set; }
        public JsonElement Rules { get; set; }
    }

    internal static void InitializeReview(string input, string output)
    {
        CreateOutput(output, db =>
        {
            CopySnapshot(input, db);
            using var tx = db.BeginTransaction();
            using var exists = Prepare(db, tx, "SELECT count(*) FROM sqlite_master WHERE type='table' AND name='review_rows'");
            if ((long)exists.ExecuteScalar()! == 0) CreateReviewRows(db, tx);
            else Execute(db, tx, ReviewOrderIndex);
            tx.Commit();
        });
    }

    private static void CreateReviewRows(SqliteConnection db, SqliteTransaction tx)
    {
        Execute(db, tx, ReviewSchema);
        Execute(db, tx, "INSERT INTO review_rows(id) SELECT rowid FROM leaves");
        Execute(db, tx, ReviewOrderIndex);
    }

    private static (string Source, string Columns) ReviewProjection(SqliteConnection db, SqliteTransaction tx, string source = ReviewSource)
    {
        if (HasMetadata(db, tx, "main"))
            return (source + " LEFT JOIN member_metadata m ON m.leaf_id=l.rowid",
                ReviewColumns + "m.hmi_readable");
        return (source, ReviewColumns + "NULL");
    }

    internal static void ReviewProfile(string input)
    {
        using var db = OpenSnapshot(input);
        using var cmd = db.CreateCommand();
        cmd.CommandText = "SELECT count(*) FROM sqlite_master WHERE type='table' AND name='review_profile'";
        if ((long)cmd.ExecuteScalar()! == 0) { Console.WriteLine("null"); return; }
        cmd.CommandText = "SELECT settings FROM review_profile WHERE id=1";
        Console.WriteLine(cmd.ExecuteScalar() as string ?? "null");
    }

    internal static void Review(string input, string requestPath)
    {
        var request = ParseReviewRequest(File.ReadAllText(requestPath));
        using var db = Connect(Path.GetFullPath(input), ReadOnlyAction(request) ? SqliteOpenMode.ReadOnly : SqliteOpenMode.ReadWrite);
        CheckFormat(db, "main");
        bool oldOperands = OperandLeaves(db, "main") == "temp.leaves";
        var response = new ArrayBufferWriter<byte>();
        RunReview(db, request, response, oldOperands);
        using var output = Console.OpenStandardOutput();
        output.Write(response.WrittenSpan);
    }

    internal static void ReviewSession(string input)
    {
        using var db = Connect(Path.GetFullPath(input), SqliteOpenMode.ReadWrite);
        CheckFormat(db, "main");
        bool oldOperands = OperandLeaves(db, "main") == "temp.leaves";
        using var requests = new StreamReader(Console.OpenStandardInput(), Encoding.UTF8);
        using var output = Console.OpenStandardOutput();
        var response = new ArrayBufferWriter<byte>();
        while (requests.ReadLine() is { } line)
        {
            response.Clear();
            try
            {
                RunReview(db, ParseReviewRequest(line), response, oldOperands);
                output.Write(response.WrittenSpan);
            }
            catch (Exception error) when (Program.IsRequestError(error))
            {
                JsonSerializer.Serialize(output, new ReviewError(error.Message), CommandJson.Default.ReviewError);
            }
            output.WriteByte((byte)'\n');
            output.Flush();
        }
    }

    private static ReviewRequest ParseReviewRequest(string json)
    {
        var request = JsonSerializer.Deserialize(json, CommandJson.Default.ReviewRequest)
            ?? throw new InvalidDataException("缺少审阅请求。");
        if (request.Skip < 0 || request.Take is < 1 or > 1000)
            throw new ArgumentException("跳过行数须为非负数，每页行数须为 1 到 1000。");
        return request;
    }

    private static bool ReadOnlyAction(ReviewRequest request) => request.Action is "page" or "window" or "types";

    private static void RunReview(SqliteConnection db, ReviewRequest request, ArrayBufferWriter<byte> response,
        bool oldOperands)
    {
        using var tx = db.BeginTransaction(deferred: ReadOnlyAction(request));
        string blockScope = ReviewBlockScope(db, request);
        if (request.Action == "pick_ids")
        {
            PickIds(db, tx, request.Ids ?? throw new ArgumentException("缺少点位编号。"), request.Picked, oldOperands, blockScope);
            tx.Commit();
            response.Write("{}"u8);
            return;
        }
        string visible = ReviewWhere(db, request, blockScope, out bool addressPrefix);
        var projection = ReviewProjection(db, tx, addressPrefix ? AddressSource : ReviewSource);
        switch (request.Action)
        {
            case "types":
                using (var writer = new Utf8JsonWriter(response, JsonOptions))
                    ListReviewTypes(db, tx, writer);
                return;
            case "window":
                using (var writer = new Utf8JsonWriter(response, JsonOptions))
                {
                    writer.WriteStartObject();
                    using var window = db.CreateCommand();
                    window.Transaction = tx;
                    string order = addressPrefix
                        ? " ORDER BY (l.absolute_address=review_address()) DESC," + ReviewOrderFields : ReviewOrder;
                    WriteReviewWindow(writer, window, projection, visible, request.Skip, request.Take, order);
                    writer.WriteEndObject();
                }
                return;
            case "page": break;
            case "apply": ApplyReviewRules(db, tx, request.Rules); break;
            case "check_all":
            case "uncheck_matches":
                string picked = request.Action == "check_all" ? "1" : "0";
                Execute(db, tx, "UPDATE review_rows SET picked=" + picked + " WHERE id IN (SELECT r.id" + projection.Source + visible + ")");
                break;
            case "uncheck_all":
                Execute(db, tx, "UPDATE review_rows SET picked=0 WHERE picked=1");
                break;
            case "pick":
                var ids = request.Ids is { Length: > 0 } ? request.Ids : [request.Id];
                if (ids.Length > 200) throw new ArgumentException("每次最多勾选 200 个指定点位。");
                PickIds(db, tx, ids, request.Picked, oldOperands, blockScope);
                break;
            case "pick_range":
                if (request.RangeStart is not int start || request.RangeEnd is not int end || start < 0 || end < start)
                    throw new ArgumentException("勾选范围须为从零开始、含两端的连续行号。");
                long length = (long)end - start + 1;
                using (var range = Prepare(db, tx,
                    "WITH selected(id) AS MATERIALIZED (SELECT r.id" + projection.Source + visible + ReviewOrder
                    + " LIMIT $length OFFSET $start) UPDATE review_rows SET picked=$picked WHERE id IN (SELECT id FROM selected)",
                    "$length", "$start", "$picked"))
                {
                    Bind(range, length, start, request.Picked);
                    if (range.ExecuteNonQuery() != length) throw new ArgumentException("指定范围超出当前筛选结果。");
                }
                break;
            case "delete":
                // -1 records a manual removal. Rule exclusions use 0 and can be reversed by editing rules.
                Execute(db, tx, "UPDATE review_rows SET active=-1,picked=0 WHERE picked=1");
                break;
            case "restore":
                Execute(db, tx, "UPDATE review_rows SET active=1,picked=0,alarm=original_alarm,trend=original_trend,deadband=original_deadband");
                break;
            default: throw new ArgumentException($"未知审阅动作 {request.Action}");
        }
        // Buffer only the requested page; publish it once the state change commits.
        using (var json = new Utf8JsonWriter(response, JsonOptions))
        {
            json.WriteStartObject();
            using var cmd = db.CreateCommand();
            cmd.Transaction = tx;
            cmd.CommandText = "SELECT count(*),total(alarm),total(trend),total(picked) FROM review_rows WHERE active=1";
            if (oldOperands) cmd.CommandText += " AND id NOT IN (SELECT id FROM temp.operand_changes WHERE excluded=1)";
            long accepted, checkedCount;
            using (var counts = cmd.ExecuteReader())
            {
                counts.Read();
                accepted = counts.GetInt64(0);
                json.WriteNumber("accepted", accepted);
                json.WriteNumber("alarms", (long)counts.GetDouble(1));
                json.WriteNumber("trends", (long)counts.GetDouble(2));
                checkedCount = (long)counts.GetDouble(3);
                json.WriteNumber("checked_count", checkedCount);
            }
            long total = accepted;
            long matchedChecked = checkedCount;
            if (visible != Included)
            {
                cmd.CommandText = "SELECT count(*),coalesce(sum(r.picked),0)" + projection.Source + visible;
                using var filtered = cmd.ExecuteReader();
                filtered.Read();
                total = filtered.GetInt64(0);
                matchedChecked = filtered.GetInt64(1);
            }
            long skip = request.Skip < total ? request.Skip : Math.Max(0, total - 1) / request.Take * request.Take;
            json.WriteNumber("total", total);
            json.WriteNumber("matched_checked", matchedChecked);
            WriteReviewWindow(json, cmd, projection, visible, skip, (int)Math.Min(request.Take, total - skip));
            json.WriteEndObject();
        }
        tx.Commit();
    }

    private static void PickIds(SqliteConnection db, SqliteTransaction tx, long[] ids, bool picked, bool oldOperands, string blockScope)
    {
        string visible = oldOperands ? " AND id NOT IN (SELECT id FROM temp.operand_changes WHERE excluded=1)" : "";
        if (blockScope.Length != 0)
            visible += " AND EXISTS(SELECT 1 FROM leaves l JOIN blocks b ON b.id=l.block_id WHERE l.rowid=$id" + blockScope + ")";
        using var pick = Prepare(db, tx, "UPDATE review_rows SET picked=$picked WHERE id=$id AND active=1" + visible, "$picked", "$id");
        foreach (long id in ids)
        {
            Bind(pick, picked, id);
            if (pick.ExecuteNonQuery() == 0) throw new ArgumentException("该点位已不在当前审阅结果中。");
        }
    }

    private static void WriteReviewWindow(Utf8JsonWriter json, SqliteCommand cmd,
        (string Source, string Columns) projection, string visible, long skip, int take, string order = ReviewOrder)
    {
        json.WriteNumber("skip", skip);
        json.WriteStartArray("rows");
        if (take > 0)
        {
            cmd.CommandText = "SELECT " + projection.Columns + projection.Source + visible + order + " LIMIT $take OFFSET $skip";
            cmd.Parameters.AddWithValue("$take", take);
            cmd.Parameters.AddWithValue("$skip", skip);
            using var rows = cmd.ExecuteReader();
            while (rows.Read()) WriteReviewRow(json, rows);
        }
        json.WriteEndArray();
    }

    private static void WriteReviewRow(Utf8JsonWriter json, SqliteDataReader row)
    {
        json.WriteStartObject();
        WriteMemberFields(json, row);
        json.WriteNumber("id", row.GetInt64(10));
        json.WriteBoolean("picked", row.GetBoolean(11));
        json.WriteBoolean("alarm", row.GetBoolean(12));
        json.WriteBoolean("trend", row.GetBoolean(13));
        json.WriteNumber("deadband", row.GetDouble(14));
        if (row.IsDBNull(15)) json.WriteNull("hmi_readable"); else json.WriteBoolean("hmi_readable", row.GetBoolean(15));
        json.WriteEndObject();
    }

    internal static void ListReview(string input)
    {
        using var output = new BufferedStream(Console.OpenStandardOutput(), 32768);
        var line = new ArrayBufferWriter<byte>();
        using var json = new Utf8JsonWriter(line, JsonOptions);
        VisitReviewRows(input, null, row =>
        {
            WriteReviewRow(json, row);
            json.Flush();
            output.Write(line.WrittenSpan);
            output.WriteByte((byte)'\n');
            line.ResetWrittenCount();
            json.Reset();
        });
    }
}
