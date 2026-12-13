using System.Buffers.Binary;
using System.Globalization;
using System.Text;

namespace Ss.OfflineDb;

internal sealed record ClassicSymbol(string Name, string Operand, string DataType, string Comment);
internal sealed record ClassicBlock(string Kind, int Number, string? SymbolName, string? Declaration,
    byte[] CompiledInterface, int CompiledDataBytes);

internal sealed class ClassicProgram(int id, string name, IReadOnlyList<ClassicSymbol> symbols,
    IReadOnlyList<ClassicBlock> blocks)
{
    private readonly Dictionary<(string, int), ClassicBlock> byNumber = blocks.ToDictionary(b => (b.Kind, b.Number));
    internal int Id { get; } = id;
    internal string Name { get; } = name;
    internal IReadOnlyList<ClassicSymbol> Symbols { get; } = symbols;
    internal IReadOnlyList<ClassicBlock> Blocks { get; } = blocks;
    internal string? ResolveDeclaration(string kind, int number) =>
        byNumber.TryGetValue((kind, number), out var block) ? block.Declaration : null;
}

internal sealed record ClassicProjectFiles(string Name, IReadOnlyList<ClassicProgram> Programs)
{
    private const int OfflineBlocksType = 0x116001;
    private const int SymbolTableType = 0x113001;

    internal static ProjectEntry Identify(string projectPath)
    {
        var path = Path.GetFullPath(projectPath);
        var encoding = ReadEncoding(Path.GetDirectoryName(path)!);
        return new ProjectEntry(path, ReadProjectName(path, encoding), ClassicReader.Version);
    }

    internal static string[] ListProgramNames(string projectPath)
    {
        string root = Path.GetDirectoryName(Path.GetFullPath(projectPath))!;
        return ReadProgramDirectory(root, ReadEncoding(root)).Select(p => p.Name).ToArray();
    }

    internal static ClassicProjectFiles Open(string projectPath, IReadOnlySet<string>? programNames = null)
    {
        string root = Path.GetDirectoryName(Path.GetFullPath(projectPath))!;
        var encoding = ReadEncoding(root);
        var name = ReadProjectName(projectPath, encoding);
        var selected = ReadProgramDirectory(root, encoding)
            .Where(p => programNames == null || programNames.Contains(p.Name)).ToArray();
        if (selected.Length == 0)
            return new ClassicProjectFiles(name, []);
        var links = File.ReadAllBytes(ProjectPath(root, "hrs", "linkhrs.lnk"));
        var mapped = selected.Select(p => (p.Id, p.Name, Links: ReadProgramLinks(links, p.Row.Int("RSRVD4_L")))).ToArray();
        var symbolIds = mapped.Select(p => p.Links.Symbols).Where(id => id != 0).ToHashSet();
        var symbolFolders = new Dictionary<int, string>();
        if (symbolIds.Count > 0)
            foreach (var row in new ClassicDbf(ProjectPath(root, "YDBs", "SYMLISTS.DBF")).Active)
            {
                int id = row.Int("_ID");
                if (!symbolIds.Contains(id)) continue;
                if (row.Text("_DELETED", Encoding.ASCII) is "T" or "Y") continue;
                symbolFolders.Add(id, row.Text("_DBPATH", encoding));
            }

        var result = new List<ClassicProgram>(mapped.Length);
        foreach (var p in mapped)
        {
            var symbols = p.Links.Symbols == 0 ? [] : ReadSymbols(root, p.Links.Symbols, symbolFolders, encoding);
            var blocks = p.Links.Blocks == 0 ? [] : ReadBlocks(root, p.Links.Blocks, symbols, encoding);
            result.Add(new ClassicProgram(p.Id, p.Name, symbols, blocks));
        }
        return new ClassicProjectFiles(name, result);
    }

    // Classic archives retain the casing used when the original Windows project was packaged.
    private static string ProjectPath(string directory, params string[] parts)
    {
        foreach (var part in parts)
        {
            var exact = Path.Combine(directory, part);
            if (Path.Exists(exact) || !Directory.Exists(directory))
            {
                directory = exact;
                continue;
            }
            var matches = Directory.EnumerateFileSystemEntries(directory)
                .Where(entry => Path.GetFileName(entry).Equals(part, StringComparison.OrdinalIgnoreCase))
                .Take(2).ToArray();
            directory = matches.Length switch
            {
                0 => exact,
                1 => matches[0],
                _ => throw new InvalidDataException($"STEP 7 Classic 工程目录中有多个同名项：{exact}。")
            };
        }
        return directory;
    }

