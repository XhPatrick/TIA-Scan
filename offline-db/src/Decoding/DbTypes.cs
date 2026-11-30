using System.Globalization;
using System.Text.RegularExpressions;

namespace Ss.OfflineDb;

internal sealed record DbValueType(string Name, long? Bits, string? Unit, bool PadArrayElements,
    IReadOnlyList<DbField>? Fields = null, long MinimumBits = 0, bool IncludeValue = false);

internal sealed record DbField(string Name, string SymbolName, long? Offset, DbValueType Value, DbArray? Array, bool IsSection,
    bool? HmiAccessible = null);

internal static partial class DbTypes
{
    private static readonly Dictionary<string, DbValueType> Scalars = ScalarTypes();

    private static Dictionary<string, DbValueType> ScalarTypes()
    {
        var types = new Dictionary<string, DbValueType>(StringComparer.OrdinalIgnoreCase);
        void Add(int bits, string unit, params string[] names)
        {
            foreach (string name in names) types.Add(name, new(name, bits, unit, false));
        }
        Add(1, "X", "Bool");
        Add(8, "B", "Byte", "Char", "SInt", "USInt");
        Add(16, "W", "Int", "UInt", "Word", "S5Time", "Date", "WChar");
        Add(32, "D", "DWord", "DInt", "UDInt", "Real", "Time", "Time_Of_Day", "TOD");
        Add(64, "X", "Date_And_Time", "DT");
        Add(64, "B", "LInt", "ULInt", "LWord", "LReal", "LTime", "LTOD", "LTime_Of_Day", "LDT", "LDate_And_Time");
        Add(96, "B", "DTL");
        return types;
    }

    internal static DbValueType? FixedScalar(string name) => Scalars.GetValueOrDefault(name);

    internal static bool IsV21HardwareWord(string? name, string? rid) => (name, rid) is
        ("HW_ANY", "0x02000090") or ("HW_IOSYSTEM", "0x02000091") or ("HW_IO", "0x02000095")
        or ("HW_INTERFACE", "0x0200009B") or ("CONN_OUC", "0x020000AA");

    // Bits covers the whole value. DBB on a multi-byte value identifies its first stored byte.
    internal static DbValueType? Scalar(string name)
    {
        if (FixedScalar(name) is { } scalar && scalar.Name == name) return scalar;

        var match = StringType().Match(name);
        if (!match.Success)
            return null;
        var wide = match.Groups[1].Value.Equals("WString", StringComparison.OrdinalIgnoreCase);
        int capacity = 254;
        if (match.Groups[2].Success &&
            !int.TryParse(match.Groups[2].Value, NumberStyles.None, CultureInfo.InvariantCulture, out capacity))
            throw new InvalidDataException($"Invalid capacity in {name}.");
        if (capacity > (wide ? 16382 : 254))
            throw new InvalidDataException($"Unsupported string capacity in {name}.");
        long bytes = wide ? 4 + 2L * capacity : 2L + capacity;
        // DBB identifies the first byte of the string header, for either character width.
        return new(name, bytes * 8, "B", true);
    }

    internal static bool IsString(string type) => StringType().IsMatch(type);

    [GeneratedRegex(@"\A(W?String)(?:\[([0-9]+)\])?\z", RegexOptions.CultureInvariant | RegexOptions.IgnoreCase)]
    private static partial Regex StringType();
}

internal sealed class DbArray
{
    private readonly (int Low, int High)[] bounds;
    private readonly long[] strides;
    internal long? Bits { get; }

    internal DbArray(string dimensions, DbValueType value, bool optimized, Func<string, int, int> resolveBound)
    {
        var ranges = dimensions.Split(',');
        bounds = new (int, int)[ranges.Length];
        strides = new long[ranges.Length];
        long bits = value.Bits ?? 0;
        if (!optimized && bits <= 0)
            throw new InvalidDataException($"Unknown standard array element size for {value.Name}.");
        if (value.PadArrayElements)
            bits = Align(bits, 16);

        for (int d = ranges.Length - 1; d >= 0; d--)
        {
            var ends = ranges[d].Split("..", StringSplitOptions.TrimEntries);
            if (ends.Length != 2)
                throw new InvalidDataException($"Invalid static array bounds [{dimensions}].");
            int low = Bound(ends[0], d * 2);
            int high = Bound(ends[1], d * 2 + 1);
            if (high < low)
                throw new InvalidDataException($"Invalid static array bounds [{dimensions}].");
            bounds[d] = (low, high);
            if (optimized)
                continue;
            strides[d] = bits;
            // Bounds are inclusive. In a multidimensional BOOL array each inner row begins on a byte.
            bits = checked(bits * (high - (long)low + 1));
            if (d > 0 && value.Name == "Bool")
                bits = Align(bits, 8);
        }
        Bits = optimized ? null : bits;

        int Bound(string text, int position) =>
            int.TryParse(text, NumberStyles.AllowLeadingSign, CultureInfo.InvariantCulture, out int n)
                ? n : resolveBound(text, position);
    }

    internal IEnumerable<(string Suffix, long Offset)> Elements()
    {
        int[] current = bounds.Select(b => b.Low).ToArray();
        while (true)
        {
            long offset = 0;
            for (int d = 0; d < bounds.Length; d++)
                offset += (current[d] - (long)bounds[d].Low) * strides[d];
            yield return ("[" + string.Join(',', current.Select(i => i.ToString(CultureInfo.InvariantCulture))) + "]", offset);
            int dim = bounds.Length - 1;
            while (dim >= 0 && current[dim] == bounds[dim].High)
            {
                current[dim] = bounds[dim].Low;
                dim--;
            }
            if (dim < 0)
                yield break;
            current[dim]++;
        }
    }

    private static long Align(long bits, int unit) => checked((bits + unit - 1) / unit * unit);
}
