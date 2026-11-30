using System.Xml.Linq;

namespace Ss.OfflineDb;

internal static partial class NativeProject
{
    private sealed partial class InterfaceReader
    {
        // An optimized FB can keep a communication-area StdO on the member
        // while its actual storage table identifies only a pointer slot.
        private static void BindOptimizedInOutUdtSlots(XElement root, IReadOnlyDictionary<int, XElement> externals)
        {
            if ((int?)root.Element("Offsets")?.Attribute("SlotPointerCount") is not int count || count <= 0) return;
            var section = root.Elements("Member").SingleOrDefault(s => (string?)s.Attribute("Name") == "InOut");
            if (section?.Element("Offsets") is not { } offsets || offsets.Attribute("stdSize") != null
                || (string?)offsets.Attribute("Flags") != "0x10") return;
            var fields = section.Elements("Member").ToArray();
            var slots = offsets.Elements("o").ToArray();
            if (fields.Length != slots.Length) return;
            for (int i = 0; i < fields.Length; i++)
            {
                if ((int?)slots[i].Attribute("SlotNo") is int slot && slot >= 0 && slot < count
                    && slots[i].Attributes().Count() == 1 && slots.Count(o => (int?)o.Attribute("SlotNo") == slot) == 1
                    && (string?)fields[i].Attribute("RID") is { } rid && rid.StartsWith("0x9100", StringComparison.Ordinal)
                    && IsCompiledInOutReference(fields[i], externals))
                    fields[i].SetAttributeValue("ReferenceParameter", true);
            }
        }

        private static void BindCompiledInOutSlots(XElement section, IReadOnlyDictionary<int, XElement> externals)
        {
            var table = section.Element("Offsets")!;
            var fields = section.Elements("Member").ToArray();
            var entries = table.Elements("o").ToArray();
            if (fields.Length == entries.Length && table.Attribute("stdSize") == null
                && (string?)table.Attribute("Flags") == "0x10" && (int?)table.Attribute("SlotPointerCount") == fields.Length)
            {
                for (int slot = 0; slot < fields.Length; slot++)
                {
                    var field = fields[slot];
                    if ((int?)entries[slot].Attribute("SlotNo") != slot || (int?)field.Attribute("SlotNo") != slot
                        || field.Attribute("StdO") != null || field.Attribute("relOff") != null
                        || ((string?)field.Attribute("RID") != "0x0200003F" && !IsCompiledInOutReference(field, externals)))
                        throw new InvalidDataException("InOut 符号引用与编译槽号不符。");
                    field.SetAttributeValue("SymbolicOnly", true);
                    field.SetAttributeValue("ReferenceParameter", true);
                }
                return;
            }
            if (fields.Length != entries.Length || (int?)table.Attribute("stdSize") is not int extent)
                throw new InvalidDataException("InOut 成员与编译偏移表不符。");
            var offsets = entries.Select(entry => (int?)entry.Attribute("o") ?? -1).ToArray();
            int pointers = 0;
            for (int i = 0; i < fields.Length; i++)
            {
                var field = fields[i];
                int start = offsets[i];
                int next = i + 1 == offsets.Length ? extent : offsets[i + 1];
                if (start < 0 || next < start || next > extent)
                    throw new InvalidDataException("InOut 编译偏移超出区段范围。");
                if (field.Attribute("SlotNo") == null)
                {
                    if ((int?)field.Attribute("StdO") != start)
                        throw new InvalidDataException("InOut 直接成员的偏移与编译表不符。");
                    continue;
                }
                if ((int?)field.Attribute("SlotNo") != pointers++ || field.Attribute("StdO") != null
                    || ((int?)field.Attribute("relOff") ?? 0) != start || next - start < 48
                    || !IsCompiledInOutReference(field, externals))
                    throw new InvalidDataException($"InOut 引用 {Required(field, "Name")} 的指针槽与编译表不符。");
                field.SetAttributeValue("StdO", start);
                field.SetAttributeValue("ReferenceParameter", true);
            }
            if (pointers != (int?)table.Attribute("SlotPointerCount"))
                throw new InvalidDataException("InOut 引用数量与编译表不符。");
        }

        private static bool IsCompiledInOutReference(XElement member, IReadOnlyDictionary<int, XElement> externals)
        {
            if ((int?)member.Attribute("SubPartIndex") is not int slot) return false;
            if (!externals.TryGetValue(slot, out var type))
                return (string?)member.Attribute("Type") == "Struct" && member.Elements("Member").Any();
            return !member.HasElements && (string?)type.Attribute("BlockClass") == "UDT"
                && Required(member, "Type") == "\"" + Required(type, "Name") + "\""
                && type.Elements("Usage").Any(usage => (string?)usage.Attribute("Section") == "InOut"
                    && (string?)usage.Attribute("Path") == Required(member, "ID")
                    && (string?)usage.Attribute("Name") == Required(member, "Name"));
        }
    }
}
