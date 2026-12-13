using System.Text.Json;
using Microsoft.Data.Sqlite;

namespace Ss.OfflineDb;

internal static partial class Snapshot
{
    private static string ExportWhere(SqliteConnection db, string? view, string schema = "main")
    {
        if (view == null) return Included;
        var request = JsonSerializer.Deserialize(File.ReadAllText(view), CommandJson.Default.ReviewRequest)
            ?? throw new InvalidDataException("缺少导出视图。");
        return ReviewWhere(db, request, ReviewBlockScope(db, request), out _, schema);
    }

    internal static void VisitReviewRows(string input, string? view, Action<SqliteDataReader> write)
    {
        using var db = OpenSnapshot(input);
        using var tx = db.BeginTransaction(deferred: true);
        var projection = ReviewProjection(db, tx);
        using var cmd = db.CreateCommand();
        cmd.Transaction = tx;
        cmd.CommandText = "SELECT " + projection.Columns + projection.Source + ExportWhere(db, view) + ReviewOrder;
        using var rows = cmd.ExecuteReader();
        while (rows.Read()) write(rows);
    }

    internal static void ExportReview(string input, string output, string? view = null)
    {
        CreateOutput(output, db =>
        {
            using var attach = db.CreateCommand();
            attach.CommandText = "ATTACH DATABASE $source AS src";
            attach.Parameters.AddWithValue("$source", FileUri(Path.GetFullPath(input)) + "?mode=ro");
            attach.ExecuteNonQuery();
            using var tx = db.BeginTransaction(deferred: true);
            CheckFormat(db, "src", tx);
            Initialize(db, tx);
            Execute(db, tx, ReviewSchema);
            string leaves = OperandLeaves(db, "src", tx);
            string where = ExportWhere(db, view, "src");
            string retained = "r.active=1";
            string subset = where == Included ? "EXISTS(SELECT 1 FROM src.review_rows WHERE active<>1)" : "1";
            Execute(db, tx, $"INSERT INTO main.origin SELECT project_name,project_version,read_db,is_subset OR {subset} FROM src.origin");
            if (where != Included)
            {
                Execute(db, tx, $"""
                    CREATE TEMP TABLE export_ids(id INTEGER PRIMARY KEY);
                    INSERT INTO export_ids SELECT r.id FROM src.blocks b JOIN {leaves} l ON l.block_id=b.id
                        JOIN src.review_rows r ON r.id=l.rowid
                    """ + where);
                retained += " AND r.id IN (SELECT id FROM temp.export_ids)";
            }

            Execute(db, tx, $"""
                INSERT INTO main.blocks SELECT b.* FROM src.blocks b
                    WHERE NOT ({subset}) OR EXISTS(SELECT 1 FROM {leaves} l JOIN src.review_rows r ON r.id=l.rowid
                                                  WHERE l.block_id=b.id AND {retained});
                INSERT INTO main.leaves(rowid,block_id,section,path,symbol,data_type,layout_bit,absolute_address,address_status)
                    SELECT {StoredLeaves} FROM {leaves} l JOIN src.blocks b ON b.id=l.block_id
                        JOIN src.review_rows r ON r.id=l.rowid WHERE {retained};
                INSERT INTO main.review_rows(id,alarm,trend,original_alarm,original_trend,deadband,original_deadband)
                    SELECT r.id,r.alarm,r.trend,r.alarm,r.trend,r.deadband,r.deadband FROM src.review_rows r
                        JOIN main.leaves l ON l.rowid=r.id WHERE {retained};
                INSERT INTO main.review_profile SELECT * FROM src.review_profile;
                """);
            CopyMetadata(db, tx);
            if (view == null) CopyFailures(db, tx);
            Execute(db, tx, Indexes + ReviewOrderIndex);
            tx.Commit();
        });
    }
}