    private static IEnumerable<(int Id, string Name, ClassicDbf.Row Row)> ReadProgramDirectory(string root, Encoding encoding)
    {
        var table = new ClassicDbf(ProjectPath(root, "hrs", "S7RESOFF.DBF"));
        var rows = table.Active.Select(r => (Id: r.Int("ID"), Name: r.Text("NAME", encoding), Row: r))
            .OrderBy(p => p.Id).ToArray();
        if (rows.Select(p => p.Id).Distinct().Count() != rows.Length)
            throw new InvalidDataException("STEP 7 Classic 程序表中存在重复的活动程序 ID。");
        var duplicateNames = rows.GroupBy(p => p.Name, StringComparer.OrdinalIgnoreCase)
            .Where(g => g.Count() > 1).Select(g => g.Key).ToHashSet(StringComparer.OrdinalIgnoreCase);
        var reservedNames = rows.Where(p => !duplicateNames.Contains(p.Name) && p.Name.Length > 0)
            .Select(p => p.Name).ToHashSet(StringComparer.OrdinalIgnoreCase);
        foreach (var row in rows)
        {
            string label = row.Name;
            if (label.Length == 0 || duplicateNames.Contains(label))
            {
                label = $"{(label.Length == 0 ? "S7 Program" : label)} [ID {row.Id}]";
                while (!reservedNames.Add(label)) label += $" [{row.Id}]";
            }
            yield return (row.Id, label, row.Row);
        }
    }

    private static Encoding ReadEncoding(string root)
    {
        Encoding.RegisterProvider(CodePagesEncodingProvider.Instance);
        string path = ProjectPath(root, "Global", "Language");
        if (!File.Exists(path)) return Encoding.GetEncoding(1252);
        using var reader = new StreamReader(path, Encoding.ASCII);
        for (int i = 0; i < 3; i++) reader.ReadLine();
        if (!int.TryParse(reader.ReadLine(), NumberStyles.Integer, CultureInfo.InvariantCulture, out int ansi) || ansi <= 0)
            throw new InvalidDataException("STEP 7 Classic 的 Global/Language 缺少有效的 ANSI 代码页。");
        return Encoding.GetEncoding(ansi);
    }

    private static string ReadProjectName(string path, Encoding encoding)
    {
        using var file = File.OpenRead(path);
        Span<byte> header = stackalloc byte[5];
        file.ReadExactly(header);
        if (BinaryPrimitives.ReadInt32LittleEndian(header) != 0 || header[4] == 0)
            throw new InvalidDataException("无法识别 STEP 7 Classic 工程入口头。");
        Span<byte> name = stackalloc byte[header[4]];
        file.ReadExactly(name);
        return encoding.GetString(name).TrimEnd('\0', ' ');
    }

    private static (int Blocks, int Symbols) ReadProgramLinks(byte[] links, int offset)
    {
        if (offset < 0 || offset > links.Length - 512)
            throw new InvalidDataException("STEP 7 Classic 程序关系记录超出 linkhrs.lnk。");
        var page = links.AsSpan(offset, 512);
        int count = BinaryPrimitives.ReadInt32LittleEndian(page[8..]);
        if (BinaryPrimitives.ReadInt32LittleEndian(page) != offset || count < 0 || count > (512 / 24) - 1)
            throw new InvalidDataException("STEP 7 Classic 程序关系记录无效。");
        int blocks = 0, symbols = 0;
        for (int i = 1; i <= count; i++)
        {
            var relation = page[(i * 24)..];
            int type = BinaryPrimitives.ReadInt32LittleEndian(relation);
            if (type != OfflineBlocksType && type != SymbolTableType) continue;
            int id = BinaryPrimitives.ReadInt32LittleEndian(relation[4..]);
            ref int target = ref (type == OfflineBlocksType ? ref blocks : ref symbols);
            if (id <= 0 || (target != 0 && target != id))
                throw new InvalidDataException("STEP 7 Classic 程序内的块目录或符号表关联不唯一。");
            target = id;
        }
        return (blocks, symbols);
    }

