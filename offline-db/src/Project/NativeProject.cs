using System.Globalization;
using System.IO.Compression;
using System.Xml;
using System.Xml.Linq;
using static Ss.OfflineDb.NativeIndex;

namespace Ss.OfflineDb;

public sealed record BlockInput(string Plc, string Name, int Number, bool Optimized,
    XElement Root, IReadOnlyDictionary<string, XElement> Parts)
{
    public string? ProjectVersion { get; init; }
    internal bool UsesS7300WatchSyntax { get; init; }
    internal bool StandardV16S7300Instance { get; init; }
    internal bool? BlockHmiAccess { get; init; }
    internal bool ReadHmiAccess { get; init; }
}

internal sealed record ProjectSourceDifference(string Path, string EntryName, string DatabaseName);

internal sealed record ProjectEntry(string Path, string Name, string Version,
    ProjectSourceDifference? ConfirmedSource = null)
{
    internal string DisplayName => ConfirmedSource?.DatabaseName ?? Name;
}

internal static partial class NativeProject
{
    private const uint Db = 0x221002, Cpu = 0x10101c, Interface = 0x22160c, Part = 0x22160b;
    private const uint Owner = 0x22046, Target = 0x12003, CurrentInterface = 0x22260a;
    private const uint UsedParts = 0x22260f, UsedByBlock = 0x222609, InstanceOfFb = 0x2204c, InstanceOfUdt = 0x222018;

    private static string EntryPath(string path)
    {
        if (!Directory.Exists(path)) return path;
        var files = Directory.EnumerateFiles(path)
            .Where(f => System.Text.RegularExpressions.Regex.IsMatch(Path.GetExtension(f),
                @"^\.ap\d+(?:_\d+)?$", System.Text.RegularExpressions.RegexOptions.IgnoreCase))
            .Take(2).ToArray();
        return files.Length == 1 ? files[0] : throw new InvalidDataException(files.Length == 0
            ? "工程目录没有原生 .ap* 入口文件。" : "目录中有多个工程入口，请指定要读取的 .ap* 文件。");
    }

    internal static ProjectEntry Identify(string path)
    {
        path = EntryPath(path);
        return ReadEntry(path, ExpectedVersion(Path.GetExtension(path).ToLowerInvariant()));
    }

    internal static ProjectEntry IdentifyForDesktop(string path)
    {
        path = EntryPath(path);
        string extension = Path.GetExtension(path).ToLowerInvariant();
        return ReadEntry(path, MatchKnownVersion(extension)
            ?? throw new NotSupportedException($"无法识别工程入口 {extension}，请选择未压缩的博图项目。"));
    }

    private static ProjectEntry ReadEntry(string path, string version)
    {
        XElement entry;
        try { entry = XElement.Load(path); }
        catch (XmlException ex)
        {
            throw new InvalidDataException($"工程入口 {Path.GetFileName(path)} 的 XML 无效（第 {ex.LineNumber} 行，第 {ex.LinePosition} 列）。请核对未修改的工程入口。", ex);
        }
        var versionElements = entry.Elements().Where(x => x.Name.LocalName == "ProjectVersion");
        // The original V14 entry records its version only in the compatibility attribute.
        bool validVersionElement = version == V14.Version ? !versionElements.Any()
            : versionElements.Count(x => x.Value == version) == 1;
        if (entry.Name.LocalName != "Data" || (string?)entry.Attribute("Type") != "Project"
            || (string?)entry.Attribute("ProjectCompatibilityVersion") != version
            || !validVersionElement
            || string.IsNullOrWhiteSpace((string?)entry.Attribute("Name")))
            throw new InvalidDataException($"工程入口与 {Path.GetExtension(path).ToLowerInvariant()} 版本不一致。");
        return new(Path.GetFullPath(path), entry.Attribute("Name")!.Value, version);
    }

    internal sealed record BlockHeader(string Plc, int Number, string Name, bool Optimized, string[] Folder,
        ObjectId Key, ObjectId Cpu, bool IsS7300, List<(uint Kind, ObjectId Id)> Relations, string? UnsupportedReason);

