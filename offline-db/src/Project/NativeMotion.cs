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

        private XElement ReadMotionV6(ObjectId instance, ObjectId target, byte[] declaration, ObjectId fb,
            (string Name, uint Number, string BlockClass) registration)
        {
            var program = index.Read(fb);
            var owners = Relations(program, 128);
            var uses = Relations(declaration, 76);
            if (One(Relations(declaration, 72), 0x1200c).Type != 0x221608 || One(owners, Target) != cpu
                || One(owners, Owner) != cpu || One(owners, 0x22260c) != target
                || Text(program, 72, 30) != registration.Name || Text(program, 104, 38) != registration.Name
                || Text(program, 72, 40) != registration.BlockClass || U32(Segment(program, 104), 33) != registration.Number
                || !uses.Contains((0x222610u, instance)) || !uses.Contains((0x22260bu, fb)))
                throw new InvalidDataException($"运动实例 {instance} 未绑定到本 PLC 的 {registration.Name} 库接口。");
            return ReadMotionParameters(target, declaration, registration.Name, uses, v6: true);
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
            return ReadMotionParameters(target, declaration, name, links, v6: false);
        }

        private XElement ReadMotionParameters(ObjectId target, byte[] declaration, string name,
            List<(uint Kind, ObjectId Id)> links, bool v6)
        {
            var root = Payload(declaration, true);
            if (root?.Name != "Root") throw new InvalidDataException($"运动指令 {name} 缺少接口。");
            var slots = links.Where(r => r.Kind == UsedParts).Select(r => r.Id).ToArray();
            var bindings = root.Elements("Externals").Elements("ExternalType").ToDictionary(e => Slot(e, slots));
            var result = new XElement("Root");
            bool v14 = v6 && optimizedS71200V14;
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
                    bool optionalPin = v14 && (sectionName, flags) is (("Input", 2055) or ("Output", 6151));
                    // S7_Visible controls the default display of optional pins. The V14
                    // ladder networks wire these pins to the public instance interface.
                    var annotations = field.Elements().Select(el =>
                        (el.Name.LocalName, (string?)el.Attribute("n"), (string?)el.Attribute("v")));
                    bool annotationMatches = optionalPin
                        ? annotations.SequenceEqual(output
                            ? [("LibData", "S7_Visible", "false"), ("LibData", "S7_ReadOnly", "true")]
                            : [("LibData", "S7_Visible", "false")])
                        : !field.HasElements || v6 && output
                            && annotations.SequenceEqual([("LibData", "S7_ReadOnly", "true")]);
                    if (sectionName is not ("Input" or "Output") && !readParameterValue || field.Attribute("Accessibility") != null
                        || (v6 ? !optionalPin && flags != (output ? 4103 : 7) : flags is not (7 or 39)) || !annotationMatches)
                        throw new NotSupportedException($"运动指令字段 {name}.{param} 的可见性未核验。");
                    if (param == "Axis" || v14 && (name, param) == ("MC_CommandTable", "CommandTable"))
                    {
                        int slot = Slot(field, slots);
                        string axis = Required(field, "Type");
                        var axisRecord = index.Read(slots[slot]);
                        if (sectionName != "Input" || (param, axis, Required(field, "RID")) is not
                                (("Axis", "TO_Axis", "0x02040034") or ("Axis", "TO_SpeedAxis", "0x02040035")
                                 or ("Axis", "TO_PositioningAxis", "0x02040036") or ("CommandTable", "TO_CommandTable", "0x02040038"))
                            || !bindings.TryGetValue(slot, out var binding) || Required(binding, "Name") != axis
                            || !(v6 ? IsMotionV6FbBinding(binding) : (string?)binding.Attribute("BlockClass") == "FB")
                            || !binding.Elements("Usage").Any(u =>
                                (string?)u.Attribute("Path") == Required(field, "ID") && (string?)u.Attribute("Name") == param
                                && (string?)u.Attribute("Section") == sectionName)
                            || slots[slot].Type != Interface || !Relations(axisRecord, 76).Contains((0x222610u, target))
                            || (v6 ? Text(axisRecord, 44, 6) != MotionTechnologyV6Registration(axis)
                                : !Text(axisRecord, 44, 6).StartsWith($"_BIVE:{axis}/2.0.0/", StringComparison.Ordinal)))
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
    }
}
