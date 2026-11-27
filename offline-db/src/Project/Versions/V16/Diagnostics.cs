namespace Ss.OfflineDb;

internal static partial class NativeProject
{
    private sealed partial class InterfaceReader
    {
        private static bool IsV16DiagnosticType(string name) => name is
            "GetSMCinfo" or "GET_IM_DATA" or "GETATTR" or "GETMULTIATTR_FB_65510_S71500" or "IM0_Data" or "IM0_Version";

        private static (string Operand, string Rid)? V16DiagnosticOperand(string name, string? kind, string label) =>
            (name, kind, label) switch
            {
                ("GetSMCinfo", "FB", "_BIVE:GetSMCinfo_FB_808_S71500/1.1.1/442e44e9-3205-482d-90fc-0966ed198129")
                    => ("GetSMCinfo", "0x02050328"),
                ("GET_IM_DATA", "FB", "_BIVE:GET_IM_DATA_FB_801_S71500/1.3.6/f874a122-cfc3-42e8-88ea-583eb2822b5d")
                    => ("Get_IM_Data", "0x02050321"),
                _ => null
            };
    }
}
