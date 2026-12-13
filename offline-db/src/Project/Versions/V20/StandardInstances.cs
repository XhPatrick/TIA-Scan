using System.Buffers.Binary;
using System.Globalization;
using System.Text;
using System.Xml.Linq;
using static Ss.OfflineDb.NativeIndex;

namespace Ss.OfflineDb;

internal static partial class NativeProject
{
    private sealed partial class InterfaceReader
    {
        private readonly HashSet<XElement> v20StandardFbBindings = [];
        private readonly HashSet<ObjectId> verifiedV20StandardFbs = [];

        private void VerifyV20InstanceImage(ObjectId db, XElement root)
        {
            var links = Relations(index.Read(db), 132);
            var compiled = One(links, 0x2204e);
            if (compiled.Type != 0x221011) throw new InvalidDataException("V20 实例 DB 缺少当前编译对象。");
            var record = index.Read(compiled);
            var owners = Relations(record, 72);
            if ((record[24], record[26], record[27]) != (0, 9, 3) || One(owners, 0x2204b) != db
                || One(owners, Target) != cpu || One(owners, 0x1200c) != One(links, 0x1200c))
                throw new InvalidDataException("V20 实例 DB 的编译映像归属不符。");

            // The first property contains the initial data for this DB. The property
            // length includes its own variable-length prefix; the image length does not.
            var data = Segment(record, 68);
            int start = checked((int)U32(data, 4)), cursor = start;
            long length = 0;
            for (int shift = 0; shift <= 28; shift += 7)
            {
                byte b = Slice(data, cursor++, 1)[0];
                length |= (long)(b & 127) << shift;
                if (b >= 128) continue;
                var packet = Slice(data, cursor, checked((int)(length - (cursor - start))));
                long imageBytes = U32(packet, 1);
                if (packet[0] != 0 || packet.Length != 24 + imageBytes
                    || 8 * imageBytes != (long?)root.Element("Offsets")?.Attribute("stdSize"))
                    throw new InvalidDataException("V20 实例 DB 的编译映像大小与父 FB 标准区不符。");
                return;
            }
            throw new InvalidDataException("V20 实例 DB 的编译映像长度无效。");
        }

