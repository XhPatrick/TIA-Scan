namespace Ss.OfflineDb;

internal static partial class NativeProject
{
    private sealed partial class InterfaceReader
    {
        private const string V19ReadRecord = "_BIVE:RDREC/1.0.3/8c8eef40-7169-43b8-a385-69cbf8c82dce";
        private const string V19WriteRecord = "_BIVE:WRREC/1.1.2/bc169451-58cd-44a3-855b-3f78cc0623c8";

        private bool IsV19Communication(string name, string? blockClass, string label) =>
            V19S71500 && ((label, name, blockClass) is
                (("_BIVE:TRCVC/3.2.3/108aaffe-e1c5-4a43-bec1-3a31f5e599fd", "TRCV_C", "FB")
                or ("_BIVE:T__RCV/4.0.1/1d235d5b-5a99-4c32-bbb2-c1351e731786", "T__RCV", "FB")
                or ("_BIVE:TADDR_Param/1.0.3/7775ce31-475e-4def-b6f5-fc0f2841afed", "TADDR_Param", "UDT"))
                || V18Communication.TryGetValue(label, out var known) && known == (name, blockClass));
    }
}
