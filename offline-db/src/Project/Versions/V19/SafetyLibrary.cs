namespace Ss.OfflineDb;

internal static partial class NativeProject
{
    private sealed partial class InterfaceReader
    {
        private static bool IsV19SafetyLibrary(string label) => label is
            "_BIVE:F_RCVDP_12001500_FB_224_S71500/2.0.21/46423604-e242-4f3b-98ee-2e58c1b45c75"
            or "_BIVE:F_SENDDP_12001500_FB_223_S71500/2.0.20/826b5071-d1f9-400c-a24f-7183dd288dcb";
    }
}
