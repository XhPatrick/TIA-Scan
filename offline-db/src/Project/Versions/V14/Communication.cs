using System.Xml.Linq;
using static Ss.OfflineDb.NativeIndex;

namespace Ss.OfflineDb;

internal static partial class NativeProject
{
    private sealed partial class InterfaceReader
    {
        private const string V14WriteRecord = "_BIVE:WRREC/1.1.1/bc169451-58cd-44a3-855b-3f78cc0623c8";
        private const string V14Configure = "_BIVE:T_CONFIG_SFB/1.0.9/ffc994b4-b87f-476d-8232-ed00be8f772a";
        private const string V14ModbusClient = "_BIVE:MB_CLIENT/4.1.15/9ca4e87a-e4ac-40dd-90d2-99fec5e6de6c";
        private const string V14ModbusServer = "_BIVE:MB_SERVER/4.2.7/9c849ea8-7c00-446b-b245-abdfa331884b";
        private const string V14UssDrive = "_BIVE:USS_DRV/1.1.1/2e584c0c-46d3-4242-833d-426bffc648f5";
        private const string V14P2pUssDrive = "_BIVE:USS_Drive_Control_FB_631_S71200/1.2.3/97e19ee1-d331-4159-a0f2-ed9ead117d50";
        private readonly bool optimizedEt200V15 = optimized && projectVersion == V15.Version
            && Text(index.Read(cpu), 64, 38) == "ET200SP.CPU";

        private static void CheckEarlyRecordParameters(XElement root, ObjectId[] slots, bool configure)
        {
            // WRREC/RDREC keep RECORD in InOut. T_CONFIG stores its reference
            // in Input, after the interface identifier.
            var groups = root.Elements("Member").ToArray();
            if (slots.Length != 0 || (int?)root.Element("Offsets")?.Attribute("SlotPointerCount") != 1
                || !groups.Select(g => (string?)g.Attribute("Name")).SequenceEqual(["Input", "Output", "InOut", "Static", "Temp"])
                || groups[0].Elements("Member").ElementAtOrDefault(1) is not { } hardware
                || Required(hardware, "Name") != (configure ? "Interface" : "ID")
                || Required(hardware, "RID") != (configure ? "0x0200009B" : "0x02000095"))
                throw new InvalidDataException("记录接口的硬件标识或参数表不符。");
            var section = groups[configure ? 0 : 2];
            int position = configure ? 2 : 0;
            if (section.Elements("Member").ElementAtOrDefault(position) is not { } data
                || Required(data, "Name") != (configure ? "Conf_Data" : "RECORD")
                || Required(data, "RID") != "0x0200003F" || data.Attribute("StdO") != null
                || (int?)data.Attribute("SlotNo") != 0
                || section.Element("Offsets")?.Elements("o").ElementAtOrDefault(position) is not { } pointer
                || pointer.Attributes().Count() != 1 || (int?)pointer.Attribute("SlotNo") != 0)
                throw new InvalidDataException("记录接口的 Variant 参数与编译指针槽不符。");
            hardware.SetAttributeValue("OptimizedHardwareId", true);
            data.SetAttributeValue("SymbolicVariant", true);
        }

        private static bool IsV14ConnectionType(string? parent, string name, string registration) =>
            (parent, name, registration) is
                ((null, "TCON_IP_v4", ConnectionIpV4)
                or (null, "IF_CONF_Header", "_BIVE:IF_CONF_Header/1.0.3/253c0678-4332-45dc-8fea-29de9bfa51bd")
                or (null, "IF_CONF_v4", "_BIVE:IF_CONF_v4/1.0.6/e7837a0a-e6cc-4eaa-aeea-bd8517e1540a")
                or ("IF_CONF_v4" or "TCON_IP_v4", "IP_V4", "_BIVE:IP_V4/1.0.4/f15b07cd-322f-410d-b967-3a660fa81f60"));

