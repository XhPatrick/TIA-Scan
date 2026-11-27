namespace Ss.OfflineDb;

internal static partial class NativeProject
{
    private sealed partial class InterfaceReader
    {
        private static (string Operand, string Rid)? V19LibraryAlias(string name, string? kind, string label) =>
            (name, kind, label) switch
            {
                ("Get_Name", "FB", "_BIVE:FB_806_S71500/1.3.3/dab43ef8-e544-4dd0-ba99-0108c2526583") => ("Get_Name", "0x02050326"),
                ("GetChecksum", "FB", "_BIVE:GetChecksum_FB_807_S71500/1.0.11/bf497715-4763-4407-bfe8-db293bb1c7f1") => ("GetChecksum", "0x02050327"),
                ("GetSMCinfo", "FB", "_BIVE:GetSMCinfo_FB_808_S71500/1.0.2/c4f7c9ef-a8c9-45ad-8a06-ec2bc6b41256") => ("GetSMCinfo", "0x02050328"),
                ("Get_IM_Data", "FB", "_BIVE:GET_IM_DATA_FB_801_S71500/1.2.11/13295478-9aea-11e3-a56f-64186288709b") => ("Get_IM_Data", "0x02050321"),
                ("F_SYSINFO", "UDT", "_BIVE:F_SYSINFO/1.1.1/8ae3a0ea-81c5-4856-bca8-b7df61226898") => ("F_SYSINFO", "0x02080022"),
                ("DiagnosticDetail", "UDT", "_BIVE:DiagnosticDetail/1.0.3/349ab1e3-d32d-41a9-9be9-8d1b5607b570")
                    => ("DiagnosticDetail", "0x02000109"),
                ("DIS", "UDT", "_BIVE:DIS/1.0.2/58ed7916-0f36-4f15-885d-0c5d2fd741ef") => ("DIS", "0x02000106"),
                ("DNN", "UDT", "_BIVE:DNN/1.0.2/9293605f-b276-4007-9f99-77d5b69dc642") => ("DNN", "0x02000108"),
                ("AssocValue_0", "UDT", "_BIVE:AssocValue_0/1.0.4/ad7a868a-84f2-4c21-90ae-2d1e6a2b1a45")
                    => ("AssocValue_0", "0x02000113"),
                ("9428800D-FFD6-4A3F-88F0-00D65C564F0C", "FB", "_BIVE:Program_Alarm/1.0.9/9428800d-ffd6-4a3f-88f0-00d65c564f0c")
                    => ("Program_Alarm", "0x020502BC"),
                ("ALARM_BASE", "FB", "_BIVE:ALARM_BASE/1.0.3/2c70d989-7282-4768-b229-c3a97412905e") => ("ALARM_BASE", "0x0204021C"),
                ("Event_ID", "UDT", "_BIVE:Event_ID/1.0.1/c7a9b5d8-6b91-4979-a9e7-27eb8f5008e1") => ("Event_ID", "0x02000110"),
                ("F_ACK_GL", "FB", "_BIVE:F_ACK_GL_12001500_FB_219_S71500/1.3.11/670a766b-d8f5-41fc-acf6-e6e078ad92e7")
                    => ("ACK_GL", "0x020500DB"),
                ("FDBACK" or "F_FDBACK", "FB", "_BIVE:F_FDBACK_12001500_FB_216_S71500/1.5.11/3be61f26-059d-4c53-836b-ec7e5e25945f")
                    => ("FDBACK", "0x020500D8"),
                ("ESTOP1" or "F_ESTOP1", "FB", "_BIVE:F_ESTOP1_12001500_FB_215_S71500/1.5.11/b462d525-15d4-4611-92c9-e378aae8e44e")
                    => ("ESTOP1", "0x020500D7"),
                ("F_8BOOL_INPUT_NC", "FB", "_BIVE:F_8BOOL_INPUT_NC_12001500_FB_147_S71500/2.0.26/37800b70-2fb9-4577-8be5-14394dad9a29")
                    => ("F_8BOOL_INPUT_NC", "0x02050093"),
                ("F_PSV2_13_RCV", "FB", "_BIVE:F_PSV2_13_RCV_12001500_FB_161_S71500/2.1.9/b7ce4754-bdf6-4d23-89f0-1ec8a623692d")
                    => ("F_PSV2_13_RCV", "0x020500A1"),
                ("F_PS_SEEDPASS_RCV_1", "FB", "_BIVE:F_PS_SEEDPASS_RCV_12001500_FB_142_S71500/2.2.4/40f2a836-e254-4826-bff6-9508098b1faa")
                    => ("F_PS_SEEDPASS_RCV", "0x0205008E"),
                ("F_PS_SEEDPASS_SEND_1", "FB", "_BIVE:F_PS_SEEDPASS_SEND_12001500_FB_143_S71500/2.1.2/ca196536-edb5-4d59-b6a6-49aa30d18dc0")
                    => ("F_PS_SEEDPASS_SEND", "0x0205008F"),
                ("F_8BOOL_OUTPUT", "FB", "_BIVE:F_8BOOL_OUTPUT_12001500_FB_154_S71500/2.0.18/2a031400-8e2c-4676-9397-26786d550823")
                    => ("F_8BOOL_OUTPUT", "0x0205009A"),
                ("F_PSV2_13_SEND", "FB", "_BIVE:F_PSV2_13_SEND_12001500_FB_162_S71500/2.0.13/6868c81b-b165-4a1a-bf7f-6e303a3a5fc0")
                    => ("F_PSV2_13_SEND", "0x020500A2"),
                ("F_MUT_P", "FB", "_BIVE:F_MUT_P_12001500_FB_212_S71500/1.4.11/809af308-8506-4570-aeef-cf2b9dc5bdad")
                    => ("MUT_P", "0x020500D4"),
                ("FGMUT_P", "FB", "_BIVE:FGMUT_P_12001500_FB_1212_S71500/1.4.11/809af308-8506-4570-aeef-cf2b9dc5bdad")
                    => ("MUT_P", "0x020504BC"),
                ("FGACK_GL", "FB", "_BIVE:FGACK_GL_12001500_FB_1219_S71500/1.3.11/670a766b-d8f5-41fc-acf6-e6e078ad92e7")
                    => ("ACK_GL", "0x020504C3"),
                ("FGESTOP1", "FB" or null, "_BIVE:FGESTOP1_12001500_FB_1215_S71500/1.5.11/b462d525-15d4-4611-92c9-e378aae8e44e")
                    => ("ESTOP1", "0x020504BF"),
                ("FGFDBACK", "FB" or null, "_BIVE:FGFDBACK_12001500_FB_1216_S71500/1.5.11/3be61f26-059d-4c53-836b-ec7e5e25945f")
                    => ("FDBACK", "0x020504C0"),
                _ => null
            };
    }
}
