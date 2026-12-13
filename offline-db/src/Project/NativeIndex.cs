using System.Buffers.Binary;
using System.Text;

namespace Ss.OfflineDb;

internal readonly record struct ObjectId(uint Type, ulong Instance)
{
    public override string ToString() => $"{Type:x}:{Instance:x}";
}

internal sealed partial class NativeIndex : IDisposable
{
    private readonly record struct Entry(Guid Guid, uint Offset, byte Flags, byte Volume);
    private readonly Dictionary<ObjectId, Entry> entries = [];
    private readonly FileStream database;
    private const int HeaderSize = 98;

    internal NativeIndex(string system)
    {
        foreach (var filename in Directory.EnumerateFiles(system))
        {
            var name = Path.GetFileName(filename);
            if (name.StartsWith("PEData", StringComparison.OrdinalIgnoreCase)
                && name is not ("PEData.idx" or "PEData.plf"))
                throw new NotSupportedException($"尚未支持工程数据库分片 {name}。");
        }
        using var index = new FileStream(Path.Combine(system, "PEData.idx"), FileMode.Open,
            FileAccess.Read, FileShare.Read, 65536, FileOptions.SequentialScan);
        database = File.OpenRead(Path.Combine(system, "PEData.plf"));
        try
        {
            Span<byte> indexHeader = stackalloc byte[HeaderSize];
            Span<byte> databaseHeader = stackalloc byte[HeaderSize];
            index.ReadExactly(indexHeader);
            database.ReadExactly(databaseHeader);
            if (U32(indexHeader, 0) != 128 || U32(databaseHeader, 0) != 64
                || !indexHeader.Slice(4, 60).SequenceEqual(databaseHeader.Slice(4, 60)))
                throw new InvalidDataException("索引与工程数据库文件头不匹配。");

            Span<byte> recordHeader = stackalloc byte[44];
            Span<byte> row = stackalloc byte[38];
            Span<byte> commitTail = stackalloc byte[421 - 38];
            var length = index.Length;
            while (index.Position < length)
            {
                long pos = index.Position;
                index.ReadExactly(row);
                // Commit records embedded between the 38-byte object index entries.
                if (U32(row, 0) == 421 || (U32(row, 4) == 0x70014 && U32(row, 0) < 0x10000))
                {
                    index.ReadExactly(commitTail);
                    if (U32(row, 0) != 421 || U32(row, 4) != 0x70014 || commitTail[^1] != 0xff)
                        throw new NotSupportedException("未知的索引提交记录。");
                    continue;
                }
                var key = Id(row, 0);
                var entry = new Entry(new Guid(row.Slice(12, 16)), U32(row, 29), row[37], row[28]);
                // Preserve flagged V21 objects in the index. Read still rejects an
                // unverified state if the requested DB actually depends on that object.
                if (entry.Volume != 0 || (entry.Flags & ~(128 | 64 | 32 | 4)) != 0)
                    throw new NotSupportedException($"索引对象 {key} 的状态或分片未知。");
                if (entry.Offset != uint.MaxValue)
                {
                    database.Position = entry.Offset;
                    database.ReadExactly(recordHeader);
                    if (entry.Offset < HeaderSize || Id(recordHeader, 4) != key)
                        throw new InvalidDataException($"索引条目 {pos} 与工程数据记录不匹配。");
                    // V14 also writes a physical close marker. Like the positionless
                    // 0x70015 entries below, it has no persistent object identity.
                    if (key.Type == 0x70015 && entry.Flags == 0 && U32(recordHeader, 0) == 101 && IsCloseMarker())
                        continue;
                    if (new Guid(recordHeader.Slice(28, 16)) != entry.Guid)
                        throw new InvalidDataException($"索引条目 {pos} 与工程数据记录不匹配。");
                }
                else if (key.Type != 0x70015 && (entry.Flags & 4) == 0)
                    throw new NotSupportedException($"索引对象 {key} 没有可解析的数据位置。");
                if (key.Type == 0x70015 && entry.Offset == uint.MaxValue)
                    continue;
                if (entries.TryGetValue(key, out var previous) && previous.Guid != entry.Guid)
                    throw new InvalidDataException($"索引中对象 {key} 对应不同 GUID。");
                entries[key] = entry;
            }
        }
        catch { database.Dispose(); throw; }
    }

    internal IEnumerable<ObjectId> Objects(uint first, uint? last = null) =>
        entries.Where(pair => pair.Key.Type >= first && pair.Key.Type <= (last ?? first)
            && (pair.Value.Flags & 4) == 0).Select(pair => pair.Key);

    internal IEnumerable<ObjectId> CurrentObjects(uint type) =>
        Objects(type).Where(key => (entries[key].Flags & ~128) == 0);

