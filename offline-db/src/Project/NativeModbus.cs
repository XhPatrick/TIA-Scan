using System.Xml.Linq;
using static Ss.OfflineDb.NativeIndex;

namespace Ss.OfflineDb;

internal static partial class NativeProject
{
    private sealed partial class InterfaceReader
    {
        private const string ClassicModbusPn = "_BIVE:MODBUSPN/2.2.3/4885e21a-9ce4-4365-ae20-dabd38db353b";
        private const string ClassicModbusParameters = "_BIVE:MB_PN_PARAM/2.0.0/50f9afaa-3fda-4004-89f4-b7dc1c350e48";
        private const string CompactModbusServer4 = "_BIVE:MB_SERVER/4.0.16/cb4176eb-bce0-428a-bbcb-e90cf15351aa";
        private const string ModbusServerV151 = "_BIVE:MB_SERVER/5.1.3/66cf9ec2-6156-4716-b95a-c6946517602e";

        private static readonly Dictionary<string, uint> ClassicModbusBlocks = new(StringComparer.Ordinal)
        {
            [ClassicModbusPn] = 70,
            ["_BIVE:MOD_CLI/2.1.5/6704b09d-581a-4686-bd32-eaa53a2d6afa"] = 72,
            ["_BIVE:MOD_SERV/2.2.4/5f7e50f7-578f-4ace-930e-31bee0ca00d2"] = 73,
            ["_BIVE:TCON/4.0.3/882fcf07-3dde-4b7d-b067-5b5dc9898641"] = 65,
            ["_BIVE:TSEND/4.0.1/54124aa6-3b0b-4635-a073-60379296182c"] = 63,
            ["_BIVE:TRCV/4.0.1/1d235d5b-5a99-4c32-bbb2-c1351e731786"] = 64,
            ["_BIVE:TDISCON/2.1.11/89532ded-04e8-41c9-ac0e-0ed50a5c06db"] = 66,
            ["_BIVE:TON/1.0.2/b966b86b-3345-49ba-8b4b-c930e1b67fde"] = 4
        };

        private XElement LoadClassicModbusParameters(ObjectId block, ObjectId instance, ObjectId library, ObjectId udt)
        {
            if (projectVersion != V18.Version || optimized || Text(index.Read(cpu), 64, 38) != "S7300.CPU" || udt.Type != 0x221003)
                throw new NotSupportedException("经典 Modbus 参数 DB 的版本、访问模式或类型未经核验。");

            var type = index.Read(udt);
            var owners = Relations(type, 124);
            var source = index.Read(library);
            var uses = Relations(source, 76);
            if (Text(source, 44, 6) != ClassicModbusParameters || Text(type, 80, 41) != "UDT"
                || Text(type, 104, 38) != "MB_PN_PARAM" || U32(Segment(type, 104), 33) != 632
                || One(owners, Owner) != cpu || One(owners, 0x22260c) != library
                || !Relations(type, 128).Contains((0x222017u, block))
                || !uses.Contains((0x22260bu, udt)) || !uses.Contains((0x222610u, instance)))
                throw new InvalidDataException("经典 Modbus 参数 DB 与所属 PLC 的 UDT632 声明不符。");

            var root = Payload(source, true);
            if (root?.Name != "Root" || (long?)root.Element("Offsets")?.Attribute("stdSize") != 5200
                || uses.Any(r => r.Kind == UsedParts) || root.Element("Externals") != null)
                throw new InvalidDataException("经典 Modbus 参数 UDT 缺少已核验的标准布局。");
            Normalize(root);
            return root;

            void Normalize(XElement container)
            {
                var members = container.Elements("Member").ToArray();
                var offsets = container.Element("Offsets");
                if ((long?)offsets?.Attribute("stdSize") is not > 0
                    || !offsets.Elements("o").Select(o => Required(o, "o"))
                        .SequenceEqual(members.Select(m => Required(m, "StdO"))))
                    throw new InvalidDataException("经典 Modbus 参数声明与编译偏移表不符。");
                foreach (var member in members)
                {
                    string name = Required(member, "Name"), rid = Required(member, "RID");
                    if ((int?)member.Attribute("MFlags") != 7 || member.Attribute("Accessibility") != null || member.Attribute("AtMemberID") != null)
                        throw new NotSupportedException($"经典 Modbus 参数 {name} 的可见性未核验。");
                    if (member.Elements("Member").Any())
                    {
                        if (!rid.StartsWith("0x91", StringComparison.Ordinal) || member.Attribute("Type") != null
                            || (int?)member.Attribute("n") != member.Elements("Member").Count())
                            throw new InvalidDataException($"经典 Modbus 参数 {name} 的内嵌结构不符。");
                        member.SetAttributeValue("Type", "Struct");
                        Normalize(member);
                    }
                    else
                    {
                        if (rid is not ("0x02000001" or "0x02000002" or "0x02000004" or "0x02010002"))
                            throw new NotSupportedException($"经典 Modbus 参数 {name} 的类型未核验。");
                        DecodeType(member, name, Required(member, "ID"), [], new Dictionary<int, XElement>());
                    }
                }
            }
        }

