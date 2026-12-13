using System.Xml.Linq;
using static Ss.OfflineDb.NativeIndex;

namespace Ss.OfflineDb;

internal static partial class NativeProject
{
    private sealed partial class InterfaceReader
    {
        private readonly HashSet<ObjectId> v20SerialDeclarations = [];
        private static readonly Dictionary<string, string> V20SerialTypes = new(StringComparer.Ordinal)
        {
            ["_BIVE:RDREC/1.0.4/8c8eef40-7169-43b8-a385-69cbf8c82dce"] = "0x02030034",
            ["_BIVE:WRREC/1.1.3/bc169451-58cd-44a3-855b-3f78cc0623c8"] = "0x02030035",
            ["_BIVE:Send_Config_FB_611_S71200/4.0.6/8991e84e-bef9-449b-9d7a-f0aad8688148"] = "0x02050263",
            ["_BIVE:Receive_Config_FB_612_S71200/4.0.4/f5d2d1ed-28d6-4ce0-b713-5e885a9dbf0f"] = "0x02050264",
            ["_BIVE:Receive_Conditions/2.0.3/3faaf456-96a6-45d5-840d-3c011560e794"] = "0x02080244",
            ["_BIVE:P2P_Header/1.0.2/fa1f390d-a2d7-4b9a-bde5-ab28a755a85b"] = "0x02080245",
            ["_BIVE:P2P_RdEstat/1.0.2/2d0ec32e-5b36-4a77-91b3-28c138670327"] = "0x02080247",
            ["_BIVE:P2P_SendCfgData/1.0.2/9d06d2db-961c-48de-b24e-4ed30cdb5bbc"] = "0x02080248",
            ["_BIVE:P2P_Rc_Seq/1.0.5/2e6cdd46-c424-49d9-887b-058c78172d39"] = "0x02080249",
            ["_BIVE:P2P_RcStart/1.0.5/a320d40d-4283-430b-9bdf-97d08ec38c2d"] = "0x0208024A",
            ["_BIVE:P2P_RcEnd/2.0.3/465c0f68-7e41-486a-9fbc-5917a4bece79"] = "0x0208024B",
            ["_BIVE:P2P_RcGeneral/1.0.4/48f3684d-80aa-4583-8815-1575d4c0c329"] = "0x0208024C",
            ["_BIVE:P2P_RcvCfgData/1.0.2/0e6be39f-65d1-4dba-995d-b050baafef30"] = "0x0208024D",
            ["_BIVE:P2P_FeaturesData/2.0.2/086e807a-3f20-4498-9182-22d30f58833e"] = "0x0208024F",
            ["_BIVE:P2P_MB_PortData/1.0.2/286a5b5d-725f-44a8-8f11-03e31f527a60"] = "0x02080258",
            ["_BIVE:P2P_MB_BASE/1.0.2/fe1eeff0-6919-4831-bb12-9812cff7bc3c"] = "0x02080264",
            ["_BIVE:IEC_TIMER/1.0.8/b68d17d6-3fcc-4468-818a-b36d847990bb"] = "0x0200001F",
            ["_BIVE:VAREF/1.0.4/b7b28c82-193b-41e2-ad50-cc7ae9fc9320"] = "0x02000066",
            ["_BIVE:Send_P2P_FB_613_S71200/4.0.53/0b4b9f48-09dc-4f88-a6ad-2e049ff11745"] = "0x02050265",
            ["_BIVE:Receive_P2P_FB_614_S71200/4.1.6/0e626897-47f1-472d-b5ee-79b4d3563b15"] = "0x02050266",
            ["_BIVE:Receive_Reset_FB_617_S71200/4.0.8/31f8c3ff-25fa-4e3b-ad0b-f7d9fd790e98"] = "0x02050269",
            ["_BIVE:P2P_ResetData/1.0.2/d4077284-baf9-4faf-968c-ebc883b90a8d"] = "0x02080252",
            ["_BIVE:P2P_SendGetData/1.0.2/d9de92c0-7494-426f-822a-37277dddb67c"] = "0x02080253",
            ["_BIVE:P2P_MB_FC1_2_Req/1.0.2/e7a3944f-c934-46bd-a0a7-5d71d04472c8"] = "0x02080259",
            ["_BIVE:P2P_MB_FC1_4_ValResp/1.0.2/b95efed6-5b60-4b42-b01f-855ac6d00f03"] = "0x0208025A",
            ["_BIVE:P2P_MB_FC3_4_Req/1.0.2/48779dbf-8f42-4c60-9c3f-6f50b8193e77"] = "0x0208025B",
            ["_BIVE:P2P_MB_FC5_6_Req/1.0.2/a5b41b55-76b8-4829-aa53-0331192d0f27"] = "0x0208025C",
            ["_BIVE:P2P_MB_FC5_6_ValResp/1.0.2/0a814002-6dd5-424a-a5eb-697235b33a8e"] = "0x0208025E",
            ["_BIVE:P2P_MB_FC8_Req/1.0.2/b9feeed4-b1dd-404b-aaa6-f58496d8eeb6"] = "0x0208025F",
            ["_BIVE:P2P_MB_FC11_Req/1.0.2/2fd1fa98-d2b8-482a-8ffb-dfeeba7bc09e"] = "0x02080260",
            ["_BIVE:P2P_MB_FC11_ValResp/1.0.2/4de7b4a1-6904-4523-925d-5a0c8a5f4b8a"] = "0x02080261",
            ["_BIVE:P2P_MB_FC15_16_Req/1.0.2/905b3847-9646-42ec-8dc4-894592bbedde"] = "0x02080262",
            ["_BIVE:P2P_MB_FCx_ErrResp/1.0.2/2ea6b145-0359-4f65-9f80-25de9faaf056"] = "0x02080263",
        };

