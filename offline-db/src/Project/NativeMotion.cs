using System.Xml.Linq;
using static Ss.OfflineDb.NativeIndex;

namespace Ss.OfflineDb;

internal static partial class NativeProject
{
    private sealed partial class InterfaceReader
    {
        private static readonly Dictionary<string, uint> MotionV2Numbers = new(StringComparer.Ordinal)
        {
            ["MC_HOME"] = 1201, ["MC_MOVEABSOLUTE"] = 1202, ["MC_MOVEJOG"] = 1203,
            ["MC_POWER"] = 1206, ["MC_RESET"] = 1207
        };

        private static readonly Dictionary<string, (string Name, uint Number, string BlockClass)> MotionV6 = new(StringComparer.Ordinal)
        {
            ["_BIVE:MC_Power/6.0.2/3cbfa48a-8116-4e76-ba26-d80e5aabdcb1"] = ("MC_Power", 1107, "FB"),
            ["_BIVE:MC_Home/6.0.2/fa121c16-e4dc-46e8-a56f-cb8f175594a2"] = ("MC_Home", 1101, "FB"),
            ["_BIVE:MC_Halt/6.0.1/6be90736-0da8-4ee0-9dce-7733629f86b0"] = ("MC_Halt", 1100, "FB.BMC.MC_Halt.V6"),
            ["_BIVE:MC_MoveAbsolute/6.0.3/eee960ac-802f-4fe4-99a7-1197868c8a32"] = ("MC_MoveAbsolute", 1102, "FB")
        };

        private static readonly Dictionary<string, uint> MotionV7 = new(StringComparer.Ordinal)
        {
            ["_BIVE:MC_Power/7.0.1/e91df860-9909-4a9b-980c-e2cb231464c6"] = 1107,
            ["_BIVE:MC_Reset/7.0.1/792eeefd-4164-4ad4-b1fb-75addf14fcb3"] = 1108,
            ["_BIVE:MC_Home/7.0.1/bd7dd413-fd04-478e-b7f2-b8288620083e"] = 1101,
            ["_BIVE:MC_MoveAbsolute/7.0.2/8780d645-b810-41ae-8fc7-305bfd9bea56"] = 1102,
            ["_BIVE:MC_MoveJog/7.0.1/95b35ad9-e4c4-4714-8af1-3764682df17e"] = 1103
        };

        private static readonly Dictionary<string, uint> MotionV8 = new(StringComparer.Ordinal)
        {
            ["_BIVE:MC_Power/8.0.2/5b245183-9290-45e0-b982-ba8af7ed567e"] = 1107,
            ["_BIVE:MC_Reset/8.0.2/a4b65eaa-f6fe-412e-a81e-d0f3afc18f45"] = 1108,
            ["_BIVE:MC_MoveJog/8.0.2/b489cb25-aaa2-4bbf-afd6-b4b3f1c128a3"] = 1103,
            ["_BIVE:MC_MoveRelative/8.0.2/e52b0a46-b686-45ea-9fde-80bf7d13e3f7"] = 1104
        };

        private static readonly Dictionary<string, uint> SmcV6 = new(StringComparer.Ordinal)
        {
            ["_BIVE:MC_HALT/6.0.0/794a3e5e-2478-180f-76ff-e6feb82aebd3"] = 1200,
            ["_BIVE:MC_HOME/6.0.0/e48ca092-80c5-af63-6067-22bb986ec74b"] = 1201,
            ["_BIVE:MC_MOVEABSOLUTE/6.0.0/13c0620c-4b25-696d-d6d0-5b9a5d1ee0fc"] = 1202,
            ["_BIVE:MC_MOVEJOG/6.0.0/215256fe-57a5-ebec-41ab-17a773ded44d"] = 1203,
            ["_BIVE:MC_MOVERELATIVE/6.0.0/a75ecf59-e445-3217-d340-089f2ff7d3af"] = 1204,
            ["_BIVE:MC_MOVEVELOCITY/6.0.0/2e1811d2-7cf6-9adf-530e-9ee780fa4f43"] = 1205,
            ["_BIVE:MC_POWER/6.0.0/11dab67f-5b36-9bea-74e6-87aa7064f2c5"] = 1206,
            ["_BIVE:MC_RESET/6.0.0/4d2bd689-e256-41ef-3f54-bb00564fb7e0"] = 1207,
            ["_BIVE:MC_STOP/6.0.0/a37bd83d-0f76-a5b0-a9a2-67c9c92bf1c0"] = 1343
        };

