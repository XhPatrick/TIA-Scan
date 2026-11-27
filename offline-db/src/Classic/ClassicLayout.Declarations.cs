using System.Globalization;

namespace Ss.OfflineDb;

internal static partial class ClassicLayout
{
    private sealed class DeclarationStore(Func<string, int, string?> resolve)
    {
        private readonly Dictionary<(string, int), Node> types = [];
        private readonly HashSet<(string, int)> active = [];
        internal int Depth { get; set; }
        internal Node Parse(string declaration) => new Parser(declaration, this).Read();

        internal Node Resolve(string kind, int number)
        {
            var key = (kind, number);
            if (types.TryGetValue(key, out var cached)) return cached;
            if (active.Count >= 64 || !active.Add(key)) throw new InvalidDataException("声明引用循环或嵌套过深。");
            try
            {
                string? source = resolve(kind, number);
                if (string.IsNullOrWhiteSpace(source))
                    throw new InvalidDataException($"缺少 {kind}{number} 的具名声明。");
                var fields = Parse(source).Fields!;
                if (kind == "UDT")
                {
                    if (fields.Count != 1 || fields[0].Type.Kind != Kind.Struct)
                        throw new InvalidDataException($"UDT{number} 缺少结构声明。");
                    return types[key] = fields[0].Type;
                }
                return types[key] = new(kind == "SFB" ? Kind.SFB : Kind.FB, number, fields);
            }
            finally { active.Remove(key); }
        }
    }

    private sealed class Parser
    {
        private readonly string input;
        private readonly DeclarationStore declarations;
        private int position;
        private string token;

        public Parser(string input, DeclarationStore declarations)
        {
            this.input = input.TrimEnd('\0', ' ', '\t', '\r', '\n');
            this.declarations = declarations;
            token = Next();
        }

        private string Next()
        {
            while (position < input.Length)
            {
                char c = input[position];
                if (char.IsWhiteSpace(c)) { position++; continue; }
                if (c == '/' && position + 1 < input.Length && input[position + 1] == '/')
                {
                    position += 2;
                    while (position < input.Length && input[position] is not ('\r' or '\n')) position++;
                    continue;
                }
                if (c == '{' || c == '(' && position + 1 < input.Length && input[position + 1] == '*')
                {
                    string closing = c == '{' ? "}" : "*)";
                    int stop = input.IndexOf(closing, position + (c == '{' ? 1 : 2), StringComparison.Ordinal);
                    if (stop < 0) throw new InvalidDataException("未闭合的属性或注释。");
                    position = stop + closing.Length;
                    continue;
                }
                int start = position++;
                if (c is '\'' or '"')
                {
                    while (position < input.Length)
                    {
                        char value = input[position++];
                        if (value == '$' && position < input.Length) { position++; continue; }
                        if (value != c) continue;
                        if (position < input.Length && input[position] == c) { position++; continue; }
                        return input[start..position];
                    }
                    throw new InvalidDataException("字符串未闭合。");
                }
                if (char.IsLetterOrDigit(c) || c == '_')
                    while (position < input.Length && (char.IsLetterOrDigit(input[position]) || input[position] == '_'))
                        position++;
                else if (position < input.Length && (c == '.' && input[position] == '.' || c == ':' && input[position] == '='))
                    position++;
                return input[start..position];
            }
            return "";
        }

        private string Take() { var current = token; token = Next(); return current; }
        private bool Is(string value) => token.Equals(value, StringComparison.OrdinalIgnoreCase);
        private bool Eat(string value) { if (!Is(value)) return false; Take(); return true; }
        private void Expect(string value)
        {
            if (!Eat(value)) throw new InvalidDataException($"声明中应为 {value}，实际为 {token}。");
        }
        private int Number()
        {
            int sign = Eat("-") ? -1 : 1;
            if (sign == 1) Eat("+");
            if (!int.TryParse(Take(), NumberStyles.None, CultureInfo.InvariantCulture, out var value))
                throw new InvalidDataException("声明中缺少整数。");
            return checked(value * sign);
        }

