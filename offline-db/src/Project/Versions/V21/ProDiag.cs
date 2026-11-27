using System.Xml.Linq;
using static Ss.OfflineDb.NativeIndex;

namespace Ss.OfflineDb;

internal static partial class NativeProject
{
    private sealed partial class InterfaceReader
    {
        private XElement ReadEmptyProDiag(ObjectId fb, List<(uint Kind, ObjectId Id)> links,
            ObjectId declaration, byte[] bytes)
        {
            var container = One(links, 0x442010);
            if (container.Type != 0x441007) throw new InvalidDataException("ProDiag FB 的监督配置关系无效。");
            CheckSupervisions(fb, container, One(links, 0x1200c));

            var root = Payload(bytes, true);
            var slots = Relations(bytes, 76).Where(r => r.Kind == UsedParts).Select(r => r.Id).ToArray();
            string[] sectionNames = ["Input", "Output", "InOut", "Static", "Temp", "Constant"];
            var sections = root?.Elements("Member").ToArray() ?? [];
            if (root?.Name != "Root" || root.Elements().Any(e => e.Name != "Member" && e.Name != "Externals" && e.Name != "Offsets")
                || !sections.Select(m => (string?)m.Attribute("Name")).SequenceEqual(sectionNames)
                || sections.Where((m, i) => m.HasElements || Slot(m, slots) != i).Any()
                || !slots.Select(k => k.Type).SequenceEqual((uint[])[0, 0, 0, Part, Part, 0, Interface, Interface, Interface, Part]))
                throw new NotSupportedException("未知的 ProDiag FB 分区或接口分片。");

            XElement ReadPart(int i, string prefix)
            {
                var record = index.Read(slots[i]);
                CheckTarget(Relations(record, 64), true);
                if (!Text(record, 44, 6).StartsWith(prefix, StringComparison.Ordinal))
                    throw new InvalidDataException("ProDiag 接口分片与分区不一致。");
                return Payload(record, false) ?? throw new InvalidDataException("ProDiag 接口分片为空。");
            }
            var stat = ReadPart(3, "BI:StaticSection:");
            var temp = ReadPart(4, "BI:TempSection:");
            var values = ReadPart(9, "BI:Values:");
            var members = stat.Elements("Member").ToArray();
            if (stat.Name != "Member" || temp.Name != "Member" || stat.Elements().Any(e => e.Name != "Member" && e.Name != "Offsets")
                || !members.Select(m => (string?)m.Attribute("Name")).SequenceEqual(["PC_Flags", "State"])
                || !members.Select(m => (string?)m.Attribute("RID")).SequenceEqual(["0x0208007E", "0x0208007C"]))
                throw new NotSupportedException("ProDiag 静态声明含未知成员或类型。");

            string[] types = ["PC_Flags_V2", "SV_FB_State_V2", "SV_State_V2"];
            var externals = root.Elements("Externals").Elements("ExternalType").ToArray();
            if (externals.Length != types.Length) throw new NotSupportedException("未知的 ProDiag 外部类型。");
            for (int i = 0; i < types.Length; i++)
            {
                int n = 6 + i;
                string type = types[i];
                var external = externals[i];
                var udt = index.Read(slots[n]);
                if (Slot(external, slots) != n || Required(external, "Name") != type || Required(external, "BlockClass") != "UDT"
                    || !Text(udt, 44, 6).StartsWith($"_BIVE:{type}/1.0.2/", StringComparison.Ordinal)
                    || One(Relations(udt, 72), 0x1200c).Type != 0x221608
                    || !Relations(udt, 76).Contains((0x222610u, declaration)))
                    throw new NotSupportedException($"尚未核验 ProDiag 类型 {type} 的声明或版本。");
                var usages = external.Elements().ToArray();
                if (usages.Length != 1 || usages[0].Name != "Usage") throw new NotSupportedException("ProDiag 类型用途不唯一。");
                var use = usages[0];
                if (i == 2)
                {
                    var transient = temp.Elements("Member").Where(m => (string?)m.Attribute("ID") == Required(use, "Path")).ToArray();
                    if (Required(use, "Section") != "Dynamic" || transient.Length != 1 || Slot(transient[0], slots) != n
                        || Required(transient[0], "Type") != type || Required(transient[0], "RID") != "0x0208007D")
                        throw new NotSupportedException("无法确认 ProDiag 监督状态类型仅由 Temp 引用。");
                    continue;
                }
                var member = members[i];
                if (Slot(member, slots) != n || Required(member, "Type") != type || Required(member, "ID") != Required(use, "Path")
                    || Required(member, "Name") != Required(use, "Name") || use.Attribute("Section") != null)
                    throw new InvalidDataException("ProDiag 静态成员与类型用途不一致。");
                var child = Load(slots[n]);
                parts.Add(slots[n].ToString(), child);
                root.Add(new XElement("External", new XAttribute("Name", type), new XAttribute("Key", slots[n])));
            }
            XNamespace ns = "http://schemas.siemens.com/Simatic/ES/11/BlockInterface/Values/V11_01.xsd";
            var version = parts[slots[6].ToString()].Elements("Member").Where(m => (string?)m.Attribute("Name") == "Version").ToArray();
            if (version.Length != 1 || Required(version[0], "Type") != "String[10]")
                throw new NotSupportedException("ProDiag 模板缺少已知的版本字段。");
            string path = Required(members[0], "ID") + ":" + Required(version[0], "ID");
            if (values.Name != ns + "Values" || values.Elements().Count() != 1 || values.Element(ns + "V") is not { } v
                || (string?)v.Attribute("p") != path || (string?)v.Attribute("v") != "'V2.0'")
                throw new NotSupportedException("尚未核验该 ProDiag 模板版本或初始值。");
            sections[3].Add(members);
            return root;
        }

