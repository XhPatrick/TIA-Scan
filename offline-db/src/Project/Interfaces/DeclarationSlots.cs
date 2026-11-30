using System.Xml.Linq;
using static Ss.OfflineDb.NativeIndex;

namespace Ss.OfflineDb;

internal static partial class NativeProject
{
    private sealed partial class InterfaceReader
    {
        private ObjectId[] ReadDeclarationSlots(ObjectId key, byte[] declaration,
            List<(uint Kind, ObjectId Id)> owners, XElement root)
        {
            var owner = One(owners, UsedByBlock);
            bool isUdt = owner.Type == 0x221003;
            var program = index.Read(owner);
            var links = Relations(program, isUdt ? 124 : 128);
            var project = One(owners, 0x1200c);
            var typeRegistry = One(owners, 0x222607);
            if ((isUdt ? Text(program, 80, 41) != "UDT" :
                    Text(program, 72, 40) is not ("FB" or "FB.Safety"))
                || One(links, CurrentInterface) != key || One(links, Target) != cpu || One(owners, Target) != cpu)
                throw new InvalidDataException($"接口 {key} 未关联到当前 PLC 声明。");

            var references = new Dictionary<int, ObjectId>();
            var members = root.Elements("Member").Where(m => m.Attribute("SubPartIndex") != null)
                .ToDictionary(DeclarationSlot);
            var partsByRole = new List<(ObjectId Part, string Role, XElement Payload)>();
            string typeName = TypeName(Text(declaration, 44, 6));
            foreach (var part in index.PartsReferencing(key))
            {
                var data = index.Read(part);
                var partOwners = Relations(data, 64);
                string label = Text(data, 44, 6);
                int separator = label.IndexOf(':', 3);
                if (!label.StartsWith("BI:", StringComparison.Ordinal) || separator < 0
                    || !label.AsSpan(separator + 1).StartsWith(typeName + "/", StringComparison.Ordinal)
                    || One(partOwners, 0x1200c) != project || One(partOwners, 0x222607) != typeRegistry
                    || One(partOwners, Target) != cpu)
                    throw new InvalidDataException($"接口 {key} 的分片 {part} 与所属声明不符。");
                string role = label[3..separator];
                if (role == "Values") continue;
                var payload = Payload(data, false);
                if (payload?.Name != "Member")
                    throw new InvalidDataException($"接口分片 {part} 没有成员声明。");
                partsByRole.Add((part, role, payload));
            }

            var paths = partsByRole.Select(item => item.Payload).Prepend(root).SelectMany(MemberSlotPaths)
                .ToLookup(reference => reference.Slot, reference => reference.Path);
            var expected = members.Keys.Concat(paths.Select(reference => reference.Key)).ToHashSet();
            foreach (var (part, role, payload) in partsByRole)
            {
                int slot = ResolvePartSlot(role, payload, members, paths);
                if (!references.TryAdd(slot, part))
                    throw new InvalidDataException($"接口 {key} 的分片 {part} 重复使用槽位 {slot}。");
            }

            foreach (var external in root.Elements("Externals").Elements("ExternalType"))
            {
                int slot = DeclarationSlot(external);
                expected.Add(slot);
                if (!references.TryAdd(slot, FindExternalDeclaration(external, project, key)))
                    throw new InvalidDataException($"接口 {key} 的外部类型槽号重复。");
            }
            foreach (var (slot, member) in members)
                if (member.Attribute("RID") == null && !member.HasElements && ((int?)member.Attribute("n") ?? 0) == 0
                    && (string?)member.Attribute("StdO") == "0" && !references.ContainsKey(slot))
                    expected.Remove(slot);
            if (!expected.SetEquals(references.Keys))
                throw new InvalidDataException($"接口 {key} 的分片未覆盖已声明的槽位。");
            var slots = new ObjectId[members.Keys.Concat(expected).Max() + 1];
            foreach (var (slot, part) in references) slots[slot] = part;
            return slots;
        }

        private static int DeclarationSlot(XElement member) => byte.TryParse((string?)member.Attribute("SubPartIndex"), out var slot)
            ? slot : throw new InvalidDataException($"接口声明 {Required(member, "Name")} 的槽号无效。");

