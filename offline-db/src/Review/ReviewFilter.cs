using System.Text.Json;
using Microsoft.Data.Sqlite;

namespace Ss.OfflineDb;

internal static partial class Snapshot
{
    private static string ReviewWhere(SqliteConnection db, ReviewRequest request, string schema = "main")
    {
        string where = Included;
        if (request.OnlyChecked) where += " AND r.picked=1";
        if (request.AlarmOnly) where += " AND r.alarm=1";
        if (request.TrendOnly) where += " AND r.trend=1";
        if (request.Plc is { Length: > 0 } plc)
        {
            db.CreateFunction("review_plc", () => plc, isDeterministic: true);
            where += " AND b.plc=review_plc()";
        }
        if (request.DbNumber is int number && request.BlockPlc is { Length: > 0 } blockPlc)
        {
            db.CreateFunction("review_block_number", () => number, isDeterministic: true);
            db.CreateFunction("review_block_plc", () => blockPlc, isDeterministic: true);
            where += " AND b.db_number=review_block_number() AND b.plc=review_block_plc()";
        }
        if (request.HasAddress is bool hasAddress)
            where += (hasAddress ? " AND " : " AND NOT ") + "(l.absolute_address IS NOT NULL OR " + MissingAddress + ")";
        if (request.DataType is { Length: > 0 } type)
        {
            db.CreateFunction("review_data_type", () => type, isDeterministic: true);
            where += " AND l.data_type=review_data_type() COLLATE NOCASE";
        }

        string query = (request.Query ?? "").Trim();
        if (query.Length == 0) return where;
        if (query.StartsWith("P#DB", StringComparison.OrdinalIgnoreCase)) query = query[2..];
        var matcher = new TextPattern(query, PatternUse.Preview);
        db.CreateFunction<string?, bool>("review_match", value => !string.IsNullOrEmpty(value) && matcher.Matches(value),
            isDeterministic: true);
        var spellings = SymbolSpellings(query).Select(s => new TextPattern(s, PatternUse.PreviewSymbol)).ToArray();
        bool MatchSpelling(string symbol)
        {
            foreach (var spelling in spellings)
                if (spelling.Matches(symbol)) return true;
            return false;
        }
        db.CreateFunction<string, bool>("review_symbol", spellings.Length == 1 ? spellings[0].Matches : MatchSpelling,
            isDeterministic: true);
        // PLC and DB names repeat across every leaf in the block.
        string matches = $"b.id IN (SELECT id FROM {schema}.blocks WHERE review_match(plc) OR review_match(CASE WHEN db_number=0 THEN db_name ELSE 'DB'||db_number END))"
            + " OR review_symbol(l.symbol)";
        bool wildcard = query.Contains('%');
        bool numeric = query.All(c => char.IsAsciiDigit(c) || c is '.' or '-');
        // A plain substring without '%' also matches the original form of a stored %DB address.
        bool canMatchRecovered = wildcard || query.All(c => char.IsAsciiDigit(c) || c is '.' or 'D' or 'd' or 'B' or 'b' or 'X' or 'x' or 'W' or 'w');
        matches += canMatchRecovered ? $" OR review_match({Address})"
            : " OR (l.absolute_address IS NOT NULL AND review_match(l.absolute_address))";
        if (wildcard || numeric)
            matches += """
                 OR (l.layout_bit IS NOT NULL AND review_match(CAST(l.layout_bit/8 AS TEXT)||
                     CASE WHEN upper(l.data_type)='BOOL' THEN '.'||(l.layout_bit%8) ELSE '' END))
                 OR (l.address_status='layout-only' AND review_match((l.layout_bit/8)||'.'||(l.layout_bit%8)))
                """;
        return where + " AND (" + matches + ")";
    }

    private static void ListReviewTypes(SqliteConnection db, SqliteTransaction tx, Utf8JsonWriter writer)
    {
        using var cmd = Prepare(db, tx, "SELECT DISTINCT data_type COLLATE NOCASE FROM leaves ORDER BY 1");
        using var rows = cmd.ExecuteReader();
        writer.WriteStartArray();
        while (rows.Read()) writer.WriteStringValue(rows.GetString(0));
        writer.WriteEndArray();
    }
}
