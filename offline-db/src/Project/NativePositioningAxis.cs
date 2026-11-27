using System.Xml.Linq;
using static Ss.OfflineDb.NativeIndex;

namespace Ss.OfflineDb;

internal static partial class NativeProject
{
    private sealed partial class InterfaceReader
    {
        private static string MotionTechnologyV6Registration(string name) => name switch
        {
            "TO_PositioningAxis" => "_BIVE:TO_PositioningAxis/6.0.1/624133b5-a5f3-4a9a-9f47-fdf8e9ea06f0",
            "TO_SpeedAxis" => "_BIVE:TO_SpeedAxis/6.0.4/94747594-7dc0-408a-98ae-3121ac799cd2",
            "TO_Axis" => "_BIVE:TO_Axis/5.0.4/3c2831f1-aec4-4e31-8135-e75556c88ed2",
            "TO_AnyMotionObject" => "_BIVE:TO_AnyMotionObject/5.0.4/f9a0379a-ce20-4736-848a-68a20423a95a",
            "TO_CommandTable" => "_BIVE:TO_CommandTable/6.0.1/9c2dbd6d-7ee1-459f-ba6b-b8122f63b234",
            _ => throw new NotSupportedException($"未知的运动工艺对象 V6 类型 {name}。")
        };

        private bool IsMotionV6FbBinding(XElement binding) => optimizedS71200V14
            ? binding.Attribute("BlockClass") == null && (string?)binding.Attribute("IsMultiFB") == "1"
            : (string?)binding.Attribute("BlockClass") == "FB";

        private XElement LoadMotionTechnologyV6(ObjectId block, ObjectId instance, ObjectId library, ObjectId instanceType, bool commandTable)
        {
            if (instanceType.Type != 0x221005 || !Relations(index.Read(instanceType), 112).Contains((0x222017u, block)))
                throw new InvalidDataException("运动工艺对象 V6 类型没有关联当前工艺 DB。");

            var layers = new Stack<XElement>();
            var consumer = instance;
            var key = library;
            (string Name, string TypeClass, string Parent, string BaseRid) anyMotion =
                ("TO_AnyMotionObject", "FBT.BMC.TO_AnyMotionObject.V5", "", "");
            (string Name, string TypeClass, string Parent, string BaseRid)[] hierarchy = commandTable
                ? [("TO_CommandTable", "FBT.BMC.TO_CommandTable.V6", "TO_AnyMotionObject", "0x02040033"), anyMotion]
                : [
                    ("TO_PositioningAxis", "FBT.BMC.TO_Axis_PTO.V6", "TO_SpeedAxis", "0x02040035"),
                    ("TO_SpeedAxis", "FBT.BMC.TO_SpeedAxis.V6", "TO_Axis", "0x02040034"),
                    ("TO_Axis", "FBT.BMC.TO_Axis.V5", "TO_AnyMotionObject", "0x02040033"),
                    anyMotion
                ];
            foreach (var (name, typeClass, parent, baseRid) in hierarchy)
            {
                var source = index.Read(key);
                var uses = Relations(source, 76);
                var types = uses.Where(r => r.Kind == 0x22260b && r.Id.Type == 0x221005)
                    .Select(r => (r.Id, Data: index.Read(r.Id))).Where(t => Relations(t.Data, 108).Contains((Owner, cpu))).ToArray();
                if (Text(source, 44, 6) != MotionTechnologyV6Registration(name) || !uses.Contains((0x222610u, consumer))
                    || types is not [var type] || key == library && type.Id != instanceType
                    || Text(type.Data, 64, 21) != name || Text(type.Data, 64, 25) != typeClass
                    || One(Relations(type.Data, 108), 0x22260c) != key)
                    throw new InvalidDataException($"运动工艺对象 V6 的 {name} 库修订或所属 PLC 不符。");

                var root = Payload(source, true);
                if (root?.Name != "Root") throw new InvalidDataException($"运动工艺对象类型 {name} 缺少声明。");
                var bases = root.Elements("Member").Where(m => m.Attribute("RID") != null).ToArray();
                if (parent.Length == 0 ? bases.Length != 0 : bases.Length != 1)
                    throw new InvalidDataException($"运动工艺对象 V6 的 {name} 基类型不唯一。");
                var declaration = TechnologyInterface(key, source, sections: true, axisV6: true);
                if (!declaration.Elements("Member").Select(m => Required(m, "Name")).SequenceEqual(["Input", "Output", "InOut", "Static"])
                    || declaration.Elements("Member").Take(3).Any(m => m.HasElements))
                    throw new InvalidDataException($"运动工艺对象 V6 的 {name} 区段不符。");
                layers.Push(declaration);
                if (parent.Length == 0) break;
                var inherited = bases[0];
                var slots = uses.Where(r => r.Kind == UsedParts).Select(r => r.Id).ToArray();
                int slot = Slot(inherited, slots);
                var binding = root.Elements("Externals").Elements("ExternalType").SingleOrDefault(e => (int?)e.Attribute("SubPartIndex") == slot);
                if (Required(inherited, "Name") != "Base" || Required(inherited, "Type") != parent || Required(inherited, "RID") != baseRid
                    || slots[slot].Type != Interface || binding == null || Required(binding, "Name") != parent
                    || !IsMotionV6FbBinding(binding) || binding.Elements("Usage").ToArray() is not [var use]
                    || Required(use, "Path") != Required(inherited, "ID") || Required(use, "Name") != "Base" || Required(use, "Section") != "Undef")
                    throw new InvalidDataException($"运动工艺对象 V6 的 {name} 继承绑定不符。");
                consumer = key;
                key = slots[slot];
            }
            return new XElement("Root", layers.SelectMany(l => l.Elements("External")),
                new XElement("Member", new XAttribute("Name", "Static"),
                    layers.SelectMany(l => l.Elements("Member").Single(m => Required(m, "Name") == "Static").Elements("Member"))));
        }

