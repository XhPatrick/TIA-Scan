namespace Ss.OfflineDb;

internal static partial class NativeProject
{
    internal static bool CanScanDesktop(string? version) => version is
        V14.Version or V15.Version or V15_1.Version or V16.Version or V17.Version
        or V18.Version or V19.Version or V20.Version or V21.Version;

    private static string? MatchKnownVersion(string extension) => extension switch
    {
        V14.Extension => V14.Version,
        V15.Extension => V15.Version,
        V15_1.Extension => V15_1.Version,
        V16.Extension => V16.Version,
        V17.Extension => V17.Version,
        V18.Extension => V18.Version,
        V19.Extension => V19.Version,
        V20.Extension => V20.Version,
        V21.Extension => V21.Version,
        _ => null
    };
}
