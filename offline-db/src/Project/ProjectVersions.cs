namespace Ss.OfflineDb;

internal static partial class NativeProject
{
    private static string ExpectedVersion(string extension) => MatchKnownVersion(extension) is { } version && CanScanDesktop(version)
        ? version : throw new NotSupportedException($"尚未支持该工程版本或归档格式 {extension}。");
}
