using System.Xml.Linq;
using static Ss.OfflineDb.NativeIndex;

namespace Ss.OfflineDb;

internal static partial class NativeProject
{
    private sealed partial class InterfaceReader
    {
        private static bool IsSharedSafetyRuntime(string label) => label is
            "_BIVE:F_CTRLD_12001500_FB_137_S71500/1.4.10/b81f17d7-d3af-4ff9-ba43-87865c0808e6"
            or "_BIVE:F_CTRL2_12001500_FB_136_S71500/1.4.22/35426667-37da-46f8-b61f-0db37b170e22"
            or "_BIVE:F_ETLI_12001500_FB_1214_S71500/2.0.23/48343f23-7092-40e3-9ce5-94a73faaa328"
            or "_BIVE:F_CTRLRT_12001500_FB_138_S71500/1.3.10/8e9ac5e8-72ef-49ae-8f7c-7583c6cae3c7";

        private bool BindOptimizedSafetyType(ObjectId consumer, ObjectId target, byte[] record, string label, XElement external)
        {
            if (!optimizedV21S71500 && !optimizedV20SafetyCpu && !(optimized && V19S71500)) return false;
            string name = Required(external, "Name");
            string? kind = (string?)external.Attribute("BlockClass");
            (string Operand, string Rid)? matched = V19S71500
                ? name is ("F_ACK_GL" or "FDBACK" or "F_FDBACK" or "ESTOP1" or "F_ESTOP1" or "F_MUT_P")
                    ? V19LibraryAlias(name, kind, label) : null
                : optimizedV20SafetyCpu ? V20SafetyAlias(name, kind, label) : V21SafetyAlias(name, kind, label);
            if (matched is not { } type) return false;
            var back = Relations(record, 76);
            var owner = One(Relations(index.Read(consumer), 72), UsedByBlock);
            if (owner.Type != 0x221001) return false;
            var fb = index.Read(owner);
            var links = Relations(fb, 128);
            if (Text(fb, 72, 40) != (kind == "FB" ? "FB.Safety" : "FB")) return false;
            if (One(links, Target) != cpu || One(links, CurrentInterface) != consumer || !back.Contains((0x222610u, consumer)))
                throw new InvalidDataException($"安全类型 {name} 未双向绑定当前 PLC 的接口 {consumer}。");
            if (kind == "FB")
            {
                var bound = back.Where(r => r.Kind == 0x22260b && r.Id.Type == 0x221001).Select(r => index.Read(r.Id))
                    .Where(p => Relations(p, 128).Contains((Target, cpu))).ToArray();
                if (bound is not [var program] || Text(program, 72, 40) != "FB.Safety"
                    || Text(program, 104, 38) != TypeName(label) || One(Relations(program, 128), 0x22260c) != target)
                    throw new InvalidDataException($"安全类型 {name} 未绑定当前 PLC 的库 FB。");
            }
            return BindLibraryAlias(external, target, name, type.Operand, type.Rid);
        }

        private static bool IsSafetySystemInfoRegistration(string registration) => registration is
            "_BIVE:F_CTRL1_12001500_FB_135_S71500/1.4.18/18f51480-caa4-445a-843c-4c08bcca0d08" or
            "_BIVE:F_CTRL1_12001500_FB_135_S71500/2.3.87/2663a1da-0f14-44a5-b4c2-667d83ce56a9";

        private XElement ReadSafetyInstance(ObjectId instance, ObjectId definition, byte[] bytes, ObjectId fb, bool system)
        {
            var program = index.Read(fb);
            var owner = Relations(bytes, 72);
            var fbLinks = Relations(program, 128);
            var uses = Relations(bytes, 76);
            if (Text(program, 72, 40) != "FB.Safety" || One(fbLinks, Target) != cpu
                || !uses.Contains((0x222610u, instance)))
                throw new InvalidDataException("优化安全实例与当前 PLC 的 FB 或接口不符。");

            string registration = Text(bytes, 44, 6);
            if (system)
            {
                if (!IsSafetySystemInfoRegistration(registration) && !(V19S71500 && IsV19SafetyLibrary(registration))
                    && !(optimizedV21S71500 && IsV21SafetyInstance(registration)) && !(optimizedV20SafetyCpu && IsV20SafetyInstance(registration))
                    && registration is not (
                    "_BIVE:F_CTRLD_12001500_FB_137_S71500/1.4.5/b81f17d7-d3af-4ff9-ba43-87865c0808e6" or
                    "_BIVE:F_CTRL2_12001500_FB_136_S71500/1.4.14/35426667-37da-46f8-b61f-0db37b170e22" or
                    "_BIVE:F_ETLI_12001500_FB_1214_S71500/1.3.13/b84d69a3-2bc0-4c8e-9ec1-8b86f2eb03b8" or
                    "_BIVE:F_ETLI_12001500_FB_1214_S71500/2.0.18/48343f23-7092-40e3-9ce5-94a73faaa328" or
                    "_BIVE:F_CTRLRT_12001500_FB_138_S71500/1.3.5/8e9ac5e8-72ef-49ae-8f7c-7583c6cae3c7"))
                    throw new NotSupportedException($"尚未核验安全实例库 {registration}。");
                if (One(owner, 0x1200c).Type != 0x221608 || One(fbLinks, 0x22260c) != definition
                    || !uses.Contains((0x22260bu, fb)) || Text(program, 104, 38) != TypeName(registration))
                    throw new InvalidDataException("安全实例的 FB 与系统库接口不符。");
            }
            else
            {
                var name = Text(program, 72, 30);
                if (!IsGeneratedSafetyName(name))
                    throw new NotSupportedException($"尚未核验安全 FB {name} 的接口。");
                if (One(fbLinks, CurrentInterface) != definition || One(owner, UsedByBlock) != fb || One(owner, Target) != cpu
                    || TypeName(registration) != name)
                    throw new InvalidDataException("安全实例没有引用同一 PLC 中该 FB 的当前接口。");
            }

            return VisibleSafetyInterface(definition, bytes, system);
        }

