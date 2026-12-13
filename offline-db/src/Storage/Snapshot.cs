using System.Buffers;
using System.Text;
using System.Text.Encodings.Web;
using System.Text.Json;
using System.Text.RegularExpressions;
using Microsoft.Data.Sqlite;

namespace Ss.OfflineDb;

internal static partial class Snapshot
{
    private const int ApplicationId = 0x53534442; // SSDB
    private const int FormatVersion = 1;
    private const string LeafColumns = "l.section,l.path,l.symbol,l.data_type,l.layout_bit,l.absolute_address,l.address_status";
    private const string Columns = "b.plc,b.db_number,b.db_name," + LeafColumns;
    private const string StoredLeaves = "l.rowid,l.block_id," + LeafColumns;
    private const string MemberSource = " FROM blocks b JOIN leaves l ON l.block_id=b.id";
    private const string MemberOrder = " ORDER BY b.plc,b.db_number,l.path";
    private static readonly JsonWriterOptions JsonOptions = new() { Encoder = JavaScriptEncoder.UnsafeRelaxedJsonEscaping };
    private const string Schema = """
        CREATE TABLE origin (project_name TEXT NOT NULL, project_version TEXT NOT NULL,
            read_db INTEGER, is_subset INTEGER NOT NULL);
        CREATE TABLE blocks (
            id INTEGER PRIMARY KEY, plc TEXT NOT NULL, db_number INTEGER NOT NULL,
            db_name TEXT NOT NULL, optimized INTEGER NOT NULL,
            UNIQUE(plc,db_number), UNIQUE(plc,db_name)
        );
        CREATE TABLE leaves (
            block_id INTEGER NOT NULL REFERENCES blocks(id), section TEXT NOT NULL,
            path TEXT NOT NULL, symbol TEXT NOT NULL, data_type TEXT NOT NULL,
            layout_bit INTEGER, absolute_address TEXT, address_status TEXT NOT NULL,
            CHECK ((address_status='absolute' AND layout_bit IS NOT NULL AND absolute_address IS NOT NULL)
                OR (address_status='layout-only' AND layout_bit IS NOT NULL AND absolute_address IS NULL)
                OR (address_status='symbolic-only' AND layout_bit IS NULL AND absolute_address IS NULL)),
            PRIMARY KEY(block_id,path)
        );
        CREATE VIEW members AS SELECT b.plc,b.db_number,b.db_name,l.section,l.path,l.symbol,
            l.data_type,l.layout_bit,l.absolute_address,l.address_status
            FROM blocks b JOIN leaves l ON l.block_id=b.id;
        """;
    private const string Indexes = """
        CREATE UNIQUE INDEX leaves_symbol ON leaves(symbol,block_id);
        CREATE INDEX leaves_address ON leaves(absolute_address) WHERE absolute_address IS NOT NULL;
        """;
    private const string MetadataSchema = """
        CREATE TABLE member_metadata (leaf_id INTEGER PRIMARY KEY, hmi_readable INTEGER);
        CREATE TABLE metadata_acquisition (note TEXT NOT NULL);
        """;

    private static bool HasMetadata(SqliteConnection db, SqliteTransaction? tx, string schema)
    {
        using var cmd = db.CreateCommand();
        cmd.Transaction = tx;
        cmd.CommandText = $"SELECT EXISTS(SELECT 1 FROM {schema}.sqlite_master WHERE type='table' AND name='member_metadata')";
        return (long)cmd.ExecuteScalar()! != 0;
    }

    // Keep the two names for review and export, without saving a local path or reusable confirmation.
    private static void StoreEntryName(SqliteConnection db, SqliteTransaction tx, string name)
    {
        Execute(db, tx, "CREATE TABLE source_difference(entry_name TEXT NOT NULL)");
        using var save = Prepare(db, tx, "INSERT INTO source_difference VALUES($name)", "$name");
        Bind(save, name);
        save.ExecuteNonQuery();
    }

    private static string? ReadEntryName(SqliteConnection db, SqliteTransaction tx, string schema)
    {
        using var cmd = Prepare(db, tx, $"SELECT 1 FROM {schema}.sqlite_master WHERE type='table' AND name='source_difference'");
        if (cmd.ExecuteScalar() == null) return null;
        cmd.CommandText = $"SELECT entry_name FROM {schema}.source_difference";
        return (string?)cmd.ExecuteScalar();
    }

    internal static string? SourceNotice(string path)
    {
        using var db = OpenSnapshot(path, projectOperands: false);
        using var tx = db.BeginTransaction(deferred: true);
        var name = ReadEntryName(db, tx, "main");
        if (name == null) return null;
        using var cmd = Prepare(db, tx, "SELECT project_name FROM origin");
        return $"入口名「{name}」与库内名「{cmd.ExecuteScalar()}」不同，已按库内数据读取。";
    }

    // Both export paths retain the source leaf ids. Copy only metadata whose member is present.
    private static void CopyMetadata(SqliteConnection db, SqliteTransaction tx)
    {
        if (ReadEntryName(db, tx, "src") is { } entryName) StoreEntryName(db, tx, entryName);
        CopyClassicInfo(db, tx);
        if (!HasMetadata(db, tx, "src")) return;
        string? note = ReadHmiNote(db, tx, "src");
        if (note == null)
        {
            using var any = Prepare(db, tx, "SELECT EXISTS(SELECT 1 FROM src.member_metadata WHERE hmi_readable IS NOT NULL)");
            if ((long)any.ExecuteScalar()! == 0) return;
        }
        Execute(db, tx, MetadataSchema);
        Execute(db, tx, """
            INSERT INTO main.member_metadata(leaf_id,hmi_readable) SELECT m.leaf_id,m.hmi_readable FROM main.leaves l
                JOIN src.member_metadata m ON m.leaf_id=l.rowid WHERE m.hmi_readable IS NOT NULL;
            """);
        if (note != null)
        {
            using var save = Prepare(db, tx, "INSERT INTO metadata_acquisition(note) VALUES($note)", "$note");
            Bind(save, note);
            save.ExecuteNonQuery();
        }
    }

