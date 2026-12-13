using System.Globalization;
using System.IO.Compression;
using System.Xml;
using System.Xml.Linq;
using static Ss.OfflineDb.NativeIndex;

namespace Ss.OfflineDb;

internal static partial class NativeProject
{
    private sealed partial class InterfaceReader
    {
        private string BindClassicGetPut(ObjectId parent, ObjectId target, string label, byte[] declaration, XElement external)
        {
            var (alias, number, kind) = label switch
            {
                "_BIVE:GET_E/1.3.0/d7949cb6-2596-4454-97f2-3762339de757" => ("GET", 34u, "FB"),
                "_BIVE:PUT_E/1.3.0/366e63d3-15d8-4ea8-b6de-0121462a47d4" => ("PUT", 35u, "FB"),
                "_BIVE:GET_SFB_PART_CLASSIC/1.3.0/d7949cb6-2596-4454-97f2-3762339de757" => ("GET", 14u, "SFB"),
                "_BIVE:PUT_SFB_PART_CLASSIC/1.3.0/366e63d3-15d8-4ea8-b6de-0121462a47d4" => ("PUT", 15u, "SFB"),
                _ => throw new NotSupportedException($"尚未核验经典通信接口 {label}。")
            };
            var uses = Relations(declaration, 76);
            var programs = uses.Where(r => r.Kind == 0x22260b && r.Id.Type == 0x221001).Select(r => index.Read(r.Id))
                .Where(p => Relations(p, 128).Contains((Target, cpu))).ToArray();
            bool externalMatches = projectVersion == V14.Version
                ? kind == "SFB" && external.Attribute("BlockClass") == null && (string?)external.Attribute("IsMultiFB") == "1"
                : (string?)external.Attribute("BlockClass") == "FB";
            if (Text(index.Read(cpu), 64, 38) != "S7300.CPU" || !externalMatches
                || !uses.Contains((0x222610u, parent)) || programs is not [var program]
                || Text(program, 72, 40) != kind || U32(Segment(program, 104), 33) != number
                || Text(program, 104, 38) != TypeName(label) || One(Relations(program, 128), 0x22260c) != target)
                throw new InvalidDataException($"经典通信类型 {label} 与当前 PLC、块号或引用接口不符。");
            systemTypes[target] = TypeName(label);
            return alias;
        }

        private static bool IsCommunicationType(string name) =>
            name is "TRCV_C" or "TSEND_C" or "MBSERVER" or "MB_SERVER" or "MB_CLIENT" or "MB_CLIENT_FB_1084_S71500"
                or "T_CON" or "T_SEND" or "T_RCV" || CommunicationVersions.ContainsKey(name);

