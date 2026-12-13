using System.Xml.Linq;
using static Ss.OfflineDb.NativeIndex;

namespace Ss.OfflineDb;

internal static partial class NativeProject
{
    private sealed partial class InterfaceReader
    {
        private readonly string optimizedV20Family = optimized && projectVersion == V20.Version ? Text(index.Read(cpu), 64, 38) : "";
        private bool optimizedG2V20 => optimizedV20Family == "S71200G2.CPU";
        private bool optimizedS71200V20 => optimizedV20Family == "S71200.CPU";
        private bool v20S71200Connection => optimizedG2V20 || optimizedS71200V20;
        private const string V20Connection = "_BIVE:TCON_IP_v4/1.0.10/b9e06085-deb7-4f58-8aef-dba917eece22";

        private ObjectId[] V20ConnectionSlots(byte[] declaration, XElement root, ObjectId[] slots)
        {
            // The third vector is the ordered list of external member types.
            var fields = root.Elements("Member").ToArray();
            if (U32(declaration, 76) == 0) slots = ObjectVector(declaration, 160).ToArray();
            if (Text(declaration, 44, 6) != V20Connection || slots is not [{ Type: Interface }]
                || optimizedS71200V20 && (declaration[26], declaration[27]) is not (9, 2 or 3)
                || (int?)root.Element("Offsets")?.Attribute("optSize") != 112
                || !fields.Select(m => (Required(m, "Name"), Required(m, "RID"), (int?)m.Attribute("StdO"))).SequenceEqual([
                    ("InterfaceId", "0x02000090", 0), ("ID", "0x020000AA", 16), ("ConnectionType", "0x02000002", 32),
                    ("ActiveEstablished", "0x02000001", 40), ("RemoteAddress", "0x02000209", 48),
                    ("RemotePort", "0x02000035", 80), ("LocalPort", "0x02000035", 96)]))
                throw new InvalidDataException("TCON_IP_v4 库声明或地址分片不符。");
            fields[0].SetAttributeValue("OptimizedHardwareId", true);
            fields[1].SetAttributeValue("OptimizedHardwareId", true);
            return slots;
        }

        private static void CheckV20Address(XElement address)
        {
            if (address.Elements("Member").ToArray() is not [var octets]
                || (int?)address.Element("Offsets")?.Attribute("optSize") != 32
                || (Required(octets, "Name"), Required(octets, "RID"), Required(octets, "Type"), (int?)octets.Attribute("StdO"))
                    != ("ADDR", "0x02010002", "Array[1..4] of Byte", 0))
                throw new InvalidDataException("IP_V4 地址的字节数组与编译尺寸不符。");
        }

        private static void BindG2ConnectionReferences(XElement root, IReadOnlyDictionary<int, XElement> externals)
        {
            var matches = root.Elements("Member").Where(m => (string?)m.Attribute("Name") == "InOut"
                && m.Attribute("RID") == null).ToArray();
            if (matches.Length == 0)
            {
                if (externals.Values.Where(e => (string?)e.Attribute("Name") == "TCON_IP_v4")
                    .Elements("Usage").Any(u => u.Attribute("Section") != null))
                    throw new InvalidDataException("TCON_IP_v4 引用缺少 InOut 分区。");
                return;
            }
            if (matches is not [var section])
                throw new InvalidDataException("TCON_IP_v4 接口声明包含重复的 InOut 分区。");
            var fields = section.Elements("Member").ToArray();
            var table = section.Element("Offsets");
            if ((int?)root.Element("Offsets")?.Attribute("SlotPointerCount") != fields.Length
                || (string?)table?.Attribute("Flags") != "0x10"
                || !table.Elements("o").Select(o => (int?)o.Attribute("SlotNo") ?? -1).SequenceEqual(Enumerable.Range(0, fields.Length)))
                throw new InvalidDataException("TCON_IP_v4 的 InOut 指针表不符。");
            foreach (var field in fields)
            {
                if ((string?)field.Attribute("Type") != "TCON_IP_v4" || (int?)field.Attribute("SubPartIndex") is not int slot
                    || !externals.TryGetValue(slot, out var binding) || !binding.Elements("Usage").Any(u =>
                        (string?)u.Attribute("Section") == "InOut" && (string?)u.Attribute("Path") == Required(field, "ID")))
                    throw new InvalidDataException("TCON_IP_v4 引用与 InOut 用途不符。");
                field.SetAttributeValue("ReferenceParameter", true);
            }
        }
    }
}
