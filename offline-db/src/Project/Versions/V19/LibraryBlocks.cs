namespace Ss.OfflineDb;

internal sealed partial class NativeIndex
{
    // A saved master copy has a block number but belongs to the project library.
    internal bool IsV19LibraryMasterCopy(ObjectId key, ObjectId owner, List<(uint Kind, ObjectId Id)> relations)
    {
        if (!relations.Contains((0x12031u, owner))) return false;
        var container = Read(owner);
        return IsV19ProjectLibrary(container, 84) && Relations(container, 88).Contains((0x12030u, key));
    }

    private bool IsV19LibraryReference(ObjectId key, Entry entry)
    {
        var record = ReadRecord(key, entry);
        if (record[24] != 0x20 || U32(record, 108) != 0) return false;
        var relations = Relations(record, 132);
        var owners = relations.Where(r => r.Kind == 0x1200c).Select(r => r.Id).ToArray();
        if (owners is not [var owner] || owner.Type is not (0x21016 or 0x221407)) return false;
        var folders = relations.Where(r => r.Kind == 0x12012).Select(r => r.Id).ToArray();
        if (folders is not [{ Type: 0x2100e } folder] || !entries.TryGetValue(folder, out var folderEntry)
            || folderEntry.Flags is not (0 or 0x20)) return false;
        var directory = ReadRecord(folder, folderEntry);
        return Relations(directory, 72).Contains((0x1200cu, owner)) && HasSingleReferenceTo(directory, key)
            && IsV19ProjectLibrary(Read(owner), owner.Type == 0x21016 ? 84 : 88);
    }

    private bool IsV19ProjectLibrary(byte[] container, int field)
    {
        var library = Relations(container, field).Where(r => r.Kind == 0x1200c).Select(r => r.Id).ToArray();
        return library is [{ Type: 0x21014 } projectLibrary] && Text(Read(projectLibrary), 56, 37) == "ProjectLib";
    }
}