    private static NativeIndex OpenIndex(ProjectEntry entry) =>
        new(Path.Combine(Path.GetDirectoryName(entry.Path)!, "System"));

    private static (ObjectId Id, string Name) CurrentProject(NativeIndex index)
    {
        var projects = index.Objects(0x21028).ToArray();
        if (projects.Length != 1)
            throw new InvalidDataException($"工程数据库中找到 {projects.Length} 个当前工程对象，无法确定唯一工程。");
        return (projects[0], Text(index.Read(projects[0]), 56, 33));
    }

    internal static ProjectSourceDifference? InspectSource(ProjectEntry entry)
    {
        using var index = OpenIndex(entry);
        var (_, name) = CurrentProject(index);
        return name == entry.Name ? null : new(entry.Path, entry.Name, name);
    }

    private static ObjectId FindProject(NativeIndex index, ProjectEntry identity)
    {
        var (project, storedName) = CurrentProject(index);
        if (identity.ConfirmedSource is { } confirmed)
        {
            if (storedName == identity.Name || confirmed != new ProjectSourceDifference(identity.Path, identity.Name, storedName))
                throw new InvalidDataException("工程名或路径已变更，请重新选择并核对工程。");
        }
        else if (storedName != identity.Name)
            throw new InvalidDataException($"入口工程名「{identity.Name}」与数据库工程名「{storedName}」不一致。请核对入口文件和 System 目录是否来自同一份工程。");
        return project;
    }

    private static IEnumerable<string> ControllerNames(NativeIndex index, ObjectId project)
    {
        foreach (var cpu in index.CurrentObjects(Cpu))
        {
            var record = index.Read(cpu);
            if (Relations(record, 116).Contains((0x1200cu, project)))
                yield return Text(record, 64, 34);
        }
    }

    internal static string[] ControllerNames(ProjectEntry identity)
    {
        using var index = OpenIndex(identity);
        var names = ControllerNames(index, FindProject(index, identity)).ToArray();
        if (names.GroupBy(name => name, StringComparer.Ordinal).FirstOrDefault(group => group.Count() > 1) is { } duplicate)
            throw new NotSupportedException($"不同 PLC 工程对象共用名称 {duplicate.Key}。");
        return names.Order(StringComparer.Ordinal).ToArray();
    }

    internal static IEnumerable<BlockHeader> Inventory(ProjectEntry identity)
    {
        using var index = OpenIndex(identity);
        foreach (var header in Headers(index, identity, null, null, null, inventory: true))
            yield return header;
    }

