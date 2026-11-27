using System.Buffers;
using System.Text;
using System.Text.Encodings.Web;
using System.Text.Json;
using System.Text.RegularExpressions;
using Microsoft.Data.Sqlite;

namespace Ss.OfflineDb;

internal static partial class Snapshot
{
    public static void List(string input, Filters filters)
    {
        using var source = OpenSnapshot(input);
        using var cmd = source.CreateCommand();
        cmd.CommandText = $"SELECT {Columns}" + MemberSource + Where(cmd, filters) + MemberOrder;
        using var reader = cmd.ExecuteReader();
        using var output = new BufferedStream(Console.OpenStandardOutput(), 32768);
        byte[] newline = Encoding.UTF8.GetBytes(Environment.NewLine);
        var buffer = new ArrayBufferWriter<byte>();
        using var json = new Utf8JsonWriter(buffer, JsonOptions);
        while (reader.Read())
        {
            WriteMember(json, reader);
            json.Flush();
            output.Write(buffer.WrittenSpan);
            output.Write(newline);
            buffer.ResetWrittenCount();
            json.Reset();
        }
    }

    public static void Catalog(string input)
    {
        using var source = OpenSnapshot(input);
        using var tx = source.BeginTransaction(deferred: true);
        using var cmd = source.CreateCommand();
        cmd.Transaction = tx;
        string? metadataNote = HasMetadata(source, tx, "main") ? ReadHmiNote(source, tx, "main") : null;
        bool classic = HasClassicInfo(source, tx, "main");
        string info = classic ? ",c.name_source,c.warning,c.layout_note" : "";
        string join = classic ? " LEFT JOIN classic_block_info c ON c.block_id=b.id" : "";
        cmd.CommandText = $"""
            SELECT project_name,project_version,is_subset FROM origin;
            SELECT b.plc,b.db_number,b.db_name,b.optimized,
                   (SELECT count(*) FROM leaves l WHERE l.block_id=b.id){info}
              FROM blocks b{join} ORDER BY b.plc,b.db_number;
            """;
        using var reader = cmd.ExecuteReader();
        if (!reader.Read()) throw new InvalidDataException("快照缺少工程来源。");
        using var output = Console.OpenStandardOutput();
        using var json = new Utf8JsonWriter(output, JsonOptions);
        json.WriteStartObject();
        json.WriteString("project_name", reader.GetString(0));
        json.WriteString("project_version", reader.GetString(1));
        json.WriteBoolean("is_subset", reader.GetBoolean(2));
        if (metadataNote != null) json.WriteString("metadata_note", metadataNote);
        json.WriteStartArray("blocks");
        reader.NextResult();
        while (reader.Read())
        {
            json.WriteStartObject();
            json.WriteString("plc", reader.GetString(0));
            json.WriteNumber("db_number", reader.GetInt32(1));
            json.WriteString("db_name", reader.GetString(2));
            json.WriteBoolean("optimized", reader.GetBoolean(3));
            json.WriteNumber("member_count", reader.GetInt64(4));
            if (classic && !reader.IsDBNull(5)) json.WriteString("name_source", reader.GetString(5));
            if (classic && !reader.IsDBNull(6)) json.WriteString("unsupported_reason", reader.GetString(6));
            if (classic && !reader.IsDBNull(7)) json.WriteString("layout_note", reader.GetString(7));
            json.WriteEndObject();
            if (json.BytesPending >= 32768) json.Flush();
        }
        json.WriteEndArray();
        json.WriteEndObject();
    }

    public static void Page(string input, Filters filters, int skip, int take)
    {
        using var source = OpenSnapshot(input);
        using var tx = source.BeginTransaction(deferred: true);
        using var cmd = source.CreateCommand();
        cmd.Transaction = tx;
        var rows = MemberSource + Where(cmd, filters);
        var countSource = filters.Any ? rows : " FROM leaves";
        cmd.CommandText = "SELECT count(*)" + countSource + "; SELECT " + Columns + rows + MemberOrder
            + " LIMIT $take OFFSET $skip";
        cmd.Parameters.AddWithValue("$skip", skip);
        cmd.Parameters.AddWithValue("$take", take);
        using var reader = cmd.ExecuteReader();
        reader.Read();
        using var output = Console.OpenStandardOutput();
        using var json = new Utf8JsonWriter(output, JsonOptions);
        json.WriteStartObject();
        json.WriteNumber("total", reader.GetInt64(0));
        json.WriteStartArray("rows");
        reader.NextResult();
        while (reader.Read()) WriteMember(json, reader);
        json.WriteEndArray();
        json.WriteEndObject();
    }