        private XElement LoadPositioningAxis(ObjectId block, ObjectId instance, ObjectId library, ObjectId instanceType)
        {
            if (instanceType.Type != 0x221005 || !Relations(index.Read(instanceType), 112).Contains((0x222017u, block)))
                throw new InvalidDataException("定位轴类型没有关联当前工艺 DB。");

            // Base is an inheritance link. Both inherited and local variables are addressed on the axis itself.
            var members = new Stack<XElement[]>();
            var consumer = instance;
            var key = library;
            foreach (var (name, revision, parent, baseRid) in new[]
            {
                ("TO_PositioningAxis", "d3b2eb2c-63e3-2d61-ca47-1894afcd0242", "TO_SpeedAxis", "0x02040035"),
                ("TO_SpeedAxis", "18b6cfe0-dcc4-9bae-61f8-bbec377dcaa3", "TO_Axis", "0x02040034"),
                ("TO_Axis", "b6b21455-a96c-aee8-5974-d29c54782ab7", "", "")
            })
            {
                var source = index.Read(key);
                var uses = Relations(source, 76);
                var types = uses.Where(r => r.Kind == 0x22260b && r.Id.Type == 0x221005)
                    .Select(r => (r.Id, Data: index.Read(r.Id))).Where(t => Relations(t.Data, 108).Contains((Owner, cpu))).ToArray();
                if (Text(source, 44, 6) != $"_BIVE:{name}/2.0.0/{revision}" || !uses.Contains((0x222610u, consumer))
                    || types is not [var type] || key == library && type.Id != instanceType
                    || Text(type.Data, 64, 21) != name || Text(type.Data, 64, 25) != $"FBT.TO.SMC.{name}.V2.0"
                    || One(Relations(type.Data, 108), 0x22260c) != key)
                    throw new InvalidDataException($"定位轴库 {name} 的修订或所属 PLC 不符。");

                var root = Payload(source, true);
                if (root?.Name != "Root") throw new InvalidDataException($"定位轴类型 {name} 缺少声明。");
                var slots = uses.Where(r => r.Kind == UsedParts).Select(r => r.Id).ToArray();
                var bindings = root.Elements("Externals").Elements("ExternalType").ToDictionary(e => Slot(e, slots));
                var sections = root.Elements("Member").Where(m => m.Attribute("RID") == null).ToArray();
                if (!sections.Select(m => Required(m, "Name")).SequenceEqual(["Input", "Output", "InOut", "Static"])
                    || sections.Take(3).Any(m => m.Elements("Member").Any())
                    || sections.Any(m => ((int?)m.Attribute("n") ?? 0) != m.Elements("Member").Count()
                        || slots.Length != 0 && slots[Slot(m, slots)] != default))
                    throw new InvalidDataException($"定位轴类型 {name} 的区段与内嵌声明不符。");
                var fields = sections[^1].Elements("Member").ToArray();
                foreach (var field in fields.SelectMany(f => f.DescendantsAndSelf("Member")))
                    DecodeAxisField(field, slots, bindings);
                members.Push(fields);

                var bases = root.Elements("Member").Where(m => m.Attribute("RID") != null).ToArray();
                if (parent.Length == 0)
                {
                    if (bases.Length != 0 || slots.Length != 0 || bindings.Count != 0)
                        throw new InvalidDataException("TO_Axis 存在未知的基类型。");
                    break;
                }
                if (bases is not [var inherited] || Required(inherited, "Type") != parent || Required(inherited, "Name") != "Base"
                    || Required(inherited, "RID") != baseRid || bindings.Count != 1)
                    throw new InvalidDataException($"{name} 的基类型与定位轴继承关系不符。");
                int slot = Slot(inherited, slots);
                if (!bindings.TryGetValue(slot, out var external) || Required(external, "Name") != parent
                    || Required(external, "BlockClass") != "FB" || external.Elements("Usage").ToArray() is not [var use]
                    || Required(use, "Path") != Required(inherited, "ID") || Required(use, "Name") != "Base"
                    || Required(use, "Section") != "Undef" || slots[slot].Type != Interface)
                    throw new InvalidDataException($"{name} 未绑定到声明的轴基类型。");
                consumer = key;
                key = slots[slot];
            }
            return new XElement("Root", new XElement("Member", new XAttribute("Name", "Static"), members.SelectMany(m => m)));
        }

        private void DecodeAxisField(XElement member, ObjectId[] slots, IReadOnlyDictionary<int, XElement> bindings)
        {
            string name = Required(member, "Name");
            if (((int?)member.Attribute("MFlags") & 4) != 4 || member.Attribute("Accessibility") != null)
                throw new NotSupportedException($"定位轴成员 {name} 的可见性未经核验。");
            if (member.Attribute("SubPartIndex") == null)
            {
                if (member.Elements("Member").Any())
                    throw new InvalidDataException($"定位轴标量 {name} 含有子成员。");
                DecodeType(member, name, Required(member, "ID"), slots, bindings);
                return;
            }
            var declared = (string?)member.Attribute("Type");
            var count = member.Elements("Member").Count();
            if (!Required(member, "RID").StartsWith("0x0209", StringComparison.Ordinal)
                || (int?)member.Attribute("SubPartIndex") < slots.Length || count == 0 || count != (int?)member.Attribute("n")
                || declared != null && (!declared.StartsWith("Array[", StringComparison.Ordinal) || ElementType(declared) != "Struct"))
                throw new InvalidDataException($"定位轴结构 {name} 的内嵌成员与类型声明不符。");
            if (declared == null) member.SetAttributeValue("Type", "Struct");
        }
    }
}