    private static IEnumerable<BlockHeader> Headers(NativeIndex index, ProjectEntry identity, int? dbNumber,
        string? plcName, ProjectScope? scope, bool inventory)
    {
        var project = FindProject(index, identity);
        var seen = new HashSet<(string Plc, int Number)>();
        var plcNames = new Dictionary<string, ObjectId>(StringComparer.Ordinal);
        var folderMembers = new Dictionary<(ObjectId Folder, ObjectId Cpu, uint BlockType), (HashSet<ObjectId> Members, string[] Path)>();
        var cpus = new Dictionary<ObjectId, (string Name, bool IsS7300)>();
        // The project tree includes technology DBs even when their library cannot be decoded.
        var blocks = index.DataBlocks(project, identity.Version).Concat(index.Objects(TechnologyDb));
        foreach (var key in blocks)
        {
            byte[] data = index.Read(key);
            int number = checked((int)U32(Segment(data, 108), 33));
            if (dbNumber.HasValue && number != dbNumber) continue;
            string name = Text(data, 84, 31);
            var relations = Relations(data, 132);
            var owner = One(relations, 0x1200c);
            if (identity.Version is V16.Version or V19.Version or V21.Version && owner.Type == 0x21016
                && index.IsLibraryMasterCopy(key, owner, relations)) continue;
            var cpu = One(relations, Owner);
            if (owner != project || cpu.Type != Cpu || cpu != One(relations, Target))
                throw new NotSupportedException($"DB{number} {name} 的 PLC 归属无法确认。");
            if (!cpus.TryGetValue(cpu, out var device))
            {
                var record = index.Read(cpu);
                device = (Text(record, 64, 34), Text(record, 64, 38) == "S7300.CPU");
                cpus.Add(cpu, device);
            }
            string plc = device.Name;
            if (plcName != null && plcName != plc) continue;
            if (scope?.Blocks != null && !scope.Blocks.ContainsKey((plc, number))) continue;
            if (scope?.Rules?.AllowsBlock(number, name) == false) continue;
            if (plcNames.TryGetValue(plc, out var other) && other != cpu)
                throw new NotSupportedException($"不同 PLC 工程对象共用名称 {plc}。");
            plcNames[plc] = cpu;
            if (!seen.Add((plc, number)))
                throw new InvalidDataException($"{plc} 存在重复 DB 编号 {number}。");

            if (scope?.Blocks != null && scope.Blocks[(plc, number)] is string chosenName && chosenName != name)
                throw new InvalidDataException($"{plc} DB{number} 的块名已从 {chosenName} 变更为 {name}，请刷新工程树。");
            bool optimized = Slice(Segment(data, 108), 37, 1)[0] switch
            {
                0 => false,
                1 => true,
                _ => throw new NotSupportedException($"DB{number} 的布局标志未知。")
            };
            if (scope?.StandardOnly == true && optimized) continue;
            var folder = One(relations, 0x22010);
            var groupKey = (folder, cpu, key.Type);
            if (!folderMembers.TryGetValue(groupKey, out var group))
            {
                var directory = index.ReadProgramFolder(folder, project, cpu, identity.Version);
                HashSet<ObjectId> members = [];
                foreach (var item in FolderChildren(directory, identity.Version))
                    if (item.Type == key.Type && !members.Add(item))
                        throw new InvalidDataException($"目录 {folder} 重复引用同一数据块。");
                bool v14Group = IsV14SubfolderVector(directory, identity.Version);
                bool v20UserFolder = NativeIndex.IsV20UserFolder(directory, identity.Version);
                var path = key.Type == TechnologyDb ? TechnologyFolder(directory, project, cpu)
                    : inventory || v14Group || v20UserFolder
                        ? UserGroupPath(index, directory, project, cpu, identity.Version) : [];
                if (v14Group && path.Length == 0)
                    throw new InvalidDataException($"V14 程序组 {folder} 未连接到所属 PLC 的程序根目录。");
                if (v20UserFolder && Text(directory, 60, 18) == "ProgramBlocksFolder.Subfolder" && path.Length == 0)
                    throw new InvalidDataException($"V20 程序组 {folder} 未连接到所属 PLC 的程序根目录。");
                group = (members, path);
                folderMembers.Add(groupKey, group);
            }
            string? unsupportedReason = null;
            if (!group.Members.Contains(key))
                unsupportedReason = "未在所属程序目录中找到";
            else if (relations.Any(r => r.Kind == 0x22065 && r.Id != default
                || r.Kind == 0x2702c && r.Id != default && r.Id != cpu))
                unsupportedReason = "使用尚未核验的命名空间或软件单元";
            else if (key.Type == TechnologyDb)
                unsupportedReason = UnsupportedTechnology(Text(data, 84, 41), identity.Version);
            yield return new(plc, number, name, optimized, group.Path, key, cpu, device.IsS7300, relations, unsupportedReason);
        }
        if (scope?.Blocks != null && !seen.IsSupersetOf(scope.Blocks.Keys))
            throw new InvalidDataException("选中的数据块已从工程移除，请刷新工程树。");
        if (seen.Count == 0 && scope?.Plc is { } selected && !ControllerNames(index, project).Contains(selected))
            throw new InvalidDataException($"工程中已找不到所选 PLC {selected}，请重新扫描。");
        if (seen.Count == 0 && scope == null && !inventory)
            throw new InvalidDataException($"在{plcName ?? "工程"}中没有找到{(dbNumber.HasValue ? $" DB{dbNumber.Value}" : "可读取的数据块")}。");
    }

