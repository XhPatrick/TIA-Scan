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
        private bool EarlyUserType => optimizedS71200V14 || optimizedEt200V16;
        private bool OptimizedNumberedFb => optimizedS71200V151 || optimizedEt200V16
            || (optimized && s71500V17) || optimizedS71200V17 || optimizedV18Family is "ET200SP.CPU" or "S71500.CPU" or "S71200.CPU";

        internal ObjectId? InstanceTemplate(List<(uint Kind, ObjectId Id)> links, string block)
        {
            ObjectId? template = links.Any(r => r.Kind == InstanceOfFb) ? One(links, InstanceOfFb) : null;
            if (template is { Type: not 0x221001 })
                throw new InvalidDataException($"{block} 的 FB 模板引用不符。");
            if (!links.Any(r => r.Kind == InstanceOfUdt))
                return template;
            bool userType = links.Any(r => r.Kind == InstanceOfUdt && r.Id.Type == 0x221003);
            if (!(projectVersion == V19.Version || optimizedV21 || optimizedEt200V18
                || userType && (EarlyUserType || standardV21S71500)))
                return template;
            if (template != null)
                throw new InvalidDataException($"{block} 同时引用 FB 与 UDT 模板。");
            var udt = One(links, InstanceOfUdt);
            if (udt.Type == 0x221003 || udt.Type == 0x221004 && optimizedV21)
                return udt;
            if (udt.Type == 0x221004 && projectVersion == V19.Version)
                return null;
            throw new InvalidDataException($"{block} 的 UDT 模板引用不符。");
        }

        private static void BindStandardInOutSlots(XElement section, Func<XElement, bool> isReference)
        {
            var table = section.Element("Offsets")!;
            var fields = section.Elements("Member").ToArray();
            var entries = table.Elements("o").ToArray();
            if (fields.Length == 0 || fields.Length != (int?)table.Attribute("SlotPointerCount")
                || entries.Length != fields.Length || (int?)table.Attribute("stdSize") != 48L * fields.Length)
                throw new InvalidDataException("标准 InOut 引用表的指针数量或空间大小不符。");
            for (int i = 0; i < fields.Length; i++)
            {
                var field = fields[i];
                long start = 48L * i;
                if ((int?)field.Attribute("SlotNo") != i || ((long?)field.Attribute("relOff") ?? 0) != start
                    || (long?)entries[i].Attribute("o") != start || field.Attribute("StdO") != null
                    || field.HasElements || !isReference(field))
                    throw new InvalidDataException("标准 InOut 的指针槽与编译偏移表不符。");
                field.SetAttributeValue("StdO", start);
                field.SetAttributeValue("ReferenceParameter", true);
            }
        }

        private XElement ReadBoundUdtCopy(ObjectId dbInterface, ObjectId target, ObjectId udt, byte[] copy,
            List<(uint Kind, ObjectId Id)> copyOwners)
        {
            // This DB retains its own copy of a scalar UDT declaration. Compare the saved
            // interfaces before using it; the type may have been edited since the DB was saved.
            var typeLinks = Relations(index.Read(udt), 124);
            var current = index.Read(One(typeLinks, CurrentInterface));
            var currentOwners = Relations(current, 72);
            var dependencies = Relations(copy, 76);
            var stored = Payload(copy, true);
            if (One(copyOwners, 0x22260d) != udt || One(copyOwners, Target) != cpu || One(typeLinks, Target) != cpu
                || One(currentOwners, UsedByBlock) != udt || One(currentOwners, Target) != cpu
                || !dependencies.Contains((0x222610u, dbInterface)) || dependencies.Any(r => r.Kind == UsedParts)
                || Relations(current, 76).Any(r => r.Kind == UsedParts) || stored?.Name != "Root"
                || !XNode.DeepEquals(stored, Payload(current, true)))
                throw new InvalidDataException($"数据块接口 {dbInterface} 的 UDT 副本与当前声明不一致。");
            return Load(target);
        }

        private void CheckTarget(List<(uint Kind, ObjectId Id)> links, bool required)
        {
            if (required || links.Any(r => r.Kind == Target))
            {
                if (One(links, Target) != cpu) throw new InvalidDataException("接口与数据块属于不同 PLC。");
            }
            else if (One(links, 0x1200c).Type != 0x221608)
                throw new NotSupportedException("无法确认接口分片的 PLC 或系统类型库归属。");
        }

        private void CheckNestedSystemFb(ObjectId key, List<(uint Kind, ObjectId Id)> owners, ObjectId target, byte[] declaration)
        {
            var owner = One(owners, UsedByBlock);
            if (owner.Type != 0x221001 || One(owners, Target) != cpu)
                throw new InvalidDataException($"嵌套 SFB 的父接口 {key} 不属于当前 PLC 的 FB。");
            var parent = index.Read(owner);
            var links = Relations(parent, 128);
            if (Text(parent, 72, 40) != "FB" || One(links, CurrentInterface) != key || One(links, Target) != cpu)
                throw new InvalidDataException($"嵌套 SFB 的父接口 {key} 与当前 FB 不一致。");
            // The project SFB and its library prototype share the same declaration.
            var programs = Relations(declaration, 76).Where(r => r.Kind == 0x22260b && r.Id.Type == 0x221001
                && Relations(index.Read(r.Id), 128).Contains((Target, cpu))).ToList();
            CheckSystemFb(key, target, declaration, One(programs, 0x22260b), nested: true);
        }

        private void CheckPrintValues(XElement values, XElement declaration)
        {
            var print = declaration.Elements("Member").Where(s => (string?)s.Attribute("Name") == "Static")
                .Elements("Member").Single(m => (string?)m.Attribute("Type") == "WRREC");
            var binding = declaration.Elements("External").Single(e => (string?)e.Attribute("Name") == "WRREC");
            var descriptor = parts[Required(binding, "Key")].Elements("Member").Where(s => (string?)s.Attribute("Name") == "InOut")
                .Elements("Member").Single(m => (string?)m.Attribute("Name") == "RECORD");
            if (values.Elements().ToArray() is not [var item] || item.Name != values.Name.Namespace + "V" || item.HasElements
                || item.Attributes().Count() != 2 || (string?)item.Attribute("v") != "NULL"
                || (string?)item.Attribute("p") != Required(print, "ID") + ":" + Required(descriptor, "ID"))
                throw new InvalidDataException("打印实例的初值与嵌套 WRREC 的 ANY 参数不符。");
        }

        private void CheckSystemFb(ObjectId instance, ObjectId target, byte[] declaration, ObjectId? expectedFb, bool nested = false)
        {
            string label = Text(declaration, 44, 6);
            string family = Text(index.Read(cpu), 64, 38);
            bool classic = !optimized && family == "S7300.CPU";
            bool classicCtu = classic && !nested && projectVersion is (V14.Version or V15.Version);
            bool classicV151 = classic && !nested && projectVersion == V15_1.Version;
            bool classicV16 = classic && !nested && projectVersion == V16.Version;
            bool classicV14 = classic && !nested && projectVersion == V14.Version;
            bool classicSerial = classicS7300V15 && !nested && label is ClassicPrint or "_BIVE:P_RCV/2.0.6/d35e9600-3ea0-43a3-8f62-32fe4473ef1b";
            bool classicRecord = classic && nested && projectVersion is V15.Version or V15_1.Version;
            bool nestedModbus = optimizedS71200V151 && nested && label == ModbusServerV151;
            uint number = label switch
            {
                ModbusServerV151 when nestedModbus => 1085,
                ClassicPrint when classicSerial => 4,
                "_BIVE:P_RCV/2.0.6/d35e9600-3ea0-43a3-8f62-32fe4473ef1b" when classicSerial => 2,
                "_BIVE:WRREC_CLASSIC/1.1.2/bc169451-58cd-44a3-855b-3f78cc0623c8"
                    when classicS7300V15 && nested => 53,
                "_BIVE:TCON/4.0.3/882fcf07-3dde-4b7d-b067-5b5dc9898641" when classicV14 || classicV16 => 65,
                "_BIVE:TSEND/4.0.1/54124aa6-3b0b-4635-a073-60379296182c" when classicV14 || classicV16 => 63,
                "_BIVE:TRCV/4.0.1/1d235d5b-5a99-4c32-bbb2-c1351e731786" when classicV14 || classicV16 => 64,
                "_BIVE:GET_E/1.3.0/d7949cb6-2596-4454-97f2-3762339de757" when classicV14 => 34,
                "_BIVE:PUT_E/1.3.0/366e63d3-15d8-4ea8-b6de-0121462a47d4" when classicV14 => 35,
                "_BIVE:GET_S/1.3.0/e3abfda2-57b9-42cc-83d6-7e0e6420ef6c" when classicV14 => 14,
                "_BIVE:PUT_S/1.3.0/f92a5596-8eae-4bc6-b8c4-dd60f9f3a4a4" when classicV14 => 15,
                "_BIVE:CTU/1.0.3/6625066c-5136-4719-9871-87e06eadcfb8" when classicCtu => 0,
                "_BIVE:CTD/1.0.3/2f9cc075-5e30-4b29-86bb-fa9266e3605b" when classicV151 => 1,
                "_BIVE:CNT2RDPN/2.0.7/319135e6-ebca-4c37-81bf-c32d78985d20" when classicV151 => 4,
                "_BIVE:RDREC_CLASSIC/1.0.3/8c8eef40-7169-43b8-a385-69cbf8c82dce"
                    when classicRecord => 52,
                "_BIVE:TP/1.0.2/4af3f5bf-ba85-4ec3-aff1-06c64e9cae5a"
                    when classic && !nested && projectVersion is (V14.Version or V15.Version or V18.Version) => 3,
                "_BIVE:TP/1.0.3/4af3f5bf-ba85-4ec3-aff1-06c64e9cae5a"
                    when classic && !nested && projectVersion == V20.Version => 3,
                "_BIVE:TON/1.0.2/b966b86b-3345-49ba-8b4b-c930e1b67fde" when classic
                    && (!nested && projectVersion is (V15.Version or V15_1.Version or V16.Version)
                        || projectVersion is V14.Version or V17.Version or V18.Version) => 4,
                _ when classic && extendedInterface && label.StartsWith("_BIVE:TON/1.0.3/", StringComparison.Ordinal) => 4,
                "_BIVE:TOF/1.0.2/e70266a6-4059-4b67-9311-bc3913a5916e"
                    when classic && projectVersion == V17.Version => 5,
                "_BIVE:TOF/1.0.3/e70266a6-4059-4b67-9311-bc3913a5916e"
                    when classic && !nested && projectVersion == V20.Version => 5,
                "_BIVE:GET_SFB_PART/1.3.0/d7949cb6-2596-4454-97f2-3762339de757"
                    when nested && (optimizedS71500V18 || optimizedS71200V16) => 14,
                "_BIVE:GET_SFB_PART/1.3.0/d7949cb6-2596-4454-97f2-3762339de757" when !nested && optimized
                    && (optimizedS71200V14 || optimizedS71200V16 || s71500V16) => 14,
                "_BIVE:PUT_SFB_PART/1.3.0/366e63d3-15d8-4ea8-b6de-0121462a47d4"
                    when optimizedS71200V16 || nested && optimizedS71500V18 => 15,
                "_BIVE:PUT_SFB_PART/1.3.0/366e63d3-15d8-4ea8-b6de-0121462a47d4" when !nested && optimized
                    && family == "S71200.CPU" && projectVersion is (V14.Version or V15.Version) => 15,
                "_BIVE:CTRL_HSC/1.0.3/566c8973-2b5d-4a19-83d5-363ac5deb51e" when optimized && !nested
                    && family == "S71200.CPU" && projectVersion is (V14.Version or V15.Version or V18.Version) => 120,
                _ => throw new NotSupportedException($"实例接口 {instance} 引用了尚未核验的系统 FB {label}。")
            };
            if (expectedFb is not { Type: 0x221001 } fb
                || One(Relations(declaration, 72), 0x1200c).Type != 0x221608)
                throw new NotSupportedException($"实例接口 {instance} 引用了尚未核验的系统 FB。");

            var program = index.Read(fb);
            var links = Relations(program, 128);
            var uses = Relations(declaration, 76);
            // A library interface is shared by several instances. The project-side
            // SFB identifies its library declaration through relation 0x22260c.
            string library = TypeName(label);
            bool classicSinglePair = classicV14 && library is "GET_S" or "PUT_S";
            string programName = classicSinglePair ? library[..^"_S".Length] : library;
            bool libraryFb = nestedModbus || classicSerial || classicSinglePair || classicV14 && number is 34 or 35
                || (classicV14 || classicV16) && number is 63 or 64 or 65
                || classicV151 && label.StartsWith("_BIVE:CNT2RDPN/", StringComparison.Ordinal);
            if (Text(program, 72, 40) != (libraryFb ? "FB" : "SFB") || U32(Segment(program, 104), 33) != number
                || libraryFb && !classicSerial && Text(program, 72, 30) != programName
                || Text(program, 104, 38) != library || One(links, Target) != cpu
                || One(links, 0x22260c) != target || !uses.Contains((0x22260bu, fb))
                || !uses.Contains((0x222610u, instance)))
                throw new InvalidDataException($"系统实例接口 {instance} 与所属 PLC 的功能块 {number} 不一致。");
            if (libraryFb || classicCtu && number == 0 || classicRecord && number is 52 or 53)
                systemTypes[target] = library;
            if (!nested && (projectVersion == V16.Version && optimized && number == 14
                || projectVersion == V20.Version && classic && number is 3 or 5))
            {
                var db = One(Relations(index.Read(instance), 72), UsedByBlock);
                string name = number == 14 ? "GET_SFB" : library + "_SFB";
                if (db.Type != Db || Text(program, 72, 30) != name || One(links, Owner) != cpu
                    || !Relations(program, 132).Contains((0x22048u, db)))
                    throw new InvalidDataException($"系统功能块 {name} 未指回当前 PLC 的实例 DB。");
                if (number is 3 or 5) systemTypes[target] = library;
            }
            if (!nested && optimized && number == 14 && projectVersion is (V14.Version or V16.Version))
                systemTypes[target] = "GET_SFB";
            if (!nested && optimized && number == 15 && projectVersion is (V14.Version or V15.Version or V16.Version))
                systemTypes[target] = "PUT_SFB";
        }

        private static int Slot(XElement node, ObjectId[] slots)
        {
            string? slot = (string?)node.Attribute("SubPartIndex");
            if (!int.TryParse(slot, out var n) || (uint)n >= (uint)slots.Length)
                throw new InvalidDataException($"声明 {node.Attribute("Name")?.Value ?? node.Name.LocalName} 的接口分片索引 {slot ?? "缺失"} 无效，当前有 {slots.Length} 个分片槽。");
            return n;
        }
    }
}
