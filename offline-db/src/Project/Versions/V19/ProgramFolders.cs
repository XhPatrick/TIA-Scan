namespace Ss.OfflineDb;

internal sealed partial class NativeIndex
{
    internal static bool IsV19FolderVector(byte[] record, string version) =>
        version == V19.Version && (record[26], record[27]) == (0x28, 0x10) && Text(record, 60, 18) is
            ("ProgramBlocksFolder" or "ProgramBlocksFolder.Subfolder" or "ProgramResourcesFolder"
            or "SafetyResourcesFolder" or "SafetyCompilerBlocksFolder");
}