    private bool IsCloseMarker()
    {
        Span<byte> tail = stackalloc byte[101 - 44];
        database.ReadExactly(tail);
        return U32(tail, 0) == 52 && U32(tail, 34) == uint.MaxValue
            && tail.Slice(38, 10).SequenceEqual("\n##CLOSE##"u8)
            && U32(tail, 52) == 52 && tail[^1] == 0xff;
    }

    internal IEnumerable<ObjectId> DataBlocks(ObjectId project, string version)
    {
        foreach (var key in Objects(0x221002))
        {
            var entry = entries[key];
            if (version is V19.Version or V21.Version && entry.Flags == 0x20 && IsLibraryReference(key, entry, version)) continue;
            if (version is V16.Version or V18.Version && entry.Flags == 0x20 &&
                IsFolderReference(key, entry, project, version)) continue;
            if (version == V15.Version && entry.Flags == 0x20 && entry.Volume == 0 &&
                IsLibraryTagPlaceholder(key, entry)) continue;
            yield return key;
        }
    }

    // An HMI tag in a library can point to a named DB placeholder in a proxy PLC folder.
    private bool IsLibraryTagPlaceholder(ObjectId key, Entry entry)
    {
        var record = ReadRecord(key, entry);
        if (record.Length < 140 || (record[24], record[26], record[27]) != (0x20, 0x18, 4)
            || U32(record, 108) != 0) return false;
        var owners = Relations(record, 132);
        var hmi = owners.FirstOrDefault(r => r.Kind == 0x1200c).Id;
        var parent = owners.FirstOrDefault(r => r.Kind == 0x12012).Id;
        var cpu = owners.FirstOrDefault(r => r.Kind == 0x12003).Id;
        var references = Relations(record, 136);
        if (owners.Count != 3 || hmi.Type != 0xb7101a || parent.Type != 0x2100e || cpu.Type != 0x10101c
            || references is not [(0x25023u, { Type: 0x25021 } tag)]
            || !entries.TryGetValue(parent, out var parentEntry) || parentEntry.Flags != 0x20 || parentEntry.Volume != 0)
            return false;
        var folder = ReadRecord(parent, parentEntry);
        if (folder.Length < 80 || (folder[24], folder[26], folder[27]) != (0x20, 9, 4)
            || Text(folder, 60, 14) != "ProgramBlocksFolder" || Text(folder, 60, 18) != "ProgramBlocksFolder"
            || !Relations(folder, 72).SequenceEqual([(0x12012u, cpu), (0x1200cu, hmi), (0x12003u, cpu)])
            || !HasSingleReferenceTo(folder, key)) return false;
        var tagRecord = Read(tag);
        return Relations(tagRecord, 60).Contains((0x1200cu, hmi))
            && Relations(tagRecord, 64).Contains((0x25022u, key))
            && Relations(Read(hmi), 92).Any(r => r.Kind == 0x1200c && r.Id.Type == 0x21014);
    }

    // A V18 folder may retain a named reference alongside its current program blocks.
    // Such a record has neither a DB number nor an interface. Only its paired
    // reference relations distinguish it from an unsupported live data block.
    private bool IsFolderReference(ObjectId key, Entry entry, ObjectId project, string version)
    {
        var record = ReadRecord(key, entry);
        if (record.Length < 140 || record[24] != 0x20 || record[26] != 24
            || !(version == V16.Version ? record[27] == 8 : record[27] is 9 or 11)
            || U32(record, 108) != 0) return false;
        var owners = Relations(record, 132);
        var parent = owners.FirstOrDefault(r => r.Kind == 0x12012).Id;
        var cpu = owners.FirstOrDefault(r => r.Kind == 0x12003).Id;
        if (owners.Count != 3 || !owners.Contains((0x1200cu, project)) ||
            cpu.Type != 0x10101c || parent.Type != 0x2100e) return false;
        if (version == V16.Version) return IsV16ProgramReference(record, key, parent, project, cpu);
        // In this V18 layout both the named placeholder and its subfolder are
        // reference records. The current PLC program root retains the subfolder
        // through the same pair of links.
        if (record[27] == 9)
        {
            if (!entries.TryGetValue(parent, out var parentEntry) || parentEntry.Flags != 0x20) return false;
            var sub = ReadRecord(parent, parentEntry);
            if (sub.Length < 80 || (sub[24], sub[26], sub[27]) != (0x20, 9, 9)
                || Text(sub, 60, 18) != "ProgramBlocksFolder.Subfolder"
                || !HasSingleReferenceTo(sub, key)) return false;
            var parents = Relations(sub, 72);
            var rootKey = parents.FirstOrDefault(r => r.Kind == 0x12012).Id;
            if (parents.Count != 3 || rootKey.Type != 0x2100e || !parents.Contains((0x1200cu, project))
                || !parents.Contains((0x12003u, cpu))) return false;
            var root = Read(rootKey);
            if (root.Length < 80 || (root[24], root[26], root[27]) != (0, 9, 9)
                || Text(root, 60, 14) != "ProgramBlocksFolder" || Text(root, 60, 18) != "ProgramBlocksFolder")
                return false;
            var rootOwners = Relations(root, 72);
            return rootOwners.Count == 3 && rootOwners.Contains((0x22012u, cpu)) && rootOwners.Contains((0x12003u, cpu))
                && rootOwners.Contains((0x1200cu, project)) && HasSingleReferenceTo(root, parent);
        }
        var folder = Read(parent);
        if (folder[26] != 9 || Text(folder, 60, 18) != "ProgramBlocksFolder.Subfolder") return false;
        var parentOwners = Relations(folder, 72);
        return parentOwners.Contains((0x1200cu, project)) && parentOwners.Contains((0x12003u, cpu))
            && HasSingleReferenceTo(folder, key);
    }

