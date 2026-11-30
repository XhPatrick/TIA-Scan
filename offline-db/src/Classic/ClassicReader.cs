using System.Globalization;
using System.Text.RegularExpressions;

namespace Ss.OfflineDb;

internal static partial class ClassicReader
{
    internal const string Version = "STEP 7 Classic";
    // STEP 7 reserves DB0. A snapshot groups program symbols under this key without assigning them DB addresses.
    private const string SymbolTable = "STEP 7 Symbol Table";

    internal static string? EntryPath(string input)
    {
        if (!Directory.Exists(input))
            return Path.GetExtension(input).Equals(".s7p", StringComparison.OrdinalIgnoreCase) ? input : null;
        var entries = Directory.EnumerateFiles(input, "*", SearchOption.TopDirectoryOnly)
            .Where(p => Path.GetExtension(p).Equals(".s7p", StringComparison.OrdinalIgnoreCase)).Take(2).ToArray();
        if (entries.Length == 0 || Directory.EnumerateFiles(input).Any(p => TiaExtension().IsMatch(Path.GetExtension(p))))
            return null;
        if (entries.Length > 1) throw new InvalidDataException("目录中有多个 STEP 7 Classic 工程，请选择具体的 .s7p 文件。");
        return entries[0];
    }

    [GeneratedRegex(@"^\.ap\d+(?:_\d+)?$", RegexOptions.IgnoreCase | RegexOptions.CultureInvariant)]
    private static partial Regex TiaExtension();

    internal static IEnumerable<ProjectBlock> Read(ProjectEntry entry, int? db, string? plc, ProjectScope? scope)
    {
        var programs = plc != null ? new HashSet<string>(StringComparer.Ordinal) { plc }
            : scope?.Blocks?.Keys.Select(k => k.Plc).ToHashSet(StringComparer.Ordinal);
        var project = ClassicProjectFiles.Open(entry.Path, programs);
        var seen = new HashSet<(string Plc, int Number)>();
        if (plc != null && !project.Programs.Any(p => p.Name == plc))
            throw new InvalidDataException($"工程中找不到所选程序 {plc}。");
        foreach (var program in project.Programs)
        {
            bool Selected(int number, string name)
            {
                if (db.HasValue && db != number) return false;
                if (scope?.Blocks is { } chosen)
                {
                    if (!chosen.TryGetValue((program.Name, number), out var oldName)) return false;
                    if (oldName != null && oldName != name)
                        throw new InvalidDataException($"{program.Name} 的块名已变更，请刷新工程树。");
                }
                if (!seen.Add((program.Name, number)))
                    throw new InvalidDataException($"{program.Name} 存在重复块号 {number}。");
                return scope?.Rules?.AllowsBlock(number, name) != false;
            }

            var blocks = program.Blocks.Where(b => b.Kind == "DB").ToArray();
            var tableName = SymbolTable;
            var blockNames = blocks.Select(b => b.SymbolName ?? $"DB{b.Number}").ToHashSet(StringComparer.Ordinal);
            while (blockNames.Contains(tableName)) tableName += " (symbols)";
            if (db is null or 0 && (scope?.Blocks == null || scope.Blocks.ContainsKey((program.Name, 0))))
            {
                var globals = program.Symbols.Select(GlobalMember).OfType<DbMember>().ToArray();
                if (globals.Length != 0 && Selected(0, tableName))
                    yield return new(program.Name, 0, tableName, false, globals, "SYMLIST");
            }
            foreach (var block in blocks)
            {
                string name = block.SymbolName ?? $"DB{block.Number}";
                if (!Selected(block.Number, name)) continue;
                var layout = ClassicLayout.Read(block.Number, name, block.CompiledInterface, block.CompiledDataBytes,
                    block.Declaration, program.ResolveDeclaration);
                yield return new(program.Name, block.Number, name, false, layout.Members, layout.Source,
                    layout.Members.Count == 0 ? layout.Warning : null, layout.Members.Count != 0 ? layout.Warning : null);
            }
        }
        if (scope?.Blocks != null && !seen.IsSupersetOf(scope.Blocks.Keys))
            throw new InvalidDataException("选中的块或符号表已从工程移除，请刷新工程树。");
        if (seen.Count == 0 && scope == null && db.HasValue)
            throw new InvalidDataException($"在所选程序中没有找到 DB{db}。");
    }

    // Timers and counters are tag names without a DB address. Bare DB/FC/UDT references denote blocks.
    [GeneratedRegex(@"^%?[TCZ][0-9]+$",
        RegexOptions.CultureInvariant | RegexOptions.IgnoreCase)]
    private static partial Regex TimerOrCounter();

    private static DbMember? GlobalMember(ClassicSymbol symbol)
    {
        if (Snapshot.TryDbOperand(symbol.Operand, 0, out var address, out var bit))
        {
            address = Snapshot.TypedOperand(address!, symbol.DataType, bit);
            return new("Global", symbol.Name, symbol.Name, symbol.DataType, address == null ? null : bit,
                address, address == null ? "symbolic-only" : "absolute");
        }
        return TimerOrCounter().IsMatch(symbol.Operand)
            ? new("Global", symbol.Name, symbol.Name, symbol.DataType, null, null, "symbolic-only") : null;
    }
}