    private static void WriteMember(Utf8JsonWriter json, SqliteDataReader reader)
    {
        json.WriteStartObject();
        WriteMemberFields(json, reader);
        json.WriteEndObject();
    }

    private static void WriteMemberFields(Utf8JsonWriter json, SqliteDataReader reader)
    {
        json.WriteString("plc", reader.GetString(0));
        json.WriteNumber("db_number", reader.GetInt32(1));
        json.WriteString("db_name", reader.GetString(2));
        json.WriteString("section", reader.GetString(3));
        json.WriteString("path", reader.GetString(4));
        json.WriteString("symbol", reader.GetString(5));
        json.WriteString("data_type", reader.GetString(6));
        if (reader.IsDBNull(7)) json.WriteNull("layout_bit");
        else json.WriteNumber("layout_bit", reader.GetInt64(7));
        json.WriteString("absolute_address", reader.IsDBNull(8) ? null : reader.GetString(8));
        json.WriteString("address_status", reader.GetString(9));
    }

    private static string Where(SqliteCommand cmd, Filters filters)
    {
        var terms = new List<string>(5);
        void Add(string condition, string parameter, object? value)
        {
            if (value == null) return;
            cmd.Parameters.AddWithValue(parameter, value);
            terms.Add(condition);
        }
        Add("b.plc=$plc", "$plc", filters.Plc);
        Add("b.db_number=$db", "$db", filters.Db);
        if (filters.Symbol is { } symbol)
        {
            var parameters = new List<string>();
            foreach (var spelling in SymbolSpellings(symbol))
            {
                string parameter = "$symbol" + parameters.Count;
                cmd.Parameters.AddWithValue(parameter, spelling);
                parameters.Add(parameter);
            }
            terms.Add("l.symbol IN (" + string.Join(',', parameters) + ")");
        }
        if (filters.Address is { } address)
        {
            const string exact = "l.absolute_address IN ($address,'%'||$address)";
            bool recoverable = address.StartsWith("DB", StringComparison.Ordinal) &&
                (address.EndsWith(".0", StringComparison.Ordinal) || address.Contains(".DBW", StringComparison.Ordinal));
            string match = recoverable
                ? "b.db_number=CAST(substr($address,3) AS INTEGER) AND (" + exact + " OR (" + MissingAddress
                    + " AND " + RecoveredAddress + "=$address))"
                : exact;
            Add(match, "$address", address);
        }
        Add("instr(l.symbol,$fragment)>0", "$fragment", filters.Contains);
        return terms.Count == 0 ? "" : " WHERE " + string.Join(" AND ", terms);
    }

    private static HashSet<string> SymbolSpellings(string symbol)
    {
        var spellings = new HashSet<string>(StringComparer.Ordinal) { symbol };
        // Watch tables and earlier snapshots can use different separators in subscripts.
        // Leave literal bracket and comma characters inside quoted identifiers intact.
        if (symbol.Contains(','))
        {
            string FormatIndices(string comma) => IndexOrQuotedName().Replace(symbol, m =>
                m.Value[0] == '[' ? m.Value.Replace(" ", "").Replace(",", comma) : m.Value);
            spellings.Add(FormatIndices(","));
            spellings.Add(FormatIndices(", "));
        }
        var inputMnemonic = TopLevelI().Match(symbol);
        if (inputMnemonic.Success)
        {
            string prefix = inputMnemonic.Groups[1].Value;
            string name = symbol[prefix.Length..].Trim('"');
            spellings.Add(prefix + name);
            spellings.Add(prefix + "\"" + name + "\"");
        }
        if (symbol.Contains("sub", StringComparison.OrdinalIgnoreCase))
        {
            // Preserve the name's case when accepting both SCL and SD quote spellings.
            foreach (var spelling in spellings.ToArray())
            {
                var pattern = SubComponent();
                spellings.Add(pattern.Replace(spelling, m => m.Value[0] == '.' ? "." + m.Value[1..].Trim('"') : m.Value));
                spellings.Add(pattern.Replace(spelling, m => m.Value[0] == '.' ? ".\"" + m.Value[1..].Trim('"') + "\"" : m.Value));
            }
        }
        return spellings;
    }

    [GeneratedRegex(@"\A(""[^""]+""\.)(?:i|""i"")\z", RegexOptions.IgnoreCase | RegexOptions.CultureInvariant)]
    private static partial Regex TopLevelI();

    [GeneratedRegex(@"""[^""]*""|\.(?:""sub""|sub)(?=\.|\z)", RegexOptions.IgnoreCase | RegexOptions.CultureInvariant)]
    private static partial Regex SubComponent();

    [GeneratedRegex(@"""[^""]*""|\[-?[0-9]+(?:, *-?[0-9]+)+\]")]
    private static partial Regex IndexOrQuotedName();
}
