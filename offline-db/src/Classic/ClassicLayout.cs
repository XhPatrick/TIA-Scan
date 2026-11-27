using System.Buffers.Binary;
using System.Globalization;

namespace Ss.OfflineDb;

internal sealed record ClassicLayoutResult(IReadOnlyList<DbMember> Members, string Source, string? Warning);

internal static partial class ClassicLayout
{
    // Values used in the STEP 7 offline interface descriptor (subblock type 10, SSBPART).
    private enum Kind
    {
        Bool = 1, Byte, Char, Word, Int, DWord, DInt, Real, Date, TOD, Time, S5Time, DT = 14,
        Array = 16, Struct, String = 19, Pointer, FB, Any, Block_FB, Block_FC, Block_DB, Block_SDB,
        SFB, Counter, Timer, Root
    }

    private enum Section { Input = 1, Output, InOut, Static, Temp }
    private sealed record Field(string Name, Section Section, Node Type);
    private sealed record Node(Kind Kind, int Argument = 0, List<Field>? Fields = null,
        (int Low, int High)[]? Bounds = null, Node? Element = null);

    internal static ClassicLayoutResult Read(int dbNumber, string dbName, byte[] compiledInterface, int compiledDataBytes,
        string? declaration, Func<string, int, string?> resolveDeclaration)
    {
        try
        {
            // Global symbols with spaces or punctuation are enclosed in double quotes.
            // STEP 7 disallows a quote in the symbol itself; such a row cannot be exported faithfully.
            if (string.IsNullOrWhiteSpace(dbName) || dbName.Contains('"') || dbName.Any(char.IsControl))
                throw new InvalidDataException("DB 名称不能表示为有效的 STEP 7 符号。");
            if (compiledInterface.Length < 7)
                throw new InvalidDataException("缺少有效编译接口。");
            int reference = BinaryPrimitives.ReadUInt16LittleEndian(compiledInterface.AsSpan(1));
            bool instance = compiledInterface[0] is 10 or 11;
            if (!instance && (compiledInterface[0] != 5 || reference != dbNumber))
                throw new InvalidDataException("编译接口的块类型或编号与 DB 不符。");
            var binary = new InterfaceReader(compiledInterface).Read();
            var declarations = new DeclarationStore(resolveDeclaration);
            var candidates = new List<(string Source, string Text)>();
            if (instance)
            {
                string type = compiledInterface[0] == 10 ? "FB" : "SFB";
                var parent = resolveDeclaration(type, reference);
                if (!string.IsNullOrWhiteSpace(parent))
                    candidates.Add((type + reference.ToString(CultureInfo.InvariantCulture), parent));
            }
            if (!string.IsNullOrWhiteSpace(declaration))
                candidates.Add(("DB", declaration));
            if (candidates.Count == 0)
                throw new InvalidDataException("只有编译接口，缺少具名声明。");

            string? rejection = null;
            foreach (var candidate in candidates)
            {
                try
                {
                    var source = declarations.Parse(candidate.Text);
                    CheckShape(source, binary);
                    var layout = new MemberWriter(dbNumber, dbName, compiledDataBytes);
                    var members = layout.Read(source);
                    return new(members, candidate.Source, layout.Warning);
                }
                catch (InvalidDataException e)
                {
                    rejection = candidate.Source + "：" + e.Message;
                }
            }
            throw new InvalidDataException(rejection);
        }
        catch (Exception e) when (e is InvalidDataException or OverflowException)
        {
            return new([], "", e.Message);
        }
    }

