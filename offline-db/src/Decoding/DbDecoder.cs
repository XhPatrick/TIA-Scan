using System.Globalization;
using System.Text.RegularExpressions;
using System.Xml.Linq;

namespace Ss.OfflineDb;

public static partial class DbDecoder
{
    public static IEnumerable<DbMember> Read(BlockInput block)
    {
        ValidateName(block.Name);
        var schema = new Schema(block);
        DbValueType root;
        try
        {
            root = schema.Aggregate(block.Name, block.Root, block.Root);
        }
        catch (OverflowException e)
        {
            throw new InvalidDataException($"Standard layout exceeds the supported range in {block.Name}.", e);
        }
        catch (Exception e) when (e is InvalidDataException or NotSupportedException)
        {
            throw new InvalidDataException($"{block.Plc} / {block.Name} [DB{block.Number}]：{e.Message}", e);
        }
        return Walk(block, root, "", Quote(block.Name), "Static", block.Optimized ? null : 0, block.BlockHmiAccess);
    }

    private sealed class Schema(BlockInput block)
    {
        private readonly Dictionary<(string Key, bool Symbolic), DbValueType> resolved = [];
        private readonly HashSet<string> resolving = new(StringComparer.Ordinal);

        internal DbValueType Aggregate(string name, XElement node, XElement context, bool includeValue = false,
            bool symbolicStorage = false)
        {
            symbolicStorage |= (bool?)context.Attribute("SymbolicStorage") == true;
            var fields = new List<DbField>();
            var names = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
            long end = 0;
            foreach (var child in node.Elements("Member"))
            {
                var member = Required(child, "Name");
                ValidateName(member);
                if (!names.Add(member))
                    throw new InvalidDataException($"Duplicate declaration {name}.{member}.");
                bool section = child.Attribute("RID") is null;
                if (section && member is ("Constant" or "Temp"))
                    continue;
                if (section && member is not ("Input" or "Output" or "InOut" or "Static"))
                    throw new InvalidDataException($"Unsupported interface section {name}.{member}.");
                bool privateByteView = !block.Optimized && block.ProjectVersion == V14.Version && name == "Input"
                    && (string?)child.Attribute("Type") == "Array[0..3] of Byte";
                if (node.Parent == block.Root && (privateByteView || block.StandardV16S7300Instance && name == "Static")
                    && (string?)child.Attribute("Accessibility") == "Private" && child.Attribute("AtMemberID") is { } overlaid)
                {
                    // The compiler's instance layout lists the base field for these private AT overlays.
                    var targets = node.Elements("Member").Where(m => (string?)m.Attribute("ID") == overlaid.Value).ToArray();
                    var (baseRid, viewRid, viewType) = privateByteView ? ("0x02000006", "0x02010002", "Array[0..3] of Byte")
                        : ("0x02000004", "0x02010001", "Array[0..15] of Bool");
                    if (targets is not [var target] || (string?)target.Attribute("RID") != baseRid
                        || target.Attribute("AtMemberID") != null || (string?)target.Attribute("Accessibility") == "Private"
                        || (string?)child.Attribute("RID") != viewRid || (string?)child.Attribute("Type") != viewType
                        || Offset(child, "StdO") != Offset(target, "StdO"))
                        throw new NotSupportedException($"未核验的 {(privateByteView ? "V14" : "V16")} 私有 AT 声明 {member}。");
                    continue;
                }
                bool symbolicOnly = block.Optimized || symbolicStorage || (bool?)child.Attribute("SymbolicOnly") == true;
                bool symbolicChild = symbolicStorage || block.ProjectVersion == V19.Version && symbolicOnly;
                long? offset = symbolicOnly ? null : Offset(child, "StdO");
                DbValueType value;
                DbArray? array = null;
                if (section)
                    value = Aggregate(member, child, context, symbolicStorage: symbolicChild);
                else
                {
                    string type = Required(child, "Type");
                    var match = ArrayType().Match(type);
                    if ((bool?)child.Attribute("ReferenceParameter") == true && name == "InOut" && node.Attribute("RID") == null)
                        value = new(type, null, null, false);
                    else if (block.StandardV16S7300Instance && name == "InOut" && node.Attribute("RID") == null
                        && type == "Any" && (string?)child.Attribute("RID") == "0x02000016")
                        // A classic ANY formal stores the 10-byte descriptor, not the target data.
                        value = new(type, 80, null, false);
                    else if (block.StandardV16S7300Instance && node.Parent == block.Root && name == "Input"
                        && node.Attribute("RID") == null && type == "Timer" && !child.HasElements
                        && string.Equals((string?)child.Attribute("RID"), "0x0200001D", StringComparison.OrdinalIgnoreCase))
                        // This 16-bit formal parameter stores a timer number. The DB operand spelling is unverified.
                        value = new(type, 16, null, false);
                    else
                    {
                        value = Resolve(match.Success ? match.Groups[2].Value : type, child, context, symbolicChild);
                        if (match.Success)
                            array = new(match.Groups[1].Value, value, symbolicOnly,
                                (text, position) => ArrayBound(context, child, text, position));
                    }
                }
                if (!block.Optimized && !symbolicChild && member == "InOut" && section &&
                    value.Fields!.Any(f => f.Array != null || f.Value.Fields != null ||
                        f.Value.Name.StartsWith("String", StringComparison.OrdinalIgnoreCase) ||
                        f.Value.Name.StartsWith("WString", StringComparison.OrdinalIgnoreCase) || f.Value.Name == "DTL"))
                    throw new InvalidDataException($"Indirect InOut parameters in {name} have no verified stored value layout.");
                long span = array?.Bits ?? value.Bits ?? value.MinimumBits;
                if (offset is long start) end = Math.Max(end, checked(start + span));
                string symbolName = SymbolComponent(member, (string?)child.Attribute("Type"), array, block, node);
                fields.Add(new(member, symbolName, offset, value, array, section,
                    !section && block.ReadHmiAccess ? NativeMemberMetadata.MemberAccess(child) : null));
            }
            // An inline STRUCT does not always carry its own compiled size. Its fields still
            // have reliable offsets, but an ARRAY of such a structure needs an explicit stride.
            var compiled = node.Element("Offsets")?.Attribute("stdSize");
            long? declared = compiled is null || block.Optimized || symbolicStorage
                ? null : Offset(compiled.Parent!, "stdSize");
            if (declared < end)
                throw new InvalidDataException($"Members exceed the declared standard size of {name}.");
            return new(name, declared, null, true, fields, end, includeValue);
        }

