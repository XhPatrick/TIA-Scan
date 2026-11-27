using System.Xml.Linq;
using static Ss.OfflineDb.NativeIndex;

namespace Ss.OfflineDb;

internal static partial class NativeProject
{
    private sealed partial class InterfaceReader
    {
        private readonly bool optimizedS71200V17 = optimized && projectVersion == V17.Version && Text(index.Read(cpu), 64, 38) == "S71200.CPU";

        private readonly bool s71500V17 = projectVersion == V17.Version && Text(index.Read(cpu), 64, 38) == "S71500.CPU";

        private void CheckPublishedFb(ObjectId consumer, ObjectId target, byte[] declaration,
            List<(uint Kind, ObjectId Id)> owners, ObjectId fb)
        {
            var program = index.Read(fb);
            var links = Relations(program, 128);
            var current = One(links, CurrentInterface);
            if (current.Type != Interface || current == target || Text(program, 72, 40) != "FB"
                || One(links, Target) != cpu || One(owners, Target) != cpu
                || One(owners, 0x22260d) != fb || !Relations(declaration, 76).Contains((0x222610u, consumer)))
                throw new InvalidDataException($"实例接口 {consumer} 的发布版本与所属 FB 不符。");
            var currentOwners = Relations(index.Read(current), 72);
            if (One(currentOwners, UsedByBlock) != fb || One(currentOwners, Target) != cpu)
                throw new InvalidDataException($"实例接口 {consumer} 的当前 FB 与所属 PLC 不符。");
        }

        private static bool IsV17ConnectionChild(string label, string name, string? blockClass) => (label, name, blockClass) is
            (("_BIVE:T_CON/4.0.3/882fcf07-3dde-4b7d-b067-5b5dc9898641", "T_CON", "FB")
            or ("_BIVE:T_SEND/4.0.1/54124aa6-3b0b-4635-a073-60379296182c", "T_SEND", "FB")
            or ("_BIVE:T_RCV/4.0.1/1d235d5b-5a99-4c32-bbb2-c1351e731786", "T_RCV", "FB"))
            || (name is "T_DIAG" or "TDiag_Status" or "T_DISCON" or "T_RESET" or "VAREF")
            && V18Communication.TryGetValue(label, out var known) && known == (name, blockClass);

        private static void BindOptimizedInOutArrays(XElement section, int pointerCount)
        {
            var table = section.Element("Offsets");
            var fields = section.Elements("Member").ToArray();
            // The optimized interface stores one reference per formal array.
            if ((string?)table?.Attribute("Flags") != "0x10" || fields.Length != pointerCount
                || !fields.All(f => (string?)f.Attribute("RID") == "0x02010007" && !f.HasElements
                    && (string?)f.Attribute("Type") is { } type && type.StartsWith("Array[", StringComparison.Ordinal)
                    && ElementType(type) == "DInt")
                || !table.Elements("o").Select(o => (int?)o.Attribute("SlotNo"))
                    .SequenceEqual(Enumerable.Range(0, pointerCount).Select(i => (int?)i)))
                return;
            foreach (var field in fields)
                field.SetAttributeValue("ReferenceParameter", true);
        }

        private static void BindOptimizedInOutUdts(XElement section, int pointerCount, IReadOnlyDictionary<int, XElement> externals)
        {
            var fields = section.Elements("Member").Where(member =>
                (string?)member.Attribute("RID") is { } rid && rid.StartsWith("0x9100", StringComparison.Ordinal)
                && (int?)member.Attribute("SubPartIndex") is int slot && externals.TryGetValue(slot, out var external)
                && (string?)external.Attribute("BlockClass") == "UDT"
                && (string?)member.Attribute("Type") == "\"" + Required(external, "Name") + "\""
                && external.Elements("Usage").Any(use => (string?)use.Attribute("Section") == "InOut"
                    && (string?)use.Attribute("Path") == Required(member, "ID")
                    && (string?)use.Attribute("Name") == Required(member, "Name"))).ToArray();
            var table = section.Element("Offsets");
            if (fields.Length != pointerCount || (string?)table?.Attribute("Flags") != "0x10"
                || !table.Elements("o").Select(o => (int?)o.Attribute("SlotNo")).OfType<int>()
                    .SequenceEqual(Enumerable.Range(0, pointerCount))
                || (long?)fields[0].Attribute("StdO") is not long start
                || !fields.Select(m => (long?)m.Attribute("StdO"))
                    .SequenceEqual(Enumerable.Range(0, pointerCount).Select(i => (long?)(start + 48L * i))))
                return;
            foreach (var field in fields)
                field.SetAttributeValue("ReferenceParameter", true);
        }
    }
}