    // User folders carry their display name and a distinct folder class. Only expose
    // a path whose links can be traced back to this CPU's program-block root.
    private static string[] UserGroupPath(NativeIndex index, byte[] folder, ObjectId project, ObjectId cpu, string version)
    {
        List<string> names = [];
        HashSet<ObjectId> visited = [];
        while (folder[26] == 9 || NativeIndex.IsEarlyRootVector(folder, version) || IsV14SubfolderVector(folder, version)
            || NativeIndex.IsProgramFolderVector(folder, version))
        {
            var current = Id(folder, 4);
            if (!visited.Add(current)) throw new InvalidDataException("工程程序组存在循环引用。");
            var parents = Relations(folder, 72);
            if (!parents.Contains((0x1200cu, project)) || !parents.Contains((0x12003u, cpu))) return [];
            string kind = Text(folder, 60, 18);
            if (kind == "ProgramBlocksFolder" && parents.Contains((0x22012u, cpu)))
            {
                names.Reverse();
                return names.ToArray();
            }
            if (kind != "ProgramBlocksFolder.Subfolder") return [];
            names.Add(Text(folder, 60, 14));
            var parent = One(parents, 0x22010);
            folder = index.ReadProgramFolder(parent, project, cpu, version);
            if (!FolderChildren(folder, version).Contains(current))
                throw new InvalidDataException("所属程序组未反向引用其子组。");
        }
        return [];
    }

    internal static IEnumerable<ProjectBlock> Open(ProjectEntry identity, int? dbNumber = null, string? plcName = null,
        ProjectScope? scope = null, bool readAccess = false)
    {
        bool extendedInterface = identity.Version is V20.Version or V21.Version;
        using var index = OpenIndex(identity);
        Dictionary<uint, string>? operandTypes = null;
        var access = readAccess && identity.Version == V21.Version ? new NativeMemberMetadata(index) : null;
        foreach (var header in Headers(index, identity, dbNumber, plcName, scope, inventory: false))
        {
            // Inventory and operand metadata are shared by the project. A failure here invalidates the scan.
            if (header.UnsupportedReason == null) operandTypes ??= ReadOperandTypes(index);
            yield return new ProjectBlock(header.Plc, header.Number, header.Name, header.Optimized, ReadMembers(header));
        }

        // Keep interface loading and the lazy member walk inside the same block's savepoint.
        IEnumerable<DbMember> ReadMembers(BlockHeader header)
        {
            var (plc, number, name, optimized, _, key, cpu, _, relations, unsupportedReason) = header;
            if (unsupportedReason != null)
                throw new NotSupportedException($"读取未完成。{plc} / {name} [DB{number}] {unsupportedReason}。可在项目树中单独选择已支持的 DB。");
            var current = One(relations, CurrentInterface);
            var parts = new Dictionary<string, XElement>(StringComparer.Ordinal);
            var reader = new InterfaceReader(index, cpu, operandTypes!, parts, identity.Version, optimized);
            var template = reader.InstanceTemplate(relations, $"{plc} / {name} [DB{number}]");
            XElement root;
            try
            {
                root = key.Type == TechnologyDb
                    ? reader.LoadTechnology(key, current, template)
                    : reader.Load(current, key, template);
            }
            catch (Exception ex) when (ex is InvalidDataException or NotSupportedException)
            {
                throw new InvalidDataException($"{plc} / {name} [DB{number}]：{ex.Message}", ex);
            }
            if (extendedInterface && !optimized)
            {
                bool allowStructArray = identity.Version == V21.Version && Text(index.Read(cpu), 64, 38) == "S71500.CPU";
                foreach (var declaration in parts.Values)
                    // These verified library FBs have a volatile extent and no fixed DB bytes.
                    if ((bool?)declaration.Attribute("VerifiedVolatileFb") != true)
                        ValidateStandardInterface(declaration, name, allowStructArray);
                if (!(identity.Version == V20.Version && template is { Type: 0x221001 } &&
                      (parts.Count == 0 && (IsEmptyFbDeclaration(root, optimized: false)
                          || header.IsS7300 && reader.IsEmptyClassicInstance(key, template.Value, root))
                       || (bool?)root.Attribute("V20VolatileParent") == true)))
                    ValidateStandardInterface(root, name, allowStructArray);
            }
            var block = new BlockInput(plc, name, number, optimized, root, parts)
            {
                ProjectVersion = identity.Version,
                UsesS7300WatchSyntax = identity.Version == V21.Version && header.IsS7300 && !optimized,
                StandardV16S7300Instance = identity.Version == V16.Version && !optimized && header.IsS7300
                    && template is { Type: 0x221001 } fb && Text(index.Read(fb), 72, 40) == "FB",
                ReadHmiAccess = access != null && !optimized,
                BlockHmiAccess = !optimized ? access?.BlockAccess(key, cpu) : null
            };
            foreach (var member in DbDecoder.Read(block)) yield return member;
        }
    }