        private XElement ReadV14SerialFb(ObjectId db, ObjectId key, ObjectId target,
            ObjectId fb, string label, XElement? values = null)
        {
            var declaration = index.Read(target);
            var program = index.Read(fb);
            var links = Relations(program, 128);
            var uses = Relations(declaration, 76);
            var (name, number) = label switch
            {
                V14P2pUssDrive => ("USS_Drive_Control", 631u),
                V14UssDrive => ("USS_DRV", 1071u),
                V14CommLoad => ("Modbus_Comm_Load", 640u),
                V14PortScan => ("USS_Port_Scan", 630u),
                V14RtuMaster => ("Modbus_Master", 641u),
                V14RtuSlave => ("Modbus_Slave", 642u),
                _ => throw new NotSupportedException($"未核验 V14 串行库 {label}。")
            };
            if (One(Relations(declaration, 72), 0x1200c).Type != 0x221608
                || One(links, Owner) != cpu || One(links, Target) != cpu || One(links, 0x22260c) != target
                || Text(program, 72, 30) != name || Text(program, 72, 40) != "FB" || U32(Segment(program, 104), 33) != number
                || Text(program, 104, 38) != TypeName(label) || !Relations(program, 132).Contains((0x22048u, db))
                || !uses.Contains((0x222610u, key)) || !uses.Contains((0x22260bu, fb)))
                throw new InvalidDataException($"串行通信实例 {key} 的库接口或 PLC 归属不符。");
            systemTypes[target] = TypeName(label);
            if (label is V14CommLoad or V14PortScan or V14RtuMaster or V14RtuSlave) p2pDefinitions.Add(target);
            var root = Load(target);
            if (values != null && (values.Elements().ToArray() is not [var preset] || preset.HasElements
                || preset.Name != values.Name.Namespace + "V" || (string?)preset.Attribute("v") != "16#0"
                || (string?)preset.Attribute("h") is not ("1" or "3") || (string?)preset.Attribute("p") != "208"
                || !root.Elements("Member").Where(m => (string?)m.Attribute("Name") == "Static").Elements("Member").Any(m =>
                    (string?)m.Attribute("ID") == "208" && (string?)m.Attribute("Name") == "MODE"
                    && (string?)m.Attribute("RID") == "0x02000034")))
                throw new InvalidDataException($"Modbus 端口实例 {key} 的初值与 MODE 声明不符。");
            return root;
        }

        private void BindV14UssType(ObjectId key, string parent, XElement binding, ObjectId target, byte[] declaration)
        {
            string label = Text(declaration, 44, 6);
            if ((parent, label) is not
                    (("USS_DRV", "_BIVE:USS_BASE/1.1.1/6e866eac-83b5-43ed-a4d7-e2b6d64e2ccb")
                    or ("USS_Drive_Control_FB_631_S71200", "_BIVE:P2P_USS_BASE/1.0.1/f641a10b-9b4d-46a1-8ec3-ede969ca2bbe")
                    or ("P2P_USS_BASE", "_BIVE:P2P_USS2_BASE/1.0.2/f253f27a-b98b-4ed2-8913-a84d4954deeb"))
                || Required(binding, "Name") != TypeName(label) || binding.Attribute("BlockClass") != null
                || (string?)binding.Attribute("IsMultiFB") != (parent == "USS_DRV" ? "1" : null)
                || !Relations(declaration, 76).Contains((0x222610u, key)))
                throw new InvalidDataException($"USS 接口 {key} 的外部库绑定不符。");
            systemTypes[target] = TypeName(label);
        }

        private static void CheckV14UssOperand(string linked, XElement member, XElement binding, string name, string path)
        {
            if ((linked, name, Required(member, "Type"), Required(member, "RID")) is not
                    (("USS_BASE", "Base", "USS_BASE", "0x02040432")
                    or ("P2P_USS_BASE", "USS_DB", "P2P_USS_BASE", "0x02080267")
                    or ("P2P_USS2_BASE", "STR", "Array[1..16] of P2P_USS2_BASE", "0x02180268"))
                || binding.Elements("Usage").ToArray() is not [var usage] || Required(usage, "Name") != name
                || Required(usage, "Path") != path || (string?)usage.Attribute("Section") != (name == "Base" ? "Undef" : null))
                throw new InvalidDataException($"USS 成员 {name} 与外部类型用途记录不符。");
        }
    }
}