        private int ArrayBound(XElement context, XElement member, string text, int position)
        {
            string? kind = text.StartsWith('#') ? "LocalConstant"
                : text.Length >= 2 && text[0] == '"' && text[^1] == '"' ? "GlobalConstant" : null;
            bool withoutKind = block.ProjectVersion == V14.Version
                || block.ProjectVersion == V18.Version && (kind == "GlobalConstant" || block.Optimized && kind == "LocalConstant");
            if ((block.ProjectVersion is not (V19.Version or V20.Version or V21.Version) && !withoutKind) || kind == null)
                throw new InvalidDataException($"Unsupported array bound {text} on {Required(member, "Name")}.");
            // A usage identifies the member ID path (section IDs are excluded) and the bound position.
            var ids = member.AncestorsAndSelf("Member").Where(e => e.Attribute("RID") != null)
                .Reverse().Select(e => Required(e, "ID"));
            var path = string.Join(':', ids.Append(position.ToString(CultureInfo.InvariantCulture)));
            var bindings = context.Elements("Constants").Elements("Constant").Where(c =>
                c.Elements("Usage").Any(u => (string?)u.Attribute("Path") == path)).Take(2).ToArray();
            // V14 and these V18 declarations identify constants by use and display without CK.
            if (bindings.Length != 1 || (string?)bindings[0].Attribute("CK") != (withoutKind ? null : kind)
                || (string?)bindings[0].Attribute("Display") != text
                || !int.TryParse((string?)bindings[0].Attribute("Value"), NumberStyles.AllowLeadingSign,
                    CultureInfo.InvariantCulture, out int value))
                throw new InvalidDataException($"Missing or inconsistent compiled array bound {text} at {path}.");
            return value;
        }

