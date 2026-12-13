using System.Buffers.Binary;
using System.Xml.Linq;
using static Ss.OfflineDb.NativeIndex;

namespace Ss.OfflineDb;

internal static partial class NativeProject
{
    private sealed partial class InterfaceReader
    {
        internal bool IsEmptyClassicInstance(ObjectId db, ObjectId fb, XElement root)
        {
            // The six empty section headers have no stdSize. The MC7 instance
            // descriptor independently confirms both the FB and zero data bytes.
            if (root.Attribute("RIdSlots") != null || root.Element("Offsets") is not { } offsets
                || offsets.HasElements || offsets.Attributes().Count() != 2
                || (string?)offsets.Attribute("Flags") != "0x10" || (string?)offsets.Attribute("CRC") != "0x1BB06EAC"
                || root.Elements().Count() != 7
                || !root.Elements("Member").Select(m => (string?)m.Attribute("Name"))
                    .SequenceEqual(["Input", "Output", "InOut", "Static", "Temp", "Constant"])
                || root.Elements("Member").Where((m, i) => m.HasElements || m.Attributes().Count() != 4
                    || (int?)m.Attribute("SubPartIndex") != i || (int?)m.Attribute("StdO") != 0).Any())
                return false;
            var program = index.Read(fb);
            var links = Relations(program, 128);
            var declaration = One(links, CurrentInterface);
            if (Text(program, 72, 40) != "FB" || One(links, Target) != cpu
                || Relations(index.Read(declaration), 76).Any(r => r.Kind == UsedParts)
                || index.PartsReferencing(declaration).Any()) return false;

            var block = index.Read(db);
            var dbLinks = Relations(block, 132);
            var binary = One(dbLinks, 0x2204e);
            if (binary.Type != 0x22100b) return false;
            var compiled = index.Read(binary);
            var owners = Relations(compiled, 68);
            var data = Segment(compiled, 48);
            return One(owners, 0x2204b) == db && One(owners, Target) == cpu
                && One(owners, 0x1200c) == One(dbLinks, 0x1200c)
                && data.Length == 127 && data[16] == 111 && data[17] == 0 && U32(data, 18) == 86
                && BinaryPrimitives.ReadUInt16LittleEndian(data[45..]) == U32(Segment(block, 108), 33)
                && U32(data, 53) == 0 && U32(data, 57) == 8 && data[^8] == 0x0a
                && BinaryPrimitives.ReadUInt16LittleEndian(data[^7..]) == U32(Segment(program, 104), 33)
                && U32(data, data.Length - 5) == 0 && data[^1] == 0x20;
        }

        private void CheckEmptySafetyDb(ObjectId db, ObjectId declaration)
        {
            var links = Relations(index.Read(db), 132);
            var compiled = One(links, 0x2204e);
            if (compiled.Type != 0x221011 || index.PartsReferencing(declaration).Any())
                throw new InvalidDataException($"空安全 DB {db} 的编译对象或分区与声明不符。");
            var owners = Relations(index.Read(compiled), 72);
            if (One(owners, 0x2204b) != db || One(owners, Target) != cpu || One(owners, 0x1200c) != One(links, 0x1200c))
                throw new InvalidDataException($"空安全 DB {db} 与当前编译对象不匹配。");
        }

        private bool IsDeclaredEmptyStruct(XElement member, byte[] part, int slot, string label)
        {
            if (optimizedV20Family != "S71500.CPU" || (string?)member.Attribute("RID") != "0x92020000"
                || member.HasElements || member.Parent?.Name != "Root")
                return false;
            var payload = Segment(part, 60);
            if (payload.Length != 89 || payload[9] != 30 || U32(payload, 16) != 68
                || payload[68] != 21 || U32(payload, 70) != 0)
                return false;
            // A missing XML packet alone is not evidence of an empty structure.
            // Resolve the editor diagnostic against its exact root member and slot.
            var key = One(Relations(part, 68), 0x222610);
            if (key.Type != Interface || !visiting.Contains(key)) return false;
            var declaration = index.Read(key);
            var owners = Relations(declaration, 72);
            var db = One(owners, UsedByBlock);
            if (db.Type != Db || One(owners, Target) != cpu || One(Relations(part, 64), Target) != cpu
                || One(Relations(index.Read(db), 132), CurrentInterface) != key
                || !label.Equals($"BI:Struct{slot}:{Text(declaration, 44, 6)[5..]}#", StringComparison.Ordinal))
                return false;
            var diagnostics = Segment(declaration, 68);
            int pos = checked((int)U32(diagnostics, 16));
            int length = Slice(diagnostics, pos, 1)[0];
            if (length is < 25 or >= 128) return false;
            var errors = ReadPagedXml(Slice(diagnostics, pos + 1, length - 1));
            return errors.Name == "Messages" && errors.Elements().ToArray() is [var msg]
                && msg.Name == "Msg" && (string?)msg.Attribute("ID") == "MsgTypeContainerEmpty"
                && (string?)msg.Attribute("Column") == "Type" && (string?)msg.Attribute("Path") == Required(member, "ID");
        }
    }
}
