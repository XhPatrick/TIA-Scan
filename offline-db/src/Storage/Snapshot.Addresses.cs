using Microsoft.Data.Sqlite;
using System.Globalization;
using System.Text.RegularExpressions;

namespace Ss.OfflineDb;

internal static partial class Snapshot
{
    private static readonly HashSet<string> WordIdentifiers = new(StringComparer.OrdinalIgnoreCase)
        { "HW_ANY", "HW_IO", "HW_IOSYSTEM", "HW_INTERFACE", "HW_SUBMODULE", "CONN_OUC" };
    private const int OperandPolicy = 4;
    // A VARIANT formal has no value storage in the instance DB (STEP 7, Basic information on VARIANT).
    private const string StoredVariant = "b.db_number>0 AND l.data_type='Variant' COLLATE NOCASE AND (l.absolute_address IS NOT NULL OR l.layout_bit IS NOT NULL)";
    private const string LongScalar = "l.data_type COLLATE NOCASE IN ('LInt','ULInt','LWord','LReal','LTime','LTOD','LTime_Of_Day','LDT','LDate_And_Time')";
    private const string BitStart = "('DB'||b.db_number||'.DBX'||(l.layout_bit/8)||'.0')";
    private const string ByteStart = "('DB'||b.db_number||'.DBB'||(l.layout_bit/8))";

    [GeneratedRegex(@"^%?DB([0-9]+)\.DB(?:X([0-9]+)\.([0-7])|([BWD])([0-9]+))\z",
        RegexOptions.IgnoreCase | RegexOptions.CultureInvariant)]
    private static partial Regex DirectDbOperand();

    [GeneratedRegex(@"^%?(?:[MIQEA]|P[IQEA])(?:[XBWD])?[0-9]+(?:\.[0-7])?(?::P)?\z",
        RegexOptions.IgnoreCase | RegexOptions.CultureInvariant)]
    private static partial Regex ExcludedOperand();

    private static string CompactOperand(string text) =>
        text.Any(char.IsWhiteSpace) ? string.Concat(text.Where(c => !char.IsWhiteSpace(c))) : text;

    // Called with the canonical address returned by TryDbOperand. A DATE_AND_TIME
    // uses a byte-aligned DBX pointer, while the same unit on a BOOL can select any bit.
    internal static string? TypedOperand(string address, string type, long bit)
    {
        int separator = address.IndexOf('.');
        char unit = address[separator + 3];
        if (DbTypes.FixedScalar(type) is { } scalar)
            return scalar.Unit![0] == unit && (scalar.Bits == 1 || bit % 8 == 0) ? address : null;
        if (WordIdentifiers.Contains(type)) return unit == 'W' ? address : null;
        if (type.Equals("C_Alarm_s", StringComparison.OrdinalIgnoreCase)) return unit == 'D' ? address : null;
        if (!DbTypes.IsString(type)) return address;
        if (unit == 'B') return address;
        if (unit != 'X' || bit % 8 != 0) return null;
        return address[..separator] + ".DBB" + (bit / 8).ToString(CultureInfo.InvariantCulture);
    }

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

    internal static bool TrySearchAddress(string text, out string? address)
    {
        string operand = text.Trim();
        if (operand.StartsWith("P#", StringComparison.OrdinalIgnoreCase)) operand = operand[2..];
        return TryDbOperand(operand, 0, out address, out _);
    }

    private static string? LegacyOperand(string raw, int block, string section, bool optimized, long? bit, string type)
    {
        if (optimized || !TryDbOperand(raw, block, out string? address, out long operandBit) || operandBit != bit)
            return null;
        if (block == 0 && !section.Equals("Global", StringComparison.OrdinalIgnoreCase)) return null;
        if (block > 0 && (type.Equals("Any", StringComparison.OrdinalIgnoreCase) ||
                          type.Equals("Variant", StringComparison.OrdinalIgnoreCase))) return null;
        if (section.Equals("InOut", StringComparison.OrdinalIgnoreCase) && DbTypes.IsString(type)) return null;
        return TypedOperand(address!, type, operandBit);
    }