    private static void CheckShape(Node source, Node compiled)
    {
        if (source.Kind != compiled.Kind || source.Argument != compiled.Argument)
            throw new InvalidDataException("具名声明与编译接口的类型或参数不一致。");
        if (source.Kind == Kind.Array)
        {
            if (!source.Bounds!.SequenceEqual(compiled.Bounds!))
                throw new InvalidDataException("数组维度或上下界与编译接口不一致。");
            CheckShape(source.Element!, compiled.Element!);
        }
        if (source.Fields is not { } left) return;
        var right = compiled.Fields!;
        if (left.Count != right.Count)
            throw new InvalidDataException($"具名声明与编译接口的成员数量不一致（{left.Count}/{right.Count}）。");
        for (int i = 0; i < left.Count; i++)
        {
            if (source.Kind is Kind.Root or Kind.FB or Kind.SFB && left[i].Section != right[i].Section)
                throw new InvalidDataException($"成员 {left[i].Name} 的接口分区不一致。");
            CheckShape(left[i].Type, right[i].Type);
        }
    }

    private sealed class InterfaceReader(byte[] bytes)
    {
        private int position = 7;
        private readonly int end = 7 + BinaryPrimitives.ReadUInt16LittleEndian(bytes.AsSpan(3));
        private int Next() => position < end && position < bytes.Length ? bytes[position++]
            : throw new InvalidDataException("编译接口记录不完整。");
        private int Word() => Next() | Next() << 8;

        public Node Read()
        {
            if (end > bytes.Length)
                throw new InvalidDataException("编译接口长度超出数据范围。");
            var fields = new List<Field>();
            while (position < end)
            {
                var field = ReadField(0);
                if (field.Section != Section.Temp) fields.Add(field);
            }
            return new(Kind.Root, Fields: fields);
        }

        private Field ReadField(int depth)
        {
            if (depth > 64) throw new InvalidDataException("编译接口嵌套过深。");
            var kind = (Kind)Next();
            if (kind is Kind.FB or Kind.SFB)
            {
                int blockNumber = Word();
                var storage = ReadField(depth + 1);
                if (storage.Type.Kind != Kind.Struct || storage.Section != Section.Static)
                    throw new InvalidDataException("多重实例缺少对应的编译结构。");
                return new("", storage.Section, new(kind, blockNumber, storage.Type.Fields));
            }
            int attr = Next();
            var section = (Section)(attr & 7);
            if (section is < Section.Input or > Section.Temp || attr >= 32)
                throw new InvalidDataException("未知编译接口分区。");
            if ((attr & 16) != 0) Next();
            Node type;
            switch (kind)
            {
                case Kind.Struct:
                    int count = Next();
                    if (count == 255) count = Word();
                    var fields = new List<Field>();
                    for (int i = 0; i < count; i++) fields.Add(ReadField(depth + 1));
                    type = new(kind, Fields: fields);
                    break;
                case Kind.Array:
                    int dimensions = Next();
                    if (dimensions is < 1 or > 6) throw new InvalidDataException("无效的数组维数。");
                    var bounds = new (int Low, int High)[dimensions];
                    for (int i = 0; i < dimensions; i++) bounds[i] = ((short)Word(), (short)Word());
                    type = new(kind, Bounds: bounds, Element: ReadField(depth + 1).Type);
                    break;
                case Kind.String:
                    type = new(kind, Next());
                    break;
                default:
                    if (!KnownScalar(kind)) throw new InvalidDataException($"未知编译类型 0x{(int)kind:X2}。");
                    type = new(kind);
                    break;
            }
            return new("", section, type);
        }
    }

    private static bool KnownScalar(Kind kind) => kind is >= Kind.Bool and <= Kind.S5Time
        or Kind.DT or Kind.Any or Kind.Pointer or >= Kind.Block_FB and <= Kind.Block_SDB or Kind.Counter or Kind.Timer;

    private sealed class MemberWriter(int db, string name, int dataBytes)
    {
        private readonly List<DbMember> members = [];
        private readonly int limit = checked(dataBytes * 8);
        private int position;
        private bool indirect;
        public string? Warning => indirect ? "复杂 IN_OUT 参数由调用点传入，未生成其目标成员的本地绝对地址。" : null;

        public List<DbMember> Read(Node root)
        {
            WalkFields(root, "", Section.Static);
            Align(16);
            if (position != limit)
                throw new InvalidDataException($"布局长度 {position / 8} 字节与编译数据长度 {dataBytes} 字节不一致。");
            return members;
        }

