namespace Ss.OfflineDb;

internal sealed partial class NativeIndex
{
    private ILookup<ObjectId, ObjectId>? partReferences;
    private ILookup<string, ObjectId>? declarationsByName;

    internal IEnumerable<ObjectId> PartsReferencing(ObjectId declaration)
    {
        partReferences ??= CollectPartReferences().ToLookup(r => r.Declaration, r => r.Part);
        return partReferences[declaration];
    }

    internal IEnumerable<ObjectId> DeclarationsNamed(string name)
    {
        declarationsByName ??= CollectDeclarations().ToLookup(r => r.Name, r => r.Key, StringComparer.Ordinal);
        return declarationsByName[name];
    }

    internal byte[]? ReadCompiledFb(ObjectId key, ObjectId owner, ObjectId cpu, string version)
    {
        if (key.Type != 0x221010 || owner.Type != 0x221001 || cpu.Type != 0x10101c
            || !entries.TryGetValue(key, out var entry) || entry.Volume != 0
            || (entry.Flags != 0x40 && !(entry.Flags == 0 && version is V20.Version or V21.Version))
            || entry.Offset == uint.MaxValue) return null;
        var record = ReadRecord(key, entry);
        if (record.Length < 80 || record[24] != 0 || record[26] != 10
            || (version, record[27]) is not ((V19.Version, 16) or (V20.Version, 3 or 5) or (V21.Version, 18))) return null;
        var back = Relations(record, 76);
        return back.Where(r => r.Kind == 0x2204b).Select(r => r.Id).SequenceEqual([owner])
            && back.Where(r => r.Kind == 0x12003).Select(r => r.Id).SequenceEqual([cpu]) ? record : null;
    }

    private IEnumerable<(string Name, ObjectId Key)> CollectDeclarations()
    {
        foreach (var key in Objects(0x22160c))
        {
            var entry = entries[key];
            if ((entry.Flags & ~0x80) != 0) continue;
            string label = Text(ReadRecord(key, entry), 44, 6);
            int separator = label.IndexOf('/');
            if (label.StartsWith("_BIVE:", StringComparison.Ordinal) && separator > 6)
                yield return (label[6..separator], key);
        }
    }

    private IEnumerable<(ObjectId Declaration, ObjectId Part)> CollectPartReferences()
    {
        foreach (var part in Objects(0x22160b))
        {
            var entry = entries[part];
            if ((entry.Flags & ~0x80) != 0) continue;
            foreach (var relation in Relations(ReadRecord(part, entry), 68))
                if (relation is (0x222610, { Type: 0x22160c } declaration))
                    yield return (declaration, part);
        }
    }
}