        private DbValueType Resolve(string type, XElement member, XElement context, bool symbolicStorage)
        {
            bool quoted = type.Length >= 2 && type[0] == '"' && type[^1] == '"';
            string name = quoted ? type[1..^1] : type;
            if (!quoted && name == "Struct")
            {
                if (!member.Elements("Member").Any() && (bool?)member.Attribute("VerifiedEmptyStruct") != true)
                    throw new InvalidDataException($"Missing inline members of {Required(member, "Name")}.");
                return Aggregate(name, member, context, symbolicStorage: symbolicStorage);
            }
            var scalar = quoted ? null : DbTypes.Scalar(name);
            if (!quoted && block.Optimized && block.ProjectVersion is V19.Version or V21.Version
                && (bool?)member.Attribute("SystemAlarmInstance") == true)
                scalar = new("Program_Alarm", null, null, false);
            if (!quoted && block.Optimized && block.ProjectVersion is (V14.Version or V15.Version or V16.Version or V20.Version or V21.Version)
                && (bool?)member.Attribute("OptimizedHardwareId") == true)
                scalar = new(name, 16, null, false);
            else if (!quoted && block.Optimized && block.ProjectVersion == V21.Version
                && (bool?)member.Attribute("DiagnosticIdentifier") == true)
                scalar = new(name, null, null, false);
            if (!quoted && block.ProjectVersion == V21.Version && !block.Optimized
                && DbTypes.IsV21HardwareWord(name, (string?)member.Attribute("RID"))
                && (symbolicStorage || (bool?)member.Attribute("StoredHardwareWord") == true))
                scalar = new(name, 16, symbolicStorage ? null : "W", false);
            if (!quoted && !symbolicStorage && name == "C_Alarm_s" && (bool?)member.Attribute("ClassicAlarmId") == true)
                scalar = new(name, 32, "D", false);
            if (!quoted && block.ProjectVersion == V19.Version)
                scalar = ResolveV19Scalar(name, (string?)member.Attribute("RID"), symbolicStorage, block.Optimized) ?? scalar;
            if (!quoted && block.ProjectVersion == V21.Version && !block.Optimized && symbolicStorage)
                scalar = (name, (string?)member.Attribute("RID")) switch
                {
                    ("Variant", "0x0200003F") or ("AOM_IDENT", "0x02000080") or ("AOM_AID", "0x02000084")
                        => new(name, null, null, false),
                    ("HW_IO", "0x02000095") or ("HW_ANY", "0x02000090") or ("CONN_OUC", "0x020000AA")
                        => new(name, 16, null, false),
                    _ => scalar
                };
            if (!quoted && block.ProjectVersion == V21.Version && (bool?)member.Attribute("StandardV21Operand") == true)
                scalar = (name, (string?)member.Attribute("RID")) switch
                {
                    ("Any", "0x02000016") => new(name, 80, null, false),
                    ("HW_SUBMODULE", "0x02000097") => new(name, 16, "W", false),
                    _ => scalar
                };
            if (!quoted && block.ProjectVersion == V16.Version && symbolicStorage)
                scalar = (name, (string?)member.Attribute("RID")) switch
                {
                    ("HW_IO", "0x02000095") => new(name, 16, null, false),
                    ("Variant", "0x0200003F") or ("AOM_IDENT", "0x02000080") or ("AOM_AID", "0x02000084")
                        => new(name, null, null, false),
                    _ => scalar
                };
            if (!quoted && block.ProjectVersion is (V14.Version or V20.Version) && !block.Optimized
                && (bool?)context.Attribute("SerialModbusPort") == true
                && (symbolicStorage || (bool?)member.Attribute("SymbolicOnly") == true)
                && (name, (string?)member.Attribute("RID")) is (("HW_IO", "0x02000095") or ("PORT", "0x020000AD")
                    or ("Variant", "0x0200003F")))
                scalar = new(name, null, null, false);
            if (block.Optimized && block.ProjectVersion is V14.Version or V15.Version or V16.Version or V18.Version or V20.Version
                && (bool?)member.Attribute("MotionObjectReference") == true)
                return new(name, null, null, false);
            if (!quoted && !block.Optimized && block.ProjectVersion is (V14.Version or V15.Version or V15_1.Version or V17.Version or V18.Version)
                && (bool?)member.Attribute("ClassicFormal") == true)
                scalar = (name, (string?)member.Attribute("RID")) switch
                {
                    ("Block_DB", "0x02000019") => new(name, 16, null, false),
                    ("Any", "0x02000016") => new(name, 80, null, false),
                    _ => throw new InvalidDataException($"未知的经典形式参数 {name}。")
                };
            // V21 standard DTL arrays and scalars share the same compiled system interface.
            // Optimized DTL references cover scalar members only.
            bool expandValue = !quoted && name == "DTL" && (!block.Optimized || (string?)member.Attribute("Type") == "DTL")
                && (block.ProjectVersion is not (V19.Version or V21.Version) || block.Optimized || !symbolicStorage)
                && member.Attribute("SubPartIndex") is { } slot
                && (context.Elements("External").Any(e => (string?)e.Attribute("ExpandValueAtSlot") == slot.Value)
                    || block.ProjectVersion == V21.Version && block.Optimized && (bool?)member.Attribute("OptimizedDtlFields") == true);
            bool connectionIdentifier = (name, (string?)member.Attribute("RID")) is
                (("HW_ANY", "0x02000090") or ("CONN_OUC", "0x020000AA"));
            if (!quoted && connectionIdentifier && (bool?)context.Attribute("StandardConnectionParameters") == true)
                scalar ??= new(name, 16, symbolicStorage ? null : "W", false);
            else if (!quoted && block.Optimized && (block.ProjectVersion == V21.Version && name is ("HW_ANY" or "HW_IO" or "CONN_OUC")
                || block.ProjectVersion is (V14.Version or V15.Version or V15_1.Version or V16.Version or V17.Version or V18.Version) && connectionIdentifier))
                scalar ??= new(name, 16, null, false);
            if (!quoted && block.Optimized && block.ProjectVersion is (V18.Version or V21.Version) && name == "HW_SUBMODULE"
                && (string?)member.Attribute("RID") == "0x02000097" && (bool?)member.Attribute("TechnologyHardwareId") == true)
                scalar = new(name, 16, null, false);
            if (!quoted && block.Optimized && block.ProjectVersion is (V14.Version or V15.Version or V18.Version)
                && name == "HW_HSC" && (string?)member.Attribute("RID") == "0x02000098")
                scalar = new(name, null, null, false);
            if (!quoted && block.Optimized && block.ProjectVersion is (V16.Version or V18.Version)
                && name == "OB_ANY" && (string?)member.Attribute("RID") == "0x020000A0")
                scalar = new(name, null, null, false);
            if (!quoted && block.Optimized && (block.ProjectVersion == V15.Version
                    || block.ProjectVersion is (V14.Version or V16.Version) && (bool?)context.Attribute("SerialModbusPort") == true)
                && name == "PORT" && (string?)member.Attribute("RID") == "0x020000AD")
                scalar = new(name, null, null, false);
            if (!quoted && block.Optimized && name == "Variant" && (bool?)member.Attribute("SymbolicVariant") == true)
                scalar = new(name, null, null, false);
            if (scalar != null && !expandValue)
            {
                if (member.Elements("Member").Any())
                    throw new InvalidDataException($"Unexpected nested declarations on scalar {name}.");
                return scalar;
            }
            XElement? reference = null;
            foreach (var candidate in context.Elements("External").Where(e => (string?)e.Attribute("Name") == name))
            {
                if (reference != null)
                    throw new InvalidDataException($"Ambiguous external type {name}.");
                reference = candidate;
            }
            if (reference is null)
                throw new InvalidDataException($"Unsupported or unresolved type {type} on {Required(member, "Name")}.");
            string key = Required(reference, "Key");
            if (resolved.TryGetValue((key, symbolicStorage), out var existing))
                return existing;
            if (!block.Parts.TryGetValue(key, out var definition))
                throw new InvalidDataException($"Missing external definition {name} ({key}).");
            if (!resolving.Add(key))
                throw new InvalidDataException($"Recursive value declaration for {name}.");
            var result = Aggregate(name, definition, definition, expandValue, symbolicStorage);
            if (expandValue)
            {
                if (!block.Optimized && !symbolicStorage && result.Bits != scalar!.Bits)
                    throw new InvalidDataException($"Standard {name} interface size disagrees with its operand type.");
                result = result with { Unit = scalar!.Unit };
            }
            resolved.Add((key, symbolicStorage), result);
            resolving.Remove(key);
            return result;
        }
    }

