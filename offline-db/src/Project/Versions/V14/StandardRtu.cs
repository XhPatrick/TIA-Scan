using System.Xml.Linq;
using static Ss.OfflineDb.NativeIndex;

namespace Ss.OfflineDb;

internal static partial class NativeProject
{
    private sealed partial class InterfaceReader
    {
        private const string V14RtuMaster = "_BIVE:Modbus_Master_FB_641_S71200/2.4.4/01b31c4e-88cb-4a63-a43a-6a7cbd97ab25";
        private const string V14RtuSlave = "_BIVE:Modbus_Slave_FB_642_S71200/3.0.13/57a84ac8-da50-4e74-a1db-72f63757c09b";

        private void RemoveV14RtuViews(ObjectId key, XElement root, ObjectId[] slots, HashSet<int> used)
        {
            if (root.Elements("Member").Where(m => (string?)m.Attribute("Name") == "Static").ToArray() is not [var section])
                throw new InvalidDataException("Modbus RTU 缺少唯一静态分区。");
            var fields = section.Elements("Member").ToArray();
            var entries = section.Element("Offsets")?.Elements("o").ToArray() ?? [];
            var bindings = root.Elements("Externals").Elements("ExternalType").ToDictionary(b => Slot(b, slots));
            var overlays = fields.Where(m => m.Attribute("AtMemberID") != null).ToArray();
            if (entries.Length != fields.Length || fields.Length != (int?)section.Attribute("n")
                || overlays.Length != (int?)section.Attribute("ATMember") || overlays.Length is not (9 or 10))
                throw new InvalidDataException("Modbus RTU 的静态成员或 AT 视图计数不符。");
            foreach (var view in overlays)
            {
                if (fields.Where(m => (string?)m.Attribute("ID") == Required(view, "AtMemberID")).ToArray() is not [var buffer])
                    throw new InvalidDataException("Modbus RTU 的 AT 视图未指向唯一缓冲区。");
                int slot = Slot(view, slots);
                var target = slots[slot];
                var library = index.Read(target);
                string type = Required(view, "Type");
                if (target.Type != Interface || !used.Add(slot) || !bindings.TryGetValue(slot, out var binding)
                    || (string?)view.Attribute("Accessibility") != "Private" || (string?)view.Attribute("Remanence") != "Classic"
                    || !type.StartsWith("P2P_MB_FC", StringComparison.Ordinal) || type != Required(binding, "Name")
                    || type != TypeName(Text(library, 44, 6)) || One(Relations(library, 72), 0x1200c).Type != 0x221608
                    || !Relations(library, 76).Contains((0x222610u, key))
                    || binding.Elements("Usage").ToArray() is not [var use] || Required(use, "Path") != Required(view, "ID")
                    || Required(use, "Name") != Required(view, "Name") || Required(view, "StdO") != Required(buffer, "StdO")
                    || Required(buffer, "RID") != "0x02010002" || (Required(buffer, "Name"), Required(buffer, "Type")) is not
                        (("INTERNAL_CDATA", "Array[1..257] of Byte") or ("TEMP_DATA", "Array[0..255] of Byte"))
                    || Required(entries[Array.IndexOf(fields, view)], "o") != Required(entries[Array.IndexOf(fields, buffer)], "o"))
                    throw new InvalidDataException("Modbus RTU 的 AT 视图与字节缓冲区不符。");
                entries[Array.IndexOf(fields, view)].Remove();
                binding.Remove();
                view.Remove();
            }
            section.SetAttributeValue("n", fields.Length - overlays.Length);
            if (bindings.Values.Where(b => (string?)b.Attribute("Name") == "VAREF").ToArray() is not [var dynamicReference])
                throw new InvalidDataException("Modbus RTU 缺少唯一的动态 VAREF 引用。");
            int reference = Slot(dynamicReference, slots);
            var declaration = index.Read(slots[reference]);
            if (!used.Add(reference) || slots[reference].Type != Interface
                || !V14SerialTypes.ContainsKey(Text(declaration, 44, 6)) || TypeName(Text(declaration, 44, 6)) != "VAREF"
                || One(Relations(declaration, 72), 0x1200c).Type != 0x221608 || !Relations(declaration, 76).Contains((0x222610u, key))
                || !dynamicReference.Elements("Usage").Select(u => (Required(u, "Name"), Required(u, "Section")))
                    .SequenceEqual([("mySrcVAREF", "Dynamic"), ("myDstVAREF", "Dynamic")]))
                throw new InvalidDataException("Modbus RTU 的动态 VAREF 引用不符。");
            dynamicReference.Remove();
        }
    }
}
