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
        // Some optimized FBs omit the suffix of empty section slots. Keep holes
        // inside the vector and verify that no stored part would be skipped.
        private bool IsShortSectionVector(ObjectId key, XElement root, string? flags, ObjectId[] slots)
        {
            if (!optimized || slots.Length >= 6 || (string?)root.Attribute("RIdSlots") != "0"
                || root.Element("Offsets") is not { } layout || layout.Attribute("stdSize") != null
                || layout.Attribute("volSize") == null || layout.Element("ParamSize")?.Attribute("volSize") == null
                || root.Element("Externals") != null || slots.Any(s => s != default && s.Type != Part))
                return false;
            bool known = slots switch
            {
                [] => optimizedS71200V16 && IsEmptyFbDeclaration(root, optimized: true),
                [{ Type: Part }, { Type: Part }] =>
                    optimizedS71200V16 && flags == "0x13" || s71500V16 && flags == "0x91",
                [{ Type: Part }, { Type: Part }, { Type: 0 }, { Type: Part }] =>
                    optimizedS71200V16 && flags is ("0x10" or "0x17") || s71500V16 && flags == "0x93",
                [{ Type: Part }, { Type: Part }, { Type: 0 }, { Type: 0 }, { Type: Part }] =>
                    optimizedS71200V151 && flags is "0x10" or "0x417" || s71500V16 && flags == "0x91"
                    || optimizedS71200V17 && flags is "0x13" or "0x417",
                [{ Type: Part }, { Type: Part }, { Type: 0 }, { Type: Part }, { Type: Part }] =>
                    optimizedS71500V151 && flags == "0x417",
                [{ Type: 0 }, { Type: 0 }, { Type: 0 }, { Type: Part }] =>
                    optimizedV18Family == "S71200.CPU" && flags == "0x10",
                _ => false
            };
            return known && !root.Elements("Member").Where((s, i) => (int?)s.Attribute("SubPartIndex") != i
                    || (int?)s.Attribute("StdO") != 0 || s.HasElements || s.Attribute("RID") != null
                    || s.Attribute("Type") != null || ((int?)s.Attribute("n") ?? 0) != 0).Any()
                && index.PartsReferencing(key).ToHashSet().SetEquals(slots.Where(s => s.Type == Part));
        }

        private void MergeMembers(XElement container, string parent, ObjectId[] slots, HashSet<int> used,
            IReadOnlyDictionary<int, XElement> externals, bool compactSystemFb = false, bool inlineSystem = false,
            (ObjectId Key, XElement Data)? graphStatics = null, int? standardFbEnd = null, bool shortUserFb = false)
        {
            bool emptyOptimizedFb = optimized
                && (slots.Length == 0 && (projectVersion is V15.Version or V17.Version || optimizedS71500V151)
                    || optimizedS71500V18 && slots is [var reserved] && reserved == default)
                && container.Name == "Root" && IsEmptyFbDeclaration(container, optimized: true);
            // Optimized FBs can retain six headers after the last stored section.
            bool shortOptimizedFb = optimized && container.Name == "Root"
                && (string?)container.Attribute("RIdSlots") == "0" && container.Element("Offsets")?.Element("ParamSize") != null
                && (shortUserFb || projectVersion == V17.Version && (Text(index.Read(cpu), 64, 38) == "S71500.CPU"
                        || Text(index.Read(cpu), 64, 38) == "S71200.CPU" && slots.Length == 4
                            && (string?)container.Element("Offsets")?.Attribute("Flags") == "0x417")
                    || optimizedS71500V18 && ((string?)container.Element("Offsets")?.Attribute("Flags") switch
                    {
                        "0x91" => slots is [{ Type: Part }] or [{ Type: Part }, { Type: Part }],
                        "0x93" => slots is [{ Type: Part }, { Type: Part }, { Type: 0 }, { Type: Part }]
                            || slots is [{ Type: Part }, { Type: Part }, { Type: Part }, { Type: Part }, var temp] && temp == default,
                        _ => false
                    }))
                && container.Elements("Member").Select(s => (string?)s.Attribute("Name"))
                    .SequenceEqual(["Input", "Output", "InOut", "Static", "Temp", "Constant"]);
            foreach (var member in container.Elements("Member"))
            {
                string name = Required(member, "Name");
                string id = Required(member, "ID");
                string path = parent.Length == 0 ? id : parent + ":" + id;
                bool section = member.Attribute("RID") == null;
                bool inlineStruct = (projectVersion, optimized, (string?)member.Attribute("RID")) is
                    ((V17.Version or V18.Version, true, "0x93050000")
                    or (V16.Version, false, "0x0209FE01" or "0x0209FE02" or "0x0209FE03"))
                    || optimizedG2V20 && slots.Length == 28 && name == "Func_Code_23_saved" && (int?)member.Attribute("SubPartIndex") == 26
                        && (string?)member.Attribute("RID") == "0x93050000" && (int?)member.Attribute("n") == 4
                    || standardV14Family == "S7300.CPU" && (name, (string?)member.Attribute("RID")) is
                        (("HS_REQ_BYTE", "0x0209FE01") or ("HS_RESP_BYTE", "0x0209FE02") or ("SFC_PARAM", "0x0209FE03"))
                    || classicS7300V15 && (string?)member.Attribute("RID") == "0x0209FE01";
                // CNT2_CHANTYPE stores its five structures inline with local slot numbers and no part vector.
                bool inlineCounterStruct = projectVersion == V15_1.Version && !optimized && slots.Length == 0
                    && (string?)member.Attribute("RID") is ("0x02093101" or "0x02093102" or "0x02093103" or "0x02093104" or "0x02093105");
                if (inlineSystem && (inlineCounterStruct || inlineStruct && slots[Slot(member, slots)] == default)
                    && member.Attribute("Type") == null && member.Attribute("AtMemberID") == null)
                {
                    var children = member.Elements("Member").ToArray();
                    var offsets = member.Element("Offsets");
                    // Counter bit and word views overlap. Their StdO values are the standard layout.
                    bool validOffsets = inlineCounterStruct
                        ? (string?)offsets?.Attribute("Flags") is "0x11" or "0x13" or "0x17"
                        : offsets?.Elements("o").Select(o => Required(o, "o"))
                            .SequenceEqual(children.Select(c => Required(c, "StdO"))) == true;
                    if (children.Length == 0 || children.Length != (int?)member.Attribute("n")
                        || !validOffsets)
                        throw new InvalidDataException($"内嵌结构 {name} 的子项和编译偏移表不符。");
                    member.SetAttributeValue("Type", "Struct");
                    MergeMembers(member, path, slots, used, externals, inlineSystem: true);
                    continue;
                }
                if (!section && !TryBindSystemMember(member, name, path, slots, externals))
                {
                    DecodeType(member, name, path, slots, externals);
                    if (inlineSystem && (string?)container.Attribute("Name") == "InOut"
                        && (string?)member.Attribute("Type") == "Variant" && (int?)member.Attribute("SlotNo") >= 0)
                        member.SetAttributeValue("SymbolicVariant", true);
                }
                if (member.Attribute("SubPartIndex") == null)
                {
                    if (section) throw new NotSupportedException($"接口分区 {name} 没有成员分片索引。");
                    continue;
                }
                // These system interfaces store the sections inline; reserved section slots are null.
                // The native count and null slot distinguish these members from a separately stored section.
                if (inlineSystem && section && container.Name == "Root")
                {
                    int count = member.Elements("Member").Count();
                    if (!int.TryParse((string?)member.Attribute("SubPartIndex"), out int inlineSlot) || inlineSlot < 0
                        || (slots.Length > 0 && (inlineSlot >= slots.Length || slots[inlineSlot] != default))
                        || ((int?)member.Attribute("n") ?? 0) != count
                        || (projectVersion != V19.Version && name is ("Temp" or "Constant") && count != 0))
                        throw new NotSupportedException($"系统接口分区 {name} 的内嵌声明与成员数量不一致。");
                    if (projectVersion == V19.Version && name is ("Temp" or "Constant")) continue;
                    MergeMembers(member, "", slots, used, externals, inlineSystem: true);
                    continue;
                }
                // A compact FB can store every section inline with no part vector.
                if ((slots.Length == 0 || emptyOptimizedFb) && section && container.Name == "Root"
                    && ((int?)member.Attribute("n") ?? 0) == member.Elements("Member").Count()
                    && (emptyOptimizedFb || (extendedInterface && (string?)container.Element("Offsets")?.Attribute("Flags") is ("0x10" or "0x91"))
                        || (projectVersion == V18.Version && optimized && !member.HasElements
                            && (string?)member.Attribute("StdO") == "0" && (string?)container.Attribute("RIdSlots") == "0"
                            && name is ("Input" or "Output" or "InOut" or "Static" or "Temp" or "Constant")
                            && (string?)container.Element("Offsets")?.Attribute("Flags") == "0x10")
                        || (compactSystemFb && (string?)container.Element("Offsets")?.Attribute("Flags") == "0x417")))
                {
                    MergeMembers(member, "", slots, used, externals);
                    continue;
                }
                // FB part vectors can end at the last stored section.
                if (section && container.Name == "Root"
                    && int.TryParse((string?)member.Attribute("SubPartIndex"), out var localSlot)
                    && localSlot >= slots.Length)
                {
                    bool empty = !member.HasElements && ((int?)member.Attribute("n") ?? 0) == 0;
                    if (empty && (shortOptimizedFb || standardFbEnd is > 0) && localSlot == member.ElementsBeforeSelf("Member").Count())
                    {
                        int? start = (int?)member.Attribute("StdO");
                        // Empty standard instance sections start at the end of
                        // the compiled DB. Temp and Constant use local offset zero.
                        if ((shortOptimizedFb || name is "Temp" or "Constant") && start == 0
                            || standardFbEnd.HasValue && name is ("InOut" or "Static") && start == standardFbEnd)
                            continue;
                    }
                    if (name is "Temp" or "Constant")
                    {
                        // V18 FB declarations retain these zero-offset local placeholders
                        // beyond the stored part vector. They occupy no instance storage.
                        bool trailingConstant = optimizedS71500V18 && name == "Constant" && localSlot == slots.Length
                            && (int?)container.Attribute("RIdSlots") == 0
                            && (string?)container.Element("Offsets")?.Attribute("Flags") is "0x10" or "0x13";
                        if (extendedInterface || projectVersion == V19.Version && empty && (int?)member.Attribute("StdO") == 0
                            || (projectVersion == V18.Version && empty
                            && (int?)member.Attribute("StdO") == 0 && (!optimized || (slots.Length > 0
                                && (trailingConstant || (string?)container.Element("Offsets")?.Attribute("Flags") == "0x91")))))
                            continue;
                    }
                    else if (extendedInterface && optimized && slots.Length > 0 && empty
                        && (string?)container.Element("Offsets")?.Attribute("Flags") == "0x91"
                        && name is ("InOut" or "Static"))
                        continue;
                }
                int slot = Slot(member, slots);
                var target = slots[slot];
                if (target == default && section) continue;
                if (target.Type == Interface && externals.TryGetValue(slot, out var linkedType))
                {
                    if (ElementType(Required(member, "Type")).Trim('"') != Required(linkedType, "Name"))
                        throw new InvalidDataException($"{name} 与引用的外部类型 {linkedType.Attribute("Name")?.Value} 不一致。");
                    continue;
                }
                if (target.Type != Part || !used.Add(slot))
                    throw new InvalidDataException($"成员 {name} 引用了缺失、重复或未知的接口分片。");
                var bytes = index.Read(target);
                CheckTarget(Relations(bytes, 64), false);
                var label = Text(bytes, 44, 6);
                if (parent.Length == 0 && !section && (string?)member.Attribute("Type") == "Struct"
                    && IsDeclaredEmptyStruct(member, bytes, slot, label))
                {
                    member.SetAttributeValue("VerifiedEmptyStruct", true);
                    continue;
                }
                var sub = graphStatics is { } graph && graph.Key == target ? graph.Data : Payload(bytes, false);
                if (sub?.Name != "Member" || (section
                    ? !label.StartsWith($"BI:{name}Section:", StringComparison.Ordinal)
                    : (string?)sub.Attribute("ParentId") != path))
                    throw new InvalidDataException($"{name} 与其接口分片的所属成员不一致。");
                MergeMembers(sub, section ? "" : path, slots, used, externals);
                member.Add(sub.Elements());
            }
        }
    }
}
