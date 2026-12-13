using System.Xml.Linq;
using static Ss.OfflineDb.NativeIndex;

namespace Ss.OfflineDb;

internal static partial class NativeProject
{
    private sealed partial class InterfaceReader
    {
        private static void CheckP2pParameters(XElement root)
        {
            var groups = root.Elements("Member").Where(m => m.Attribute("RID") == null).ToArray();
            if (groups.Length == 0) return;
            if (!groups.Select(m => Required(m, "Name")).SequenceEqual(["Input", "Output", "InOut", "Static", "Temp", "Constant"])
                || groups.SelectMany(m => m.Elements("Member")).Any(m =>
                    m.Attribute("Accessibility") != null || m.Attribute("AtMemberID") != null || (((int?)m.Attribute("MFlags") ?? 0) & 4) == 0))
                throw new InvalidDataException("串行库接口的成员分区或可见性不符。");
            var pointers = groups.SelectMany(g => g.Elements("Member").Where(m =>
                Required(g, "Name") == "InOut" || (string?)m.Attribute("RID") == "0x0200003F")).ToArray();
            if (pointers.Length != ((int?)root.Element("Offsets")?.Attribute("SlotPointerCount") ?? 0) || pointers.Length > 1)
                throw new InvalidDataException("串行库接口的指针数量不符。");
            if (pointers is not [var member]) return;
            var section = member.Parent!;
            if (section.Element("Offsets")?.Elements("o").ElementAtOrDefault(member.ElementsBeforeSelf("Member").Count()) is not { } entry
                || entry.Attributes().Count() != 1 || (int?)entry.Attribute("SlotNo") != 0)
                throw new InvalidDataException("串行库接口的编译指针槽不符。");
            if (Required(section, "Name") == "InOut" && (Required(member, "Name"), Required(member, "Type")) is
                (("MB_DB", "P2P_MB_BASE") or ("USS_DB", "P2P_USS_BASE")))
                member.SetAttributeValue("ReferenceParameter", true);
            else if (Required(section, "Name") == "Input" && Required(member, "Type") == "Variant"
                && (int?)member.Attribute("SlotNo") == 0 && member.Attribute("StdO") == null)
                member.SetAttributeValue("SymbolicVariant", true);
            else
                throw new InvalidDataException("串行库接口的引用参数不符。");
        }

        // The parent carries two distinct layouts. StdO is the DB bit offset.
        // The communication table advances by the full TComSize of each FB.
        private void CheckRtuLayout(XElement root, ObjectId[] slots, IReadOnlyDictionary<int, XElement> externals)
        {
            var layout = root.Element("Offsets");
            if ((int?)layout?.Attribute("stdSize") is not int extent || (int?)layout.Attribute("SlotPointerCount") != 1
                || !root.Elements("Member").Select(m => Required(m, "Name")).SequenceEqual(["Input", "Output", "InOut", "Static", "Temp", "Constant"]))
                throw new InvalidDataException("Modbus RTU 的标准尺寸或分区不符。");
            int delta = 0;
            var nested = new List<string>();
            foreach (var section in root.Elements("Member").Take(4))
            {
                var fields = section.Elements("Member").ToArray();
                var entries = section.Element("Offsets")?.Elements("o").ToArray() ?? [];
                if (fields.Length != entries.Length || (int?)section.Attribute("StdO") != 0)
                    throw new InvalidDataException("Modbus RTU 的分区起点或成员数不符。");
                for (int i = 0; i < fields.Length; i++)
                {
                    var field = fields[i];
                    string name = Required(field, "Name");
                    if (Required(section, "Name") == "InOut")
                    {
                        if (fields.Length != 1 || name is not ("DATA_PTR" or "MB_HOLD_REG") || Required(field, "RID") != "0x0200003F"
                            || field.Attribute("StdO") != null || (int?)field.Attribute("SlotNo") != 0
                            || entries[i].Attributes().Count() != 1 || (int?)entries[i].Attribute("SlotNo") != 0)
                            throw new InvalidDataException("Modbus RTU 的 InOut 引用与指针槽不符。");
                        field.SetAttributeValue("SymbolicOnly", true);
                        field.SetAttributeValue("ReferenceParameter", true);
                        continue;
                    }
                    if ((int?)field.Attribute("StdO") is not int start || start < 0 || start >= extent
                        || (int?)entries[i].Attribute("o") != start + delta || (int?)field.Attribute("MFlags") is not (7 or 262151)
                        || field.Attribute("Accessibility") != null)
                        throw new InvalidDataException($"Modbus RTU 成员 {name} 的标准位置与通信表不符。");
                    if ((int?)field.Attribute("SubPartIndex") is not int slot || !externals.TryGetValue(slot, out var binding))
                        continue;
                    bool fb = projectVersion == V20.Version
                        ? (string?)binding.Attribute("BlockClass") == "FB"
                        : (string?)binding.Attribute("IsMultiFB") == "1";
                    if (!fb) continue;
                    var child = parts[slots[slot].ToString()].Element("Offsets");
                    int size = (int?)child?.Attribute("stdSize") ?? 0;
                    if ((int?)child?.Attribute("TComSize") is not int span || span < size || start + size > extent
                        || binding.Elements("Usage").ToArray() is not [var usage] || (int?)usage.Attribute("claStart") != start)
                        throw new InvalidDataException($"Modbus RTU 的嵌套块 {name} 缺少可核验的标准范围。");
                    nested.Add(Required(binding, "LibraryType"));
                    delta += span - size;
                    if (size == 0) field.SetAttributeValue("SymbolicOnly", true);
                }
            }
            if ((int?)layout.Attribute("TComSize") != extent + delta || nested.ToArray() is not
                    (["Send_P2P", "Receive_P2P"] or ["Send_P2P", "Receive_P2P", "Receive_Reset"]))
                throw new InvalidDataException("Modbus RTU 的标准区与通信区总尺寸不符。");
        }

        private static void BindRtuStorage(XElement root, string library)
        {
            if (!root.Elements("Member").Any(m => m.Attribute("RID") == null)) return;
            if (library is "WRREC" or "RDREC" or "Receive_Reset_FB_617_S71200")
            {
                if (root.Element("Offsets")?.Attribute("stdSize") != null)
                    throw new InvalidDataException($"Modbus RTU 的 {library} 出现未核验的标准区。");
                root.SetAttributeValue("SymbolicStorage", true);
                return;
            }
            // Only the Classic buffer of each transfer FB has standard storage.
            var fields = root.Elements("Member").Elements("Member").ToArray();
            if ((int?)root.Element("Offsets")?.Attribute("stdSize") != 8224
                || fields.Where(f => (string?)f.Attribute("Remanence") == "Classic").ToArray() is not [var buffer]
                || Required(buffer, "RID") != "0x02010002" || (int?)buffer.Attribute("StdO") != 0
                || (library, Required(buffer, "Name"), Required(buffer, "Type")) is not
                    (("Send_P2P_FB_613_S71200", "SendBuffer", "Array[0..1026] of Byte")
                    or ("Receive_P2P_FB_614_S71200", "ReceiveBuffer", "Array[0..1027] of Byte")))
                throw new InvalidDataException($"Modbus RTU 的 {library} 缓冲区布局不符。");
            foreach (var field in fields)
                if (field != buffer) field.SetAttributeValue("SymbolicOnly", true);
        }
    }
}
