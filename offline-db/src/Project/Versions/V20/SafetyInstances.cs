namespace Ss.OfflineDb;

internal static partial class NativeProject
{
    private sealed partial class InterfaceReader
    {
        private bool optimizedV20SafetyCpu => optimizedV20Family is "S71500.CPU" or "S71200.CPU";
        private const string V20RuntimeInfo = "_BIVE:F_CTRL1_12001500_FB_135_S71500/2.4.140/1ed5f4bc-933a-40f1-934c-003bba5e7233";
        private const string V20S71200RuntimeInfo = "_BIVE:F_CTRL1_12001500_FB_135_S71200/2.3.87/2663a1da-0f14-44a5-b4c2-667d83ce56a9";

        private bool IsV20SafetyInstance(string registration) =>
            optimizedS71200V20 ? registration is V20S71200RuntimeInfo
                or "_BIVE:F_CTRLD_12001500_FB_137_S71200/1.4.10/b81f17d7-d3af-4ff9-ba43-87865c0808e6"
                or "_BIVE:F_CTRL2_12001500_FB_136_S71200/1.4.22/35426667-37da-46f8-b61f-0db37b170e22"
                or "_BIVE:F_ETLI_12001500_FB_1214_S71200/2.0.23/48343f23-7092-40e3-9ce5-94a73faaa328"
                or "_BIVE:F_CTRLRT_12001500_FB_138_S71200/1.3.10/8e9ac5e8-72ef-49ae-8f7c-7583c6cae3c7"
                or "_BIVE:F_CTRLSM_12001500_FB_1174_S71200/1.0.62/b48852b2-1f32-4d5b-a656-77e8ec5b78d5"
                or V20S71200Estop or V20S71200Mirror
            : IsSharedSafetyRuntime(registration) || IsSafetySystemInfoRegistration(registration) || registration is
                V20RuntimeInfo or "_BIVE:F_CTRLSM_12001500_FB_1174_S71500/1.0.62/b48852b2-1f32-4d5b-a656-77e8ec5b78d5"
                or "_BIVE:F_ETLI_12001500_FB_1214_S71500/1.3.13/b84d69a3-2bc0-4c8e-9ec1-8b86f2eb03b8";

        private const string V20S71200Estop = "_BIVE:F_ESTOP1_12001500_FB_215_S71200/1.6.17/a2942be1-1dce-4fec-b04c-51b324a91eff";
        private const string V20S71200Mirror = "_BIVE:FGESTOP1_12001500_FB_1215_S71200/1.6.17/a2942be1-1dce-4fec-b04c-51b324a91eff";

        private (string Operand, string Rid)? V20SafetyAlias(string name, string? kind, string label) =>
            optimizedS71200V20 ? (name, kind, label) switch
            {
                ("F_SFDOOR", "FB", "_BIVE:F_SFDOOR_12001500_FB_217_S71200/1.3.15/eca09a26-aec1-4711-9dcf-7edc1c43ccf7") => ("SFDOOR", "0x020500D9"),
                ("F_TP", "FB", "_BIVE:F_TP_12001500_FB_184_S71200/1.4.17/4b8d3345-b06c-4670-9284-2e3da5c7eb45") => ("TP", "0x020500B8"),
                ("F_1oo2DI", "FB", "_BIVE:F_1oo2DI_12001500_FB_190_S71200/1.3.15/7d8ff0f2-cf36-452d-b96b-e3b3a582ba6f") => ("EV1oo2DI", "0x020500BE"),
                ("F_MUT_P", "FB", "_BIVE:F_MUT_P_12001500_FB_212_S71200/1.4.15/809af308-8506-4570-aeef-cf2b9dc5bdad") => ("MUT_P", "0x020500D4"),
                ("F_ESTOP1", "FB", V20S71200Estop) => ("ESTOP1", "0x020500D7"),
                ("F_ACK_GL", "FB", "_BIVE:F_ACK_GL_12001500_FB_219_S71200/1.3.16/670a766b-d8f5-41fc-acf6-e6e078ad92e7") => ("ACK_GL", "0x020500DB"),
                _ => null
            } : (name, kind, label) switch
            {
                ("F_ESTOP1", "FB", "_BIVE:F_ESTOP1_12001500_FB_215_S71500/1.6.17/a2942be1-1dce-4fec-b04c-51b324a91eff") => ("ESTOP1", "0x020500D7"),
                ("F_ACK_GL", "FB", "_BIVE:F_ACK_GL_12001500_FB_219_S71500/1.3.16/670a766b-d8f5-41fc-acf6-e6e078ad92e7") => ("ACK_GL", "0x020500DB"),
                _ => null
            };
    }
}