        private void VerifyV20StandardFb(ObjectId key, ObjectId owner, XElement root, IReadOnlyDictionary<int, XElement> externals)
        {
            if (verifiedV20StandardFbs.Contains(key)) return;
            var fb = index.Read(owner);
            var links = Relations(fb, 128);
            if (Slice(Segment(fb, 104), 37, 1)[0] != 0 || Text(fb, 72, 40) != "FB" || One(links, CurrentInterface) != key
                || One(links, Target) != cpu || (long?)root.Element("Offsets")?.Attribute("stdSize") is not > 0
                || index.ReadCompiledFb(One(links, 0x2204e), owner, cpu, projectVersion) is not { } record
                || CompiledTypeTable(record, 0) is not { } type || CompiledFieldSections(type) is not { } table || U32(table.Fields, 0) != 0x80000004)
                throw new NotSupportedException($"V20 标准 FB {key} 缺少已核验的当前编译布局。");

            var slots = Relations(index.Read(key), 76).Where(r => r.Kind == UsedParts).Select(r => r.Id).ToArray();
            int nameAt = 0, fieldAt = 4;
            long occupiedEnd = 0, rootSize = (long)root.Element("Offsets")!.Attribute("stdSize")!;
            int instances = 0;
            foreach (var section in root.Elements("Member").Where(s => s.Elements("Member").Any()))
            {
                string sectionName = Required(section, "Name");
                if (sectionName is "Temp" or "Constant") continue;
                byte area = sectionName switch {
                    "Input" => 0x90, "Output" => 0xa0, "InOut" => 0xb0, "Static" => 0xc0,
                    _ => throw new NotSupportedException($"未知的 V20 标准 FB 分区 {sectionName}。")
                };
                var fields = section.Elements("Member").ToArray();
                var layout = section.Element("Offsets");
                var positions = layout?.Elements("o").ToArray();
                if (positions?.Length != fields.Length || (long?)section.Attribute("StdO") is not long start || start < occupiedEnd
                    || (long?)layout?.Attribute("stdSize") is not long size || size < 0 || size > rootSize - start)
                    throw new InvalidDataException($"V20 标准 FB 的 {sectionName} 与分区边界不符。");
                occupiedEnd = start + size;
                if (sectionName == "InOut")
                {
                    // This descriptor occupies six standard bytes. The compiled FB value
                    // table excludes it; following its run-time target would give a false address.
                    BindStandardInOutSlots(section, m => IsCompiledInOutReference(m, externals));
                    continue;
                }
                long end = 0;
                for (int i = 0; i < fields.Length; i++)
                {
                    var member = fields[i];
                    string name = Required(member, "Name");
                    if ((long?)member.Attribute("StdO") is not long local || local < end || local >= size
                        || (long?)positions![i].Attribute("o") != local || member.Attribute("AtMemberID") != null)
                        throw new InvalidDataException($"V20 标准 FB 成员 {name} 与分区偏移表不符。");
                    long bit = start + local;
                    var nameBytes = Encoding.UTF8.GetBytes(name);
                    if (Slice(table.Names, nameAt, 1)[0] != nameBytes.Length
                        || !Slice(table.Names, nameAt + 1, nameBytes.Length).SequenceEqual(nameBytes)
                        || Slice(table.Names, nameAt + 1 + nameBytes.Length, 1)[0] != 0)
                        throw new InvalidDataException($"V20 标准 FB 成员 {name} 与当前编译名称表不符。");
                    nameAt += nameBytes.Length + 2;
                    var shape = Slice(table.Fields, fieldAt + 8, 4);
                    uint rid = uint.Parse(Required(member, "RID").AsSpan(2), NumberStyles.HexNumber, CultureInfo.InvariantCulture);
                    if (U32(table.Fields, fieldAt) != (uint?)member.Attribute("LID") || shape[2] != area)
                        throw new InvalidDataException($"V20 标准 FB 成员 {name} 与当前编译成员标识不符。");
                    long span;
                    if ((rid >> 16) == 0x0200 && shape[0] == (rid & 0xffff) && shape[1] == 0x8a
                        && DbTypes.FixedScalar(Required(member, "Type"))?.Bits is long bits)
                    {
                        var offsets = Slice(table.Fields, fieldAt + 12, 4);
                        uint pos = BinaryPrimitives.ReadUInt16LittleEndian(offsets);
                        long bitNumber = bit % 8;
                        if (shape[3] != 8 + 17 * bitNumber || (bitNumber != 0 && rid != 0x02000001)
                            || pos != bit / 8 || pos != BinaryPrimitives.ReadUInt16LittleEndian(offsets[2..]))
                            throw new InvalidDataException($"V20 标准 FB 成员 {name} 与当前编译位偏移不符。");
                        span = bits;
                        fieldAt += 16;
                    }
                    else
                    {
                        int slot = Slot(member, slots);
                        if (!externals.TryGetValue(slot, out var binding) || !parts.TryGetValue(slots[slot].ToString(), out var definition)
                            || (long?)definition.Element("Offsets")?.Attribute("stdSize") is not long extent || extent <= 0
                            || Required(binding, "OffsetCRC") != Required(definition.Element("Offsets")!, "CRC")
                            || shape[0] != 0x11 || bit % 8 != 0 || U32(table.Fields, fieldAt + 16) != bit / 8
                            || U32(table.Fields, fieldAt + 20) != bit / 8 || U32(table.Fields, fieldAt + 24) != rid)
                            throw new InvalidDataException($"V20 标准 FB 成员 {name} 与当前编译类型或起点不符。");
                        if ((rid >> 16) == 0x9100 && shape[1] == 0xca && shape[3] == 8 && (string?)binding.Attribute("BlockClass") == "UDT")
                            fieldAt += 44;
                        else if ((rid >> 16) == 0x9300 && shape[1] == 0xfa && shape[3] == 0 && v20StandardFbBindings.Contains(binding))
                        {
                            fieldAt += 52;
                            instances++;
                        }
                        else throw new NotSupportedException($"V20 标准 FB 成员 {name} 的编译类型尚未核验。");
                        span = extent;
                    }
                    if (span > size - local) throw new InvalidDataException($"V20 标准 FB 成员 {name} 超出其分区。");
                    end = local + span;
                }
            }
            if (fieldAt != table.Fields.Length || nameAt != table.Names.Length || occupiedEnd != rootSize
                || instances != ((int?)root.Element("Externals")?.Attribute("MultiFBCount") ?? 0))
                throw new InvalidDataException($"V20 标准 FB {key} 的实例数量、分区终点或编译表长度不符。");
            verifiedV20StandardFbs.Add(key);
        }
    }
}