    // Project old files once per connection. All queries, filters and exports then read
    // the same leaves. Current writers already distinguish reference slots from values.
    private static string OperandLeaves(SqliteConnection db, string schema, SqliteTransaction? tx = null)
    {
        using var scan = db.CreateCommand();
        scan.Transaction = tx;
        string candidates = "";
        scan.CommandText = $"SELECT EXISTS(SELECT 1 FROM {schema}.sqlite_master WHERE type='table' AND name='db_operand_policy_v1')";
        if ((long)scan.ExecuteScalar()! != 0)
        {
            scan.CommandText = $"SELECT COALESCE(MAX(version),0) FROM {schema}.db_operand_policy_v1";
            long version = (long)scan.ExecuteScalar()!;
            if (version == OperandPolicy) return schema + ".leaves";
            // Preserve established layout-only rows outside the affected types.
            if (version == 2)
                candidates = $"(({StoredVariant}) OR (l.absolute_address IS NOT NULL AND l.data_type COLLATE NOCASE IN ('Any','C_Alarm_s'))) AND";
            else if (version == 3)
                candidates = $"({StoredVariant}) AND";
        }
        db.CreateFunction<string, int, string, bool, long?, string, string?>("ss_legacy_operand", LegacyOperand, isDeterministic: true);
        db.CreateFunction<string, bool>("ss_is_string", DbTypes.IsString, isDeterministic: true);
        db.CreateFunction<string, bool>("ss_word_identifier", WordIdentifiers.Contains, isDeterministic: true);
        string view = schema == "main" ? "temp.leaves" : "temp.export_leaves";
        db.CreateFunction<string?, bool>("ss_excluded_operand", s => s != null && ExcludedOperand().IsMatch(CompactOperand(s)),
            isDeterministic: true);
        // Nested paths only retain their outer section in old snapshots. They cannot
        // establish whether the member is itself an IN_OUT reference.
        string address = $"""
            CASE WHEN l.absolute_address IS NOT NULL THEN
                ss_legacy_operand(l.absolute_address,b.db_number,l.section,b.optimized,l.layout_bit,l.data_type)
            WHEN l.address_status='layout-only' AND b.db_number>0 AND b.optimized=0 AND l.layout_bit>=0
                 AND l.layout_bit%8=0 AND instr(l.path,'.')=0 AND l.section!='InOut' COLLATE NOCASE THEN
                CASE WHEN l.data_type='WChar' COLLATE NOCASE OR
                          (ss_word_identifier(l.data_type) AND (SELECT project_version FROM {schema}.origin)='{V19.Version}')
                          THEN 'DB'||b.db_number||'.DBW'||(l.layout_bit/8)
                     WHEN l.data_type COLLATE NOCASE IN ('Date_And_Time','DT') THEN {BitStart}
                     WHEN {LongScalar} OR l.data_type='DTL' COLLATE NOCASE OR ss_is_string(l.data_type) THEN {ByteStart}
                END
            END
            """;
        scan.CommandText = $"""
            CREATE TEMP TABLE operand_changes(id INTEGER PRIMARY KEY, excluded INTEGER NOT NULL, address TEXT);
            INSERT INTO operand_changes
                SELECT l.rowid,ss_excluded_operand(l.absolute_address),{address}
                FROM {schema}.leaves l JOIN {schema}.blocks b ON b.id=l.block_id
                WHERE {candidates} ({address} IS NOT l.absolute_address
                   OR ({StoredVariant}) OR (l.layout_bit IS NOT NULL AND (b.optimized<>0 OR l.layout_bit<0)));
            """;
        scan.ExecuteNonQuery();
        scan.CommandText = "SELECT EXISTS(SELECT 1 FROM temp.operand_changes)";
        if ((long)scan.ExecuteScalar()! == 0) return schema + ".leaves";
        scan.CommandText = $"""
            CREATE VIEW {view} AS SELECT l.rowid AS rowid,l.block_id,l.section,l.path,l.symbol,l.data_type,
                CASE WHEN c.id IS NULL OR c.address IS NOT NULL THEN l.layout_bit END AS layout_bit,
                CASE WHEN c.id IS NULL THEN l.absolute_address ELSE c.address END AS absolute_address,
                CASE WHEN c.id IS NULL THEN l.address_status WHEN c.address IS NULL THEN 'symbolic-only' ELSE 'absolute' END AS address_status
                FROM {schema}.leaves l LEFT JOIN operand_changes c ON c.id=l.rowid WHERE c.id IS NULL OR c.excluded=0;
            """;
        scan.ExecuteNonQuery();
        return view;
    }

}
