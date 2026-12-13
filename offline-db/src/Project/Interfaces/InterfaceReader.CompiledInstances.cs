using System.Buffers.Binary;
using System.Text;
using System.Xml;
using System.Xml.Linq;
using static Ss.OfflineDb.NativeIndex;

namespace Ss.OfflineDb;

internal static partial class NativeProject
{
    private sealed partial class InterfaceReader
    {
        // Split standard/volatile statics have three positions: the fixed DB, the
        // communication image and volatile storage. The named TypeInfo FB operand
        // identifies the first one even when the declaration RID is a local ordinal.
        private void BindCompiledStaticInstances(ObjectId key, ObjectId owner, XElement root, ObjectId[] slots,
            IReadOnlyDictionary<int, XElement> externals)
        {
            var section = root.Elements("Member").SingleOrDefault(m => (string?)m.Attribute("Name") == "Static");
            if ((long?)section?.Attribute("StdO") is not long sectionBase || sectionBase < 0
                || (long?)section.Element("Offsets")?.Attribute("stdSize") is not long sectionSize)
                return;
            var members = section.Elements("Member").ToArray();
            Dictionary<string, (uint Lid, uint Type, uint Byte)>? operands = null;
            foreach (var member in members.Where(m => (bool?)m.Attribute("SymbolicOnly") == true))
            {
                if (!Required(member, "RID").StartsWith("0x9300", StringComparison.OrdinalIgnoreCase)
                    || (int?)member.Attribute("SubPartIndex") is not int slot || !externals.TryGetValue(slot, out var external)
                    || (uint?)external.Attribute("UserFbNumber") is not uint number || number > ushort.MaxValue
                    || (uint?)member.Attribute("LID") is not uint lid
                    || (long?)member.Attribute("StdO") is not long start || start < 0 || start >= sectionSize
                    || (sectionBase + start) % 8 != 0 || !parts.TryGetValue(slots[slot].ToString(), out var child)
                    || (long?)child.Element("Offsets")?.Attribute("stdSize") is not long size || size <= 0)
                    continue;

                // StdO belongs to the standard DB. The section's <o> entries can instead
                // count communication bytes, including a preceding volatile-only FB.
                if (members.Any(s => s.Attribute("StdO") == null)) continue;
                long end = members.Select(m => (long)m.Attribute("StdO")!).Where(pos => pos > start)
                    .Append(sectionSize).Min();
                if (end - start != size || members.Any(s => s != member && (long)s.Attribute("StdO")! == start
                    && !IsVolatileOnlyStatic(s, slots, externals)))
                    continue;
                operands ??= CompiledFbOperands(key, owner);
                if (operands.TryGetValue(Required(member, "Name"), out var op) && op.Lid == lid
                    && op.Type == (0x93000000u | number) && op.Byte == (sectionBase + start) / 8)
                    member.Attribute("SymbolicOnly")!.Remove();
            }
        }

        private bool IsVolatileOnlyStatic(XElement member, ObjectId[] slots, IReadOnlyDictionary<int, XElement> externals)
        {
            return member.Attribute("AtMemberID") == null && (int?)member.Attribute("SubPartIndex") is int slot
                && externals.TryGetValue(slot, out var external) && (string?)external.Attribute("BlockClass") == "FB"
                && parts.TryGetValue(slots[slot].ToString(), out var child) && child.Element("Offsets") is { } offsets
                && offsets.Attribute("stdSize") == null && (long?)offsets.Attribute("volSize") is > 0;
        }

        private void BindCompiledHardwareInputs(ObjectId key, ObjectId owner, XElement root)
        {
            var input = root.Elements("Member").SingleOrDefault(m => (string?)m.Attribute("Name") == "Input");
            if ((long?)input?.Attribute("StdO") is not long sectionBase || sectionBase < 0) return;
            var fields = input.Elements("Member").ToArray();
            var offsets = input.Element("Offsets")?.Elements("o").ToArray();
            if (offsets?.Length != fields.Length) return;
            Dictionary<string, (uint Lid, uint Type, uint Byte)>? operands = null;
            for (int i = 0; i < fields.Length; i++)
            {
                var field = fields[i];
                string? rid = (string?)field.Attribute("RID");
                if (!DbTypes.IsV21HardwareWord((string?)field.Attribute("Type"), rid)
                    || (uint?)field.Attribute("LID") is not uint lid
                    || (long?)field.Attribute("StdO") is not long bit || bit < 0 || (sectionBase + bit) % 8 != 0
                    || (long?)offsets[i].Attribute("o") != bit || field.Attribute("AtMemberID") != null)
                    continue;
                operands ??= CompiledFbOperands(key, owner);
                if (operands.TryGetValue(Required(field, "Name"), out var op) && op.Lid == lid
                    && rid == $"0x{op.Type:X8}" && op.Byte == (sectionBase + bit) / 8)
                    field.SetAttributeValue("StoredHardwareWord", true);
            }
        }

        private Dictionary<string, (uint Lid, uint Type, uint Byte)> CompiledFbOperands(ObjectId key, ObjectId owner, byte subtype = 0,
            Dictionary<string, (uint VolatileByte, uint CommunicationByte)>? volatileStarts = null)
        {
            try
            {
                var links = Relations(index.Read(owner), 128);
                if (One(links, CurrentInterface) != key || One(links, Target) != cpu
                    || One(links, 0x2204e) is not { Type: 0x221010 } compiled)
                    return [];
                var record = index.ReadCompiledFb(compiled, owner, cpu, projectVersion);
                if (record != null && CompiledTypeTable(record, subtype) is { } type)
                    return NamedFbOperands(type, subtype, volatileStarts);
            }
            catch (Exception e) when (e is InvalidDataException or NotSupportedException or FormatException
                or OverflowException or XmlException or EndOfStreamException or DecoderFallbackException)
            {
                // The independently compiled object is optional; unsupported forms keep
                // their existing symbolic result.
            }
            return [];
        }

