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
        private (ObjectId, XElement) VisibleGraphStatics(ObjectId key, List<(uint Kind, ObjectId Id)> owners,
            XElement root, ObjectId[] slots, HashSet<int> used)
        {
            var fb = One(owners, UsedByBlock);
            var program = index.Read(fb);
            if (fb.Type != 0x221001 || Text(program, 72, 40) != "FB"
                || One(Relations(program, 128), CurrentInterface) != key || One(owners, Target) != cpu)
                throw new InvalidDataException("GRAPH 声明没有指向所属 PLC 的当前 FB。");
            var bindings = root.Elements("Externals").Elements("ExternalType").ToArray();
            var members = root.Elements("Member").ToArray();
            if (members.Where(m => (string?)m.Attribute("Type") == "GRAPH_BASE").ToArray() is not [var baseMember]
                || (string?)baseMember.Attribute("Name") != "Base" || (string?)baseMember.Attribute("MFlags") != "11"
                || (string?)baseMember.Attribute("RID") != "0x020400C8"
                || members.Where(m => (string?)m.Attribute("Name") == "Static" && m.Attribute("RID") == null)
                    .ToArray() is not [var section])
                throw new InvalidDataException("GRAPH 基类或静态分区声明不符。");

            // GRAPH_BASE and private implementation instances have stored bindings even
            // though their members are absent from the instance DB in the editor.
            bool v20 = projectVersion == V20.Version;
            void RemoveBinding(int slot, string name, string kind, string version, IEnumerable<XElement> fields)
            {
                var target = slots[slot];
                if (target.Type != Interface || !used.Add(slot)
                    || bindings.Where(b => (int?)b.Attribute("SubPartIndex") == slot).ToArray() is not [var binding]
                    || (string?)binding.Attribute("Name") != name || (string?)binding.Attribute("BlockClass") != kind
                    || binding.Elements("Usage").Any(u => name == "GRAPH_BASE"
                        ? (string?)u.Attribute("Name") != "Base" || (string?)u.Attribute("Section") != "Undef"
                        : u.Attribute("Name") != null)
                    || !binding.Elements("Usage").Select(u => Required(u, "Path")).Order(StringComparer.Ordinal)
                        .SequenceEqual(fields.Select(m => Required(m, "ID")).Order(StringComparer.Ordinal)))
                    throw new InvalidDataException($"GRAPH 内部类型 {name} 的声明与用途不符。");
                var library = index.Read(target);
                string label = Text(library, 44, 6);
                bool pointsToInterface = HasV151TimerVectors(library, label)
                    ? ObjectVector(library, 148).Contains(key)
                    : Relations(library, 76).Contains((0x222610u, key));
                if (v20 && name == "IEC_TIMER" && label == "_BIVE:IEC_TIMER/1.0.8/b68d17d6-3fcc-4468-818a-b36d847990bb")
                {
                    CheckRegisteredType(key, target, library);
                    pointsToInterface = true;
                }
                if (!label.StartsWith($"_BIVE:{name}/{version}/", StringComparison.Ordinal)
                    || One(Relations(library, 72), 0x1200c).Type != 0x221608
                    || !pointsToInterface)
                    throw new InvalidDataException($"GRAPH 内部类型 {name} 与库接口不符。");
                binding.Remove();
            }

            RemoveBinding(Slot(baseMember, slots), "GRAPH_BASE", "FB", v20 ? "1.0.2" : "1.0.1", [baseMember]);
            baseMember.Remove();
            var staticKey = slots[Slot(section, slots)];
            if (staticKey.Type != Part)
                throw new InvalidDataException("GRAPH 静态分区缺少成员分片。");
            var data = Payload(index.Read(staticKey), false);
            if (data?.Name != "Member")
                throw new InvalidDataException("GRAPH 静态分区的成员分片无效。");
            var hidden = data.Elements("Member").Where(m => (string?)m.Attribute("MFlags") == "4176").ToArray();
            if (hidden.Any(m => (string?)m.Attribute("Accessibility") != "Private"
                && !((string?)m.Attribute("Name") == "HMI_INFO" && (string?)m.Attribute("RID") == "0x02010035")))
                throw new NotSupportedException("尚未核验该 GRAPH 内部成员的可见性。");
            foreach (var group in hidden.Where(m => m.Attribute("SubPartIndex") != null).GroupBy(m => Slot(m, slots)))
            {
                var type = Required(group.First(), "Type");
                var (kind, version) = type switch
                {
                    "G7_IfParPlus_V2" when optimizedS71500V151 || v20 => ("UDT", "1.0.1"),
                    "Program_Alarm" when optimizedS71500V151 => ("FB", "1.0.9"),
                    "Program_Alarm" when v20 => ("FB", "1.0.10"),
                    "IEC_TIMER" when v20 => ("UDT", "1.0.8"),
                    "G7_IfParPlus_V6" => ("UDT", "1.0.1"),
                    "Diag_Alarm" => ("FB", "1.0.6"),
                    "IEC_TIMER" => ("UDT", optimizedS71500V151 || s71500V16 ? "1.0.6" : "1.0.7"),
                    _ => throw new NotSupportedException($"尚未核验 GRAPH 内部类型 {type}。")
                };
                if (group.Any(m => Required(m, "Type") != type))
                    throw new InvalidDataException("GRAPH 内部成员的类型与分片不符。");
                RemoveBinding(group.Key, type, kind, version, group);
            }
            foreach (var member in hidden) member.Remove();
            return (staticKey, data);
        }

        private (ObjectId, XElement) VisibleClassicGraphStatics(ObjectId key, List<(uint Kind, ObjectId Id)> owners,
            XElement root, ObjectId[] slots, HashSet<int> used)
        {
            var fb = One(owners, UsedByBlock);
            var program = index.Read(fb);
            if (fb.Type != 0x221001 || Text(program, 72, 40) != "FB" || One(owners, Target) != cpu
                || One(Relations(program, 128), CurrentInterface) != key
                || (string?)root.Element("Offsets")?.Attribute("Flags") != "0x417")
                throw new InvalidDataException("经典 GRAPH 声明没有指向所属 PLC 的当前标准 FB 接口。");
            var section = root.Elements("Member").Single(m => (string?)m.Attribute("Name") == "Static");
            var staticKey = slots[Slot(section, slots)];
            if (staticKey.Type != Part) throw new InvalidDataException("经典 GRAPH 静态分区缺少成员分片。");
            var data = Payload(index.Read(staticKey), false);
            if (data?.Name != "Member" || (string?)data.Element("Offsets")?.Attribute("Flags") != "0x417")
                throw new InvalidDataException("经典 GRAPH 静态分区缺少标准布局。");

            // The classic declaration stores the reserved work areas with flag 16.
            // Their two shared library references carry an unnamed usage, unlike the real steps and transitions.
            var fields = data.Elements("Member").ToArray();
            if (fields.Any(m => (int?)m.Attribute("MFlags") is not (16 or 20)))
                throw new NotSupportedException("尚未核验经典 GRAPH 静态成员的可见性。");
            foreach (var hidden in fields.Where(m => (int?)m.Attribute("MFlags") == 16))
            {
                if (hidden.Attribute("SubPartIndex") != null)
                {
                    int slot = Slot(hidden, slots);
                    var target = slots[slot];
                    string id = Required(hidden, "ID");
                    if (target.Type == Interface)
                    {
                        var binding = root.Elements("Externals").Elements("ExternalType").Single(e => Slot(e, slots) == slot);
                        if (Required(binding, "Name") != Required(hidden, "Type")
                            || binding.Elements("Usage").Count(u => (string?)u.Attribute("Path") == id && u.Attribute("Name") == null) != 1)
                            throw new InvalidDataException("经典 GRAPH 保留区的外部类型用途不符。");
                    }
                    else if (target.Type != Part || !used.Add(slot)
                        || !Relations(index.Read(target), 68).Contains((0x222610u, key))
                        || (string?)Payload(index.Read(target), false)?.Attribute("ParentId") != id)
                        throw new InvalidDataException("经典 GRAPH 保留区的成员分片归属不符。");
                }
                hidden.Remove();
            }
            return (staticKey, data);
        }

        // These two unnamed uses are implementation instances omitted by the V21 DB editor.
    }
}
