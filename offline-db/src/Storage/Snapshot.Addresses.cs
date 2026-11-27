using Microsoft.Data.Sqlite;

namespace Ss.OfflineDb;

internal static partial class Snapshot
{
    private const string WordIdentifier = "l.data_type IN ('HW_ANY','HW_IO','HW_IOSYSTEM','HW_INTERFACE','HW_SUBMODULE','CONN_OUC')";
    private const string MissingAddress = $"""
        (l.address_status='layout-only' AND b.optimized=0 AND l.layout_bit%8=0 AND
          (l.data_type IN ('Date_And_Time','DT','String') OR l.data_type GLOB 'String[[]*]'
           OR ({WordIdentifier} AND (SELECT project_version FROM main.origin)='{V19.Version}')))
        """;
    private const string RecoveredAddress = $"""
        ('DB'||b.db_number||CASE WHEN {WordIdentifier} THEN '.DBW'||(l.layout_bit/8)
                                    ELSE '.DBX'||(l.layout_bit/8)||'.0' END)
        """;
    private const string Address = "CASE WHEN l.absolute_address IS NULL THEN CASE WHEN " + MissingAddress
        + " THEN " + RecoveredAddress + " END WHEN substr(l.absolute_address,1,3)='%DB' THEN substr(l.absolute_address,2)"
        + " ELSE l.absolute_address END";
    private const string AddressStatus = "CASE WHEN " + MissingAddress + " THEN 'absolute' ELSE l.address_status END";

    private static void RestoreAddresses(SqliteConnection db)
    {
        using var cmd = db.CreateCommand();
        cmd.CommandText = $"""
            WITH recovered(id,address) AS MATERIALIZED (
                SELECT l.rowid,{RecoveredAddress} FROM blocks b CROSS JOIN leaves l ON l.block_id=b.id
                WHERE {MissingAddress}
            )
            UPDATE leaves SET absolute_address=recovered.address,address_status='absolute'
            FROM recovered WHERE leaves.rowid=recovered.id
            """;
        cmd.ExecuteNonQuery();
    }
}