    private static List<ClassicSymbol> ReadSymbols(string root, int id, Dictionary<int, string> folders, Encoding encoding)
    {
        if (!folders.TryGetValue(id, out var folder))
            throw new InvalidDataException($"STEP 7 Classic 符号表 {id} 缺少活动目录记录。");
        // The symbol-table path is one directory name in the YDBs catalog.
        if (folder.Length == 0 || folder is "." or ".." ||
            folder.IndexOfAny(['/', '\\', ':']) >= 0 || folder.EndsWith('.') || folder.EndsWith(' '))
            throw new InvalidDataException($"STEP 7 Classic 符号表 {id} 的目录名无效。");
        var table = new ClassicDbf(ProjectPath(root, "YDBs", folder, "SYMLIST.DBF"));
        var result = new List<ClassicSymbol>();
        foreach (var r in table.Active)
        {
            string name = r.Text("_SKZ", encoding), operand = r.Text("_OPIEC", Encoding.ASCII);
            if (name.Length > 0 && operand.Length > 0)
                result.Add(new ClassicSymbol(name, string.Concat(operand.Where(c => !char.IsWhiteSpace(c))),
                    r.Text("_DATATYP", encoding), r.Text("_COMMENT", encoding)));
        }
        return result;
    }

    private static List<ClassicBlock> ReadBlocks(string root, int folderId, List<ClassicSymbol> symbols, Encoding encoding)
    {
        var folder = ProjectPath(root, "ombstx", "offline", folderId.ToString("x8", CultureInfo.InvariantCulture));
        var parents = new ClassicDbf(ProjectPath(folder, "BAUSTEIN.DBF"));
        var parts = new ClassicDbf(ProjectPath(folder, "SUBBLK.DBF"));
        using var references = new ClassicMemo(ProjectPath(folder, "BAUSTEIN.DBT"));
        using var payloads = new ClassicMemo(ProjectPath(folder, "SUBBLK.DBT"));
        var names = symbols.ToLookup(s => s.Operand, s => s.Name, StringComparer.OrdinalIgnoreCase);
        var blocks = new List<ClassicBlock>();
        foreach (var parent in parents.Active)
        {
            var (kind, textType) = parent.Int("TYP") switch
            {
                0 => ("UDT", 1), 10 => ("DB", 6), 14 => ("FB", 4), 15 => ("SFB", 9), _ => ("", 0)
            };
            if (kind.Length == 0) continue;
            int number = parent.Int("NUMMER"), objectId = parent.Int("ID");
            string? declaration = null;
            byte[] compiled = [];
            int bytes = -1;
            var children = references.Read(parent.Int("SUBBLOCKS"));
            if (children.Length % 8 != 0) throw new InvalidDataException($"{kind}{number} 子块索引长度错误。");
            var seen = new HashSet<int>();
            for (int index = 0; index < children.Length; index += 8)
            {
                int type = BinaryPrimitives.ReadInt32LittleEndian(children.AsSpan(index));
                int record = BinaryPrimitives.ReadInt32LittleEndian(children.AsSpan(index + 4));
                var r = parts.Record(record);
                if (!r.IsActive || r.Int("OBJECTID") != objectId || r.Int("BLKNUMBER") != number || r.Int("SUBBLKTYP") != type)
                    throw new InvalidDataException($"{kind}{number} 子块 {record} 与父块索引冲突。");
                if (type != textType && !(type == 10 && kind == "DB")) continue;
                if (!seen.Add(type)) throw new InvalidDataException($"{kind}{number} 有重复的活动子块类型 {type}。");
                if (type == textType)
                {
                    var raw = payloads.Read(r.Int("MC5CODE"), r.Int("MC5LEN"));
                    var text = encoding.GetString(raw).TrimEnd('\0');
                    if (!string.IsNullOrWhiteSpace(text)) declaration = text;
                }
                else
                {
                    bytes = r.Int("MC5LEN");
                    payloads.CheckLength(r.Int("MC5CODE"), bytes);
                    compiled = payloads.Read(r.Int("SSBPART"), r.Int("SSBLEN"));
                }
            }
            var blockNames = names[kind + number.ToString(CultureInfo.InvariantCulture)].Distinct().Take(2).ToArray();
            blocks.Add(new ClassicBlock(kind, number, blockNames.Length == 1 ? blockNames[0] : null,
                declaration, compiled, bytes));
        }
        return blocks;
    }
}
