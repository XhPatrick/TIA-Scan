using System.Xml.Linq;
using static Ss.OfflineDb.NativeIndex;

namespace Ss.OfflineDb;

internal static partial class NativeProject
{
    private sealed partial class InterfaceReader
    {
        private const string V14CommLoad = "_BIVE:Modbus_Comm_Load_FB_640_S71200/3.0.6/644630cd-c97c-4b01-a5aa-95d1ce21b149";
        private const string V14PortScan = "_BIVE:USS_Port_Scan_FB_630_S71200/2.4.1/d77782d3-d7fc-4059-a8ee-f8947d0e080f";
        private readonly HashSet<ObjectId> p2pDefinitions = [];

        // Names on calls and the names in the library differ for the P2P FBs.
        private static readonly Dictionary<string, (string Type, string Rid)> V14SerialTypes = new(StringComparer.Ordinal)
        {
            [V14WriteRecord] = ("WRREC", "0x02030035"),
            [V19ReadRecord] = ("RDREC", "0x02030034"),
            ["_BIVE:IEC_TIMER/1.0.5/b68d17d6-3fcc-4468-818a-b36d847990bb"] = ("TON_TIME", "0x0200001F"),
            ["_BIVE:Receive_Reset_FB_617_S71200/1.2.1/38a957e2-8ee7-442a-b79f-e7b3d00f58c0"] = ("Receive_Reset", "0x02050269"),
            ["_BIVE:P2P_ResetData/1.0.1/d4077284-baf9-4faf-968c-ebc883b90a8d"] = ("P2P_ResetData", "0x02080252"),
            ["_BIVE:Port_Config_FB_610_S71200/1.2.1/75df4d14-6d81-4276-a320-1c239e968650"] = ("Port_Config", "0x02050262"),
            ["_BIVE:Send_Config_FB_611_S71200/1.2.1/a58beb5b-af3a-48a5-8a1b-3e47ad42fd26"] = ("Send_Config", "0x02050263"),
            ["_BIVE:Receive_Config_FB_612_S71200/1.2.1/82d3fd23-2b9e-43af-9ec3-fc17f1942e2b"] = ("Receive_Config", "0x02050264"),
            ["_BIVE:Send_P2P_FB_613_S71200/2.2.5/d2d3138b-2bc5-448a-a24f-347071eda62d"] = ("Send_P2P", "0x02050265"),
            ["_BIVE:Receive_P2P_FB_614_S71200/1.5.4/199b96e1-00f1-4ef4-97ae-cf055b2bc904"] = ("Receive_P2P", "0x02050266"),
            ["_BIVE:Receive_Conditions/2.0.2/3faaf456-96a6-45d5-840d-3c011560e794"] = ("Receive_Conditions", "0x02080244"),
            ["_BIVE:P2P_Header/1.0.1/fa1f390d-a2d7-4b9a-bde5-ab28a755a85b"] = ("P2P_Header", "0x02080245"),
            ["_BIVE:P2P_PortData/1.0.1/9b0d0188-24d8-4a51-a421-f2dcf9302014"] = ("P2P_PortData", "0x02080246"),
            ["_BIVE:P2P_RdEstat/1.0.1/2d0ec32e-5b36-4a77-91b3-28c138670327"] = ("P2P_RdEstat", "0x02080247"),
            ["_BIVE:P2P_SendCfgData/1.0.1/9d06d2db-961c-48de-b24e-4ed30cdb5bbc"] = ("P2P_SendCfgData", "0x02080248"),
            ["_BIVE:P2P_Rc_Seq/1.0.4/2e6cdd46-c424-49d9-887b-058c78172d39"] = ("P2P_Rc_Seq", "0x02080249"),
            ["_BIVE:P2P_RcStart/1.0.4/a320d40d-4283-430b-9bdf-97d08ec38c2d"] = ("P2P_RcStart", "0x0208024A"),
            ["_BIVE:P2P_RcEnd/2.0.2/465c0f68-7e41-486a-9fbc-5917a4bece79"] = ("P2P_RcEnd", "0x0208024B"),
            ["_BIVE:P2P_RcGeneral/1.0.3/48f3684d-80aa-4583-8815-1575d4c0c329"] = ("P2P_RcGeneral", "0x0208024C"),
            ["_BIVE:P2P_RcvCfgData/1.0.1/0e6be39f-65d1-4dba-995d-b050baafef30"] = ("P2P_RcvCfgData", "0x0208024D"),
            ["_BIVE:P2P_FeaturesData/2.0.1/086e807a-3f20-4498-9182-22d30f58833e"] = ("P2P_FeaturesData", "0x0208024F"),
            ["_BIVE:P2P_SendGetData/1.0.1/d9de92c0-7494-426f-822a-37277dddb67c"] = ("P2P_SendGetData", "0x02080253"),
            ["_BIVE:P2P_MB_PortData/1.0.1/286a5b5d-725f-44a8-8f11-03e31f527a60"] = ("P2P_MB_PortData", "0x02080258"),
            ["_BIVE:P2P_MB_BASE/1.0.1/fe1eeff0-6919-4831-bb12-9812cff7bc3c"] = ("P2P_MB_BASE", "0x02080264"),
            ["_BIVE:P2P_USS_BASE/1.0.1/f641a10b-9b4d-46a1-8ec3-ede969ca2bbe"] = ("P2P_USS_BASE", "0x02080267"),
            ["_BIVE:VAREF/1.0.3/b7b28c82-193b-41e2-ad50-cc7ae9fc9320"] = ("VAREF", "0x02000066")
        };

