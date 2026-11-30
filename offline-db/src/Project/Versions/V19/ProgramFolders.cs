namespace Ss.OfflineDb;

internal sealed partial class NativeIndex
{
    internal static bool IsProgramFolderVector(byte[] record, string version) =>
        version == V20.Version && IsV20ProgramFolderVector(record)
        || (version, record[26], record[27]) is (V19.Version, 0x28, 0x10) or (V21.Version, 0x2f, 0x12)
        && Text(record, 60, 18) is
            ("ProgramBlocksFolder" or "ProgramBlocksFolder.Subfolder" or "ProgramResourcesFolder"
            or "SafetyResourcesFolder" or "SafetyCompilerBlocksFolder");
}