    // A compiled empty FB has a volatile local extent but no standard data extent.
    // Check its explicit sections before preserving the enclosing DB as an empty block.
    private static bool IsEmptyFbDeclaration(XElement root, bool optimized)
    {
        var sections = root.Elements("Member").ToArray();
        var offsets = root.Element("Offsets");
        return (string?)root.Attribute("RIdSlots") == "0" && (string?)offsets?.Attribute("Flags") == "0x10"
            && offsets?.Attribute("volSize") != null && offsets.Attribute("stdSize") == null
            && (!offsets.HasElements || optimized && offsets.Elements().ToArray() is [var param]
                && param.Name == "ParamSize" && !param.HasElements && param.Attribute("stdSize") == null
                && param.Attribute("volSize") != null && (string?)param.Attribute("allFlags") == "0x10")
            && root.Elements().All(e => e.Name == "Member" || e == offsets || e.Name == "ExtensionMemory" && !e.HasElements)
            && sections.Select(s => (string?)s.Attribute("Name")).SequenceEqual(["Input", "Output", "InOut", "Static", "Temp", "Constant"])
            && sections.All(s => !s.HasElements && s.Attribute("RID") == null && (int?)s.Attribute("n") is null or 0
                && (string?)s.Attribute("StdO") == "0");
    }

    private static void ValidateStandardInterface(XElement root, string name, bool allowStructArray)
    {
        if (root.Element("Offsets")?.Attribute("stdSize") == null)
            throw new NotSupportedException($"{name} 的标准接口缺少编译尺寸。");
        var types = root.Elements("Externals").Elements("ExternalType").ToArray();
        if (types.Any(t => (string?)t.Attribute("BlockClass") != "UDT" &&
            !((string?)t.Attribute("BlockClass") == "FB"
                && (t.Attribute("UserFbNumber") != null || (bool?)t.Attribute("VerifiedVolatileFb") == true))))
            throw new NotSupportedException($"{name} 引用了尚未核验标准偏移的嵌套 FB 或系统类型。");
        foreach (var member in root.Descendants("Member"))
        {
            if ((string?)member.Attribute("Type") is not { } type
                || !type.StartsWith("Array[", StringComparison.OrdinalIgnoreCase)) continue;
            string element = ElementType(type);
            if (DbTypes.Scalar(element) != null) continue;
            // MergeMembers has bound the part by slot and ParentId. Its stdSize is
            // the element extent in bits; DbArray rounds that extent to a word.
            if (allowStructArray && element == "Struct" && member.Attribute("SubPartIndex") != null
                && member.Elements("Member").Any() && member.Elements("Offsets").ToArray() is [var layout]
                && (long?)layout.Attribute("stdSize") is > 0)
                continue;
            // Referenced UDTs and system timers both carry their compiled element size.
            if (member.Attribute("SubPartIndex") is { } slot && types.Any(t =>
                (string?)t.Attribute("SubPartIndex") == slot.Value
                && (element == $"\"{t.Attribute("Name")?.Value}\"" || element == (string?)t.Attribute("SystemArrayType"))))
                continue;
            throw new NotSupportedException($"{name} 的数组元素 {element} 缺少可核验的标准步长。");
        }
    }