        private bool TryMotionInstance(string label, out (string Name, uint Number, string BlockClass) registration)
        {
            registration = default;
            uint number = optimizedS71200V16 ? MotionV7.GetValueOrDefault(label)
                : optimizedV18Family == "S71200.CPU" ? MotionV8.GetValueOrDefault(label)
                : projectVersion == V20.Version && optimized && SmcV6.GetValueOrDefault(label) == 1205
                    && Text(index.Read(cpu), 64, 38) == "S71500.CPU" ? 1205u : 0u;
            if (number == 0) return false;
            string name = TypeName(label);
            registration = (name, number, projectVersion == V20.Version ? $"FB.SMC.{name}.V6.0" : "FB");
            return true;
        }

        private bool BindMotionExternal(ObjectId parent, ObjectId target, byte[] declaration,
            XElement root, XElement external, string name, string label)
        {
            if (!optimized || (string?)external.Attribute("BlockClass") != "FB") return false;
            bool smc = projectVersion == V20.Version && Text(index.Read(cpu), 64, 38) == "S71500.CPU";
            if (!smc && optimizedV18Family != "S71200.CPU") return false;
            var links = Relations(declaration, 76);
            if (name == "TO_PositioningAxis")
            {
                var types = links.Where(r => r.Kind == 0x22260b && r.Id.Type == 0x221005)
                    .Select(r => index.Read(r.Id)).Where(t => Relations(t, 108).Contains((Owner, cpu))).ToArray();
                if (types is not [var type] || Text(type, 64, 21) != name
                    || Text(type, 64, 25) != (smc ? "FBT.TO.SMC.TO_PositioningAxis.V6.0" : "FBT.BMC.TO_Axis_PTO.V8")
                    || One(Relations(type, 108), 0x22260c) != target || !links.Contains((0x222610u, parent))
                    || !MatchesMotionAxis(declaration, name, bmc: !smc))
                    throw new InvalidDataException("定位轴参数与本 PLC 的工艺对象引用不符。");
            }
            else if (smc && SmcV6.TryGetValue(label, out uint number) && TypeName(label) == name)
            {
                var programs = links.Where(r => r.Kind == 0x22260b && r.Id.Type == 0x221001)
                    .Select(r => r.Id).Where(id => Relations(index.Read(id), 128).Contains((Target, cpu))).ToArray();
                if (programs is not [var fb])
                    throw new InvalidDataException($"运动指令 {name} 未关联到本 PLC 的唯一 FB。");
                var child = ReadMotionFb(parent, target, declaration, fb, (name, number, $"FB.SMC.{name}.V6.0"));
                external.SetAttributeValue("MotionFbNumber", number);
                parts.TryAdd(target.ToString(), child);
                root.Add(new XElement("External", new XAttribute("Name", name), new XAttribute("Key", target)));
            }
            else return false;
            systemTypes[target] = name;
            return true;
        }

        private static void BindMotionPointers(XElement root, IReadOnlyDictionary<int, XElement> externals)
        {
            // A user FB stores references to the axis and any InOut UDT in the
            // same slot table. StdO on the UDT is not an inline data offset.
            BindOptimizedInOutUdtSlots(root, externals);
            int count = (int?)root.Element("Offsets")?.Attribute("SlotPointerCount") ?? 0;
            var seen = new HashSet<int>();
            foreach (var section in root.Elements("Member"))
            {
                string group = Required(section, "Name");
                var slots = section.Element("Offsets")?.Elements("o").ToArray() ?? [];
                var fields = section.Elements("Member").ToArray();
                for (int i = 0; i < fields.Length; i++)
                {
                    var field = fields[i];
                    bool axis = (bool?)field.Attribute("MotionObjectReference") == true;
                    if (!axis && (group != "InOut" || (string?)field.Attribute("RID") != "0x91000001")) continue;
                    string name = Required(field, "Name");
                    if (fields.Length != slots.Length || (int?)slots[i].Attribute("SlotNo") is not int slot
                        || slot < 0 || slot >= count || !seen.Add(slot) || slots[i].Attributes().Count() != 1
                        || !axis && (bool?)field.Attribute("ReferenceParameter") != true)
                        throw new InvalidDataException($"运动参数 {name} 的指针槽不符。");
                    if (axis && ((group, (int?)field.Attribute("MFlags")) is not (("Input", 527) or ("InOut", 76))
                        || !externals[(int)field.Attribute("SubPartIndex")!].Elements("Usage").Any(u =>
                            (string?)u.Attribute("Name") == name && (string?)u.Attribute("Path") == Required(field, "ID")
                            && (string?)u.Attribute("Section") == group)))
                        throw new InvalidDataException($"定位轴 {name} 的参数分区不符。");
                }
            }
        }

