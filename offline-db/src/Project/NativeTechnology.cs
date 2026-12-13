using System.Xml.Linq;
using static Ss.OfflineDb.NativeIndex;

namespace Ss.OfflineDb;

internal static partial class NativeProject
{
    private const uint TechnologyDb = 0x221014;
    private const string EarlyPidDb = "DB.TO.PID.Compact.Compact";
    private const string PidCompactDb = "DB.TO.PID.Compact.Compact_2.0";
    private const string PidCompactV3Db = "DB.TO.PID.Compact.Compact_3.0";
    private const string PidTempDb = "DB.TO.PID.Compact.Temp";
    private const string ContCDb = "DB.TO.PID.Basic.CONT_C";
    private const string PidCompact1500 = "_BIVE:PID_Compact_1500/2.4.1/6f1901d5-ae25-4f38-9693-59e751ab09d8";

    private const string HighSpeedCounterDb = "DB.TO.TM.HSC1500";
    private const string PositioningAxisDb = "DB.TO.SMC.TO_PositioningAxis.V2.0";
    private const string PositioningAxisV6Db = "DB.TO.BMC.TO_PositioningAxis.V6";
    private const string PositioningAxisV7Db = "DB.TO.BMC.TO_PositioningAxis.V7";
    private const string PositioningAxisV8Db = "DB.TO.BMC.TO_PositioningAxis.V8";
    private const string SmcAxisV6Db = "DB.TO.SMC.TO_PositioningAxis.V6.0";
    private const string CommandTableV6Db = "DB.TO.BMC.TO_CommandTable.V6";
    private const string ClassicModbusParameterDb = "DB.TO.MB_PN_PARAM";
    private static bool IsMotionTechnology(string kind, string version) =>
        (kind, version) is ((PositioningAxisV6Db, V14.Version or V15.Version) or (CommandTableV6Db, V14.Version)
            or (PositioningAxisV7Db, V16.Version) or (PositioningAxisV8Db, V18.Version) or (SmcAxisV6Db, V20.Version));

    private static string? UnsupportedTechnology(string kind, string version) => (kind, version) switch
    {
        (EarlyPidDb, V14.Version or V15.Version)
            or (PidCompactDb, V15_1.Version or V16.Version or V17.Version or V18.Version or V20.Version)
            or (ContCDb, V15_1.Version) or (PidTempDb, V16.Version) or (PidCompactV3Db, V20.Version)
            or (HighSpeedCounterDb or PositioningAxisDb or ClassicModbusParameterDb, V18.Version) => null,
        _ when IsMotionTechnology(kind, version) => null,
        _ => $"尚未支持工艺类型 {kind}（工程版本 {version}）"
    };

    private static string[] TechnologyFolder(byte[] directory, ObjectId project, ObjectId cpu)
    {
        var parents = Relations(directory, 72);
        if (Text(directory, 60, 18) != "TechnologicalParamFolder" || One(parents, 0x22012) != cpu
            || One(parents, Target) != cpu || One(parents, 0x1200c) != project)
            throw new InvalidDataException("工艺对象的目录与所属 PLC 不一致。");
        return ["工艺对象"];
    }

