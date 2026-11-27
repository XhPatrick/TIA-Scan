using System.Xml.Linq;
using static Ss.OfflineDb.NativeIndex;

namespace Ss.OfflineDb;

internal static partial class NativeProject
{
    private static bool IsV14SubfolderVector(byte[] folder, string version) =>
        version == V14.Version && (folder[26], folder[27]) is ((0x19, 3) or (0x1e, 4))
        && Text(folder, 60, 18) == "ProgramBlocksFolder.Subfolder";
    private sealed partial class InterfaceReader
    {
        private readonly string standardV14Family = !optimized && projectVersion == V14.Version ? Text(index.Read(cpu), 64, 38) : "";

        private readonly bool optimizedS71500V14 = optimized && projectVersion == V14.Version && Text(index.Read(cpu), 64, 38) == "S71500.CPU";

        private readonly bool optimizedS71200V14 = optimized && projectVersion == V14.Version && Text(index.Read(cpu), 64, 38) == "S71200.CPU";

        // RUNTIME retains the six empty section headers but stores only two null section slots.
        private bool IsV14EmptyOptimizedFb(XElement root, ObjectId[] slots) =>
            optimizedS71200V14 && slots is [var input, var output] && input == default && output == default
            && root.Element("Offsets")?.Element("ParamSize") != null && IsEmptyFbDeclaration(root, optimized: true);

        private ObjectId[] ReadV14UdtPartSlots(ObjectId key, byte[] declaration,
            List<(uint Kind, ObjectId Id)> owners, XElement root)
        {
            var owner = One(owners, UsedByBlock);
            var udt = index.Read(owner);
            var udtLinks = Relations(udt, 124);
            if (Text(udt, 80, 41) != "UDT" || One(owners, Target) != cpu
                || One(udtLinks, Target) != cpu || One(udtLinks, CurrentInterface) != key
                || root.Element("Externals") != null)
                throw new InvalidDataException($"无正向分片表的 UDT 接口 {key} 未关联到当前 PLC 类型。");

            var members = root.Elements("Member").ToArray();
            var slots = new ObjectId[members.Length + 1];
            var paths = new Dictionary<int, string>();
            for (int i = 0; i < members.Length; i++)
            {
                var member = members[i];
                uint rid = 0x91010000u + (standardV14Family == "S71500.CPU" ? (uint)i << 16 : 0);
                if ((string?)member.Attribute("RID") != $"0x{rid:X8}" || member.HasElements
                    || !paths.TryAdd(Slot(member, slots), Required(member, "ID")))
                    throw new NotSupportedException($"无正向分片表的 UDT 接口 {key} 含未核验的成员形态。");
            }

            // The current UDT and its structure parts share the registration revision and GUID.
            string registration = Text(declaration, 44, 6);
            int separator = registration.IndexOf('/');
            if (!registration.StartsWith("_BIVE:", StringComparison.Ordinal) || separator < 7)
                throw new InvalidDataException($"UDT 接口 {key} 的登记版本缺失。");
            string revision = registration[separator..] + "#";
            const string prefix = "BI:Struct";
            foreach (var part in index.Objects(Part))
            {
                var data = index.Read(part);
                if (!Relations(data, 68).Contains((0x222610u, key))) continue;
                CheckTarget(Relations(data, 64), true);
                string label = Text(data, 44, 6);
                if (label.StartsWith("BI:Values:", StringComparison.Ordinal) && label.Contains(revision, StringComparison.Ordinal))
                    continue;
                int colon = label.StartsWith(prefix, StringComparison.Ordinal) ? label.IndexOf(':', prefix.Length) : -1;
                if (colon < 0
                    || !label.Contains(revision, StringComparison.Ordinal)
                    || !int.TryParse(label.AsSpan(prefix.Length, colon - prefix.Length), out int slot)
                    || !paths.TryGetValue(slot, out var path) || slots[slot] != default
                    || (string?)Payload(data, false)?.Attribute("ParentId") != path)
                    throw new InvalidDataException($"UDT 接口 {key} 的分片 {part} 与父成员或槽号不符。");
                slots[slot] = part;
            }
            if (paths.Keys.Any(slot => slots[slot] == default))
                throw new InvalidDataException($"UDT 接口 {key} 的结构分片不齐。");
            return slots;
        }