        private static IEnumerable<(int Slot, string Path)> MemberSlotPaths(XElement payload)
        {
            string? parent = (string?)payload.Attribute("ParentId");
            foreach (var member in payload.Elements("Member").Where(m => m.Attribute("RID") != null && m.Attribute("SubPartIndex") != null))
            {
                string id = Required(member, "ID");
                yield return (DeclarationSlot(member), parent == null ? id : parent + ":" + id);
            }
        }

        private static int ResolvePartSlot(string role, XElement payload, Dictionary<int, XElement> members, ILookup<int, string> paths)
        {
            if (role.EndsWith("Section", StringComparison.Ordinal) && payload.Attribute("ParentId") == null)
            {
                var sections = members.Where(pair => pair.Value.Attribute("RID") == null &&
                    Required(pair.Value, "Name") == role[..^7]).ToArray();
                if (sections is [var section]) return section.Key;
            }
            string prefix = role.StartsWith("Structure", StringComparison.Ordinal) ? "Structure" : "Struct";
            if (role.StartsWith(prefix, StringComparison.Ordinal) && int.TryParse(role.AsSpan(prefix.Length), out int slot)
                && payload.Attribute("ParentId") is { } parent && paths[slot].SequenceEqual([parent.Value]))
                return slot;
            throw new InvalidDataException($"接口分片 {role} 未指向声明中的结构槽。");
        }

        private ObjectId FindExternalDeclaration(XElement external, ObjectId project, ObjectId ownerInterface)
        {
            if (FindV16PidInterface(ownerInterface, external) is { } pid) return pid;
            string name = Required(external, "Name");
            string blockClass = Required(external, "BlockClass");
            uint type = blockClass switch { "UDT" => 0x221003, "FB" => 0x221001, _ => 0u };
            string nativeName = name == "R_TRIG" && blockClass == "FB" && (V19S71500 || standardV21S71500) ? "R_TRIG_1500" : name;
            var matches = index.DeclarationsNamed(nativeName).Where(key =>
            {
                var record = index.Read(key);
                var links = Relations(record, 72);
                if (name == "IEC_TIMER" && blockClass == "UDT" && V16TimerHasUse(record, Text(record, 44, 6), ownerInterface)
                    && links.Any(link => link.Kind == 0x1200c && link.Id.Type == 0x221608))
                    return true;
                if (name == "IEC_TIMER" && blockClass == "UDT"
                    && (projectVersion == V19.Version && Text(record, 44, 6) == V19IecTimer
                        || standardV21S71500 && Text(record, 44, 6) == "_BIVE:IEC_TIMER/1.0.8/b68d17d6-3fcc-4468-818a-b36d847990bb"
                            && Payload(record, true)?.Element("Offsets") is { } offsets
                            && (uint?)offsets.Attribute("stdSize") == 128 && (string?)offsets.Attribute("CRC") == "0x11CEF6A8")
                    && links.Any(link => link.Kind == 0x1200c && link.Id.Type == 0x221608))
                    return true;
                if (projectVersion == V19.Version && nativeName == "R_TRIG_1500" && Text(record, 44, 6) == V19EdgeTrigger
                    && links.Any(link => link.Kind == 0x1200c && link.Id.Type == 0x221608))
                    return true;
                if (standardV21S71500 && nativeName == "R_TRIG_1500" && Text(record, 44, 6) == V21EdgeTrigger
                    && links.Any(link => link.Kind == 0x1200c && link.Id.Type == 0x221608)
                    && Relations(record, 76).Contains((0x222610u, ownerInterface)))
                    return true;
                if (!links.Contains((0x1200cu, project)) || !links.Contains((Target, cpu))) return false;
                var owner = links.Where(r => r.Kind == UsedByBlock && r.Id.Type == type).Select(r => r.Id).ToArray();
                return owner is [var program] && One(Relations(index.Read(program), type == 0x221003 ? 124 : 128), CurrentInterface) == key
                    && (string?)Payload(record, true)?.Element("Offsets")?.Attribute("CRC") == Required(external, "OffsetCRC");
            }).ToArray();
            return matches is [var target] ? target : throw new InvalidDataException($"外部类型 {name} 的编译布局无法唯一确认。");
        }
    }
}
