using System.Xml.Linq;
using static Ss.OfflineDb.NativeIndex;

namespace Ss.OfflineDb;

internal static partial class NativeProject
{
    private sealed partial class InterfaceReader
    {
        // A user FB refers to TRCV by its PLC name. The linked SFB's library
        // name is T_RCV. Only the local registration connects these two names.
        private bool BindS71200Socket(ObjectId parent, ObjectId target, byte[] source, string? caller,
            string name, string? kind, string label)
        {
            if (!optimizedS71200V16 && !optimizedS71200V20) return false;
            if (kind == "UDT")
            {
                bool known = optimizedS71200V16
                    ? (caller, name, label) == (null, "TCON_IP_v4", ConnectionIpV4)
                    : (caller, name, label) is
                        ((null, "TCON_QDN_SEC", "_BIVE:TCON_QDN_SEC/1.0.4/3c067667-287e-4855-94b3-3549c8700ec3")
                         or ("TCON_QDN_SEC", "TCON_QDN", "_BIVE:TCON_QDN/1.0.5/2337fb98-b3af-4be6-ab84-be9ba0ccff4d")
                         or (null, "TCON_IP_V4_SEC", "_BIVE:TCON_IP_V4_SEC/1.0.4/0ba99e88-68a2-4726-973b-b94f35918dd1")
                         or ("TCON_IP_V4_SEC", "TCON_IP_v4", V20Connection));
                if (!known) return false;
                if ((source[26], source[27]) != (9, optimizedS71200V16 ? 5 : 3))
                    throw new InvalidDataException($"连接参数 {target} 的库修订未核验。");
                CheckRegisteredType(parent, target, source);
                return true;
            }
            if (kind != "FB" || caller != null) return false;
            string native = TypeName(label);
            uint number = (name, native) switch
            {
                ("TRCV", "T_RCV") => 151,
                ("TCON", "T_CON") when optimizedS71200V16 => 109,
                ("TSEND", "T_SEND") when optimizedS71200V16 => 150,
                ("T_DISCON", "T_DISCON") when optimizedS71200V16 => 103,
                ("TSEND_C", "TSEND_C") when optimizedS71200V20 => 1030,
                _ => 0
            };
            if (number == 0) return false;
            bool valid = optimizedS71200V16 ? IsV17ConnectionChild(label, native, kind)
                : number == 1030 ? V20SystemBlocks.TryGetValue(label, out var spec) && spec.Library == name
                : V20SocketVersion(native, label) != null;
            if (!valid || (source[26], source[27]) != (9, optimizedS71200V16 ? 5 : 3))
                throw new InvalidDataException($"通信块 {target} 与当前 PLC 的库注册不符。");
            var programs = SystemRegistrations(parent, source).Where(id => id.Type == 0x221001)
                .Select(index.Read).Where(p => Relations(p, 128).Contains((Target, cpu))).ToArray();
            if (programs is not [var program] || program[26] != 0x17 || program[27] != source[27]
                || Text(program, 72, 40) != (number == 1030 ? "FB" : "SFB") || Text(program, 72, 30) != name
                || Text(program, 104, 38) != native || U32(Segment(program, 104), 33) != number
                || One(Relations(program, 128), Owner) != cpu || One(Relations(program, 128), 0x22260c) != target)
                throw new InvalidDataException($"通信块 {target} 的程序名称、编号或 PLC 绑定不符。");
            return true;
        }

        private static void BindSocketParameters(XElement root)
        {
            var input = RequiredSection(root, "Input");
            var inOut = RequiredSection(root, "InOut");
            var fields = input.Elements("Member").ToArray();
            var offsets = input.Element("Offsets")?.Elements("o").ToArray();
            if ((int?)root.Element("Offsets")?.Attribute("SlotPointerCount") != 2
                || offsets == null || offsets.Length != fields.Length
                || offsets.Where(o => o.Attribute("SlotNo") != null).ToArray() is not [var pointer]
                || (int?)pointer.Attribute("SlotNo") != 0 || pointer.Attributes().Count() != 1
                || inOut.Elements("Member").ToArray() is not [var chars]
                || (Required(chars, "RID"), Required(chars, "Type")) != ("0x02010003", "Array[*] of Char")
                || inOut.Element("Offsets")?.Elements("o").ToArray() is not [var arrayPointer]
                || (int?)arrayPointer.Attribute("SlotNo") != 1 || arrayPointer.Attributes().Count() != 1)
                throw new InvalidDataException("通信接口的 Variant 和开放字符数组未绑定到独立指针槽。");
            var variant = fields[Array.IndexOf(offsets, pointer)];
            if ((Required(variant, "RID"), Required(variant, "Type")) != ("0x0200003F", "Variant"))
                throw new InvalidDataException("通信接口的输入指针未指向 Variant。");
            variant.SetAttributeValue("SymbolicVariant", true);
            chars.SetAttributeValue("ReferenceParameter", true);
        }
    }
}