        private static byte[]? CompiledTypeTable(byte[] record, byte subtype)
        {
            // DB type tables and FB type tables share the packet format.
            bool isDb = U32(record, 4) == 0x221011;
            int field = isDb ? 64 : 72;
            if (U32(record, field) == 0) return null;
            var data = Segment(record, field);
            int start = checked((int)U32(data, 4));
            int at = start, size = 0;
            for (int shift = 0; shift <= 14; shift += 7)
            {
                byte b = Slice(data, at++, 1)[0];
                size |= (b & 127) << shift;
                if (b >= 128) continue;
                if (size < 25 || data.Length - start != size) return null;
                var packet = data[at..];
                if (packet[0] is not (0 or 1)) return null;
                var xml = ReadPagedXml(packet);
                if (xml.Name != "TypeInfoContainer") return null;
                var types = xml.Elements("TypeInfo").Select(t => Convert.FromHexString(t.Value))
                    .Where(t => t.Length > 85 && t[9] == 0xa1 && t[10] == (isDb ? 0x92 : 0x93) && t[11] == subtype).Take(2).ToArray();
                return types is [var type] ? type : null;
            }
            return null;
        }

        private static (byte[] Fields, byte[] Names)? CompiledFieldSections(byte[] type)
        {
            int at = Array.IndexOf(type, (byte)0xab, 85);
            if (at < 0) return null;
            byte[] Section(byte tag)
            {
                if (Slice(type, at++, 1)[0] != tag) throw new InvalidDataException();
                using var result = new MemoryStream();
                while (true)
                {
                    int length = BinaryPrimitives.ReadUInt16BigEndian(Slice(type, at, 2));
                    at += 2;
                    if (length == 0) return result.ToArray();
                    result.Write(Slice(type, at, length));
                    at += length;
                }
            }
            var fields = Section(0xab);
            var names = Section(0xac);
            return at == type.Length - 1 && type[at] == 0xa2 ? (fields, names) : null;
        }

        private static Dictionary<string, (uint, uint, uint)> NamedFbOperands(byte[] type, byte subtype,
            Dictionary<string, (uint VolatileByte, uint CommunicationByte)>? volatileStarts)
        {
            uint header = volatileStarts == null ? 0x80000002u : 0x80000004u;
            if (CompiledFieldSections(type) is not { } table || U32(table.Fields, 0) != header) return [];
            var (fields, names) = table;
            Dictionary<string, (uint, uint, uint)> operands = [];
            var utf8 = new UTF8Encoding(false, true);
            int row = 4;
            for (int pos = 0; pos < names.Length;)
            {
                int count = names[pos++];
                var name = utf8.GetString(Slice(names, pos, count));
                pos += count;
                if (count == 0 || Slice(names, pos++, 1)[0] != 0) return [];
                var shape = Slice(fields, row + 8, 4);
                int width = (shape[1] >> 4) switch
                {
                    1 or 8 => 16, 3 or 10 => 32, 9 => 24, 12 => 44, 13 => 60, 15 => 52, _ => 0
                };
                if (width == 0) return [];
                var field = Slice(fields, row, width);
                if (shape[0] is 0x90 or 0x91 or 0x95 or 0x9b or 0xaa && shape[1] == 0x80 && shape[2] == 0x90 && shape[3] == 8)
                {
                    ushort position = BinaryPrimitives.ReadUInt16LittleEndian(field[12..14]);
                    if (position == BinaryPrimitives.ReadUInt16LittleEndian(field[14..16])
                        && !operands.TryAdd(name, (U32(field, 0), 0x02000000u | shape[0], position))) return [];
                }
                if (width == 52 && shape[0] == 0x11 && shape[2] == 0xc0 && shape[3] == 0
                    && !operands.TryAdd(name, (U32(field, 0), U32(field, 24), U32(field, 16))))
                    return [];
                if (volatileStarts != null && width == 52 && shape is [0x11, 0xfa, 0xc0, 0]
                    && U32(field, 48) >= 8 && !volatileStarts.TryAdd(name, (U32(field, 48) - 8, U32(field, 20))))
                    return [];
                if (volatileStarts != null && width == 16 && shape is [0x05, 0x8a, 0x90, 0])
                {
                    uint area = BinaryPrimitives.ReadUInt16LittleEndian(field[12..14]);
                    uint communication = BinaryPrimitives.ReadUInt16LittleEndian(field[14..16]);
                    if (!volatileStarts.TryAdd(name, (area, communication))
                        || !operands.TryAdd(name, (U32(field, 0), 0x02000005, communication))) return [];
                }
                // Named inline FB structure and the HW_ANY field in its own numbered type table.
                if (width == 44 && subtype == 0 && shape is [0x11, 0xca, 0x90, 8]
                    && U32(field, 16) == U32(field, 20)
                    && !operands.TryAdd(name, (U32(field, 0), U32(field, 24), U32(field, 16)))) return [];
                if (width == 16 && subtype != 0 && shape is [0x90, 0x1a, 0x80, 0]
                    && !operands.TryAdd(name, (U32(field, 0), 0x02000090, BinaryPrimitives.ReadUInt16LittleEndian(field[12..14]))))
                    return [];
                row += width;
            }
            return row == fields.Length ? operands : [];
        }
    }
}
