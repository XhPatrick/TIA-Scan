using System.Globalization;

namespace Ss.OfflineDb;

internal sealed record Filters(string? Plc, int? Db, string? Symbol, string? Address, string? Contains)
{
    public bool ByMember => Symbol != null || Address != null || Contains != null;
    public bool Any => ByMember || Plc != null || Db != null;

    public static Filters Parse(string[] args, bool readProject)
        => FromOptions(ReadOptions(args), readProject);

    public static Filters ParsePage(string[] args, out int skip, out int take)
    {
        var options = ReadOptions(args);
        skip = PageNumber(options, "--skip", 0, 0, int.MaxValue);
        take = PageNumber(options, "--take", 200, 1, 1000);
        return FromOptions(options, false);
    }

    private static int PageNumber(Dictionary<string, string> options, string name, int fallback, int min, int max)
    {
        if (!options.Remove(name, out var text)) return fallback;
        if (!int.TryParse(text, NumberStyles.None, CultureInfo.InvariantCulture, out int value)
            || value < min || value > max)
            throw new ArgumentException($"无效的分页参数 {name} {text}，范围为 {min} 到 {max}。");
        return value;
    }

    private static Dictionary<string, string> ReadOptions(string[] args)
    {
        var options = new Dictionary<string, string>(StringComparer.Ordinal);
        for (int i = 0; i < args.Length; i += 2)
        {
            var key = args[i];
            if (i + 1 == args.Length || args[i + 1].Length == 0)
                throw new ArgumentException($"缺少参数值 {key}");
            if (!options.TryAdd(key, args[i + 1]))
                throw new ArgumentException($"重复参数 {key}");
        }
        return options;
    }

    private static Filters FromOptions(Dictionary<string, string> options, bool readProject)
    {
        foreach (string key in options.Keys)
            if (readProject ? key is not ("--db" or "--plc") : key is not ("--plc" or "--db" or "--symbol" or "--address" or "--contains"))
                throw new ArgumentException($"此操作不支持参数 {key}");
        int? db = null;
        if (options.TryGetValue("--db", out var number))
        {
            if (!int.TryParse(number, NumberStyles.None, CultureInfo.InvariantCulture, out var value) || value < 1)
                throw new ArgumentException($"无效的 DB 编号 {number}");
            db = value;
        }
        var address = options.GetValueOrDefault("--address")?.Trim().ToUpperInvariant();
        if (address?.StartsWith("%DB", StringComparison.Ordinal) == true) address = address[1..];
        if (address?.StartsWith("P#DB", StringComparison.Ordinal) == true) address = address[2..];
        return new(options.GetValueOrDefault("--plc"), db, options.GetValueOrDefault("--symbol"),
            address, options.GetValueOrDefault("--contains"));
    }
}
