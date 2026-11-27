using System.Globalization;
using System.Text.RegularExpressions;

namespace Ss.OfflineDb;

internal sealed record DbValueType(string Name, long? Bits, string? Unit, bool PadArrayElements,
    IReadOnlyList<DbField>? Fields = null, long MinimumBits = 0, bool IncludeValue = false);

internal sealed record DbField(string Name, string SymbolName, long? Offset, DbValueType Value, DbArray? Array, bool IsSection,
    bool? HmiAccessible = null);

internal static partial class DbTypes
{
    // Bits covers the whole value. The unit formats its address in the watch table.
    internal static DbValueType? Scalar(string name)
    {
        (int width, string? unit) = name switch
        {
            "Bool" => (1, "X"),
            "Byte" or "Char" or "SInt" or "USInt" => (8, "B"),
            "Int" or "UInt" or "Word" or "S5Time" or "Date" => (16, "W"),
            "DWord" or "DInt" or "UDInt" or "Real" or "Time" or "Time_Of_Day" or "TOD" => (32, "D"),
            "WChar" => (16, null),
            "Date_And_Time" or "DT" => (64, "X"),
            "LInt" or "ULInt" or "LWord" or "LReal"
                or "LTime" or "LTOD" or "LTime_Of_Day" or "LDT" or "LDate_And_Time" => (64, null),
            "DTL" => (96, null),
            _ => (0, null)
        };
        if (width != 0)
            return new(name, width, unit, false);

        var match = StringType().Match(name);
        if (!match.Success)
            return null;
        var wide = match.Groups[1].Value == "WString";
        int capacity = 254;
        if (match.Groups[2].Success &&
            !int.TryParse(match.Groups[2].Value, NumberStyles.None, CultureInfo.InvariantCulture, out capacity))
            throw new InvalidDataException($"Invalid capacity in {name}.");
        if (capacity > (wide ? 16382 : 254))
            throw new InvalidDataException($"Unsupported string capacity in {name}.");
        long bytes = wide ? 4 + 2L * capacity : 2L + capacity;
        return new(name, bytes * 8, wide ? null : "X", true);
    }

    [GeneratedRegex(@"\A(W?String)(?:\[([0-9]+)\])?\z", RegexOptions.CultureInvariant)]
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
