using System.Text;
using System.Xml.Linq;
using static Ss.OfflineDb.NativeIndex;

namespace Ss.OfflineDb;

internal static partial class NativeProject
{
    private sealed partial class InterfaceReader
    {
        // An optimized user FB can have only two stored sections. Its compiled
        // operand table must enumerate every field in those two parts, in order.
        private bool IsV20OptimizedIoFb(ObjectId key, List<(uint Kind, ObjectId Id)> owners, XElement root, ObjectId[] slots)
        {
            if (projectVersion != V20.Version || !optimized || slots is not [{ Type: Part }, { Type: Part }]
                || (string?)root.Attribute("RIdSlots") != "0" || root.Element("Offsets") is not { } layout
                || (string?)layout.Attribute("Flags") != "0x497" || layout.Attribute("stdSize") != null
                || layout.Element("ParamSize")?.Attribute("volSize") == null || root.Element("Externals") != null
                || Text(index.Read(cpu), 64, 38) != "S71500.CPU"
                || !root.Elements("Member").Select(s => (string?)s.Attribute("Name"))
                    .SequenceEqual(["Input", "Output", "InOut", "Static", "Temp", "Constant"])
                || !owners.Any(r => r.Kind == UsedByBlock && r.Id.Type == 0x221001))
                return false;
            var fb = One(owners, UsedByBlock);
            var program = index.Read(fb);
            var fbLinks = Relations(program, 128);
            string[] sections = ["Input", "Output", "InOut", "Static", "Temp", "Constant"];
            var headers = root.Elements("Member").ToArray();
            if (!owners.Contains((Target, cpu)) || One(fbLinks, Target) != cpu || One(fbLinks, Owner) != cpu
                || One(fbLinks, CurrentInterface) != key
                || Text(program, 72, 40) != "FB" || !index.PartsReferencing(key).ToHashSet().SetEquals(slots)
                || headers.Length != sections.Length || headers.Where((s, i) => Required(s, "Name") != sections[i]
                    || (int?)s.Attribute("SubPartIndex") != i || (int?)s.Attribute("StdO") != 0 || s.HasElements
                    || s.Attribute("RID") != null || s.Attribute("Type") != null || ((int?)s.Attribute("n") ?? 0) != 0).Any())
                throw new InvalidDataException($"优化 FB {key} 的所属 PLC、分区或尾部空声明不符。");

            var compiled = One(fbLinks, 0x2204e);
            if (compiled.Type != 0x221010) throw new InvalidDataException($"优化 FB {key} 缺少编译字典。");
            var record = index.Read(compiled);
            var back = Relations(record, 76);
            if (One(back, 0x2204b) != fb || One(back, Target) != cpu || (record[26], record[27]) != (10, 4)
                || FbTypeTable(record, 0) is not { } type || FbFieldSections(type) is not { } table
                || U32(table.Fields, 0) != 0x80000004)
                throw new InvalidDataException($"优化 FB {key} 与当前编译字典的归属或格式不符。");
            int row = 4, pos = 0;
            var utf8 = new UTF8Encoding(false, true);
            for (int i = 0; i < slots.Length; i++)
            {
                var part = index.Read(slots[i]);
                var partOwners = Relations(part, 64);
                string label = Text(part, 44, 6);
                if (!partOwners.Contains((Target, cpu)) || One(partOwners, 0x1200c) != One(owners, 0x1200c)
                    || !Relations(part, 68).Contains((0x222610u, key))
                    || !label.StartsWith($"BI:{sections[i]}Section:{Text(program, 72, 30)}/", StringComparison.Ordinal)
                    || Payload(part, false) is not { Name.LocalName: "Member" } section)
                    throw new InvalidDataException($"优化 FB {key} 的 {sections[i]} 分片未绑定当前声明。");
                foreach (var field in section.Elements("Member"))
                {
                    int length = Slice(table.Names, pos++, 1)[0];
                    string name = utf8.GetString(Slice(table.Names, pos, length));
                    pos += length;
                    var data = Slice(table.Fields, row, 16);
                    string? rid = data[8] switch { 0x28 => "0x02000001", 5 => "0x02000005", 8 => "0x02000008", _ => null };
                    if (Slice(table.Names, pos++, 1)[0] != 0 || name != Required(field, "Name")
                        || (uint?)field.Attribute("LID") != U32(data, 0) || rid == null || Required(field, "RID") != rid
                        || data[9] != 0x8a || data[10] != (i == 0 ? 0x90 : 0xa0) || field.Attribute("SubPartIndex") != null)
                        throw new InvalidDataException($"优化 FB {key} 的字段 {name} 与编译操作数不符。");
                    row += 16;
                }
            }
            if (row != table.Fields.Length || pos != table.Names.Length)
                throw new InvalidDataException($"优化 FB {key} 的声明未包含全部编译操作数。");
            root.SetAttributeValue("V20CompactIo", true);
            return true;
        }
    }
}