        private XElement ClassicModbusInterface(ObjectId key, ObjectId parent, ObjectId? expectedFb = null)
        {
            byte[] data = index.Read(key);
            var uses = Relations(data, 76);
            string label = Text(data, 44, 6), name = TypeName(label);
            var programs = uses.Where(r => r.Kind == 0x22260b && r.Id.Type == 0x221001)
                .Where(r => Relations(index.Read(r.Id), 128).Contains((Target, cpu))).Select(r => r.Id).ToArray();
            if (!ClassicModbusBlocks.TryGetValue(label, out uint number) || programs is not [var fb]
                || expectedFb.HasValue && expectedFb != fb || One(Relations(data, 72), 0x1200c).Type != 0x221608
                || !uses.Contains((0x222610u, parent)))
                throw new InvalidDataException($"经典 Modbus 声明 {key} 的注册、PLC 或引用不符。");
            var program = index.Read(fb);
            if (Text(program, 72, 40) != (number == 4 ? "SFB" : "FB") || Text(program, 104, 38) != name
                || U32(Segment(program, 104), 33) != number || One(Relations(program, 128), 0x22260c) != key)
                throw new InvalidDataException($"经典 Modbus 声明 {name} 未绑定到所属 PLC 的功能块。");
            if (parts.TryGetValue(key.ToString(), out var prior)) return prior;
            var root = Payload(data, true);
            if (root?.Name != "Root" || (long?)root.Element("Offsets")?.Attribute("stdSize") is not > 0)
                throw new InvalidDataException($"经典 Modbus 声明 {name} 缺少标准布局。");
            var slots = uses.Where(r => r.Kind == UsedParts).Select(r => r.Id).ToArray();
            var bindings = root.Elements("Externals").Elements("ExternalType").ToDictionary(x => Slot(x, slots));
            if (slots.Where(k => k != default).Count() != bindings.Count)
                throw new NotSupportedException($"经典 Modbus 接口 {name} 引用了尚未核验的外部类型。");
            foreach (var section in root.Elements("Member"))
            {
                string sectionName = Required(section, "Name");
                if (sectionName == "Temp") continue;
                if (sectionName is not ("Input" or "Output" or "InOut" or "Static") || (long?)section.Attribute("StdO") != 0)
                    throw new InvalidDataException($"经典 Modbus 分区 {sectionName} 的布局不符。");
                Normalize(section, sectionName);
            }
            parts.Add(key.ToString(), root);
            return root;

            void Normalize(XElement container, string section)
            {
                foreach (var member in container.Elements("Member").ToArray())
                {
                    string field = Required(member, "Name"), rid = Required(member, "RID");
                    var offset = (long?)member.Attribute("StdO");
                    if (offset is null or < 0) throw new InvalidDataException($"经典 Modbus 字段 {field} 缺少位置。");
                    if (member.Attribute("AtMemberID") is { } alias && (string?)member.Attribute("Accessibility") == "Private")
                    {
                        if (member.Attribute("MFlags") != null || !container.Elements("Member").Any(m =>
                            (string?)m.Attribute("ID") == alias.Value && (int?)m.Attribute("MFlags") == 7 && (long?)m.Attribute("StdO") == offset))
                            throw new InvalidDataException($"经典 Modbus 覆盖 {field} 与原字段不符。");
                        member.Remove();
                        continue;
                    }
                    if ((int?)member.Attribute("MFlags") != 7 || member.Attribute("Accessibility") != null || member.Attribute("AtMemberID") != null)
                        throw new NotSupportedException($"经典 Modbus 字段 {field} 的可见性未核验。");
                    if (rid.StartsWith("0x0209FE", StringComparison.Ordinal) && member.Elements("Member").Any())
                    {
                        if (member.Element("Offsets")?.Attribute("stdSize") == null || ((int?)member.Attribute("n") != member.Elements("Member").Count()))
                            throw new InvalidDataException($"经典 Modbus 结构 {field} 的成员或大小不符。");
                        if (member.Attribute("Type") == null) member.SetAttributeValue("Type", "Struct");
                        else if (!Required(member, "Type").EndsWith(" of Struct", StringComparison.Ordinal))
                            throw new NotSupportedException($"经典 Modbus 结构 {field} 的数组类型不符。");
                        Normalize(member, section);
                    }
                    else if (rid.StartsWith("0x0205", StringComparison.Ordinal) || rid == "0x02030004")
                    {
                        int slot = Slot(member, slots);
                        string childName = Required(member, "Type");
                        bool knownChild = (name, childName) is ("MODBUSPN", "MOD_CLI" or "MOD_SERV" or "TON")
                            or ("MOD_CLI" or "MOD_SERV", "TCON" or "TSEND" or "TRCV" or "TDISCON" or "TON");
                        if (!knownChild || slots[slot].Type != Interface || !bindings.TryGetValue(slot, out var entry)
                            || Required(entry, "Name") != childName || Required(entry, "BlockClass") != "FB"
                            || !entry.Elements("Usage").Any(u => (string?)u.Attribute("Name") == field
                                && (string?)u.Attribute("Path") == Required(member, "ID")))
                            throw new InvalidDataException($"经典 Modbus 子实例 {field} 的引用不符。");
                        string childLabel = Text(index.Read(slots[slot]), 44, 6);
                        if (TypeName(childLabel) != childName || !ClassicModbusBlocks.TryGetValue(childLabel, out uint childNumber)
                            || rid != $"0x{((childNumber == 4 ? 0x02030000u : 0x02050000u) | childNumber):X8}")
                            throw new InvalidDataException($"经典 Modbus 子实例 {field} 的操作数不符。");
                        ClassicModbusInterface(slots[slot], key);
                        root.Add(new XElement("External", new XAttribute("Name", childName), new XAttribute("Key", slots[slot])));
                    }
                    else
                    {
                        DecodeType(member, field, Required(member, "ID"), slots, bindings);
                        if ((section, rid) is ("Input", "0x02000019") or ("InOut", "0x02000016"))
                            member.SetAttributeValue("ClassicFormal", true);
                    }
                }
            }
        }

