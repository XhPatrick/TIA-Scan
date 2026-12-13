using System.Buffers.Binary;
using System.Text;
using System.Xml.Linq;
using static Ss.OfflineDb.NativeIndex;

namespace Ss.OfflineDb;

internal static partial class NativeProject
{
    private sealed partial class InterfaceReader
    {
        // An edit can change the order of packed bits without replacing the
        // compiled field dictionary. Keep the current name, never reuse an
        // older bit or assign the same address to its new occupant.
        private void CheckV16ScalarAddresses(ObjectId db, XElement root)
        {
            if (Text(index.Read(cpu), 64, 38) != "S71200.CPU"
                || (string?)root.Element("Offsets")?.Attribute("Flags") is not ("0x10" or "0x13"))
                return;
            var members = root.Elements("Member").ToArray();
            if (members.Length == 0 || members.Any(m => m.Attribute("LID") == null || m.Attribute("AtMemberID") != null
                || (string?)m.Attribute("RID") is not ("0x02000001" or "0x02000005"))) return;
            var links = Relations(index.Read(db), 132);
            if (!links.Any(r => r.Kind == 0x2204e && r.Id.Type == 0x221011)) return;
            var compiled = index.Read(One(links, 0x2204e));
            if ((compiled[26], compiled[27]) != (9, 3)) return;
            var owners = Relations(compiled, 72);
            if (One(owners, 0x2204b) != db || One(owners, Target) != cpu
                || One(owners, 0x1200c) != One(links, 0x1200c)
                || CompiledTypeTable(compiled, 0) is not { } type || CompiledFieldSections(type) is not { } table
                || U32(table.Fields, 0) != 0x80000002 || (table.Fields.Length - 4) % 16 != 0)
                throw new InvalidDataException("标准 DB 与本次保存的编译字段表不符。");

            var confirmed = new HashSet<(uint Id, string Name, string Rid, int Bit)>();
            int pos = 0;
            var utf8 = new UTF8Encoding(false, true);
            for (int row = 4; row < table.Fields.Length; row += 16)
            {
                var field = Slice(table.Fields, row, 16);
                int length = Slice(table.Names, pos++, 1)[0];
                string name = utf8.GetString(Slice(table.Names, pos, length));
                pos += length;
                string? rid = field[8] switch { 1 => "0x02000001", 5 => "0x02000005", _ => null };
                int bit = (field[11] >> 4) & 7;
                if (Slice(table.Names, pos++, 1)[0] != 0 || rid == null || field[9] != 0x8a || field[10] != 0xc0
                    || (field[8] == 5 && bit != 0))
                    throw new InvalidDataException($"标准 DB 的编译字段 {name} 不符合标量布局。");
                int offset = 8 * BinaryPrimitives.ReadUInt16LittleEndian(field[14..]) + bit;
                confirmed.Add((U32(field, 0), name, rid, offset));
            }
            if (pos != table.Names.Length)
                throw new InvalidDataException("标准 DB 的编译字段与名称数量不一致。");
            foreach (var member in members)
                if ((int?)member.Attribute("StdO") is not int offset
                    || !confirmed.Contains(((uint)member.Attribute("LID")!, Required(member, "Name"),
                                            Required(member, "RID"), offset)))
                    member.SetAttributeValue("SymbolicOnly", true);
        }
    }
}