    private static bool HasSingleReferenceTo(byte[] folder, ObjectId child) =>
        Relations(folder, 76).Where(r => r.Id == child).Select(r => r.Kind).SequenceEqual([0x12011u]);

    internal byte[] Read(ObjectId key) => Read(key, null);

    internal bool IsInterfaceValuesPart(ObjectId key, ObjectId owner, string version)
    {
        if (key.Type != 0x22160b) return false;
        if (version is V16.Version or V19.Version or V21.Version && entries.TryGetValue(key, out var entry) && entry.Flags == 0x40)
        {
            // V16 can mark an initial-value part in the index while leaving its record active.
            var record = ReadRecord(key, entry);
            return (version, record[24], record[25], record[26], record[27]) is
                ((V16.Version, 0, 0, 7, 3 or 6) or (V19.Version, 0, 0, 7, 0x10) or (V21.Version, 0, 0, 7, 0x12))
                && Text(record, 44, 6).StartsWith("BI:Values:", StringComparison.Ordinal)
                && Relations(record, 68) is [(0x222610u, var parent)] && parent == owner;
        }
        return Text(Read(key), 44, 6).StartsWith("BI:Values:", StringComparison.Ordinal);
    }

    internal byte[] ReadProgramFolder(ObjectId key, ObjectId project, ObjectId cpu, string version)
    {
        var record = Read(key, version is V14.Version or V15.Version or V16.Version or V18.Version or V19.Version or V20.Version or V21.Version ? (project, cpu, version) : null);
        bool earlyRoot = (version is V15_1.Version or V16.Version or V17.Version || version == V15.Version && (record[26], record[27]) == (0x20, 5))
            && IsEarlyRootVector(record, version);
        bool v20Group = IsV20UserFolder(record, version);
        if (earlyRoot || IsEarlyResourceVector(record, version) || IsProgramFolderVector(record, version) || v20Group)
        {
            var parents = Relations(record, 72);
            if (!parents.Where(r => r.Kind == 0x1200c).Select(r => r.Id).SequenceEqual([project])
                || !parents.Where(r => r.Kind == 0x12003).Select(r => r.Id).SequenceEqual([cpu])
                || (earlyRoot || v20Group && Text(record, 60, 18) == "ProgramBlocksFolder")
                   && !parents.Where(r => r.Kind == 0x22012).Select(r => r.Id).SequenceEqual([cpu]))
                throw new InvalidDataException($"程序目录 {key} 与工程或 PLC 的归属不一致。");
        }
        return record;
    }

    internal static bool IsEarlyRootVector(byte[] record, string version) =>
        (version, record[26], record[27]) is (V15.Version, 0x1f or 0x23, 4) or (V15_1.Version or V17.Version, 0x23, 5)
            or (V15.Version, 0x20, 5) or (V16.Version, V16.FolderVector, 6) or (V16.Version, 0x28, 8)
            or (V17.Version, 0x22, 3 or 6)
            or (V18.Version, 0x26, 5) or (V18.Version, 0x25, 9 or 11)
        && Text(record, 60, 14) == "ProgramBlocksFolder" && Text(record, 60, 18) == "ProgramBlocksFolder";

    internal static bool IsEarlyResourceVector(byte[] record, string version) =>
        (version, record[26], record[27]) is (V15.Version, 0x23, 4) or (V15_1.Version, 0x23, 5)
            or (V16.Version, V16.FolderVector, 6) or (V16.Version, 0x29, 4) or (V17.Version, 0x23, 3)
        && Text(record, 60, 14) == "ProgramResourcesFolder" && Text(record, 60, 18) == "ProgramResourcesFolder";