        private XElement ReadMotionFb(ObjectId instance, ObjectId target, byte[] declaration, ObjectId fb,
            (string Name, uint Number, string BlockClass) registration, ObjectId? block = null)
        {
            var program = index.Read(fb);
            var owners = Relations(program, 128);
            var uses = Relations(declaration, 76);
            if (One(Relations(declaration, 72), 0x1200c).Type != 0x221608 || One(owners, Target) != cpu
                || One(owners, Owner) != cpu || One(owners, 0x22260c) != target
                || Text(program, 72, 30) != registration.Name || Text(program, 104, 38) != registration.Name
                || Text(program, 72, 40) != registration.BlockClass || U32(Segment(program, 104), 33) != registration.Number
                || block is { } db && projectVersion is V16.Version or V18.Version or V20.Version
                    && !Relations(program, 132).Contains((0x22048u, db))
                || !uses.Contains((0x222610u, instance)) || !uses.Contains((0x22260bu, fb)))
                throw new InvalidDataException($"运动实例 {instance} 未绑定到本 PLC 的 {registration.Name} 库接口。");
            return ReadMotionParameters(target, declaration, registration.Name, uses, bmc: projectVersion != V20.Version);
        }

        private XElement ReadMotionV2(ObjectId parent, ObjectId target, XElement external, byte[] declaration, uint number)
        {
            string name = Required(external, "Name");
            var links = Relations(declaration, 76);
            var programs = links.Where(r => r.Kind == 0x22260b && r.Id.Type == 0x221001)
                .Select(r => index.Read(r.Id)).Where(fb => Relations(fb, 128).Contains((Target, cpu))).ToArray();
            if (Required(external, "BlockClass") != "FB" || !links.Contains((0x222610u, parent))
                || !Text(declaration, 44, 6).StartsWith($"_BIVE:{name}/2.0.0/", StringComparison.Ordinal)
                || programs is not [var program] || Text(program, 72, 40) != $"FB.SMC.{name}.V2.0"
                || Text(program, 72, 30) != name || U32(Segment(program, 104), 33) != number
                || One(Relations(program, 128), 0x22260c) != target)
                throw new NotSupportedException($"运动指令 {name} 与当前 PLC 的 V2.0 库接口不符。");
            if (parts.TryGetValue(target.ToString(), out var prior)) return prior;
            return ReadMotionParameters(target, declaration, name, links, bmc: false);
        }

