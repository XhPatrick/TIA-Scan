using System.Globalization;
using System.IO.Enumeration;
using System.Text;
using System.Text.Json;
using System.Text.RegularExpressions;
using Microsoft.Data.Sqlite;

namespace Ss.OfflineDb;

internal static partial class Snapshot
{
    private static void ApplyReviewRules(SqliteConnection db, SqliteTransaction tx, JsonElement rules, bool fresh = false)
    {
        if (rules.ValueKind != JsonValueKind.Object) throw new ArgumentException("缺少审阅规则。");
        var evaluator = new ReviewEvaluator(rules);
        if (!fresh || evaluator.HasRules)
        {
            using var read = Prepare(db, tx,
                "SELECT l.rowid,b.db_number,l.symbol,l.data_type,r.active" + ReviewSource + " WHERE r.active<>-1");
            using var previousProfile = Prepare(db, tx, "SELECT settings FROM review_profile WHERE id=1");
            using var previousRules = previousProfile.ExecuteScalar() is string previousJson ? JsonDocument.Parse(previousJson) : null;
            var previous = previousRules == null ? null : new ReviewEvaluator(previousRules.RootElement);
            using var update = Prepare(db, tx, """
                UPDATE review_rows SET active=$a, picked=CASE WHEN $a=1 THEN picked ELSE 0 END,
                    alarm=$b, trend=$c, deadband=$deadband
                WHERE id=$id AND active<>-1
                """, "$a","$b","$c","$deadband","$id");
            using var rows = read.ExecuteReader();
            while (rows.Read())
            {
                int number = rows.GetInt32(1);
                string symbol = rows.GetString(2), type = rows.GetString(3);
                // Older sessions stored both manual removals and rule exclusions as zero.
                bool wasRemoved = rows.GetInt32(4) == 0 && (previous == null || previous.Evaluate(number, symbol, type).Active);
                var flags = evaluator.Evaluate(number, symbol, type);
                int active = wasRemoved ? -1 : flags.Active ? 1 : 0;
                Bind(update, active, flags.Alarm, flags.Trend, flags.Deadband, rows.GetInt64(0));
                update.ExecuteNonQuery();
            }
        }
        using var save = Prepare(db, tx, "INSERT OR REPLACE INTO review_profile VALUES(1,$settings)", "$settings");
        Bind(save, rules.GetRawText());
        save.ExecuteNonQuery();
    }

    private enum PatternUse { Rule, Preview, PreviewSymbol }

    private sealed partial class TextPattern
    {
        private readonly string text;
        private readonly string? glob;

