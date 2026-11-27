namespace Ss.OfflineDb;

internal static partial class NativeProject
{
    private sealed partial class InterfaceReader
    {
        private bool IsV16SocketType(string name, string? kind, string label)
        {
            if (!s71500V16 || !optimized) return false;
            if (kind == "FB" && name == "MB_CLIENT")
                return label == "_BIVE:MB_CLIENT_FB_1084_S71500/5.2.18/586e710f-8da5-417b-8e0e-64591c8abc45";
            if (kind == "UDT")
                return (name, label) is ("TCON_IP_RFC", "_BIVE:TCON_IP_RFC/1.0.10/20355172-f01f-4240-b897-13b741777034")
                    or ("TSelector", "_BIVE:TSelector/1.0.7/1674dbd1-f9a4-4cce-bef9-10bbaca3d086");
            string? registered = name switch { "TSEND" => "T__SEND", "TCON" => "T__CON", "T_DISCON" => name, _ => null };
            return kind == "FB" && registered != null && V18Communication.TryGetValue(label, out var known)
                && known == (registered, kind);
        }
    }
}