        private XElement ReadMotionParameters(ObjectId target, byte[] declaration, string name,
            List<(uint Kind, ObjectId Id)> links, bool bmc)
        {
            var root = Payload(declaration, true);
            if (root?.Name != "Root") throw new InvalidDataException($"运动指令 {name} 缺少接口。");
            var slots = links.Where(r => r.Kind == UsedParts).Select(r => r.Id).ToArray();
            var bindings = root.Elements("Externals").Elements("ExternalType").ToDictionary(e => Slot(e, slots));
            var result = new XElement("Root");
            bool v14 = bmc && optimizedS71200V14;
            bool inlineVariant = v14 && slots.Length == 0 && name is "MC_ReadParam" or "MC_WriteParam";
            if (inlineVariant && !root.Elements("Member").Select(section =>
                    ((string?)section.Attribute("Name"), (int?)section.Attribute("SubPartIndex")))
                .SequenceEqual([("Input", 0), ("Output", 1), ("InOut", 2), ("Static", 3), ("Temp", 4)]))
                throw new InvalidDataException($"运动指令 {name} 的内嵌分区与声明不符。");
            foreach (var section in root.Elements("Member"))
            {
                string sectionName = Required(section, "Name");
                var fields = section.Elements("Member").ToArray();
                if (!inlineVariant && slots[Slot(section, slots)] != default
                    || fields.Length != ((int?)section.Attribute("n") ?? 0))
                    throw new InvalidDataException($"运动指令 {name}.{sectionName} 的内嵌字段数量不符。");
                var visible = new XElement("Member", new XAttribute("Name", sectionName));
                foreach (var field in fields)
                {
                    string param = Required(field, "Name");
                    int? flags = (int?)field.Attribute("MFlags");
                    if ((string?)field.Attribute("Accessibility") == "Private"
                        && (field.Elements("LibData").Any(d => (string?)d.Attribute("n") == "S7_Visible" && (string?)d.Attribute("v") == "false")
                            || v14 && (name, sectionName, param, flags) == ("MC_CommandTable", "Static", "FB_ID", 4)
                                && (string?)field.Attribute("RID") == "0x02000007" && !field.HasElements))
                        continue;
                    bool output = sectionName == "Output";
                    bool readParameterValue = v14 && (name, sectionName, param) == ("MC_ReadParam", "InOut", "Value");
                    bool optionalPin = bmc && projectVersion is V14.Version or V16.Version or V18.Version
                        && (sectionName, flags) is (("Input", 2055) or ("Output", 6151));
                    // S7_Visible controls the default display of optional pins. The V14
                    // ladder networks wire these pins to the public instance interface.
                    var annotations = field.Elements().Select(el =>
                        (el.Name.LocalName, (string?)el.Attribute("n"), (string?)el.Attribute("v")));
                    bool annotationMatches = optionalPin
                        ? annotations.SequenceEqual(output
                            ? [("LibData", "S7_Visible", "false"), ("LibData", "S7_ReadOnly", "true")]
                            : [("LibData", "S7_Visible", "false")])
                        : !field.HasElements || bmc && output
                            && annotations.SequenceEqual([("LibData", "S7_ReadOnly", "true")]);
                    if (sectionName is not ("Input" or "Output") && !readParameterValue || field.Attribute("Accessibility") != null
                        || (bmc ? !optionalPin && flags != (output ? 4103 : 7) : flags is not (7 or 39)) || !annotationMatches)
                        throw new NotSupportedException($"运动指令字段 {name}.{param} 的可见性未核验。");
                    if (param == "Axis" || v14 && (name, param) == ("MC_CommandTable", "CommandTable"))
                    {
                        int slot = Slot(field, slots);
                        string axis = Required(field, "Type");
                        var axisRecord = index.Read(slots[slot]);
                        if (sectionName != "Input" || (param, axis, Required(field, "RID")) is not
                                (("Axis", "TO_Axis", "0x02040034") or ("Axis", "TO_SpeedAxis", "0x02040035")
                                 or ("Axis", "TO_PositioningAxis", "0x02040036") or ("CommandTable", "TO_CommandTable", "0x02040038"))
                                && !(projectVersion == V20.Version && name == "MC_RESET" && axis == "TO_Object"
                                    && Required(field, "RID") == "0x0204003E")
                            || !bindings.TryGetValue(slot, out var binding) || Required(binding, "Name") != axis
                            || !IsMotionV6FbBinding(binding)
                            || !binding.Elements("Usage").Any(u =>
                                (string?)u.Attribute("Path") == Required(field, "ID") && (string?)u.Attribute("Name") == param
                                && (string?)u.Attribute("Section") == sectionName)
                            || slots[slot].Type != Interface || !Relations(axisRecord, 76).Contains((0x222610u, target))
                            || !MatchesMotionAxis(axisRecord, axis, bmc))
                            throw new InvalidDataException($"运动指令 {name} 的工艺对象引用与版本化接口不符。");
                        field.SetAttributeValue("MotionObjectReference", true);
                    }
                    else
                    {
                        if (field.Attribute("SubPartIndex") != null)
                            throw new NotSupportedException($"运动指令 {name}.{param} 的外部类型未核验。");
                        DecodeType(field, param, Required(field, "ID"), slots, bindings);
                        if (v14 && (string?)field.Attribute("Type") == "Variant"
                            && (name, sectionName, param, (int?)field.Attribute("SlotNo")) is
                                (("MC_WriteParam" or "MC_ReadParam", "Input", "Parameter", 0)
                                 or ("MC_WriteParam", "Input", "Value", 1) or ("MC_ReadParam", "InOut", "Value", 1)))
                            field.SetAttributeValue("SymbolicVariant", true);
                    }
                    visible.Add(field);
                }
                if (visible.HasElements) result.Add(visible);
            }
            return result;
        }

        private bool MatchesMotionAxis(byte[] record, string axis, bool bmc)
        {
            string label = Text(record, 44, 6);
            if (!bmc && projectVersion != V20.Version)
                return label.StartsWith($"_BIVE:{axis}/2.0.0/", StringComparison.Ordinal);
            string kind = projectVersion switch
            {
                V16.Version => PositioningAxisV7Db,
                V18.Version => PositioningAxisV8Db,
                V20.Version => SmcAxisV6Db,
                _ => PositioningAxisV6Db
            };
            return label == MotionRegistration(kind, axis);
        }
    }
}
