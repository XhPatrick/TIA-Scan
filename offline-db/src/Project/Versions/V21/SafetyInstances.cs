namespace Ss.OfflineDb;

internal static partial class NativeProject
{
    private sealed partial class InterfaceReader
    {
        private static bool IsV21SafetyInstance(string label) => IsV19SafetyLibrary(label) || IsSharedSafetyRuntime(label)
            || label == "_BIVE:F_CTRL1_12001500_FB_135_S71500/2.3.87/2663a1da-0f14-44a5-b4c2-667d83ce56a9";

        private static (string Operand, string Rid)? V21SafetyAlias(string name, string? kind, string label) =>
            (name, kind, label) switch
            {
                ("F_SYSINFO", "UDT", "_BIVE:F_SYSINFO/1.1.1/8ae3a0ea-81c5-4856-bca8-b7df61226898") => ("F_SYSINFO", "0x02080022"),
                ("F_ACK_GL", "FB", "_BIVE:F_ACK_GL_12001500_FB_219_S71500/1.3.16/670a766b-d8f5-41fc-acf6-e6e078ad92e7") => ("ACK_GL", "0x020500DB"),
                ("FDBACK" or "F_FDBACK", "FB", "_BIVE:F_FDBACK_12001500_FB_216_S71500/1.5.15/3be61f26-059d-4c53-836b-ec7e5e25945f") => ("FDBACK", "0x020500D8"),
                ("ESTOP1" or "F_ESTOP1", "FB", "_BIVE:F_ESTOP1_12001500_FB_215_S71500/1.5.11/b462d525-15d4-4611-92c9-e378aae8e44e") => ("ESTOP1", "0x020500D7"),
                ("F_MUT_P", "FB", "_BIVE:F_MUT_P_12001500_FB_212_S71500/1.4.15/809af308-8506-4570-aeef-cf2b9dc5bdad") => ("MUT_P", "0x020500D4"),
                _ => null
            };
    }
}