    private static IEnumerable<DbMember> Walk(BlockInput block, DbValueType value, string path,
        string symbol, string section, long? origin, bool? readable)
    {
        if (value.Fields is null || value.IncludeValue)
        {
            long? byteOffset = origin / 8;
            long? bit = origin % 8;
            if (bit is > 0 && value.Name != "Bool")
                throw new InvalidDataException($"Non-Boolean member {symbol} starts inside a byte.");
            string? absolute = null;
            if (origin.HasValue && value.Unit is { } unit)
            {
                absolute = FormattableString.Invariant($"DB{block.Number}.DB{unit}{byteOffset}");
                if (unit == "X")
                    absolute += "." + bit!.Value.ToString(CultureInfo.InvariantCulture);
            }
            string status = origin is null ? "symbolic-only" : absolute is null ? "layout-only" : "absolute";
            yield return new(section, path, symbol, value.Name, origin, absolute, status) { HmiAccessible = readable };
            if (value.Fields is null)
                yield break;
        }
        foreach (var field in value.Fields)
        {
            long? start = Sum(origin, field.Offset);
            if (field.IsSection)
            {
                foreach (var row in Walk(block, field.Value, path, symbol, path.Length == 0 ? field.Name : section, start, readable))
                    yield return row;
                continue;
            }
            var component = field.Name.IndexOfAny(['.', '[', ']']) >= 0 ? Quote(field.Name) : field.Name;
            string fieldPath = path.Length == 0 ? component : path + "." + component;
            string fieldSymbol = symbol + "." + field.SymbolName;
            bool? memberAccess = block.ReadHmiAccess ? readable & field.HmiAccessible : null;
            if (field.Array is null)
            {
                foreach (var row in Walk(block, field.Value, fieldPath, fieldSymbol, section, start, memberAccess))
                    yield return row;
                continue;
            }
            foreach (var (suffix, delta) in field.Array.Elements())
            {
                // The V21 S7-300 watch table separates numeric dimensions with a comma and a space.
                var symbolSuffix = block.UsesS7300WatchSyntax ? suffix.Replace(",", ", ") : suffix;
                foreach (var row in Walk(block, field.Value, fieldPath + suffix, fieldSymbol + symbolSuffix, section, Sum(start, delta), memberAccess))
                    yield return row;
            }
        }
    }