        private void Align(int bits) => position = checked((position + bits - 1) / bits * bits);
        private void Advance(int bits)
        {
            position = checked(position + bits);
            if (position > limit) throw new InvalidDataException("成员超出编译 DB 的数据长度。");
        }

        private void WalkFields(Node node, string path, Section inherited)
        {
            bool sections = node.Kind is Kind.Root or Kind.FB or Kind.SFB;
            Section? previous = null;
            foreach (var field in node.Fields!)
            {
                if (sections && field.Section != previous) Align(16);
                previous = field.Section;
                var section = node.Kind == Kind.Root ? field.Section : inherited;
                if (sections && field.Section == Section.InOut && field.Type.Kind is Kind.Struct or Kind.Array or Kind.String or Kind.DT)
                {
                    Align(16);
                    Advance(48);
                    indirect = true;
                    continue;
                }
                string child = path.Length == 0 ? field.Name : path + "." + field.Name;
                Walk(field.Type, child, section);
            }
        }

        private void Walk(Node node, string path, Section section)
        {
            if (node.Kind is Kind.Struct or Kind.FB or Kind.SFB)
            {
                Align(16);
                WalkFields(node, path, section);
                Align(16);
                return;
            }
            if (node.Kind == Kind.Array)
            {
                Align(16);
                var bounds = node.Bounds!;
                if (bounds.Any(b => b.High < b.Low)) throw new InvalidDataException("无效的数组上下界。");
                if (node.Element!.Kind == Kind.Bool && bounds.Length > 1 &&
                    bounds.Take(bounds.Length - 1).Any(b => b.Low < b.High) &&
                    (bounds[^1].High - bounds[^1].Low + 1) % 8 != 0)
                    throw new InvalidDataException("二维或多维 BOOL 的行末未填满字节，当前缺少原生编译样本核验。");
                int count = 1;
                foreach (var b in bounds) count = checked(count * (b.High - b.Low + 1));
                if (count > limit + 1) throw new InvalidDataException("数组元素数量超过 DB 数据范围。");
                var indices = bounds.Select(b => b.Low).ToArray();
                for (int i = 0; i < count; i++)
                {
                    int before = position;
                    string indexText = string.Join(",", indices.Select(n => n.ToString(CultureInfo.InvariantCulture)));
                    Walk(node.Element, path + "[" + indexText + "]", section);
                    if (position == before) throw new InvalidDataException("数组元素没有可核验的存储长度。");
                    for (int d = indices.Length - 1; d >= 0; d--)
                    {
                        if (++indices[d] <= bounds[d].High) break;
                        indices[d] = bounds[d].Low;
                    }
                }
                Align(16);
                return;
            }
            string dataType = node.Kind == Kind.String ? $"String[{node.Argument}]" : node.Kind.ToString();
            (int bits, string? unit) = node.Kind switch
            {
                Kind.Bool => (1, "X"),
                Kind.Byte or Kind.Char => (8, "B"),
                Kind.Word or Kind.Int or Kind.Date or Kind.S5Time => (16, "W"),
                Kind.DWord or Kind.DInt or Kind.Real or Kind.TOD or Kind.Time => (32, "D"),
                Kind.String => ((node.Argument + 2) * 8, "X"),
                Kind.DT => (64, "X"), Kind.Pointer => (48, null), Kind.Any => (80, null),
                _ => (16, null)
            };
            Align(Math.Min(bits, 16));
            int offset = position;
            Advance(bits);
            // Classic S7-SCL §7.3.2: the two-byte header and character payload occupy
            // capacity + 2 bytes, and the following declaration starts after word padding.
            if (node.Kind == Kind.String) Align(16);
            string? address = unit == null ? null : FormattableString.Invariant($"DB{db}.DB{unit}{offset / 8}");
            if (unit == "X") address += "." + (offset % 8).ToString(CultureInfo.InvariantCulture);
            members.Add(new(section.ToString(), path, "\"" + name + "\"." + path, dataType, offset,
                address, address == null ? "layout-only" : "absolute"));
        }
    }
}
