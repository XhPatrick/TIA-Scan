using System.Text.Json;

namespace Ss.OfflineDb;

internal sealed record ProjectScope(Dictionary<(string Plc, int Number), string?>? Blocks, bool StandardOnly,
    bool HmiOnly, Snapshot.ReviewEvaluator? Rules, JsonElement? RuleProfile = null, string? Plc = null,
    ProjectSourceDifference? ConfirmedSource = null)
{
    public bool IsSubset => Blocks != null || Plc != null || StandardOnly || HmiOnly || Rules?.HasBlockRules == true;

    public static ProjectScope Load(string file, bool applyToReview = false, bool allowSymbolTable = false)
    {
        using var stream = File.OpenRead(file);
        using var json = JsonDocument.Parse(stream);
        var root = json.RootElement;
        if (root.ValueKind != JsonValueKind.Object || !root.TryGetProperty("blocks", out var blocks) ||
            !root.TryGetProperty("standard_only", out var standard) ||
            standard.ValueKind is not (JsonValueKind.True or JsonValueKind.False))
            throw new InvalidDataException("读取范围需要 blocks 和 standard_only 字段。");

        Dictionary<(string, int), string?>? selection = null;
        if (blocks.ValueKind != JsonValueKind.Null)
        {
            if (blocks.ValueKind != JsonValueKind.Array)
                throw new InvalidDataException("blocks 必须是选中的数据块列表。");
            selection = [];
            foreach (var item in blocks.EnumerateArray())
            {
                if (item.ValueKind != JsonValueKind.Object || !item.TryGetProperty("plc", out var plc) ||
                    plc.ValueKind != JsonValueKind.String || string.IsNullOrWhiteSpace(plc.GetString()) ||
                    !item.TryGetProperty("db_number", out var number) || number.ValueKind != JsonValueKind.Number ||
                    !number.TryGetInt32(out var value) || value < (allowSymbolTable ? 0 : 1))
                    throw new InvalidDataException("所选数据块缺少有效 PLC 名称或 DB 编号。");
                string? name = null;
                if (item.TryGetProperty("db_name", out var dbName) && dbName.ValueKind != JsonValueKind.Null)
                {
                    if (dbName.ValueKind != JsonValueKind.String)
                        throw new InvalidDataException("数据块名称应为字符串。");
                    name = dbName.GetString();
                }
                if (!selection.TryAdd((plc.GetString()!, value), name))
                    throw new InvalidDataException("读取范围重复指定了同一 PLC 的数据块。");
            }
        }

        Snapshot.ReviewEvaluator? rules = null;
        JsonElement? profile = null;
        if ((applyToReview || selection == null) && root.TryGetProperty("rules", out var options)
            && options.ValueKind != JsonValueKind.Null)
        {
            if (options.ValueKind != JsonValueKind.Object)
                throw new InvalidDataException("读取规则应为 JSON 对象。");
            if (applyToReview) profile = options.Clone();
            else rules = new Snapshot.ReviewEvaluator(options);
        }
        bool Flag(string field)
        {
            if (!root.TryGetProperty(field, out var flag)) return false;
            if (flag.ValueKind is not (JsonValueKind.True or JsonValueKind.False))
                throw new InvalidDataException($"{field} 应为布尔值。");
            return flag.GetBoolean();
        }
        string? selectedPlc = null;
        if (root.TryGetProperty("plc", out var controller) && controller.ValueKind != JsonValueKind.Null)
        {
            if (controller.ValueKind != JsonValueKind.String || string.IsNullOrWhiteSpace(controller.GetString()))
                throw new InvalidDataException("所选 PLC 缺少有效名称。");
            selectedPlc = controller.GetString();
            if (selection?.Keys.Any(key => key.Item1 != selectedPlc) == true)
                throw new InvalidDataException("所选数据块不属于同一 PLC。");
        }
        ProjectSourceDifference? source = null;
        if (applyToReview && !allowSymbolTable && root.TryGetProperty("confirmed_source", out var confirmation))
            source = confirmation.Deserialize(CommandJson.Default.ProjectSourceDifference);
        return new(selection, standard.GetBoolean(), Flag("hmi_only"), rules, profile, selectedPlc, source);
    }
}

internal static class ScopeCommands
{
    internal static void Read(string input, string output, string request, bool review)
    {
        var entry = OfflineProject.Identify(input);
        var scope = ProjectScope.Load(request, review, allowSymbolTable: entry.Version == ClassicReader.Version);
        Snapshot.ReadProject(entry with { ConfirmedSource = scope.ConfirmedSource }, output,
            new Filters(null, null, null, null, null), scope, initializeReview: review);
    }

    internal static bool TryRun(string[] args)
    {
        switch (args)
        {
            case ["scope", var project, .. var options]:
                var entry = DesktopProjectCommands.ForSelection(project, options);
                var blocks = OfflineProject.Inventory(entry).OrderBy(b => b.Plc, StringComparer.Ordinal)
                    .ThenBy(b => b.DbNumber).ToArray();
                var scope = new ScopeResponse(entry.DisplayName, entry.Version, false, entry.Version == V21.Version, blocks);
                using (var output = Console.OpenStandardOutput())
                    JsonSerializer.Serialize(output, scope, CommandJson.Default.ScopeResponse);
                return true;
            case ["read-scope", var input, var result, var request]:
                Read(input, result, request, review: false);
                return true;
            default:
                return false;
        }
    }
}