        private void BindV14P2pType(ObjectId key, ObjectId target, byte[] declaration, string label, XElement binding, bool system)
        {
            if (!system || !V14SerialTypes.TryGetValue(label, out var expected)
                || Required(binding, "Name") != TypeName(label) || binding.Attribute("BlockClass") != null
                || !Relations(declaration, 76).Contains((0x222610u, key)))
                throw new InvalidDataException($"串行接口 {key} 与库类型 {label} 的引用不符。");
            bool fb = expected.Rid.StartsWith("0x0203", StringComparison.Ordinal) || expected.Rid.StartsWith("0x0205", StringComparison.Ordinal);
            if ((string?)binding.Attribute("IsMultiFB") != (fb ? "1" : null))
                throw new InvalidDataException($"串行接口 {key} 的多实例登记不符。");
            // The same system declaration is shared by two PLCs. Its program
            // registration must be the one owned by the current controller.
            bool udt = expected.Rid.StartsWith("0x0208", StringComparison.Ordinal);
            int offset = fb ? 128 : udt ? 124 : 120;
            var registrations = Relations(declaration, 76).Where(r =>
                    r.Kind == 0x22260b && r.Id.Type == (fb ? 0x221001 : udt ? 0x221003 : 0x221004))
                .Select(r => index.Read(r.Id)).Where(p => Relations(p, offset).Contains((Target, cpu))).ToArray();
            string name = TypeName(label);
            if (registrations is not [var block] || One(Relations(block, offset), Owner) != cpu
                || One(Relations(block, offset), 0x22260c) != target
                || fb && (Text(block, 104, 38) != name || Text(block, 72, 40) != (name == expected.Type ? "SFB" : "FB")
                    || Text(block, 72, 30) != (name == expected.Type ? name + "_SFB" : expected.Type)
                    || U32(Segment(block, 104), 33) != Convert.ToUInt32(expected.Rid[6..], 16))
                || udt && (Text(block, 80, 41) != "UDT" || Text(block, 80, 31) != name)
                || !udt && !fb && (Text(block, 76, 34) != "SDT" || Text(block, 100, 38) != name))
                throw new InvalidDataException($"串行库类型 {name} 与当前 PLC 的块登记不符。");
            if (expected.Type != "P2P_USS_BASE") p2pDefinitions.Add(target);
            BindLibraryAlias(binding, target, name, expected.Type, expected.Rid);
        }
    }
}