        private void CheckSupervisions(ObjectId fb, ObjectId container, ObjectId project)
        {
            bool found = false;
            foreach (var id in index.Objects(0x440000, 0x44ffff))
            {
                // These are project settings, categories and text definitions.
                if (id.Type is >= 0x441001 and <= 0x441006 or 0x441009) continue;
                if (id.Type is not (0x441007 or 0x441008 or 0x44100c))
                    throw new NotSupportedException("工程含尚未核验的 ProDiag 监督对象。");
                var record = index.Read(id);
                var owners = Relations(record, 60);
                if (One(owners, Target) != cpu) continue;
                if (One(owners, 0x1200c) != project)
                    throw new NotSupportedException("PLC 含尚未核验的库或软件单元监督配置。");
                var segment = Segment(record, 56);
                if (U32(segment, 4) != 8) throw new NotSupportedException("未知的 ProDiag 监督配置编码。");
                var xml = ReadPagedXml(segment[10..]);
                if (xml.Name != "Supervisions" || xml.Attributes().Count() != 1 || (string?)xml.Attribute("Version") != V14.Version)
                    throw new NotSupportedException("未知的 ProDiag 监督配置版本。");
                if (id.Type == 0x441007)
                {
                    if (id != container || One(owners, 0x44200f) != fb ||
                        !xml.Elements().Select(e => e.Name).SequenceEqual((XName[])["SupervisionFB", "GlobalEnabler", "CategoryEnablers"])
                        || !xml.Elements().All(IsEmpty))
                        throw new NotSupportedException("PLC 含非空或尚未核验的 ProDiag FB 监督配置。");
                    found = true;
                    continue;
                }
                bool block = id.Type == 0x441008;
                var owner = One(owners, block ? 0x442013u : 0x44201au);
                if (owner.Type != Db || One(Relations(index.Read(owner), 132), block ? 0x442014u : 0x44201bu) != id)
                    throw new InvalidDataException("ProDiag 实例指派与所属 DB 不一致。");
                var ident = One(Relations(record, 64), 0x222202);
                var identification = index.Read(ident);
                if (ident.Type != 0x221202 || One(Relations(identification, 60), 0x222201) != id
                    || !Relations(identification, 64).Where(r => r.Kind == 0x22220b && r.Id.Type == fb.Type)
                        .Select(r => r.Id).SequenceEqual([fb]))
                    throw new NotSupportedException("无法将 ProDiag 监督指派关联到当前 FB。");
                if (!EmptyInstanceGroups(xml, block))
                    throw new NotSupportedException("PLC 含非空或尚未核验的 ProDiag 实例监督组。");
            }
            if (!found) throw new InvalidDataException("未找到该 FB 的当前 ProDiag 配置。");
        }

        private static bool IsEmpty(XElement e) => !e.HasAttributes && !e.HasElements && string.IsNullOrWhiteSpace(e.Value);

        private static bool EmptyInstanceGroups(XElement xml, bool block)
        {
            // An assignment can exist while every assigned supervision group is empty.
            foreach (string tag in new[] { "CheckAndAdaptTimestamp", "SetDirtyTimeStamp", "InconsistentInstanceSupervisionsPersistence" })
            {
                var nodes = xml.Elements(tag).ToArray();
                if (nodes.Length != 1 || nodes[0].HasAttributes || nodes[0].HasElements ||
                    (tag.StartsWith("Inconsistent", StringComparison.Ordinal) ? nodes[0].Value != "False" : !long.TryParse(nodes[0].Value, out _)))
                    return false;
                nodes[0].Remove();
            }
            static bool Reference(XElement e) => !e.HasElements && string.IsNullOrWhiteSpace(e.Value)
                && e.Attributes().Select(a => a.Name).ToHashSet().SetEquals([XName.Get("RefId"), XName.Get("UId")])
                && (uint?)e.Attribute("RefId") > 0 && (uint?)e.Attribute("UId") > 0;
            if (block)
                return xml.Elements().Select(e => e.Name).SequenceEqual((XName[])["SupervisionFB", "BlockInstSupervisionGroups"])
                    && Reference(xml.Element("SupervisionFB")!) && IsEmpty(xml.Element("BlockInstSupervisionGroups")!);
            var roots = xml.Element("UdtInstSupervisionRoots");
            return roots != null && xml.Elements().Count() == 1 && !roots.HasAttributes && roots.HasElements
                && roots.Elements().All(r => r.Name == "UdtInstSupervisionRoot" && !r.HasAttributes
                    && r.Elements().Select(e => e.Name).SequenceEqual((XName[])["UdtInstance", "SupervisionFB", "UdtInstSupervisionGroups"])
                    && Reference(r.Element("UdtInstance")!) && Reference(r.Element("SupervisionFB")!)
                    && IsEmpty(r.Element("UdtInstSupervisionGroups")!));
        }
    }
}