    private static string? ReadHmiNote(SqliteConnection db, SqliteTransaction tx, string schema)
    {
        using var cmd = Prepare(db, tx, $"SELECT note FROM {schema}.metadata_acquisition");
        string? note = cmd.ExecuteScalar() as string;
        // Earlier sessions combined multiple acquisition summaries using a full-width semicolon.
        return note?.Split('；')[0] is string first && first.Contains("HMI", StringComparison.Ordinal) ? first : null;
    }

    private static void Initialize(SqliteConnection db, SqliteTransaction tx)
    {
        Execute(db, tx, $"PRAGMA main.application_id={ApplicationId}; PRAGMA main.user_version={FormatVersion}");
        Execute(db, tx, Schema);
    }

    private static SqliteConnection OpenSnapshot(string path, bool projectOperands = true)
    {
        var db = Connect(Path.GetFullPath(path), SqliteOpenMode.ReadOnly);
        try
        {
            CheckFormat(db, "main");
            if (projectOperands) OperandLeaves(db, "main");
            return db;
        }
        catch { db.Dispose(); throw; }
    }

    private static void CheckFormat(SqliteConnection db, string schema, SqliteTransaction? tx = null)
    {
        using var cmd = db.CreateCommand();
        cmd.Transaction = tx;
        cmd.CommandText = $"PRAGMA {schema}.application_id";
        if ((long)cmd.ExecuteScalar()! != ApplicationId)
            throw new InvalidDataException("输入文件不是 SS 的 DB 地址快照。");
        cmd.CommandText = $"PRAGMA {schema}.user_version";
        if ((long)cmd.ExecuteScalar()! != FormatVersion)
            throw new InvalidDataException("此版本的 SS 快照格式尚不支持。");
    }

    private static string FileUri(string path) => "file:" + Uri.EscapeDataString(path);

    private static SqliteConnection Connect(string path, SqliteOpenMode mode)
    {
        var db = new SqliteConnection(new SqliteConnectionStringBuilder
        {
            DataSource = FileUri(path), Mode = mode, Pooling = false, ForeignKeys = true
        }.ToString());
        try
        {
            db.Open();
            return db;
        }
        catch { db.Dispose(); throw; }
    }

    private static void CreateOutput(string path, Action<SqliteConnection> write)
    {
        string target = Path.GetFullPath(path);
        if (File.Exists(target) || Directory.Exists(target))
            throw new IOException($"输出路径已存在，请选择新文件名：{target}");
        string tmp = Path.Combine(Path.GetDirectoryName(target)!, $".ssdb-{Guid.NewGuid():N}.tmp");
        using (new FileStream(tmp, FileMode.CreateNew, FileAccess.Write)) { }
        try
        {
            string summary;
            using (var db = Connect(tmp, SqliteOpenMode.ReadWrite))
            {
                write(db);
                using var cmd = db.CreateCommand();
                // Leaves are immutable once published. Older readers ignore this format-1 metadata table.
                cmd.CommandText = $"""
                    CREATE TABLE IF NOT EXISTS main.db_operand_policy_v1 (version INTEGER PRIMARY KEY);
                    INSERT OR IGNORE INTO main.db_operand_policy_v1 VALUES({OperandPolicy});
                    """;
                cmd.ExecuteNonQuery();
                string failures = HasFailures(db, null, "main") ? "(SELECT count(*) FROM scan_failures)" : "0";
                cmd.CommandText = $"""
                    SELECT project_name,project_version,is_subset,(SELECT count(*) FROM blocks WHERE db_number<>0),
                           (SELECT count(*) FROM leaves),(SELECT count(*) FROM blocks WHERE db_number=0),{failures} FROM origin
                    """;
                using var row = cmd.ExecuteReader();
                if (!row.Read()) throw new InvalidDataException("快照缺少工程来源。");
                string scope = row.GetBoolean(2) ? "所选范围" :
                    row.GetString(1) == ClassicReader.Version ? "整个工程" : "整个工程的 DB 范围";
                string tables = row.GetInt64(5) == 0 ? "" : $"，{row.GetInt64(5)} 个全局符号表";
                summary = $"{row.GetString(0)}（{row.GetString(1)}），{scope}，{row.GetInt64(3)} 个 DB{tables}，{row.GetInt64(4)} 个成员";
                if (row.GetInt64(6) != 0) summary += $"，{row.GetInt64(6)} 个 DB 未通过核验";
            }
            File.Move(tmp, target);
            Console.Error.WriteLine($"已保存 {target}，{summary}。");
        }
        finally { File.Delete(tmp); }
    }

    private static void Execute(SqliteConnection db, SqliteTransaction tx, string sql)
    {
        using var cmd = db.CreateCommand();
        cmd.Transaction = tx;
        cmd.CommandText = sql;
        cmd.ExecuteNonQuery();
    }

    private static SqliteCommand Prepare(SqliteConnection db, SqliteTransaction tx, string sql, params string[] names)
    {
        var cmd = db.CreateCommand();
        cmd.Transaction = tx;
        cmd.CommandText = sql;
        foreach (string name in names) cmd.Parameters.Add(new SqliteParameter { ParameterName = name });
        cmd.Prepare();
        return cmd;
    }

    private static void Bind(SqliteCommand cmd, params object?[] values)
    {
        for (int i = 0; i < values.Length; i++)
            cmd.Parameters[i].Value = values[i] ?? DBNull.Value;
    }
}
