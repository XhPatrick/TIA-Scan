using System.Xml.Linq;
using static Ss.OfflineDb.NativeIndex;

namespace Ss.OfflineDb;

internal static partial class NativeProject
{
    private sealed partial class InterfaceReader
    {
        private void RemoveV20RtuViews(XElement root, ObjectId[] slots, IReadOnlyDictionary<int, XElement> bindings)
        {
            var section = RequiredSection(root, "Static");
            var fields = section.Elements("Member").ToArray();
            var entries = section.Element("Offsets")?.Elements("o").ToArray() ?? [];
            var overlays = fields.Where(m => m.Attribute("AtMemberID") != null).ToArray();
            if ((int?)root.Element("Offsets")?.Attribute("stdSize") != 19152
                || (int?)section.Attribute("ATMember") != 13 || overlays.Length != 13
                || (int?)section.Attribute("n") != fields.Length || entries.Length != fields.Length
                || !bindings.TryGetValue(23, out var dynamic) || Required(dynamic, "Name") != "VAREF"
                || !dynamic.Elements("Usage").Select(u => (Required(u, "Name"), Required(u, "Section")))
                    .SequenceEqual([("MB_DATA_PTR_VAREF", "Dynamic"), ("MB_DATA_PTR_VAREF_original", "Dynamic"), ("mySrcVAREF", "Dynamic")]))
                throw new InvalidDataException("Modbus_Master 的 AT 视图数、动态参数或标准区尺寸不符。");

            // The thirteen private AT views share just two public values, a
            // byte and a byte array. Both layouts must agree on each alias.
            foreach (var view in overlays)
            {
                string target = Required(view, "AtMemberID");
                if (fields.Where(m => Required(m, "ID") == target).ToArray() is not [var original])
                    throw new InvalidDataException($"Modbus_Master 的 AT 视图找不到唯一的基础成员 {target}。");
                int position = Array.IndexOf(fields, view);
                if ((string?)view.Attribute("Accessibility") != "Private" || (string?)view.Attribute("Remanence") != "Classic"
                    || view.Attribute("StdO")?.Value != Required(original, "StdO")
                    || Required(entries[position], "o") != Required(entries[Array.IndexOf(fields, original)], "o"))
                    throw new InvalidDataException("Modbus_Master 的私有 AT 视图与基础成员偏移不符。");
                if (view.Attribute("SubPartIndex") == null)
                {
                    if ((Required(original, "Name"), Required(original, "RID"), Required(view, "Name"), Required(view, "RID"))
                        != ("y_FCode", "0x02000002", "FCode_usint", "0x02000034"))
                        throw new InvalidDataException("Modbus_Master 的功能码视图不符。");
                }
                else
                {
                    int slot = Slot(view, slots);
                    if ((Required(original, "Name"), Required(original, "Type"), Required(original, "RID"))
                        != ("INTERNAL_CDATA", "Array[1..257] of Byte", "0x02010002"))
                        throw new InvalidDataException("Modbus_Master 的报文缓冲区不符。");
                    if (slot is 20 or 21)
                    {
                        if (slots[slot] != default || (int?)view.Element("Offsets")?.Attribute("stdSize") != 64
                            || view.Elements("Member").Count() != (int?)view.Attribute("n")
                            || (Required(view, "Name"), Required(view, "RID"), slot) is not
                                (("MB_Header", "0x93010000", 20) or ("FC11", "0x93020000", 21)))
                            throw new InvalidDataException("Modbus_Master 的内嵌报文视图不符。");
                    }
                    else if (slot is < 10 or > 19 || !bindings.TryGetValue(slot, out var binding)
                        || !Required(binding, "Name").StartsWith("P2P_MB_FC", StringComparison.Ordinal)
                        || (int?)parts[slots[slot].ToString()].Element("Offsets")?.Attribute("stdSize") is not (> 0 and <= 2056)
                        || !BindLibraryMember(view, Required(view, "Name"), Required(view, "ID"), binding))
                        throw new InvalidDataException("Modbus_Master 的报文视图与子库不符。");
                }
                entries[position].Remove();
                view.Remove();
            }
            section.SetAttributeValue("n", fields.Length - overlays.Length);
        }
    }
}
