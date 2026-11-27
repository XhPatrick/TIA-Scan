using System.Runtime.CompilerServices;
using System.Runtime.InteropServices;
using System.Text;
using Microsoft.Data.Sqlite;

namespace Ss.OfflineDb;

internal static class Program
{
    private const string Usage = """
        ssdb --version
        ssdb read 工程文件或目录 新结果.sqlite [--plc 名称] [--db 块号]
        ssdb scope 工程文件或目录
        ssdb read-scope 工程文件或目录 新结果.sqlite 范围.json
        ssdb review-project 工程文件或目录 新工作.sqlite 范围.json
        ssdb list 结果.sqlite [筛选条件]
        ssdb catalog 结果.sqlite
        ssdb page 结果.sqlite [--skip 跳过行数] [--take 每页行数] [筛选条件]
        ssdb export 结果.sqlite 新结果.sqlite [筛选条件]
        ssdb review-init 结果.sqlite 新工作.sqlite
        ssdb review 工作.sqlite 请求.json
        ssdb review-profile 工作.sqlite
        ssdb review-list 工作.sqlite
        ssdb review-export 工作.sqlite 新结果.sqlite [视图.json]
        ssdb review-file 工作.sqlite 导出文件 [视图.json]
        筛选条件可组合：--plc 名称、--db 块号、--symbol 完整符号、--address DB绝对地址、--contains 路径片段。
        list 每行输出一个 JSON 对象。read 和 export 需要新的输出文件名。
        """;

    private static int Main(string[] args)
    {
        Console.OutputEncoding = new UTF8Encoding(false);
        try
        {
            if (DesktopProjectCommands.TryRun(args) || ScopeCommands.TryRun(args)) return 0;
            switch (args)
            {
                case ["--version"]:
                    var version = typeof(Program).Assembly.GetName().Version!.ToString(3);
                    var dynamicCode = RuntimeFeature.IsDynamicCodeSupported ? "enabled" : "disabled";
                    Console.WriteLine($"ssdb {version} {RuntimeInformation.RuntimeIdentifier} dynamic-code={dynamicCode}");
                    return 0;
                case ["review-init", var input, var output]:
                    Snapshot.InitializeReview(input, output);
                    return 0;
                case ["review-project", var input, var output, var scope]:
                    Snapshot.ReadProject(input, output, new Filters(null, null, null, null, null),
                        ProjectScope.Load(scope, applyToReview: true), initializeReview: true);
                    return 0;
                case ["review", var input, var request]:
                    Snapshot.Review(input, request);
                    return 0;
                case ["review-session", var input]:
                    Snapshot.ReviewSession(input);
                    return 0;
                case ["review-profile", var input]:
                    Snapshot.ReviewProfile(input);
                    return 0;
                case ["review-list", var input]:
                    Snapshot.ListReview(input);
                    return 0;
                case ["review-export", var input, var output, .. var view] when view.Length <= 1:
                    Snapshot.ExportReview(input, output, view.FirstOrDefault());
                    return 0;
                case ["review-file", var input, var output, .. var view] when view.Length <= 1:
                    ReviewFiles.Export(input, output, view.FirstOrDefault());
                    return 0;
                case ["--help"] or ["-h"] or ["help"]:
                    Console.WriteLine(Usage);
                    return 0;
                case ["read", var input, var output, .. var options]:
                    var filter = Filters.Parse(options, true);
                    Snapshot.ReadProject(input, output, filter);
                    return 0;
                case ["export", var input, var output, .. var options]:
                    Snapshot.Export(input, output, Filters.Parse(options, false));
                    return 0;
                case ["list", var input, .. var options]:
                    Snapshot.List(input, Filters.Parse(options, false));
                    return 0;
                case ["catalog", var input]:
                    Snapshot.Catalog(input);
                    return 0;
                case ["page", var input, .. var options]:
                    var pageFilter = Filters.ParsePage(options, out int skip, out int take);
                    Snapshot.Page(input, pageFilter, skip, take);
                    return 0;
                default:
                    Console.Error.WriteLine(Usage);
                    return 2;
            }
        }
        catch (Exception ex) when (IsRequestError(ex))
        {
            Console.Error.WriteLine($"ssdb: {ex.Message}");
            return 1;
        }
    }

    internal static bool IsRequestError(Exception error) => error is IOException or InvalidDataException or SqliteException
        or UnauthorizedAccessException or ArgumentException or FormatException or OverflowException
        or System.Xml.XmlException or System.Text.Json.JsonException or NotSupportedException;
}
