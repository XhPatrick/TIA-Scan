using static Ss.OfflineDb.NativeIndex;

namespace Ss.OfflineDb;

internal static partial class NativeProject
{
    private sealed partial class InterfaceReader
    {
        private readonly bool optimizedV20SafetyCpu = projectVersion == V20.Version && optimized
            && Text(index.Read(cpu), 64, 38) == "S71500.CPU";
        private const string V20RuntimeInfo = "_BIVE:F_CTRL1_12001500_FB_135_S71500/2.4.140/1ed5f4bc-933a-40f1-934c-003bba5e7233";

        private static bool IsV20SafetyInstance(string registration) => IsSharedSafetyRuntime(registration) || registration is
            V20RuntimeInfo or "_BIVE:F_CTRLSM_12001500_FB_1174_S71500/1.0.62/b48852b2-1f32-4d5b-a656-77e8ec5b78d5";

        private static (string Operand, string Rid)? V20SafetyAlias(string name, string? kind, string label) =>
            (name, kind, label) switch
            {
                ("F_ESTOP1", "FB", "_BIVE:F_ESTOP1_12001500_FB_215_S71500/1.6.17/a2942be1-1dce-4fec-b04c-51b324a91eff") => ("ESTOP1", "0x020500D7"),
                ("F_ACK_GL", "FB", "_BIVE:F_ACK_GL_12001500_FB_219_S71500/1.3.16/670a766b-d8f5-41fc-acf6-e6e078ad92e7") => ("ACK_GL", "0x020500DB"),
                _ => null
            };
    }
}