    private static long? Sum(long? left, long? right) =>
        left is null || right is null || left <= long.MaxValue - right
            ? left + right : throw new InvalidDataException("DB layout offset overflow.");

    private static long Offset(XElement member, string attribute)
    {
        var text = Required(member, attribute);
        return long.TryParse(text, NumberStyles.None, CultureInfo.InvariantCulture, out long bits)
            ? bits : throw new InvalidDataException($"Invalid {attribute} on {member.Attribute("Name")}: {text}.");
    }

    private static string Required(XElement node, string attr) =>
        (string?)node.Attribute(attr) ?? throw new InvalidDataException($"Missing {attr} on {node.Name}.");

    private static void ValidateName(string name)
    {
        if (name.Length == 0 || name.Contains('"') || name.Any(char.IsControl))
            throw new InvalidDataException($"Unsupported symbolic identifier '{name}'.");
    }

    private static string Quote(string name) => "\"" + name + "\"";

    // V21 SD assignment operands disambiguate these instruction/area mnemonics
    // in unindexed member references. A subscript is a separate token (m[1,2]).
    private static readonly HashSet<string> QuotedV21Mnemonics = new(StringComparer.OrdinalIgnoreCase)
        { "SUB", "I", "M", "Z" };

    private static string SymbolComponent(string name, string? declaredType, DbArray? array, BlockInput block, XElement parent)
    {
        if (block.ProjectVersion == V21.Version && array == null && QuotedV21Mnemonics.Contains(name))
        {
            // The V21 S7-300 watch table shows a top-level Int named i without quotes.
            if (block.UsesS7300WatchSyntax && name == "i" && declaredType == "Int" &&
                (parent == block.Root || parent.Parent == block.Root && parent.Attribute("RID") == null))
                return name;
            // A V21 watch operand uses bare Sub for a standard inline Struct.
            // Quoted type references (including FB instances) retain their spelling.
            if (!block.Optimized && declaredType == "Struct" && name.Equals("Sub", StringComparison.OrdinalIgnoreCase))
                return name;
            return Quote(name);
        }
        return (char.IsLetter(name[0]) || name[0] == '_') && !name.EndsWith('_') &&
            !name.Contains("__", StringComparison.Ordinal) && name.All(c => char.IsLetterOrDigit(c) || c == '_')
                ? name : Quote(name);
    }

    [GeneratedRegex(@"\AArray\s*\[([^\]]+)\]\s+of\s+(.+)\z", RegexOptions.IgnoreCase | RegexOptions.CultureInvariant)]
    private static partial Regex ArrayType();
}
