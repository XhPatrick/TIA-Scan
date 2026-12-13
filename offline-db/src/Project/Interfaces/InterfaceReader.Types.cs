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
        private void DecodeType(XElement member, string name, string path, ObjectId[] slots,
            IReadOnlyDictionary<int, XElement> externals)
        {
            string value = Required(member, "RID");
            if (!value.StartsWith("0x", StringComparison.OrdinalIgnoreCase)
                || !uint.TryParse(value.AsSpan(2), NumberStyles.HexNumber, CultureInfo.InvariantCulture, out var rid))
                throw new InvalidDataException($"{name} 的 RID 无效。");
            uint shape = rid >> 16;
            var declared = (string?)member.Attribute("Type");
            if (optimizedS71200V14 && (rid, declared) is
                ((0x0200017e, "HSC_Count") or (0x0200017c, "HSC_Period") or (0x0200017d, "HSC_Frequency")))
            {
                int slot = Slot(member, slots);
                if (systemTypes.GetValueOrDefault(slots[slot]) != declared || !externals.TryGetValue(slot, out var binding)
                    || !binding.Elements("Usage").Any(u => (string?)u.Attribute("Path") == path && (string?)u.Attribute("Name") == name))
                    throw new InvalidDataException($"字段 {name} 与当前的高速计数库接口不符。");
                return;
            }
            if (rid == 0x02000324 && declared == "TimeTransformationRule" && (optimizedS71200V14 || projectVersion == V17.Version && optimized))
            {
                int slot = Slot(member, slots);
                if (systemTypes.GetValueOrDefault(slots[slot]) != declared || !externals.TryGetValue(slot, out var binding)
                    || Required(binding, "Name") != declared || !binding.Elements("Usage").Any(u =>
                        (string?)u.Attribute("Path") == path && (string?)u.Attribute("Name") == name))
                    throw new InvalidDataException($"字段 {name} 与当前的时区规则库接口不符。");
                return;
            }
            // These V21 system operands carry a slot pointing to the versioned interface.
            if (extendedInterface && optimized && (rid, declared) is
                    ((0x020503e9, "R_TRIG") or (0x0200020b, "TCON_IP_v4")
                    or (0x02000202, "TADDR_Param") or (0x02000209, "IP_V4"))
                && systemTypes.GetValueOrDefault(slots[Slot(member, slots)]) == declared)
                return;
            if (shape is 0x200 or 0x201 && operandTypes.TryGetValue(rid & 0xffff, out var primitive))
            {
                if (optimizedV21S71500 && ((primitive, rid) is
                    (("HW_SUBMODULE", 0x02000097) or ("HW_DEVICE", 0x02000093 or 0x02010093) or ("HW_IO", 0x02010095))
                    || DbTypes.IsV21HardwareWord(primitive, value))
                    || optimizedEt200V15 && (primitive, rid) == ("HW_IO", 0x02000095u)
                    || optimizedS71200V16 && (primitive, rid) is (("HW_INTERFACE", 0x0200009B) or ("HW_DEVICE", 0x02000093)))
                    member.SetAttributeValue("OptimizedHardwareId", true);
                if (optimizedV21 && rid == 0x02000043 && primitive == "DTL" && member.Attribute("SubPartIndex") != null
                    && externals.TryGetValue(Slot(member, slots), out var dtl) && (bool?)dtl.Attribute("OptimizedDtlFields") == true
                    && dtl.Elements("Usage").Any(u => (string?)u.Attribute("Path") == path && (string?)u.Attribute("Name") == name))
                    member.SetAttributeValue("OptimizedDtlFields", true);
                if (standardV21S71500 && (rid, primitive) is ((0x02000016, "Any") or (0x02000097, "HW_SUBMODULE"))
                    && (long?)member.Attribute("StdO") is >= 0 && member.Attribute("SlotNo") == null)
                    member.SetAttributeValue("StandardV21Operand", true);
                if (declared == null && shape == 0x200) member.SetAttributeValue("Type", primitive);
                else if (declared == null || (shape == 0x201) != declared.StartsWith("Array[", StringComparison.OrdinalIgnoreCase))
                    throw new InvalidDataException($"{name} 的数组标志与类型声明不一致。");
                if (declared != null)
                {
                    string element = ElementType(declared).Split('[', 2)[0];
                    if ((projectVersion, optimized, rid, primitive, element) is
                        ((V14.Version or V17.Version, true, 0x0200001f, "IEC_Timer", "IEC_TIMER")
                         or (V15.Version, _, 0x0200001f, "IEC_Timer", "TON_TIME")
                         or (V18.Version, _, 0x0200001f, "IEC_Timer", "TON_TIME")
                         or (V19.Version, _, 0x0200001f, "IEC_Timer", "TON_TIME" or "TOF_TIME" or "TP_TIME" or "IEC_TIMER")
                         or (V18.Version, _, 0x0201001f, "IEC_Timer", "IEC_TIMER")
                         or (V19.Version, _, 0x0201001f, "IEC_Timer", "IEC_TIMER" or "TON_TIME" or "TOF_TIME" or "TP_TIME")
                         or (V19.Version, _, 0x0200001e or 0x0201001e, "IEC_Counter", "IEC_COUNTER" or "CTU_INT" or "CTD_INT" or "CTUD_INT")
                         or (V18.Version, _, 0x0201001e, "IEC_Counter", "IEC_COUNTER")
                         or (V18.Version, true, 0x0200001f, "IEC_Timer", "TOF_TIME" or "TP_TIME" or "IEC_TIMER")
                         or (V18.Version, true, 0x0200001e, "IEC_Counter", "CTU_INT" or "CTUD_INT")
                         or (V17.Version, true, 0x0200001f, "IEC_Timer", "TON_TIME" or "TP_TIME")
                         or (V17.Version, true, 0x0200001e, "IEC_Counter", "CTU_INT"))
                        || projectVersion == V20.Version && optimized && (rid, primitive, declared) is
                            ((0x0200001f, "IEC_Timer", "TP_TIME") or (0x0200001e, "IEC_Counter", "CTUD_INT"))
                            && (Text(index.Read(cpu), 64, 38) == "S71500.CPU"
                                || declared == "TP_TIME" && externals.TryGetValue(Slot(member, slots), out var pulse)
                                    && (bool?)pulse.Attribute("V20PulseTimer") == true)
                        || standardV21S71500 && (rid, primitive, element) is
                            ((0x0200001f, "IEC_Timer", "IEC_TIMER" or "TOF_TIME" or "TP_TIME")
                            or (0x0200001e, "IEC_Counter", "CTU_INT" or "IEC_COUNTER"))
                        || optimizedS71500V151 && (rid, primitive, element) is
                            ((0x0200001fu, "IEC_Timer", "TON_TIME" or "TOF_TIME" or "TP_TIME")
                            or (0x0200001eu, "IEC_Counter", "CTU_INT" or "CTUD_INT"))
                        || optimizedS71200V151 && (rid, primitive, element) == (0x0200001fu, "IEC_Timer", "TON_TIME")
                        || optimizedS71200V16 && (rid, primitive, element) is (0x0200001fu, "IEC_Timer", "TON_TIME" or "IEC_TIMER")
                        || optimizedEt200V16 && (rid, primitive, element) is (0x0200001fu, "IEC_Timer", "TON_TIME" or "TOF_TIME")
                        || standardV14Family == "S71500.CPU"
                            && (rid, primitive, element) == (0x0200001fu, "IEC_Timer", "TON_TIME")
                        || s71500V16 && (rid, primitive, element) is
                            ((0x0200001fu, "IEC_Timer", "TON_TIME" or "TOF_TIME" or "TONR_TIME" or "IEC_TIMER")
                            or (0x0200001eu, "IEC_Counter", "CTU_INT"))
                        || optimizedS71200V14 && (rid, primitive, element) == (0x0200001eu, "IEC_Counter", "IEC_COUNTER")
                        || optimizedS71500V14 && (rid, primitive, element) is
                            ((0x0200001fu, "IEC_Timer", "TON_TIME" or "TOF_TIME") or (0x0200001eu, "IEC_Counter", "CTU_INT" or "CTD_INT")))
                    {
                        int slot = Slot(member, slots);
                        string library = primitive == "IEC_Timer" ? "IEC_TIMER" : "IEC_COUNTER";
                        if (systemTypes.GetValueOrDefault(slots[slot]) != library || !externals.TryGetValue(slot, out var binding)
                            || projectVersion == V20.Version && (string?)binding.Attribute("BlockClass") != "UDT"
                            || !binding.Elements("Usage").Any(u => (string?)u.Attribute("Path") == path && (string?)u.Attribute("Name") == name))
                            throw new InvalidDataException($"{name} 的 IEC 成员与系统类型用途记录不符。");
                        if (projectVersion == V20.Version && library == "IEC_COUNTER")
                            CheckCounterFields(parts[slots[slot].ToString()], "Int");
                        member.SetAttributeValue("Type", declared[..^element.Length] + library);
                        return;
                    }
                    string? libraryType = (primitive, element) switch
                    {
                        ("IEC_Timer", "TON_TIME" or "IEC_TIMER") => "IEC_TIMER",
                        ("IEC_Counter", "CTU_INT" or "IEC_COUNTER") => "IEC_COUNTER",
                        _ => null
                    };
                    bool standardTon = rid == 0x0200001f && declared == "TON_TIME";
                    bool standardTonArray = !optimized && projectVersion == V21.Version
                        && rid == 0x0201001f && element == "TON_TIME";
                    if (extendedInterface && (optimized || standardTon || standardTonArray) && libraryType != null
                        && systemTypes.GetValueOrDefault(slots[Slot(member, slots)]) == libraryType)
                    {
                        if (standardTonArray)
                        {
                            if (!externals.TryGetValue(Slot(member, slots), out var timer)
                                || (string?)timer.Attribute("SystemArrayType") != libraryType
                                || !timer.Elements("Usage").Any(u =>
                                    (string?)u.Attribute("Path") == path && (string?)u.Attribute("Name") == name))
                                throw new InvalidDataException($"{name} 的定时器数组与系统类型引用不符。");
                        }
                        member.SetAttributeValue("Type", declared[..^element.Length] + libraryType);
                        return;
                    }
                    if (element != primitive && !(element == "LTime_Of_Day" && primitive == "LTOD"))
                        throw new InvalidDataException($"{name} 的类型声明 {declared} 与工程操作数 {primitive} 不一致。");
                    if (optimizedS71500V18 && rid == 0x02010002 && declared == "Array[*] of Byte"
                        && member.Attribute("SubPartIndex") == null)
                        member.SetAttributeValue("ReferenceParameter", true);
                }
                return;
            }
            if (shape is 0x9100 or 0x9900 && declared != null
                && (shape == 0x9900) == declared.StartsWith("Array[", StringComparison.OrdinalIgnoreCase)
                && slots[Slot(member, slots)].Type == Interface)
            {
                bool openArray = (optimizedV21 || optimizedS71200V14) && shape == 0x9900
                    && declared.StartsWith("Array[*] of ", StringComparison.OrdinalIgnoreCase);
                bool namedUdt = (optimizedEt200V18 || optimizedS71500V18) && shape == 0x9100 && declared.StartsWith('"') && declared.EndsWith('"');
                if ((openArray || namedUdt)
                    && externals.TryGetValue(Slot(member, slots), out var target)
                    && (optimizedS71200V14 ? (uint?)target.Attribute("InOutUdtNumber") == (rid & 0xffff)
                        : (string?)target.Attribute("BlockClass") == "UDT")
                    && target.Elements("Usage").Any(u => (string?)u.Attribute("Section") == "InOut"
                        && (string?)u.Attribute("Path") == path && (string?)u.Attribute("Name") == name))
                    member.SetAttributeValue("ReferenceParameter", true);
                return;
            }
            bool splitFbLayout = projectVersion == V19.Version || standardV21S71500;
            if (shape == 0x9300 && member.Attribute("SubPartIndex") != null
                && externals.TryGetValue(Slot(member, slots), out var standardFb) && v20StandardFbBindings.Contains(standardFb)
                && (uint?)standardFb.Attribute("UserFbNumber") == (rid & 0xffff)
                && declared == "\"" + Required(standardFb, "Name") + "\""
                && standardFb.Elements("Usage").Any(u => (string?)u.Attribute("Path") == path && (string?)u.Attribute("Name") == name))
                return;
            if (shape == 0x9300 && declared != null && member.Attribute("SubPartIndex") != null
                && externals.TryGetValue(Slot(member, slots), out var v20Fb)
                && (bool?)v20Fb.Attribute("V20VolatileInstances") == true
                && (uint?)v20Fb.Attribute("UserFbNumber") == (rid & 0xffff)
                && declared == "\"" + Required(v20Fb, "Name") + "\"" && (long?)member.Attribute("StdO") == 0
                && member.Parent?.Element("Offsets") is { } area && area.Attribute("stdSize") == null
                && v20Fb.Elements("Usage").Any(u => (string?)u.Attribute("Path") == path && (string?)u.Attribute("Name") == name
                    && (uint?)u.Attribute("CompiledVolatileLID") is uint lid && (uint?)member.Attribute("LID") == lid))
            {
                member.SetAttributeValue("SymbolicOnly", true);
                return;
            }
            if ((standardV14Family is ("S7300.CPU" or "S71500.CPU") || splitFbLayout
                    || OptimizedNumberedFb || optimizedS71500V151)
                && (shape == 0x9300 || splitFbLayout && shape == 0x9b00) && declared != null
                && externals.TryGetValue(Slot(member, slots), out var userFb)
                && (uint?)userFb.Attribute("UserFbNumber") is uint fbNumber
                // The observed V14 S7-1500 declaration stores a single multi-instance with ordinal 1.
                && (standardV14Family == "S71500.CPU"
                    ? (rid & 0xffff) == 1 && (int?)userFb.Parent?.Attribute("MultiFBCount") == 1
                    : (rid & 0xffff) == fbNumber || splitFbLayout && (optimized || userFb.Elements("Usage").Any(u =>
                        (string?)u.Attribute("Path") == path && (string?)u.Attribute("Name") == name
                        && (int?)u.Attribute("volStart") is >= 0)))
                && (shape == 0x9300 ? declared : ElementType(declared)) == "\"" + Required(userFb, "Name") + "\""
                && (shape == 0x9300 || declared.StartsWith("Array[", StringComparison.Ordinal))
                && userFb.Elements("Usage").Any(u => (string?)u.Attribute("Path") == path && (string?)u.Attribute("Name") == name))
            {
                if (splitFbLayout && !optimized && userFb.Elements("Usage").Any(u =>
                    (string?)u.Attribute("Path") == path && (int?)u.Attribute("volStart") is >= 0)
                    && !(shape == 0x9300 && (rid & 0xffff) == fbNumber
                        && HasStandardInstanceSpace(member, slots[Slot(member, slots)])))
                    member.SetAttributeValue("SymbolicOnly", true);
                return;
            }
            if (extendedInterface && optimized && shape is 0x9300 or 0x9b00 && declared != null
                && (shape == 0x9b00) == declared.StartsWith("Array[", StringComparison.OrdinalIgnoreCase)
                && nestedFbs.Contains(slots[Slot(member, slots)]))
                return;
            bool structArray = (rid >> 24) switch
            {
                0x99 => splitFbLayout || optimizedS71500V18 || optimizedV20Family == "S71500.CPU",
                0x9a => splitFbLayout || extendedInterface && optimized || projectVersion == V17.Version || optimizedS71500V18,
                0x9b => splitFbLayout || optimizedV18Family is "S71200.CPU" or "S71500.CPU",
                _ => false
            };
            bool compiledStructArray = structArray
                && (rid & 0xffff) == 0 && (shape & 0xff) != 0;
            // The member part carries the element fields and their compiled bit extent.
            if ((compiledStructArray || (optimizedS71200V14 || StandardS71500V16) && rid == 0x9a010000
                    || projectVersion == V14.Version && !optimized && rid == 0x9b010000
                    || optimizedS71200V20 && rid == 0x9b010000 && declared == "Array[0..32] of Struct")
                && declared != null && declared.StartsWith("Array[", StringComparison.OrdinalIgnoreCase)
                && ElementType(declared) == "Struct" && slots[Slot(member, slots)].Type == Part)
                return;
            if (declared == null && (rid >> 24) is 0x91 or 0x92 or 0x93 && (rid & 0xffff) == 0
                && ((rid >> 16) & 0xff) != 0 && slots[Slot(member, slots)].Type == Part)
            {
                member.SetAttributeValue("Type", "Struct");
                return;
            }
            throw new NotSupportedException($"成员 {name} 的原生类型标识 {value} 尚未支持。");
        }

        // A multi-instance can occupy both standard DB bytes and a separate volatile area.
        // The child's standard extent is from the bound interface whose OffsetCRC was checked.
        private bool HasStandardInstanceSpace(XElement member, ObjectId target)
        {
            var section = member.Parent!;
            var table = section.Element("Offsets");
            if ((long?)member.Attribute("StdO") is not long start || start < 0 || start % 8 != 0
                || (long?)table?.Attribute("stdSize") is not long end || start >= end
                || !parts.TryGetValue(target.ToString(), out var child)
                || (bool?)child.Attribute("SymbolicStorage") == true
                || (long?)child.Element("Offsets")?.Attribute("stdSize") is not long size || size <= 0)
                return false;

            var offsets = table!.Elements("o").ToArray();
            int ordinal = member.ElementsBeforeSelf("Member").Count();
            if (offsets.Length != section.Elements("Member").Count() || (long?)offsets[ordinal].Attribute("o") != start)
                return false;
            // Interface declaration order can differ from physical order.
            for (int i = 0; i < offsets.Length; i++)
            {
                if (i == ordinal) continue;
                if ((long?)offsets[i].Attribute("o") is not long other || other == start)
                    return false;
                if (other > start && other < end)
                    end = other;
            }
            return size <= end - start;
        }
    }
}
