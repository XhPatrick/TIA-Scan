using Microsoft.Data.Sqlite;

namespace Ss.OfflineDb;

internal static partial class Snapshot
{
    private const string ClassicInfoSchema = """
        CREATE TABLE classic_block_info(block_id INTEGER PRIMARY KEY REFERENCES blocks(id),
            name_source TEXT, warning TEXT, layout_note TEXT);
        """;

    private static SqliteCommand PrepareClassicInfo(SqliteConnection db, SqliteTransaction tx)
    {
        Execute(db, tx, ClassicInfoSchema);
        return Prepare(db, tx, "INSERT INTO classic_block_info VALUES($id,$source,$warning,$note)",
            "$id", "$source", "$warning", "$note");
    }

    private static bool HasClassicInfo(SqliteConnection db, SqliteTransaction tx, string schema)
    {
        using var cmd = Prepare(db, tx,
            $"SELECT EXISTS(SELECT 1 FROM {schema}.sqlite_master WHERE type='table' AND name='classic_block_info')");
        return (long)cmd.ExecuteScalar()! != 0;
    }

    private static void CopyClassicInfo(SqliteConnection db, SqliteTransaction tx)
    {
        if (!HasClassicInfo(db, tx, "src")) return;
        Execute(db, tx, ClassicInfoSchema);
        Execute(db, tx, """
            INSERT INTO main.classic_block_info SELECT c.* FROM src.classic_block_info c
            JOIN main.blocks b ON b.id=c.block_id;
            """);
    }
}
