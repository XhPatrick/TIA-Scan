using System.Xml.Linq;
using static Ss.OfflineDb.NativeIndex;

namespace Ss.OfflineDb;

internal static partial class NativeProject
{
    private sealed partial class InterfaceReader
    {
        private bool V20VolatileParent(XElement root, List<(uint Kind, ObjectId Id)> owners) =>
            projectVersion == V20.Version && !optimized && Text(index.Read(cpu), 64, 38) == "S71500.CPU"
            && root.Element("Offsets") is { } layout && layout.Attribute("stdSize") == null
            && (long?)layout.Attribute("volSize") is > 0
            && owners.Any(r => r.Kind == UsedByBlock && r.Id.Type == 0x221001);

        private void BindV20VolatileInstances(ObjectId declaration, ObjectId parent, ObjectId target,
            XElement external, XElement child)
        {
            // A standard S7-1500 parent can store an optimized child's instances
            // entirely in volatile storage.
            if (Slice(Segment(index.Read(parent), 104), 37, 1)[0] != 0 || Slice(Segment(index.Read(target), 104), 37, 1)[0] != 1
                || child.Element("Offsets") is not { } layout || layout.Attribute("stdSize") != null
                || (long?)layout.Attribute("volSize") is not > 0)
                throw new NotSupportedException("嵌套 FB 的 V20 标准区与易失区尚未核验。");
            Dictionary<string, (uint VolatileByte, uint CommunicationByte)> volatileStarts = [];
            var compiled = CompiledFbOperands(declaration, parent, volatileStarts: volatileStarts);
            uint type = 0x93000000u | (uint)external.Attribute("UserFbNumber")!;
            foreach (var usage in external.Elements("Usage"))
            {
                string name = Required(usage, "Name");
                // V20 omits volStart for the first instance. Its compiled record still
                // includes the eight-byte prefix before the volatile data.
                if (!compiled.TryGetValue(name, out var row) || row.Type != type || row.Byte != 0
                    || !volatileStarts.TryGetValue(name, out var start)
                    || (long)start.VolatileByte * 8 != ((long?)usage.Attribute("volStart") ?? 0))
                    throw new InvalidDataException($"嵌套 FB {name} 与 V20 父块编译操作数不符。");
                usage.SetAttributeValue("CompiledVolatileLID", row.Lid);
                usage.SetAttributeValue("CompiledCommunicationBit", (long)start.CommunicationByte * 8);
            }
            external.SetAttributeValue("V20VolatileInstances", true);
            child.SetAttributeValue("SymbolicStorage", true);
            child.SetAttributeValue("VerifiedVolatileFb", true);

            var childTypes = child.Elements("Externals").Elements("ExternalType")
                .ToDictionary(e => (int)e.Attribute("SubPartIndex")!);
            BindOptimizedInOutUdtSlots(child, childTypes);
            var childSections = child.Elements("Member").ToArray();
            var input = childSections.Single(s => (string?)s.Attribute("Name") == "Input");
            var indirect = childSections.Single(s => (string?)s.Attribute("Name") == "InOut").Elements("Member").ToArray();
            if (childSections.Except([input]).Where(s => (string?)s.Attribute("Name") != "InOut").Any(s => s.Elements("Member").Any())
                || (int?)layout.Attribute("SlotPointerCount") != indirect.Length || indirect.Any(m => (bool?)m.Attribute("ReferenceParameter") != true))
                throw new NotSupportedException("V20 易失子 FB 含未核验的接口成员。");
            var childDeclaration = One(Relations(index.Read(target), 128), CurrentInterface);
            volatileStarts.Clear();
            var inputs = CompiledFbOperands(childDeclaration, target, volatileStarts: volatileStarts);
            var fields = input.Elements("Member").ToArray();
            var positions = input.Element("Offsets")?.Elements("o").ToArray();
            if (positions == null || positions.Length != fields.Length || inputs.Count != fields.Length
                || fields.Where((field, ordinal) =>
                    !inputs.TryGetValue(Required(field, "Name"), out var row) || row.Type != 0x02000005
                    || (string?)field.Attribute("RID") != "0x02000005" || row.Lid != (uint?)field.Attribute("LID")
                    || !volatileStarts.TryGetValue(Required(field, "Name"), out var start)
                    || (long)start.VolatileByte * 8 != (long?)positions[ordinal].Attribute("o")
                    || (long)start.CommunicationByte * 8 != (long?)field.Attribute("StdO")).Any())
                throw new InvalidDataException("V20 易失子 FB 与当前编译输入表不符。");
        }

        private static void VerifyV20VolatileParent(XElement root, Dictionary<int, XElement> externals)
        {
            var sections = root.Elements("Member").ToArray();
            if (!sections.Select(s => (string?)s.Attribute("Name")).SequenceEqual(["Input", "Output", "InOut", "Static", "Temp", "Constant"])
                || sections.Take(3).Any(s => s.Elements("Member").Any()) || sections[3].Element("Offsets") is not { } layout
                || layout.Attribute("stdSize") != null || !sections[3].Elements("Member").Any())
                throw new NotSupportedException("V20 标准父 FB 含未核验的存储分区。");
            var members = sections[3].Elements("Member").ToArray();
            var offsets = layout.Elements("o").ToArray();
            if (offsets.Length != members.Length || members.Where((member, ordinal) => (bool?)member.Attribute("SymbolicOnly") != true
                || (int?)member.Attribute("SubPartIndex") is not int slot || !externals.TryGetValue(slot, out var type)
                || (bool?)type.Attribute("V20VolatileInstances") != true
                || !type.Elements("Usage").Any(u => (uint?)u.Attribute("CompiledVolatileLID") == (uint?)member.Attribute("LID")
                    && (long?)u.Attribute("CompiledCommunicationBit") is long bits && (long?)offsets[ordinal].Attribute("o") == bits)).Any())
                throw new NotSupportedException("V20 标准父 FB 含未核验的静态成员。");
            root.SetAttributeValue("V20VolatileParent", true);
            root.SetAttributeValue("SymbolicStorage", true);
        }
    }
}
