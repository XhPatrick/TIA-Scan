using System.Xml.Linq;
using static Ss.OfflineDb.NativeIndex;

namespace Ss.OfflineDb;

internal static partial class NativeProject
{
    private sealed partial class InterfaceReader
    {
        private void BindSafetySystemInfo(XElement output, XElement field, XElement declaration, ObjectId owner, ObjectId[] slots)
        {
            var ownerRecord = index.Read(owner);
            var library = One(Relations(ownerRecord, 72), 0x1200c);
            byte[] ReadRegistration(ObjectId key, string registration, ObjectId parent)
            {
                if (key.Type != Interface)
                    throw new InvalidDataException($"安全系统类型 {registration} 未指向库接口。");
                var record = index.Read(key);
                if (Text(record, 44, 6) != registration || One(Relations(record, 72), 0x1200c) != library
                    || !Relations(record, 76).Contains((0x222610u, parent)))
                    throw new InvalidDataException($"安全系统类型 {registration} 与所属库或用途接口 {parent} 不符。");
                return record;
            }

            int slot = Slot(field, slots);
            var bindings = declaration.Elements("Externals").Elements("ExternalType")
                .Where(e => (int?)e.Attribute("SubPartIndex") == slot).ToArray();
            string label = Text(ownerRecord, 44, 6);
            if (!(optimizedS71500V18 || optimized && V19S71500 || optimizedV20SafetyCpu || optimizedV21S71500) || library.Type != 0x221608
                || !(IsSafetySystemInfoRegistration(label) || optimizedV20SafetyCpu && label is V20RuntimeInfo or V20S71200RuntimeInfo)
                || Required(field, "RID") != "0x02080022"
                || Required(field, "Type") != "F_SYSINFO" || Required(field, "Name") != "F_SYSINFO"
                || bindings is not [var binding] || Required(binding, "Name") != "F_SYSINFO" || Required(binding, "BlockClass") != "UDT"
                || binding.Elements("Usage").ToArray() is not [var use] || Required(use, "Section") != "Output"
                || Required(use, "Path") != Required(field, "ID") || Required(use, "Name") != Required(field, "Name"))
                throw new InvalidDataException($"安全接口 {owner} 的 F_SYSINFO 输出与类型用途不符。");

            var info = slots[slot];
            var record = ReadRegistration(info, "_BIVE:F_SYSINFO/1.1.1/8ae3a0ea-81c5-4856-bca8-b7df61226898", owner);
            var infoSlots = Relations(record, 76).Where(r => r.Kind == UsedParts).Select(r => r.Id).ToArray();
            if (infoSlots is not [var dtl])
                throw new InvalidDataException($"F_SYSINFO 接口 {info} 的 DTL 类型引用不唯一。");
            ReadRegistration(dtl, optimizedV21S71500 || optimizedV20SafetyCpu ? "_BIVE:DTL/1.0.3/e1abdd20-c0b2-41a8-b93b-3eb5dce20d6b"
                : "_BIVE:DTL/1.0.2/e1abdd20-c0b2-41a8-b93b-3eb5dce20d6b", info);

            // Load decodes the original member records and registers the DTL definition.
            var definition = Load(info);
            var dates = definition.Elements("Member").Where(m => m.Attribute("SubPartIndex") != null).ToArray();
            if (definition.Elements("Externals").Elements("ExternalType").ToArray() is not [var dateBinding]
                || Required(dateBinding, "BlockClass") != "UDT" || Required(dateBinding, "Name") != "DTL"
                || Slot(dateBinding, infoSlots) != 0 || dates.Length != 2
                || dates.Any(m => Required(m, "RID") != "0x02000043" || Required(m, "Type") != "DTL" || Slot(m, infoSlots) != 0)
                || !dateBinding.Elements("Usage").Select(u => (Required(u, "Path"), Required(u, "Name")))
                    .SequenceEqual(dates.Select(m => (Required(m, "ID"), Required(m, "Name"))))
                || definition.Elements("External").ToArray() is not [var link] || Required(link, "Key") != dtl.ToString())
                throw new InvalidDataException($"F_SYSINFO 接口 {info} 的 DTL 成员与库用途不符。");
            link.SetAttributeValue("ExpandValueAtSlot", 0);
            parts.TryAdd(info.ToString(), definition);
            output.Add(new XElement("External", new XAttribute("Name", "F_SYSINFO"), new XAttribute("Key", info)));
        }
    }
}