        public Node Read()
        {
            var fields = new List<Field>();
            if (Is("STRUCT"))
            {
                fields.Add(new("", Section.Static, Type()));
                Eat(";");
            }
            else
            {
                while (token.Length != 0)
                {
                    var section = Take().ToUpperInvariant() switch
                    {
                        "VAR_INPUT" => Section.Input, "VAR_OUTPUT" => Section.Output, "VAR_IN_OUT" => Section.InOut,
                        "VAR" => Section.Static, "VAR_TEMP" => Section.Temp,
                        var key => throw new InvalidDataException($"未知的声明分区 {key}。")
                    };
                    if (section == Section.Temp)
                    {
                        // Temporaries have no storage in this DB, including types defined only in the FB.
                        while (token.Length != 0 && !Is("END_VAR")) Take();
                    }
                    else fields.AddRange(Fields(section, "END_VAR"));
                    // The last END_VAR is routinely omitted in the persisted instance-DB declaration.
                    if (token.Length != 0) Expect("END_VAR");
                    Eat(";");
                }
            }
            if (token.Length != 0) throw new InvalidDataException("声明末尾含未识别内容。");
            var exportedNames = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
            foreach (var field in fields)
                if (!exportedNames.Add(field.Name))
                    throw new InvalidDataException($"不同声明分区含同名成员 {field.Name}。");
            return new(Kind.Root, Fields: fields);
        }

        private List<Field> Fields(Section section, string stop)
        {
            var result = new List<Field>();
            var names = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
            while (token.Length != 0 && !Is(stop))
            {
                var group = new List<string>();
                do
                {
                    string name = Take();
                    if (name.Length == 0 || !(char.IsLetter(name[0]) || name[0] == '_')
                        || !name.All(c => char.IsLetterOrDigit(c) || c == '_') || !names.Add(name))
                        throw new InvalidDataException($"无效或重复的成员名 {name}。");
                    group.Add(name);
                } while (Eat(","));
                Expect(":");
                Node type = Type();
                if (Eat(":="))
                    while (token.Length != 0 && !Is(";")) Take();
                Expect(";");
                foreach (string name in group) result.Add(new(name, section, type));
            }
            return result;
        }

        private Node Type()
        {
            if (declarations.Depth >= 64) throw new InvalidDataException("声明嵌套过深。");
            declarations.Depth++;
            try { return ReadType(); }
            finally { declarations.Depth--; }
        }

        private Node ReadType()
        {
            string spelling = Take().ToUpperInvariant();
            switch (spelling)
            {
                case "STRUCT":
                    var fields = Fields(Section.Static, "END_STRUCT");
                    Expect("END_STRUCT");
                    return new(Kind.Struct, Fields: fields);
                case "ARRAY":
                    Expect("[");
                    var bounds = new List<(int, int)>();
                    do
                    {
                        int low = Number();
                        Expect("..");
                        int high = Number();
                        if (bounds.Count >= 6 || low < short.MinValue || high > short.MaxValue || low > high)
                            throw new InvalidDataException("无效的数组维数或上下界。");
                        bounds.Add((low, high));
                    } while (Eat(","));
                    Expect("]");
                    Expect("OF");
                    return new(Kind.Array, Bounds: bounds.ToArray(), Element: Type());
                case "STRING":
                    int capacity = 254;
                    if (Eat("["))
                    {
                        capacity = Number();
                        Expect("]");
                    }
                    if (capacity is < 0 or > 254) throw new InvalidDataException("无效的 STRING 容量。");
                    return new(Kind.String, capacity);
                case "UDT": case "FB": case "SFB":
                    return declarations.Resolve(spelling, Number());
                case "TIME_OF_DAY": return new(Kind.TOD);
                case "DATE_AND_TIME": return new(Kind.DT);
                default:
                    if (Enum.TryParse<Kind>(spelling, true, out var kind) && KnownScalar(kind) && char.IsLetter(spelling[0]))
                        return new(kind);
                    throw new InvalidDataException($"未知的 Classic 声明类型 {spelling}。");
            }
        }
    }
}