        // In the 3.1.5 interface the communication instances are visible. The same
        // parameter type is expanded in Static but remains a single reference in InOut.
        private void BindS71200ModbusType(ObjectId parent, ObjectId target, string owner,
            string label, byte[] declaration, XElement binding)
        {
            (string Class, string Rid)? type = (owner, label) switch
            {
                ("MB_SERVER" or "MB_CLIENT", "_BIVE:T_CON/3.0.1/09903e0f-3f3e-4e53-9af1-a490c4ab7cff") => ("FB", "0x02030066"),
                ("MB_SERVER" or "MB_CLIENT", "_BIVE:T_DISCON/2.1.11/89532ded-04e8-41c9-ac0e-0ed50a5c06db") => ("FB", "0x02030067"),
                ("MB_SERVER" or "MB_CLIENT", "_BIVE:T_SEND/3.0.2/95a4510d-ae47-4ae1-9fcd-cbd5f947528b") => ("FB", "0x02030064"),
                ("MB_SERVER" or "MB_CLIENT", "_BIVE:T_RCV/3.0.3/193e6c8c-49ad-41d7-a489-c787c53c2266") => ("FB", "0x02030065"),
                ("MB_SERVER" or "MB_CLIENT" or "T_CON", "_BIVE:TCON_Param/1.0.4/74f83f3a-0b64-4f9f-bd53-107a5fbb0c1a") => ("UDT", "0x02000203"),
                ("T_SEND" or "T_RCV", "_BIVE:TADDR_Param/1.0.3/7775ce31-475e-4def-b6f5-fc0f2841afed") => ("UDT", "0x02000202"),
                _ => null
            };
            if (type is not { } match) return;
            string name = TypeName(label);
            if (Required(binding, "Name") != name || Required(binding, "BlockClass") != match.Class
                || !Relations(declaration, 76).Contains((0x222610u, parent)))
                throw new InvalidDataException($"通信类型 {name} 的库归属或反向引用不符。");
            systemTypes[target] = name;
            binding.SetAttributeValue("ModbusOperand", match.Rid);
        }