        private bool IsGeneratedSafetyName(string name) => name.StartsWith("F_PS_IN_", StringComparison.Ordinal)
            || optimizedV20SafetyCpu && (name.StartsWith("F_PS_INOUT_R_", StringComparison.Ordinal)
                || name.StartsWith("F_PS_INOUT_S_", StringComparison.Ordinal))
            || name.StartsWith("F_PS_OUT_", StringComparison.Ordinal) || System.Text.RegularExpressions.Regex.IsMatch(name, @"^FB[0-9]+_C$");

        private XElement VisibleSafetyInterface(ObjectId definition, byte[] bytes, bool system)
        {
            var declaration = Payload(bytes, true);
            if (declaration?.Name != "Root") throw new InvalidDataException("安全 FB 缺少接口声明。");
            var slots = Relations(bytes, 76).Where(r => r.Kind == UsedParts).Select(r => r.Id).ToArray();
            var groups = declaration.Elements("Member").Where(m => (string?)m.Attribute("Name") is not ("Temp" or "Constant")).ToArray();
            if (!groups.Select(m => (string?)m.Attribute("Name")).SequenceEqual(["Input", "Output", "InOut", "Static"]))
                throw new NotSupportedException("尚未核验这种安全 FB 接口分区。");

            var output = new XElement("Root", declaration.Attributes());
            var scalarBindings = new Dictionary<int, XElement>();
            foreach (var group in groups)
            {
                string section = Required(group, "Name");
                var fields = SafetySection(group, section, definition, slots, system);
                var visible = new XElement("Member", group.Attributes());
                output.Add(visible);
                foreach (var original in fields.Elements("Member"))
                {
                    // The same-save DB indexes omit private Static fields, including private nested FBs.
                    var flags = (string?)original.Attribute("MFlags");
                    if (flags is "0" or "32" or "512" || flags == "8" && !system && (V19S71500 || optimizedV21S71500)) continue;
                    if (flags is not ("4" or "7" or "39" or "519"))
                        throw new NotSupportedException($"尚未核验安全 FB 成员 {original.Attribute("Name")} 的可见性。");
                    var field = new XElement(original);
                    if (field.Attribute("SubPartIndex") != null)
                        BindSafetySystemInfo(output, field, declaration, definition, slots);
                    else
                    {
                        DecodeType(field, Required(field, "Name"), Required(field, "ID"), slots, scalarBindings);
                        if (optimizedV21S71500 && section == "Input" && (string?)field.Attribute("RID") == "0x02000097"
                            && (string?)field.Attribute("Type") == "HW_SUBMODULE")
                            field.SetAttributeValue("TechnologyHardwareId", true);
                    }
                    visible.Add(field);
                }
            }
            return output;
        }

        private XElement SafetySection(XElement section, string name, ObjectId definition, ObjectId[] slots, bool system)
        {
            int pos = (int?)section.Attribute("SubPartIndex") ?? -1;
            if (pos < 0 || (!system && pos >= slots.Length))
                throw new InvalidDataException($"安全 FB 的 {name} 缺少对应的分区索引。");
            var part = pos < slots.Length ? slots[pos] : default;
            if (part == default)
            {
                int count = section.Elements("Member").Count();
                if (((int?)section.Attribute("n") ?? 0) != count || (!system && count != 0))
                    throw new InvalidDataException($"安全 FB 的 {name} 分区成员数不符。");
                return section;
            }
            if (system || part.Type != Part || section.Elements("Member").Any())
                throw new InvalidDataException($"安全 FB 的 {name} 分区引用无效。");
            var bytes = index.Read(part);
            var group = Payload(bytes, false);
            if (group?.Name != "Member" || !Text(bytes, 44, 6).StartsWith($"BI:{name}Section:", StringComparison.Ordinal)
                || One(Relations(bytes, 64), Target) != cpu || !Relations(bytes, 68).Contains((0x222610u, definition)))
                throw new InvalidDataException($"安全 FB 的 {name} 分区未指回所属接口。");
            return group;
        }
    }
}
