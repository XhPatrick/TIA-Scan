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