        private bool TryBindSystemMember(XElement member, string name, string path, ObjectId[] slots,
            IReadOnlyDictionary<int, XElement> externals)
        {
            if (!int.TryParse((string?)member.Attribute("SubPartIndex"), out int index)
                || !externals.TryGetValue(index, out var binding) || !systemTypes.TryGetValue(slots[index], out var linked))
                return false;
            if ((optimizedS71200V14 || optimizedS71200V20) && linked == "P2P_Rc_Seq" && (string?)member.Attribute("RID") == "0x02180249")
            {
                if (Required(member, "Type") != "Array[1..4] of P2P_Rc_Seq"
                    || !binding.Elements("Usage").Any(u => (string?)u.Attribute("Name") == name && (string?)u.Attribute("Path") == path))
                    throw new InvalidDataException($"串行接收条件 {name} 的数组用途不符。");
                return true;
            }
            if (binding.Attribute("LibraryRID") != null)
                return BindLibraryMember(member, name, path, binding);
            if (optimizedS71200V14 && linked is ("USS_BASE" or "P2P_USS_BASE" or "P2P_USS2_BASE"))
            {
                CheckV14UssOperand(linked, member, binding, name, path);
                return true;
            }
            if (linked == "IEC_DCOUNTER")
            {
                string type = Required(member, "Type");
                bool array = type.StartsWith("Array[", StringComparison.Ordinal);
                if (ElementType(type) != linked || Required(member, "RID") != (array ? "0x02010046" : "0x02000046")
                    || !binding.Elements("Usage").Any(u => (string?)u.Attribute("Path") == path
                        && (string?)u.Attribute("Name") == name && (string?)u.Attribute("Section") == (array ? null : "InOut")))
                    throw new InvalidDataException($"成员 {name} 与 IEC_DCOUNTER 的类型或用途不符。");
                // The array owns its elements. The scalar InOut section holds only a pointer.
                if (!array)
                {
                    var root = binding.Parent?.Parent;
                    if ((int?)root?.Element("Offsets")?.Attribute("SlotPointerCount") != 1
                        || member.Parent?.Elements("Member").Count() != 1
                        || member.Parent.Element("Offsets")?.Elements("o").ToArray() is not [var pointer]
                        || (int?)pointer.Attribute("SlotNo") != 0 || pointer.Attributes().Count() != 1)
                        throw new InvalidDataException($"成员 {name} 与 IEC_DCOUNTER 的 InOut 指针槽不符。");
                    member.SetAttributeValue("ReferenceParameter", true);
                }
                return true;
            }
            if (binding.Attribute("ModbusOperand") is { } operand)
            {
                string declaredType = linked switch { "T_CON" => "TCON", "T_DISCON" => "TDISCON",
                    "T_SEND" => "TSEND", "T_RCV" => "TRCV", _ => linked };
                bool inOut = (string?)member.Parent?.Attribute("Name") == "InOut";
                string? usageSection = inOut ? "InOut" : null;
                if (linked == "MB_BASE" && !inOut)
                {
                    if (member.Parent?.Name != "Root" || name != "Base")
                        throw new InvalidDataException($"串行 Modbus 基类成员 {name} 的位置不符。");
                    usageSection = "Undef";
                }
                if (Required(member, "RID") != operand.Value || Required(member, "Type") != declaredType
                    || !binding.Elements("Usage").Any(u => (string?)u.Attribute("Path") == path
                        && (string?)u.Attribute("Name") == name && (string?)u.Attribute("Section") == usageSection))
                    throw new InvalidDataException($"通信成员 {name} 的类型或用法不符。");
                if (inOut) member.SetAttributeValue("ReferenceParameter", true);
                member.SetAttributeValue("Type", linked);
                return true;
            }
            if (GraphTypeIds.TryGetValue(linked, out var graphRid))
            {
                if ((string?)member.Attribute("RID") != graphRid || (string?)member.Attribute("Type") != linked
                    || !binding.Elements("Usage").Any(u => (string?)u.Attribute("Path") == path && (string?)u.Attribute("Name") == name))
                    throw new InvalidDataException($"GRAPH 成员 {name} 的类型与用途不符。");
                return true;
            }
            if (linked == "TO_PositioningAxis")
            {
                if (Required(member, "RID") != "0x02040036" || Required(member, "Type") != linked
                    || member.Attribute("StdO") != null || !binding.Elements("Usage").Any(u =>
                        (string?)u.Attribute("Path") == path && (string?)u.Attribute("Name") == name))
                    throw new InvalidDataException($"定位轴 {name} 的参数类型或用途不符。");
                member.SetAttributeValue("MotionObjectReference", true);
                return true;
            }
            bool motion = (uint?)binding.Attribute("MotionFbNumber") is uint motionNumber
                || MotionV2Numbers.TryGetValue(linked, out motionNumber);
            if (motion || linked is "TON_SFB" or "GET_SFB" or "PUT_SFB" or "GET_E" or "PUT_E" or "GET_SFB_PART_CLASSIC" or "PUT_SFB_PART_CLASSIC" or "RDREC_CLASSIC" or "WRREC_CLASSIC")
            {
                string marker = motion ? $"0x{(0x02050000u | motionNumber):X8}" : linked switch
                {
                    "TON_SFB" => "0x02030004", "GET_E" => "0x02050022", "PUT_E" => "0x02050023",
                    "GET_SFB" or "GET_SFB_PART_CLASSIC" => "0x0203000E", "RDREC_CLASSIC" => "0x02030034",
                    "WRREC_CLASSIC" => "0x02030035", _ => "0x0203000F"
                };
                if (Required(member, "RID") != marker || member.Attribute("Type")?.Value != Required(binding, "Name")
                    || !binding.Elements("Usage").Any(u => (string?)u.Attribute("Path") == path && (string?)u.Attribute("Name") == name))
                    throw new InvalidDataException($"嵌套成员 {name} 与 {linked} 的用途记录不符。");
                return true;
            }
            if (linked is "R_TRIG_1200" or "R_TRIG_1500" or "F_TRIG_1200" or "F_TRIG_1500")
            {
                string declaration = linked is "F_TRIG_1200" or "F_TRIG_1500" ? "F_TRIG" : "R_TRIG";
                string marker = declaration == "R_TRIG" ? "0x020503E9" : "0x020503EA";
                string type = Required(member, "Type");
                bool volatileArray = s71500V17 && declaration == "R_TRIG" && (string?)member.Attribute("RID") == "0x021503E9"
                    && type.StartsWith("Array[", StringComparison.Ordinal) && ElementType(type) == declaration
                    && (int?)member.Attribute("MFlags") == 526;
                if ((!volatileArray && (s71500V17 && !optimized || type != declaration || (string?)member.Attribute("RID") != marker))
                    || !binding.Elements("Usage").Any(u => (string?)u.Attribute("Path") == path && (string?)u.Attribute("Name") == name))
                    throw new InvalidDataException($"触发器成员 {name} 与引用用途不符。");
                // The edge instances occupy volatile storage outside the standard DB image.
                if (volatileArray || projectVersion == V19.Version && !optimized || standardV21S71500 && linked == "R_TRIG_1500")
                    member.SetAttributeValue("SymbolicOnly", true);
                return true;
            }
            if (linked == "MB_DataArea")
            {
                string type = Required(member, "Type");
                if (Required(member, "RID") != "0x02180279" || !type.StartsWith("Array[", StringComparison.Ordinal) || ElementType(type) != linked
                    || ElementType(type) != linked || (string?)binding.Attribute("BlockClass") != "UDT"
                    || !binding.Elements("Usage").Any(u => (string?)u.Attribute("Path") == path && (string?)u.Attribute("Name") == name))
                    throw new InvalidDataException($"Modbus 数据区数组 {name} 与接口用途记录不符。");
                return true;
            }
            bool ipParameter = (!extendedInterface || standardV21S71500 || v20S71200Connection) && linked is ("TCON_IP_v4" or "IP_V4")
                || optimizedS71200V14 && linked is ("IF_CONF_Header" or "IF_CONF_v4")
                || s71500V16 && optimized && linked is ("TCON_IP_RFC" or "TSelector")
                || (projectVersion == V19.Version || standardV21S71500) && linked == "TADDR_Param"
                || (optimizedS71500V18 || optimizedS71200V20) && linked is ("TCON_QDN_SEC" or "TCON_QDN" or "TCON_IP_V4_SEC")
                || optimizedEt200V18 && linked == "TCON_Param";
            bool receive = (optimizedS71500V18 || s71500V17 && optimized) && linked == "TRCV";
            if (!(ipParameter || receive || IsCommunicationType(linked) || linked is "GET_IM_DATA" or "IM0_Data" or "IM0_Version"
                || (projectVersion == V19.Version || standardV21S71500) && linked is ("RDREC" or "WRREC") || StandardS71500V16 && linked == "RDREC"))
                return false;

            // TRCV/TURCV and TSEND/TUSEND each share one compiled interface.
            string declared = Required(member, "Type");
            string? rid = (linked, declared) switch
            {
                ("TCON_IP_v4", "TCON_IP_v4") when ipParameter => "0x0200020B",
                ("IP_V4", "IP_V4") when ipParameter => "0x02000209",
                ("IF_CONF_Header", "IF_CONF_Header") when optimizedS71200V14 => "0x0200021C",
                ("IF_CONF_v4", "IF_CONF_v4") when optimizedS71200V14 => "0x0200021D",
                ("TCON_IP_RFC", "TCON_IP_RFC") when ipParameter => "0x0200020C",
                ("TSelector", "TSelector") when ipParameter => "0x0200020A",
                ("TADDR_Param", "TADDR_Param") when ipParameter => "0x02000202",
                ("TCON_Param", "TCON_Param") when optimizedEt200V18 => "0x02000203",
                ("TCON_QDN_SEC", "TCON_QDN_SEC") when ipParameter => "0x0200023B",
                ("TCON_QDN", "TCON_QDN") when ipParameter => "0x02000238",
                ("TCON_IP_V4_SEC", "TCON_IP_V4_SEC") when ipParameter => "0x02000239",
                ("TRCV", "TRCV") when receive => "0x02030097",
                ("TRCV_C", "TRCV_C") => "0x02050407",
                ("TSEND_C", "TSEND_C") => "0x02050406",
                ("T__CON" or "T_CON", "TCON") => "0x0203006D",
                ("T_RCV" or "T__RCV", "TRCV") or ("T__RCV", "TURCV") => "0x02030097",
                ("T_SEND" or "T__SEND", "TSEND") or ("T__SEND", "TUSEND") => "0x02030096",
                ("T_RCV", "TURCV") when optimizedS71200V16 || optimizedS71200V17 || optimizedS71200V20 => "0x02030097",
                ("T_SEND", "TUSEND") when optimizedS71200V17 || optimizedS71200V20 => "0x02030096",
                ("T_DISCON", "TDISCON") => "0x02030067",
                ("T_DIAG", "T_DIAG") => "0x0203006A",
                ("T_RESET", "T_RESET") => "0x0203006B",
                ("TDiag_Status", "TDiag_Status") => "0x02000235",
                ("MB_CLIENT_FB_1084_S71500", "MB_CLIENT") when s71500V16 => "0x0205043C",
                ("GET_IM_DATA", "Get_IM_Data") => "0x02050321",
                ("IM0_Data", "IM0_Data") => "0x02080323",
                ("IM0_Version", "IM0_Version") => "0x02080324",
                ("RDREC", "RDREC") when StandardS71500V16 || projectVersion == V19.Version || standardV21S71500 => "0x02030034",
                ("WRREC", "WRREC") when projectVersion == V19.Version || standardV21S71500 => "0x02030035",
                _ => null
            };
            if (rid != Required(member, "RID") || (string?)binding.Attribute("BlockClass") !=
                (ipParameter || linked is "TDiag_Status" or "IM0_Data" or "IM0_Version" ? "UDT" : "FB") || !binding.Elements("Usage").Any(u =>
                    (string?)u.Attribute("Path") == path && (string?)u.Attribute("Name") == name))
                throw new InvalidDataException($"系统类型成员 {name} 与接口用途记录不一致。");
            member.SetAttributeValue("Type", linked);
            if ((projectVersion == V19.Version || StandardS71500V16 || standardV21S71500) && !optimized
                && parts.TryGetValue(slots[index].ToString(), out var definition)
                && (bool?)definition.Attribute("SymbolicStorage") == true)
                member.SetAttributeValue("SymbolicOnly", true);
            return true;
        }
    }
}