    private static string ElementType(string expression)
    {
        int start = expression.IndexOf("] of ", StringComparison.OrdinalIgnoreCase);
        return start < 0 ? expression : expression[(start + 5)..];
    }

    private static List<ObjectId> FolderChildren(byte[] directory, string version)
    {
        if (Id(directory, 4).Type != 0x2100e)
            throw new NotSupportedException("未知的程序目录类型。");
        if (directory[26] != 0x2c && !NativeIndex.IsEarlyRootVector(directory, version)
            && !NativeIndex.IsEarlyResourceVector(directory, version) && !IsV14SubfolderVector(directory, version)
            && !NativeIndex.IsProgramFolderVector(directory, version))
            return Relations(directory, 76).Where(r => r.Kind == 0x22013).Select(r => r.Id).ToList();

        return ObjectVector(directory, 76);
    }

    internal static List<ObjectId> ObjectVector(byte[] record, int field)
    {
        var vector = Segment(record, field);
        if (vector.Length < 12 || (vector.Length - 12) % 12 != 0)
            throw new InvalidDataException("工程对象引用列表长度无效。");
        int count = checked((int)U32(vector, 8));
        if (count > (vector.Length - 12) / 12)
            throw new InvalidDataException("工程对象引用数超过列表容量。");
        List<ObjectId> ids = new(count);
        for (int i = 0; i < count; i++) ids.Add(Id(vector, 12 + 12 * i));
        return ids;
    }

    private static ObjectId One(List<(uint Kind, ObjectId Id)> relations, uint kind)
    {
        var matches = relations.Where(r => r.Kind == kind).Select(r => r.Id).ToArray();
        if (matches.Length != 1 || matches[0].Type == 0)
            throw new InvalidDataException($"工程对象关系 {kind:x} 的目标缺失或不唯一。");
        return matches[0];
    }

    private static Dictionary<uint, string> ReadOperandTypes(NativeIndex index)
    {
        Dictionary<uint, string>? agreed = null;
        foreach (var key in index.Objects(0x70000))
        {
            var candidate = OperandTypes(index.Read(key));
            if (agreed == null)
            {
                agreed = candidate;
                continue;
            }
            // A saved project can contain more than one revision of the enumeration.
            // A primitive RID is usable only if every revision defines it with the same name.
            foreach (var (id, name) in agreed.ToArray())
            {
                if (!candidate.TryGetValue(id, out var other) || name != other)
                    agreed.Remove(id);
            }
        }
        return agreed ?? throw new InvalidDataException("工程没有当前有效的对象类型元数据。");
    }

    private static Dictionary<uint, string> OperandTypes(byte[] bytes)
    {
        using var packed = new MemoryStream(bytes, 48, checked((int)U32(bytes, 44)), false);
        using var stream = new ZLibStream(packed, CompressionMode.Decompress);
        using var xml = XmlReader.Create(stream);
        const string ns = "http://www.siemens.com/Automation/2004/04/ObjectFrame/Meta";
        xml.MoveToContent();
        if (!xml.IsStartElement("MetaInfo", ns)) throw new NotSupportedException("未知的工程元数据格式。");
        XElement? types = null;
        while (xml.ReadToFollowing("Enumeration", ns))
        {
            if (xml.GetAttribute("id") != "0x00225208" || xml.GetAttribute("name") != "OperandType") continue;
            if (types != null) throw new InvalidDataException("工程含重复的 OperandType 类型表。");
            using var enumeration = xml.ReadSubtree();
            types = XElement.Load(enumeration);
        }
        if (types == null) throw new InvalidDataException("工程缺少 OperandType 类型表。");
        Dictionary<uint, string> names = [];
        foreach (var item in types.Elements())
            if (uint.TryParse((string?)item.Attribute("value"), out var value)
                && item.Attribute("name") is { } name && !names.TryAdd(value, name.Value))
                throw new InvalidDataException($"重复的工程操作数类型 {value}。");
        return names;
    }
}