        private void BindV14StandardUdtReference(XElement root, ObjectId[] slots, IReadOnlyDictionary<int, XElement> externals)
        {
            var section = root.Elements("Member").SingleOrDefault(m => m.Attribute("RID") == null
                && (string?)m.Attribute("Name") == "InOut");
            if (section?.Elements("Member").ToArray() is not [var field] || field.HasElements
                || (string?)field.Attribute("RID") is not { } rid || !rid.StartsWith("0x9100", StringComparison.Ordinal)
                || (int?)field.Attribute("SubPartIndex") is not int slot || !externals.TryGetValue(slot, out var binding)
                || !binding.Elements("Usage").Any(u => (string?)u.Attribute("Name") == Required(field, "Name")
                    && (string?)u.Attribute("Path") == Required(field, "ID") && (string?)u.Attribute("Section") == "InOut"))
                return;
            var layout = section.Element("Offsets");
            bool slotMatches = standardV14Family == "S7300.CPU"
                ? (int?)field.Attribute("StdO") == 0 && field.Attribute("SlotNo") == null
                : field.Attribute("StdO") == null && (int?)field.Attribute("SlotNo") == 0
                    && (int?)layout?.Attribute("SlotPointerCount") == 1
                    && layout.Elements("o").Select(o => (int?)o.Attribute("o")).SequenceEqual([0]);
            var udt = slots[slot];
            var native = index.Read(udt);
            var typeOwners = Relations(native, 72);
            if (!slotMatches || (int?)layout?.Attribute("stdSize") != 48 || (string?)layout.Attribute("Flags") != "0x417"
                || One(typeOwners, UsedByBlock).Type != 0x221003 || One(typeOwners, Target) != cpu
                || (string?)parts[udt.ToString()].Element("Offsets")?.Attribute("CRC") != Required(binding, "OffsetCRC"))
                throw new InvalidDataException($"标准 InOut 参数 {Required(field, "Name")} 与编译指针槽或 PLC 类型不符。");
            field.SetAttributeValue("StdO", 0);
            field.SetAttributeValue("ReferenceParameter", true);
        }

        private static readonly Dictionary<string, (string Name, uint Number, string BlockClass)> V14MotionV6 = new(StringComparer.Ordinal)
        {
            ["_BIVE:MC_MoveRelative/6.0.1/37542c6f-54f7-47ee-9c14-4b6eebe86a40"] = ("MC_MoveRelative", 1104, "FB.BMC.MC_MoveRelative.V6"),
            ["_BIVE:MC_MoveVelocity/6.0.3/9662bb5b-1bf0-4b4a-a0ae-0c0ffbdc4d2d"] = ("MC_MoveVelocity", 1105, "FB"),
            ["_BIVE:MC_MoveJog/6.0.3/79dd036b-e40d-4957-a95b-559eb9f88625"] = ("MC_MoveJog", 1103, "FB"),
            ["_BIVE:MC_WriteParam/6.0.1/97d47740-6576-43e0-95dd-4868c3afd25a"] = ("MC_WriteParam", 1117, "FB.BMC.MC_WriteParam.V6"),
            ["_BIVE:MC_ReadParam/6.0.1/7c7354f9-77b6-41dc-ad86-102d8a155861"] = ("MC_ReadParam", 1116, "FB.BMC.MC_ReadParam.V6"),
            ["_BIVE:MC_CommandTable/6.0.1/37c8a817-b2ab-48dc-bff8-2fee11467359"] = ("MC_CommandTable", 1112, "FB.BMC.MC_CommandTable.V6")
        };
    }
}