    private sealed partial class InterfaceReader
    {
        internal XElement LoadTechnology(ObjectId block, ObjectId instance, ObjectId? fb)
        {
            var data = index.Read(block);
            string kind = Text(data, 84, 41);
            string family = Text(index.Read(cpu), 64, 38);
            bool motion = IsMotionTechnology(kind, projectVersion) && optimized
                && family == (kind == SmcAxisV6Db ? "S71500.CPU" : "S71200.CPU");
            bool pid = kind is EarlyPidDb or PidCompactDb or ContCDb or PidTempDb or PidCompactV3Db;
            if (instance.Type != Interface || (pid ? !optimized :
                !optimizedS71500V18 && kind != ClassicModbusParameterDb && !motion))
                throw new NotSupportedException("工艺 DB 的版本、访问模式或实例模板未核验。");
            var own = index.Read(instance);
            var parents = Relations(own, 72);
            var library = One(Relations(own, 76), UsedParts);
            if (One(parents, Target) != cpu || One(parents, UsedByBlock) != block || library.Type != Interface)
                throw new InvalidDataException("工艺 DB 与自有实例接口的归属不符。");
            var values = Payload(own, true);
            XNamespace ns = "http://schemas.siemens.com/Simatic/ES/11/BlockInterface/Values/V11_01.xsd";
            if (values != null && (values.Name != ns + "Values" || values.Elements().Any(v =>
                    v.Name != ns + "V" || v.HasElements || v.Attribute("p") == null || v.Attribute("v") == null)))
                throw new NotSupportedException("工艺实例包含初值以外的自有声明。");
            if (kind == ClassicModbusParameterDb && fb == null)
                return LoadClassicModbusParameters(block, instance, library, One(Relations(data, 132), InstanceOfUdt));
            if (kind == PositioningAxisDb && fb == null)
                return LoadPositioningAxis(block, instance, library, One(Relations(data, 132), InstanceOfUdt));
            if (motion && fb == null)
                return LoadMotionTechnology(block, instance, library, One(Relations(data, 132), InstanceOfUdt), kind);
            if (fb is not { Type: 0x221001 } function)
                throw new NotSupportedException("工艺 DB 的实例模板未经核验。");
            var program = index.Read(function);
            var programLinks = Relations(program, 128);
            if (One(programLinks, Owner) != cpu || One(programLinks, 0x22260c) != library
                || !Relations(program, 132).Contains((0x22048u, block)))
                throw new InvalidDataException("工艺 DB、自有接口与同一 PLC 的 FB 绑定不符。");
            var source = index.Read(library);
            var links = Relations(source, 76);
            if (One(Relations(source, 72), 0x1200c).Type != 0x221608 || !links.Contains((0x22260bu, function))
                || !links.Contains((0x222610u, instance)))
                throw new InvalidDataException("工艺 FB 未指向当前实例所用的库声明。");
            string label = Text(source, 44, 6);
            const string compact22 = "_BIVE:PID_Compact_1500/2.2.1/69b0f79b-974e-43c4-b81d-35a0ad1fdd83";
            string expected = (kind, projectVersion, family) switch
            {
                (EarlyPidDb, V14.Version or V15.Version, "S71200.CPU") =>
                    "_BIVE:PID_Compact/1.2.2/87917398-b7ab-4ea3-b9fe-a81d425f175c",
                (ContCDb, V15_1.Version, "S71500.CPU") =>
                    "_BIVE:CONT_C_1500/1.1.8/23cc5567-ca32-49a7-a62b-5bf413b3bf34",
                (PidCompactDb, V15_1.Version, "S71200.CPU") =>
                    "_BIVE:PID_Compact/2.2.1/69b0f79b-974e-43c4-b81d-35a0ad1fdd83",
                (PidCompactDb, V17.Version, "S71200.CPU") =>
                    "_BIVE:PID_Compact/2.3.3/43a8157a-8505-49e8-9cf2-087a8ffc030d",
                (PidCompactDb, V15_1.Version or V16.Version or V20.Version, "S71500.CPU") when label == compact22 => compact22,
                (PidCompactDb, _, "S71500.CPU") => PidCompact1500,
                (PidCompactV3Db, V20.Version, "S71500.CPU") =>
                    "_BIVE:PID_Compact_1500/3.0.3/7f891188-9245-4950-8b0c-338f5fe35922",
                (PidTempDb, V16.Version, "S71200.CPU") =>
                    "_BIVE:PID_Temp_1200/1.1.3/1fe77afd-9782-4eda-b8bf-d48f3ca335c6",
                (HighSpeedCounterDb, V18.Version, "S71500.CPU") =>
                    "_BIVE:High_Speed_Counter/5.0.13/106445e7-8f92-49a9-8ee8-c9400dfc3836",
                _ => throw new NotSupportedException($"尚未支持 {family} 上的工艺类型 {kind}。")
            };
            uint number = kind switch { ContCDb => 41u, PidTempDb => 1132u, HighSpeedCounterDb => 1150u, _ => 1130u };
            string blockClass = kind is ContCDb or HighSpeedCounterDb ? "FB" : "FB" + kind[2..];
            if (label != expected || Text(program, 72, 40) != blockClass
                || U32(Segment(program, 104), 33) != number || pid && Text(program, 104, 38) != TypeName(expected))
                throw new NotSupportedException("工艺 DB 的指令库或 FB 修订尚未核验。");
            return TechnologyInterface(library, source, sections: true, inlinePid: kind is EarlyPidDb or ContCDb);
        }