        private void BindV20SerialType(ObjectId parent, ObjectId target, byte[] source, string label, XElement binding, bool system)
        {
            string name = Required(binding, "Name");
            if (!system || !V20SerialTypes.TryGetValue(label, out var rid) || name != TypeName(label)
                || (source[26], source[27]) != (9, 8))
                throw new InvalidDataException($"串口子类型 {name} 的库声明未核验。");
            if (name is "VAREF" or "IEC_TIMER")
            {
                if (optimized || Required(binding, "BlockClass") != "UDT")
                    throw new InvalidDataException($"串口子类型 {name} 的块类别不符。");
                CheckRegisteredType(parent, target, source);
                BindLibraryAlias(binding, target, name, name == "IEC_TIMER" ? "TON_TIME" : name, rid);
                return;
            }
            bool udt = rid.StartsWith("0x0208", StringComparison.Ordinal);
            string operand = name.Split("_FB_", StringSplitOptions.None)[0];
            int offset = udt ? 124 : 128;
            var programs = SystemRegistrations(parent, source).Where(id => id.Type == (udt ? 0x221003 : 0x221001))
                .Select(index.Read).Where(p => Relations(p, offset).Contains((Target, cpu))).ToArray();
            if (programs is not [var program] || Required(binding, "BlockClass") != (udt ? "UDT" : "FB")
                || program[26] != (udt ? 0x16 : 0x17) || program[27] != 8
                || One(Relations(program, offset), Owner) != cpu || One(Relations(program, offset), 0x22260c) != target
                || udt && (Text(program, 80, 41) != "UDT" || Text(program, 80, 31) != name)
                || !udt && (Text(program, 104, 38) != name
                    || Text(program, 72, 40) != (name == operand ? "SFB" : "FB")
                    || Text(program, 72, 30) != (name == operand ? name + "_SFB" : operand)
                    || U32(Segment(program, 104), 33) != Convert.ToUInt32(rid[6..], 16)))
                throw new InvalidDataException($"串口子类型 {name} 的块类型、编号或 PLC 绑定不符。");
            if (!optimized && !udt)
            {
                // The transfer FBs have one classic array. The reset FB and
                // both SFBs own only volatile data, checked by BindRtuStorage.
                if (operand is "Send_P2P" or "Receive_P2P")
                    binding.SetAttributeValue("UserFbNumber", U32(Segment(program, 104), 33));
                else if (operand is "Receive_Reset" or "WRREC" or "RDREC")
                    binding.SetAttributeValue("VerifiedVolatileFb", true);
                else
                    throw new NotSupportedException($"未核验的标准串口子块 {name}。");
            }
            v20SerialDeclarations.Add(target);
            BindLibraryAlias(binding, target, name, operand, rid);
        }

        private static void CheckV20SerialParameters(XElement root, string type)
        {
            var sections = root.Elements("Member").Where(m => m.Attribute("RID") == null).ToArray();
            if (sections.Length == 0) return;
            if (type == "Send_P2P_FB_613_S71200")
            {
                var statics = RequiredSection(root, "Static");
                var hidden = statics.Elements("Member").Where(m => (string?)m.Attribute("Accessibility") == "Private").ToArray();
                if ((int?)statics.Attribute("Hidden") != 2
                    || !hidden.Select(m => Required(m, "Name")).SequenceEqual(["mySrcVAREF", "myDstVAREF"])
                    || hidden.Any(m => Required(m, "Type") != "VAREF" || (int?)m.Attribute("MFlags") != 262160))
                    throw new InvalidDataException("发送块的私有 VAREF 成员与声明不符。");
                hidden.Remove();
            }
            bool record = type is "WRREC" or "RDREC";
            if (!record)
                CheckP2pParameters(root);
            else if (!sections.Select(m => Required(m, "Name")).SequenceEqual(["Input", "Output", "InOut", "Static", "Temp"])
                || (int?)root.Element("Offsets")?.Attribute("SlotPointerCount") != 1
                || sections[2].Elements("Member").ToArray() is not [var variant]
                || (Required(variant, "Type"), Required(variant, "Name"), (int?)variant.Attribute("SlotNo")) != ("Variant", "RECORD", 0)
                || sections[2].Element("Offsets")?.Elements("o").ToArray() is not [var entry]
                || (int?)entry.Attribute("SlotNo") != 0 || entry.Attributes().Count() != 1)
                throw new InvalidDataException($"通信块 {type} 的记录指针与编译槽位不符。");
            if (type is "Send_P2P_FB_613_S71200" or "Receive_P2P_FB_614_S71200" or "Receive_Reset_FB_617_S71200")
                return;
            if (sections[0].Elements("Member").ElementAtOrDefault(1) is not { } id
                || (Required(id, "Type"), Required(id, "RID")) != (record ? ("HW_IO", "0x02000095") : ("PORT", "0x020000AD"))
                || (int?)id.Attribute("StdO") != 16)
                throw new InvalidDataException($"通信块 {type} 的串口或硬件引用不符。");
            id.SetAttributeValue("OptimizedHardwareId", true);
        }
    }
}