    private byte[] Read(ObjectId key, (ObjectId Project, ObjectId Cpu, string Version)? folder)
    {
        if (!entries.TryGetValue(key, out var entry) || (entry.Flags & 4) != 0
            || entry.Offset == uint.MaxValue)
            throw new InvalidDataException($"索引没有对象 {key} 的当前有效记录。");
        bool flaggedFolder = entry.Flags == 0x40 && key.Type == 0x2100e && folder.HasValue;
        if (entry.Volume != 0 || ((entry.Flags & ~128) != 0 && !flaggedFolder))
            throw new NotSupportedException($"对象 {key} 的索引状态或分片尚未支持。");
        var bytes = ReadRecord(key, entry);
        if (flaggedFolder && folder is { } owner)
        {
            var parents = Relations(bytes, 72);
            bool knownRoot = (owner.Version, bytes[26], bytes[27]) == (V21.Version, 9, 11)
                || (IsEarlyRootVector(bytes, owner.Version) || owner.Version != V20.Version && IsProgramFolderVector(bytes, owner.Version) ||
                    (owner.Version == V20.Version || owner.Version == V14.Version && bytes[24] == 0 && bytes[25] == 0)
                    && (bytes[26], bytes[27]) == (9, 4)
                    && Text(bytes, 60, 18) == "ProgramBlocksFolder" ||
                    (owner.Version, bytes[26], bytes[27]) is (V18.Version, 9, 2 or 6)
                    && Text(bytes, 60, 18) == "ProgramBlocksFolder")
                    && parents.Where(r => r.Kind == 0x12003).Select(r => r.Id).SequenceEqual([owner.Cpu]);
            if (!knownRoot || Text(bytes, 60, 14) != "ProgramBlocksFolder"
                || !parents.Where(r => r.Kind == 0x1200c).Select(r => r.Id).SequenceEqual([owner.Project])
                || !parents.Where(r => r.Kind == 0x22012).Select(r => r.Id).SequenceEqual([owner.Cpu]))
                throw new InvalidDataException($"程序目录 {key} 与工程或 PLC 的归属不一致。");
        }
        return bytes;
    }

    private byte[] ReadRecord(ObjectId key, Entry entry)
    {
        database.Position = entry.Offset;
        Span<byte> head = stackalloc byte[44];
        database.ReadExactly(head);
        int size = checked((int)U32(head, 0));
        if (size < head.Length || (long)entry.Offset + size + 32 > database.Length
            || Id(head, 4) != key || new Guid(head.Slice(28, 16)) != entry.Guid
            || (head[24] & 4) != 0)
            throw new InvalidDataException($"索引与当前对象 {key} 的记录不一致。");
        var bytes = new byte[size];
        head.CopyTo(bytes);
        database.ReadExactly(bytes.AsSpan(head.Length));
        return bytes;
    }

    internal static ReadOnlySpan<byte> Slice(ReadOnlySpan<byte> bytes, int offset, int size)
    {
        if (offset < 0 || size < 0 || offset > bytes.Length - size)
            throw new InvalidDataException("原生工程记录长度或字段偏移无效。");
        return bytes.Slice(offset, size);
    }

    internal static uint U32(ReadOnlySpan<byte> b, int p) =>
        BinaryPrimitives.ReadUInt32LittleEndian(Slice(b, p, 4));
    internal static ObjectId Id(ReadOnlySpan<byte> b, int p) =>
        new(U32(b, p), BinaryPrimitives.ReadUInt64LittleEndian(Slice(b, p + 4, 8)));
    internal static ReadOnlySpan<byte> Segment(byte[] record, int field)
    {
        int offset = checked((int)U32(record, field));
        if (offset < 44) throw new InvalidDataException($"工程记录缺少字段 {field}。");
        return Slice(record, offset, checked((int)U32(record, offset)));
    }

    internal static string Text(byte[] record, int field, int pointer)
    {
        var segment = Segment(record, field);
        int start = checked((int)U32(segment, pointer));
        int count = Slice(segment, start, 1)[0];
        if (count is 0 or >= 128)
            throw new NotSupportedException("工程名称字段采用未经支持的长度编码。");
        return new UTF8Encoding(false, true).GetString(Slice(segment, start + 1, count - 1));
    }

    internal static List<(uint Kind, ObjectId Id)> Relations(byte[] record, int field)
    {
        List<(uint, ObjectId)> values = [];
        int start = checked((int)U32(record, field));
        if (start == 0) return values;
        int size = BinaryPrimitives.ReadUInt16LittleEndian(Slice(record, start, 2));
        var segment = Slice(record, start, size);
        int count = BinaryPrimitives.ReadUInt16LittleEndian(Slice(segment, 2, 2));
        for (int n = 0; n < count; n++)
        {
            int pos = 4 + 16 * n;
            values.Add((U32(segment, pos), Id(segment, pos + 4)));
        }
        return values;
    }

    public void Dispose() => database.Dispose();
}
