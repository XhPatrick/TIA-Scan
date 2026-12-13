namespace Ss.OfflineDb;

internal sealed partial class NativeIndex
{
    // V20 saves both relation tables and object vectors in field 76.
    private static bool IsV20ProgramFolderVector(byte[] record) => (record[26], record[27]) switch
    {
        (0x2f, 8) => Text(record, 60, 18) == "ProgramBlocksFolder",
        (0x2e, 5) => Text(record, 60, 18) is "ProgramBlocksFolder" or "ProgramResourcesFolder",
        (0x2e, 4) => Text(record, 60, 18) == "SafetyCompilerBlocksFolder",
        _ => false
    };

    internal static bool IsV20UserFolder(byte[] record, string version) => (version, record[26], record[27]) switch
    {
        (V20.Version, 0x2f, 8) => IsV20ProgramFolderVector(record),
        (V20.Version, 0x2e, 5) => Text(record, 60, 18) == "ProgramBlocksFolder",
        (V20.Version, 9, 4 or 5 or 8) => Text(record, 60, 18) is "ProgramBlocksFolder" or "ProgramBlocksFolder.Subfolder",
        _ => false
    };
}