        private XElement TechnologyInterface(ObjectId key, byte[] source, bool sections, bool axis = false, bool inlinePid = false)
        {
            if (parts.TryGetValue(key.ToString(), out var prior)) return prior;
            if (!visiting.Add(key)) throw new InvalidDataException("工艺接口类型引用成环。");
            var root = Payload(source, true);
            if (root?.Name != "Root") throw new InvalidDataException("工艺库缺少成员声明。");
            var slots = Relations(source, 76).Where(r => r.Kind == UsedParts).Select(r => r.Id).ToArray();
            var bindings = root.Elements("Externals").Elements("ExternalType").ToDictionary(e => Slot(e, slots));
            var result = new XElement("Root");
            if (sections)
            {
                if (inlinePid && (slots.Length != 0 || bindings.Count != 0 ||
                    !root.Elements("Member").Select(m => Required(m, "Name"))
                        .SequenceEqual(["Input", "Output", "InOut", "Static", "Temp"])))
                    throw new InvalidDataException("工艺 PID 的内嵌分区与库版本不符。");
                bool emptyAxisBase = axis && slots.Length == 0 && !root.Elements("Member").Elements("Member").Any();
                foreach (var section in root.Elements("Member").Where(m => !axis || m.Attribute("RID") == null))
                {
                    string name = Required(section, "Name");
                    if (name is not ("Input" or "Output" or "InOut" or "Static" or "Temp" or "Constant")
                        || (inlinePid || emptyAxisBase ? (int?)section.Attribute("SubPartIndex") != section.ElementsBeforeSelf("Member").Count()
                            : slots[Slot(section, slots)] != default)
                        || ((int?)section.Attribute("n") ?? 0) != section.Elements("Member").Count())
                        throw new InvalidDataException($"工艺分区 {name} 不是已核验的内嵌声明。");
                    if (name is "Temp" or "Constant") continue;
                    var dest = new XElement("Member", new XAttribute("Name", name));
                    AddMembers(section, dest);
                    result.Add(dest);
                }
            }
            else AddMembers(root, result);
            visiting.Remove(key);
            parts.Add(key.ToString(), result);
            return result;

            void AddMembers(XElement from, XElement dest)
            {
                foreach (var member in from.Elements("Member"))
                {
                    // PID's searchable parameters include two private diagnostics with bit 2 set.
                    int flags = (int?)member.Attribute("MFlags") ??
                        throw new InvalidDataException("工艺成员缺少可见性标志。");
                    if (axis && member.Attribute("Accessibility") is { } access)
                    {
                        if (access.Value is not ("Private" or "Internal") || (flags & 7) != 4)
                            throw new InvalidDataException("定位轴 V6 的不可见成员标志不符。");
                        continue;
                    }
                    if ((flags & 4) == 0) continue;
                    string name = Required(member, "Name"), id = Required(member, "ID");
                    if (inlinePid && (int?)member.Attribute("SubPartIndex") is int part)
                    {
                        var children = member.Elements("Member").ToArray();
                        if (part is < 6 or > 10 || Required(member, "RID") != $"0x{0x02098001 + part - 6:X8}"
                            || children.Length == 0 || children.Length != (int?)member.Attribute("n")
                            || children.Any(m => m.Attribute("SubPartIndex") != null))
                            throw new InvalidDataException($"工艺 PID 结构 {name} 的内嵌声明与库版本不符。");
                        member.SetAttributeValue("Type", "Struct");
                        foreach (var field in children)
                            DecodeType(field, Required(field, "Name"), Required(field, "ID"), slots, bindings);
                    }
                    else if (member.Attribute("SubPartIndex") != null)
                    {
                        int slot = Slot(member, slots);
                        string declared = Required(member, "Type");
                        bool array = axis && declared.StartsWith("Array[", StringComparison.Ordinal);
                        string type = array ? ElementType(declared) : declared;
                        if (slots[slot].Type != Interface || !bindings.TryGetValue(slot, out var ext)
                            || Required(ext, "Name") != type
                            || (string?)ext.Attribute("BlockClass") != (axis && optimizedS71200V14 ? null : "UDT")
                            || !ext.Elements("Usage").Any(u => (string?)u.Attribute("Name") == name && (string?)u.Attribute("Path") == id))
                            throw new InvalidDataException($"工艺参数 {name} 的 UDT 用途不符。");
                        var child = index.Read(slots[slot]);
                        var uses = Relations(child, 76);
                        if (!uses.Contains((0x222610u, key)) || TypeName(Text(child, 44, 6)) != type)
                            throw new InvalidDataException($"工艺参数 {name} 未指回所属接口。");
                        if (axis && projectVersion == V20.Version && type == "VREF")
                            CheckAxisReference(member, slots[slot], child);
                        else
                        {
                            var udts = uses.Where(r => r.Kind == 0x22260b && r.Id.Type == 0x221003)
                                .Select(r => index.Read(r.Id)).Where(u => Relations(u, 124).Contains((Owner, cpu))).ToArray();
                            if (udts is not [var udt] || Text(udt, 80, 41) != "UDT" || Text(udt, 104, 38) != type
                                || One(Relations(udt, 124), 0x22260c) != slots[slot]
                                || Required(member, "RID") != $"0x{((array ? 0x02180000u : 0x02080000u) | U32(Segment(udt, 104), 33)):X8}")
                                throw new InvalidDataException($"工艺参数 {name} 与所属 PLC 的 UDT 类型号不符。");
                        }
                        TechnologyInterface(slots[slot], child, sections: false, axis: axis);
                        if (!result.Elements("External").Any(e => (string?)e.Attribute("Key") == slots[slot].ToString()))
                            result.Add(new XElement("External", new XAttribute("Name", type), new XAttribute("Key", slots[slot])));
                    }
                    else
                    {
                        DecodeType(member, name, id, slots, bindings);
                        if (name == "HWID" && (string?)member.Attribute("RID") == "0x02000097"
                            && (string?)member.Attribute("Type") == "HW_SUBMODULE"
                            && Text(source, 44, 6) == "_BIVE:HSC_Configuration/4.0.2/bb0162d7-446a-410a-98f4-b397a474187b")
                            member.SetAttributeValue("TechnologyHardwareId", true);
                    }
                    dest.Add(member);
                }
            }
        }
    }
}
