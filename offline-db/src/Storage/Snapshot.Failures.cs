using Microsoft.Data.Sqlite;

namespace Ss.OfflineDb;

internal static partial class Snapshot
{
    // A failed DB has no trustworthy layout. Keep it out of blocks and members, even when saving a session.
    private sealed record ScanFailure(string Plc, int Number, string Name, bool Optimized, string Reason);

    private const string FailureSchema = """
        CREATE TABLE scan_failures (
            plc TEXT NOT NULL, db_number INTEGER NOT NULL, db_name TEXT NOT NULL,
            optimized INTEGER NOT NULL, reason TEXT NOT NULL, PRIMARY KEY(plc,db_number)
        );
        """;

    private static bool HasFailures(SqliteConnection db, SqliteTransaction? tx, string schema)
    {
        using var cmd = db.CreateCommand();
        cmd.Transaction = tx;
        cmd.CommandText = $"SELECT EXISTS(SELECT 1 FROM {schema}.sqlite_master WHERE type='table' AND name='scan_failures')";
        return (long)cmd.ExecuteScalar()! != 0;
    }

    private static void StoreFailures(SqliteConnection db, SqliteTransaction tx, List<ScanFailure> failures)
    {
        Execute(db, tx, FailureSchema + "UPDATE origin SET is_subset=1;");
        using var save = Prepare(db, tx, "INSERT INTO scan_failures VALUES($p,$n,$b,$o,$r)", "$p","$n","$b","$o","$r");
        foreach (var failure in failures)
        {
            Bind(save, failure.Plc, failure.Number, failure.Name, failure.Optimized, failure.Reason);
            save.ExecuteNonQuery();
        }
    }

    private static void CopyFailures(SqliteConnection db, SqliteTransaction tx)
    {
        if (!HasFailures(db, tx, "src")) return;
        Execute(db, tx, FailureSchema + "INSERT INTO main.scan_failures SELECT * FROM src.scan_failures;");
    }
}
