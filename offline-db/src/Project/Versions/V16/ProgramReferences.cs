namespace Ss.OfflineDb;

internal sealed partial class NativeIndex
{
    // V16 program references have no DB number or compiled interface. Check the
    // folder and the instructions that refer back before excluding a placeholder.
    private bool IsV16ProgramReference(byte[] record, ObjectId key, ObjectId parent, ObjectId project, ObjectId cpu)
    {
        var sub = Read(parent);
        if ((sub[26], sub[27]) != (9, 8) || Text(sub, 60, 18) != "ProgramBlocksFolder.Subfolder"
            || !HasSingleReferenceTo(sub, key)) return false;
        var owners = Relations(sub, 72);
        if (owners.Count != 3 || !owners.Contains((0x1200cu, project)) || !owners.Contains((0x12003u, cpu))
            || owners.FirstOrDefault(r => r.Kind == 0x22010).Id is not { Type: 0x2100e } rootId)
            return false;
        var root = ReadProgramFolder(rootId, project, cpu, V16.Version);
        if (!IsEarlyRootVector(root, V16.Version) || !NativeProject.ObjectVector(root, 76).Contains(parent))
            return false;
        var references = Relations(record, 136);
        if (references.Count == 0) return false;
        foreach (var (kind, id) in references)
        {
            if (kind != 0x22220c || id.Type != 0x221202) return false;
            var instruction = Read(id);
            var links = Relations(instruction, 60);
            if (!links.Contains((0x1200cu, project)) || !links.Contains((0x12003u, cpu))) return false;
            bool pointsBack = (instruction[26], instruction[27]) switch
            {
                (6, 8) => Relations(instruction, 64).Contains((0x22220bu, key)),
                (0x1d, 8) => NativeProject.ObjectVector(instruction, 156).Contains(key),
                _ => false
            };
            if (!pointsBack) return false;
        }
        return true;
    }
}
