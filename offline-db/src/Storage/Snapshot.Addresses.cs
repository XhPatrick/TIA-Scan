using Microsoft.Data.Sqlite;
using System.Globalization;
using System.Text.RegularExpressions;

namespace Ss.OfflineDb;

internal static partial class Snapshot
{
    private const string WordIdentifier = "l.data_type IN ('HW_ANY','HW_IO','HW_IOSYSTEM','HW_INTERFACE','HW_SUBMODULE','CONN_OUC')";
    private const string MissingAddress = $"""
        (l.address_status='layout-only' AND b.db_number>0 AND b.optimized=0 AND l.layout_bit%8=0 AND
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

    [GeneratedRegex(@"^%?DB([0-9]+)\.DB(?:X([0-9]+)\.([0-7])|([BWD])([0-9]+))\z",
        RegexOptions.IgnoreCase | RegexOptions.CultureInvariant)]
    private static partial Regex DirectDbOperand();

    [GeneratedRegex(@"^%?(?:[MIQEA]|P[IQEA])(?:[XBWD])?[0-9]+(?:\.[0-7])?(?::P)?\z",
        RegexOptions.IgnoreCase | RegexOptions.CultureInvariant)]
    private static partial Regex ExcludedOperand();

    private static string CompactOperand(string text) =>
        text.Any(char.IsWhiteSpace) ? string.Concat(text.Where(c => !char.IsWhiteSpace(c))) : text;

    internal static bool TryDbOperand(string operand, int block, out string? address, out long offset)
    {
        address = null;
        offset = 0;
        var match = DirectDbOperand().Match(CompactOperand(operand));
        if (!match.Success || !int.TryParse(match.Groups[1].ValueSpan, out int number)
            || number == 0 || (block != 0 && block != number)) return false;
        bool isBit = match.Groups[2].Success;
        if (!int.TryParse(match.Groups[isBit ? 2 : 5].ValueSpan, out int index)) return false;
        int bit = isBit ? match.Groups[3].Value[0] - '0' : 0;
        offset = (long)index * 8 + bit;
        address = FormattableString.Invariant($"DB{number}.DB{(isBit ? "X" : match.Groups[4].Value.ToUpperInvariant())}{index}")
            + (isBit ? "." + bit.ToString(CultureInfo.InvariantCulture) : "");
        return true;
    }

    // Old files can hold localised process/peripheral operands or non-DB addresses.
    // Install a connection-local projection, leaving the source file and its review state untouched.
    private static string OperandLeaves(SqliteConnection db, string schema, SqliteTransaction? tx = null)
    {
        using var scan = db.CreateCommand();
        scan.Transaction = tx;
        scan.CommandText = $"SELECT EXISTS(SELECT 1 FROM {schema}.sqlite_master WHERE type='table' AND name='db_operand_policy_v1')";
        if ((long)scan.ExecuteScalar()! != 0) return schema + ".leaves";
        db.CreateFunction<string, int, string?>("ss_db_operand", (raw, block) =>
            TryDbOperand(raw, block, out string? address, out _) ? address : null, isDeterministic: true);
        string view = schema == "main" ? "temp.leaves" : "temp.export_leaves";
        scan.CommandText = $"""
            SELECT EXISTS(SELECT 1 FROM {schema}.leaves l JOIN {schema}.blocks b ON b.id=l.block_id
                WHERE l.absolute_address IS NOT NULL AND ss_db_operand(l.absolute_address,b.db_number) IS NOT l.absolute_address)
            """;
        if ((long)scan.ExecuteScalar()! == 0) return schema + ".leaves";
        db.CreateFunction<string, bool>("ss_excluded_operand", s => ExcludedOperand().IsMatch(CompactOperand(s)),
            isDeterministic: true);
        scan.CommandText = $"""
            CREATE TEMP TABLE operand_changes(id INTEGER PRIMARY KEY, excluded INTEGER NOT NULL, address TEXT);
            INSERT INTO operand_changes
                SELECT l.rowid,ss_excluded_operand(l.absolute_address),ss_db_operand(l.absolute_address,b.db_number)
                FROM {schema}.leaves l JOIN {schema}.blocks b ON b.id=l.block_id
                WHERE l.absolute_address IS NOT NULL AND ss_db_operand(l.absolute_address,b.db_number) IS NOT l.absolute_address;
            CREATE VIEW {view} AS SELECT l.rowid AS rowid,l.block_id,l.section,l.path,l.symbol,l.data_type,
                CASE WHEN c.id IS NULL OR c.address IS NOT NULL THEN l.layout_bit END AS layout_bit,
                CASE WHEN c.id IS NULL THEN l.absolute_address ELSE c.address END AS absolute_address,
                CASE WHEN c.id IS NOT NULL AND c.address IS NULL THEN 'symbolic-only' ELSE l.address_status END AS address_status
                FROM {schema}.leaves l LEFT JOIN operand_changes c ON c.id=l.rowid WHERE c.id IS NULL OR c.excluded=0;
            """;
        scan.ExecuteNonQuery();
        return view;
    }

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