        // The Modbus libraries keep AT overlays and dynamic-only dependencies alongside DB tags.
        private void SelectModbusMembers(ObjectId key, XElement root, ObjectId[] slots, HashSet<int> used, bool zeroFlagHidden)
        {
            var section = RequiredSection(root, "Static");
            Dictionary<string, XElement> members = new(StringComparer.Ordinal);
            foreach (var member in section.Elements("Member"))
            {
                string id = Required(member, "ID");
                if (!members.TryAdd(id, member))
                    throw new InvalidDataException($"Modbus 静态区存在重复的成员编号 {id}。");
            }
            bool v21Client = optimizedV21S71500 && Text(index.Read(key), 44, 6) == V21ModbusClient;
            bool v14 = optimizedS71200V14 && Text(index.Read(key), 44, 6) is V14ModbusClient or V14ModbusServer;
            var hidden = members.Values.Where(m => (string?)m.Attribute("Accessibility") switch
            {
                null => zeroFlagHidden && (string?)m.Attribute("MFlags") == "0",
                "Private" => true,
                "Internal" => (string?)m.Attribute("MFlags") switch
                {
                    "4" => false, "20" when v14 || V19S71500 || v21Client => false, "0" or "32" => true,
                    _ => throw new NotSupportedException("未知的 Modbus 内部成员可见性。")
                },
                _ => throw new NotSupportedException("未知的 Modbus 成员访问属性。")
            }).ToHashSet();
            var overlays = hidden.Where(m => m.Attribute("AtMemberID") != null).ToArray();
            if ((int?)section.Attribute("n") != members.Count
                || (int?)section.Attribute("ATMember") != overlays.Length
                || (int?)section.Attribute("Hidden") != hidden.Count - overlays.Length
                || overlays.Any(m => (string?)m.Attribute("Accessibility") != "Private"
                    || !members.TryGetValue(Required(m, "AtMemberID"), out var target) || hidden.Contains(target)))
                throw new InvalidDataException("Modbus 静态区的成员数、可见性或 AT 目标不符。");

            bool compactSocketNames = v14 || optimizedS71200V151 || optimizedV18Family == "S71200.CPU"
                || projectVersion == V17.Version && Text(index.Read(cpu), 64, 38) == "S71200.CPU";

            foreach (var binding in root.Elements("Externals").Elements("ExternalType").ToArray())
            {
                int slot = Slot(binding, slots);
                var id = slots[slot];
                string name = Required(binding, "Name");
                if (id.Type != Interface)
                    throw new InvalidDataException($"Modbus 外部类型 {name} 的接口槽无效。");
                if (v14 && binding.Attribute("BlockClass") != null)
                    throw new InvalidDataException($"V14 Modbus 外部类型 {name} 的类别不符。");
                var library = index.Read(id);
                string label = Text(library, 44, 6);
                bool v21Timer = v21Client && label == "_BIVE:IEC_TIMER/1.0.8/b68d17d6-3fcc-4468-818a-b36d847990bb"
                    && (library[26], library[27]) == (0x21, 0x12) && U32(library, 76) == 0
                    && ObjectVector(library, 152).Contains(key);
                bool g2Timer = optimizedG2V20 && label == "_BIVE:IEC_TIMER/1.0.8/b68d17d6-3fcc-4468-818a-b36d847990bb";
                if (g2Timer) CheckRegisteredType(key, id, library);
                if (One(Relations(library, 72), 0x1200c).Type != 0x221608 || TypeName(label) != name
                    || !(V19S71500 && label == V19IecTimer)
                        && !v21Timer && !g2Timer && !Relations(library, 76).Contains((0x222610u, key)) && !V16TimerHasUse(library, label, key))
                    throw new InvalidDataException($"Modbus 外部类型 {name} 的库归属或反向引用不符。");
                bool visible = false;
                var usages = binding.Elements("Usage").ToArray();
                if (usages.Length == 0)
                    throw new InvalidDataException($"Modbus 类型 {name} 缺少用途记录。");
                foreach (var usage in usages)
                {
                    if ((string?)usage.Attribute("Section") == "Dynamic") continue;
                    if (usage.Attribute("Section") != null || !members.TryGetValue(Required(usage, "Path"), out var member)
                        || (int?)member.Attribute("SubPartIndex") != slot || Required(member, "Name") != Required(usage, "Name"))
                        throw new InvalidDataException($"Modbus 类型 {name} 的用途与成员不符。");
                    if (name == "IEC_TIMER" && !hidden.Contains(member))
                    {
                        if (!v14 && (string?)binding.Attribute("BlockClass") != "UDT" || (string?)member.Attribute("Type") != "TON_TIME"
                            || Required(member, "RID") != "0x0200001F")
                            throw new InvalidDataException($"Modbus 定时器 {Required(member, "Name")} 的类型不符。");
                        member.SetAttributeValue("Type", name);
                    }
                    visible |= !hidden.Contains(member);
                }
                if (!visible)
                {
                    if (!used.Add(slot)) throw new InvalidDataException($"重复的 Modbus 外部类型槽 {slot}。");
                    binding.Remove();
                    continue;
                }
                if (v14)
                {
                    string kind = name is "IEC_TIMER" or "TDiag_Status" ? "UDT" : "FB";
                    if (name != "IEC_TIMER" && !IsV17ConnectionChild(label, name, kind))
                        throw new InvalidDataException($"V14 Modbus 通信类型 {name} 的版本不符。");
                    binding.SetAttributeValue("BlockClass", kind);
                }
                string version = name switch
                {
                    "IEC_TIMER" when v14 => "1.0.5",
                    "IEC_TIMER" when v21Timer || g2Timer => "1.0.8",
                    "MB_DataArea" when optimizedG2V20 && label == G2MbDataArea => "1.0.4",
                    _ when (v21Client || optimizedG2V20) && V21StandardLibraries.ContainsKey(label) && CommunicationVersions.ContainsKey(name) => CommunicationVersions[name],
                    "T_CON" when compactSocketNames && label == "_BIVE:T_CON/4.0.3/882fcf07-3dde-4b7d-b067-5b5dc9898641" => "4.0.3",
                    "T_SEND" when compactSocketNames && label == "_BIVE:T_SEND/4.0.1/54124aa6-3b0b-4635-a073-60379296182c" => "4.0.1",
                    "T_RCV" when compactSocketNames && label == "_BIVE:T_RCV/4.0.1/1d235d5b-5a99-4c32-bbb2-c1351e731786" => "4.0.1",
                    "T__CON" => "4.0.3", "T__SEND" or "T__RCV" => "4.0.1", "T_DIAG" or "T_RESET" => "1.2.0",
                    "T_DISCON" => "2.1.11", "TDiag_Status" => "1.0.2", "MB_DataArea" => "1.0.3",
                    "IEC_TIMER" when s71500V16 && label == V16IecTimer => "1.0.6", "IEC_TIMER" => "1.0.7",
                    _ => throw new NotSupportedException($"尚未核验 Modbus 类型 {name} 的可见接口。")
                };
                if (!label.StartsWith($"_BIVE:{name}/{version}/", StringComparison.Ordinal))
                    throw new NotSupportedException($"尚未核验 Modbus 的库接口 {label}。");
                systemTypes[id] = name;
            }
            foreach (var member in hidden) member.Remove();
            section.SetAttributeValue("n", members.Count - hidden.Count);
        }
    }
}