        public TextPattern(string text, PatternUse use = PatternUse.Rule)
        {
            this.text = text;
            bool preview = use != PatternUse.Rule;
            if (preview ? !text.Contains('%') : text.IndexOfAny(['*','%','?']) < 0) return;
            string pattern = text.Replace(@"\", @"\\", StringComparison.Ordinal);
            if (preview)
                pattern = pattern.Replace("*", @"\*", StringComparison.Ordinal)
                    .Replace("?", @"\?", StringComparison.Ordinal);
            if (use == PatternUse.PreviewSymbol && text.Contains('"'))
            {
                string expanded = QuotedNameOrPercent().Replace(pattern, part => part.Value == "%" ? "*" : part.Value);
                if (expanded != pattern) glob = expanded;
            }
            else glob = pattern.Replace('%', '*');
        }

        [GeneratedRegex(@"""[^""]*""|%")]
        private static partial Regex QuotedNameOrPercent();

        public bool Matches(string candidate) => glob == null
            ? candidate.Contains(text, StringComparison.OrdinalIgnoreCase)
            : FileSystemName.MatchesSimpleExpression(glob, candidate);
    }

    internal sealed class ReviewEvaluator
    {
        private readonly List<(int Lo, int Hi)> keepDbs, omitDbs;
        private readonly List<TextPattern> keep, omit, alarmIn, alarmOut, trendIn, trendOut;
        private readonly bool analogTrend;
        private readonly double analogDeadband;
        private static readonly HashSet<string> Analog = new(StringComparer.OrdinalIgnoreCase)
        {
            "BYTE","USINT","SINT","WORD","UINT","DWORD","UDINT","LWORD","ULINT","INT","DINT","LINT","REAL","LREAL",
            "TIME","DATE","TIME_OF_DAY","TOD","DATE_AND_TIME","DT","LTIME","LDATE","LTIME_OF_DAY","LTOD","LDT","DTL",
            "CHAR","WCHAR","FLOAT"
        };

        internal ReviewEvaluator(JsonElement rules)
        {
            analogDeadband = rules.TryGetProperty("analogDeadband", out var value) ? value.GetDouble() : 0.1;
            if (!double.IsFinite(analogDeadband) || analogDeadband is < 0 or > 1000)
                throw new ArgumentException("模拟量死区应为 0 到 1000。");
            string[] Values(string enabled, string field)
            {
                if (!rules.TryGetProperty(enabled, out var toggle) || !toggle.GetBoolean() ||
                    !rules.TryGetProperty(field, out var tokens) || tokens.ValueKind == JsonValueKind.Null) return [];
                IEnumerable<string?> entries = tokens.ValueKind == JsonValueKind.String
                    ? [tokens.GetString()] : tokens.EnumerateArray().Select(x => x.GetString());
                return entries.Where(x => x != null)
                    .SelectMany(x => Ss.Shared.ReviewRuleList.Entries(x!))
                    .Distinct(StringComparer.OrdinalIgnoreCase).ToArray();
            }
            List<TextPattern> Names(string enabled, string field) => Values(enabled, field).Select(x => new TextPattern(x)).ToList();
            List<(int, int)> Ranges(string enabled, string field) => Values(enabled, field).Select(ParseRange).ToList();
            keepDbs = Ranges("keepEnabled", "includeDBs");
            omitDbs = Ranges("excludeEnabled", "excludeDBs");
            keep = Names("keepEnabled", "includeNames");
            omit = Names("excludeEnabled", "excludeNames");
            alarmIn = Names("alarmEnabled", "alarmIncludeNames");
            alarmOut = Names("alarmEnabled", "alarmExcludeNames");
            trendIn = Names("trendEnabled", "trendIncludeNames");
            trendOut = Names("trendEnabled", "trendExcludeNames");
            analogTrend = rules.TryGetProperty("trendEnabled", out var trend) && trend.GetBoolean()
                && (rules.TryGetProperty("trendAnalogEnabled", out var analog) ? analog.GetBoolean() : trendIn.Count > 0);
        }

        private static (int, int) ParseRange(string token)
        {
            var ends = token.Split('-', 2, StringSplitOptions.TrimEntries);
            static int Number(string value) => int.TryParse(value.StartsWith("DB", StringComparison.OrdinalIgnoreCase)
                ? value[2..].Trim() : value, NumberStyles.None, CultureInfo.InvariantCulture, out var n) ? n : -1;
            int first = Number(ends[0]), last = ends.Length == 1 ? first : Number(ends[1]);
            if (first < 0 || last < first) throw new ArgumentException($"无效的 DB 编号或区间：{token}");
            return (first, last);
        }

        internal bool HasBlockRules => keepDbs.Count != 0 || omitDbs.Count != 0 || omit.Count != 0;
        internal bool HasRules => HasBlockRules || keep.Count != 0 || alarmIn.Count != 0 || trendIn.Count != 0 || analogTrend;

        private bool AllowsDb(int db) =>
            (keepDbs.Count == 0 || keepDbs.Any(r => db >= r.Lo && db <= r.Hi))
                && !omitDbs.Any(r => db >= r.Lo && db <= r.Hi);

        internal bool AllowsBlock(int db, string blockName) => AllowsDb(db) && !omit.Any(p => p.Matches(blockName));

        private static string Code(string symbol)
        {
            var name = symbol.AsSpan();
            if (name.Length > 1 && name[0] == '"')
            {
                int end = symbol.IndexOf('"', 1);
                if (end > 1 && (char.IsLetter(symbol[1]) || symbol[1]=='_') &&
                    symbol.AsSpan(1,end-1).ToString().All(c => char.IsLetterOrDigit(c) || c=='_'))
                {
                    name = (symbol.Substring(1,end-1) + symbol[(end+1)..]).AsSpan();
                }
            }
            var code = new StringBuilder(name.Length);
            bool replaced = false;
            foreach (char c in name)
            {
                if (char.IsLetterOrDigit(c) || c is '_' or '-')
                {
                    code.Append(c);
                    replaced = false;
                }
                else if (c == '.')
                {
                    if (code.Length > 0 && code[^1] != '.') code.Append('.');
                    replaced = false;
                }
                else if (!replaced && code.Length > 0 && code[^1] != '.')
                {
                    code.Append('_');
                    replaced = true;
                }
            }
            return code.ToString().Trim('.', '_');
        }

        internal (bool Active, bool Alarm, bool Trend, double Deadband) Evaluate(int db, string symbol, string type)
        {
            if (!AllowsDb(db)) return (false,false,false,0);
            string name = symbol + " " + Code(symbol);
            bool Match(List<TextPattern> patterns) => patterns.Any(p => p.Matches(name));
            if ((keep.Count > 0 && !Match(keep)) || Match(omit)) return (false,false,false,0);
            bool digital = type.Equals("BOOL", StringComparison.OrdinalIgnoreCase);
            bool alarm = digital && Match(alarmIn) && !Match(alarmOut);
            bool trend = (digital ? Match(trendIn) : analogTrend && Analog.Contains(type)) && !Match(trendOut);
            return (true,alarm,trend,trend && !digital ? analogDeadband : 0);
        }
    }
}
