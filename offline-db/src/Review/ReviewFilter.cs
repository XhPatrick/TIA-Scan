using System.Text.Json;
using System.Text.RegularExpressions;
using Microsoft.Data.Sqlite;

namespace Ss.OfflineDb;

internal static partial class Snapshot
{
    private static string ReviewBlockScope(SqliteConnection db, ReviewRequest request)
    {
        string where = "";
        if (request.Plc is { Length: > 0 } plc)
        {
            db.CreateFunction("review_plc", () => plc, isDeterministic: true);
            where += " AND b.plc=review_plc()";
        }
        if (request.DbNumber is int number)
        {
            db.CreateFunction("review_block_number", () => number, isDeterministic: true);
            where += " AND b.db_number=review_block_number()";
        }
        if (request.BlockPlc is { Length: > 0 } blockPlc)
        {
            db.CreateFunction("review_block_plc", () => blockPlc, isDeterministic: true);
            where += " AND b.plc=review_block_plc()";
        }
        return where;
    }

    // While typing, a TIA operand can end at the unit or before the bit number.
    [GeneratedRegex(@"^(?:P#)?%?(DB[0-9]+\.(?:D|DB|DB[BWD]|DBX(?:[0-9]+\.?)?)?)\z")]
    private static partial Regex IncompleteDbAddress();

    private static string ReviewWhere(SqliteConnection db, ReviewRequest request, string blockScope,
        out bool addressPrefix, string schema = "main")
    {
        addressPrefix = false;
        string where = Included + blockScope;
        if (request.OnlyChecked) where += " AND r.picked=1";
        if (request.AlarmOnly) where += " AND r.alarm=1";
        if (request.TrendOnly) where += " AND r.trend=1";
        if (request.HasAddress is bool hasAddress)
            where += " AND l.absolute_address IS " + (hasAddress ? "NOT NULL" : "NULL");
        if (request.DataType is { Length: > 0 } type)
        {
            db.CreateFunction("review_data_type", () => type, isDeterministic: true);
            where += " AND l.data_type=review_data_type() COLLATE NOCASE";
        }

        string query = (request.Query ?? "").Trim();
        if (query.Length == 0) return where;
        bool online = request.Action == "window" && request.AddressPrefix;
        if (!TrySearchAddress(query, out string? address) && online)
        {
            var match = IncompleteDbAddress().Match(CompactOperand(query).ToUpperInvariant());
            if (match.Success) address = match.Groups[1].Value;
        }
        if (address != null)
        {
            addressPrefix = online;
            db.CreateFunction("review_address", () => address, isDeterministic: true);
            if (addressPrefix)
            {
                // Increment the last ASCII character to close the binary index range.
                string end = address[..^1] + (char)(address[^1] + 1);
                db.CreateFunction("review_address_end", () => end, isDeterministic: true);
                return where + " AND l.absolute_address>=review_address() AND l.absolute_address<review_address_end()";
            }
            return where + " AND l.absolute_address=review_address()";
        }
        if (query.StartsWith("P#DB", StringComparison.OrdinalIgnoreCase)) query = query[2..];
        var matcher = new TextPattern(query, PatternUse.Preview);
        db.CreateFunction<string?, bool>("review_match", value => !string.IsNullOrEmpty(value) && matcher.Matches(value),
            isDeterministic: true);
        // PLC and DB names repeat across every leaf in the block.
        string matches = $"b.id IN (SELECT id FROM {schema}.blocks WHERE review_match(plc) OR review_match(CASE WHEN db_number=0 THEN db_name ELSE 'DB'||db_number END))";
        bool wildcard = query.Contains('%');
        bool numeric = query.All(c => char.IsAsciiDigit(c) || c is '.' or '-');
        var variants = SymbolSpellings(query);
        // SQLite LIKE folds ASCII only. Keep Unicode case pairs and alternate spellings
        // in the managed matcher, but avoid a string allocation per leaf for literal searches.
        if (!wildcard && variants.Count == 1 && query.Length <= 4096
            && query.All(c => char.IsAscii(c) || !char.IsSurrogate(c) && char.ToUpperInvariant(c) == char.ToLowerInvariant(c)))
        {
            string pattern = "%" + query.Replace(@"\", @"\\").Replace("_", @"\_") + "%";
            db.CreateFunction("review_literal", () => pattern, isDeterministic: true);
            matches += @" OR l.symbol LIKE review_literal() ESCAPE '\'
                OR (l.absolute_address IS NOT NULL AND l.absolute_address LIKE review_literal() ESCAPE '\')";
        }
        else
        {
            var spellings = variants.Select(s => new TextPattern(s, PatternUse.PreviewSymbol)).ToArray();
            bool MatchSpelling(string symbol)
            {
                foreach (var spelling in spellings)
                    if (spelling.Matches(symbol)) return true;
                return false;
            }
            db.CreateFunction<string, bool>("review_symbol", spellings.Length == 1 ? spellings[0].Matches : MatchSpelling,
                isDeterministic: true);
            matches += " OR review_symbol(l.symbol) OR (l.absolute_address IS NOT NULL AND review_match(l.absolute_address))";
        }
        if (wildcard || numeric)
            matches += " OR (l.layout_bit IS NOT NULL AND review_match((l.layout_bit/8)||'.'||(l.layout_bit%8)))";
        // Wildcards match the whole field. Keep byte-only patterns working for non-Boolean values.
        if (wildcard)
            matches += " OR (l.layout_bit IS NOT NULL AND upper(l.data_type)!='BOOL' AND review_match(CAST(l.layout_bit/8 AS TEXT)))";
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
