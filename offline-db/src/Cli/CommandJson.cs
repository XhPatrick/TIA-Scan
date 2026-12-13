using System.Text.Json.Serialization;

namespace Ss.OfflineDb;

internal sealed record ProjectIdentity(string Path, string ProjectName, string ProjectVersion,
    bool CanScan, bool SupportsHmiScope, ProjectSourceDifference? SourceDifference);

internal sealed record ScopeBlock(string Plc, int DbNumber, string DbName, bool Optimized,
    string[] Folder, string? UnsupportedReason);

internal sealed record ScopeResponse(string ProjectName, string ProjectVersion, bool IsSubset,
    bool SupportsHmiScope, IEnumerable<ScopeBlock> Blocks);

internal sealed record ReviewError(string Error);

[JsonSourceGenerationOptions(PropertyNamingPolicy = JsonKnownNamingPolicy.SnakeCaseLower,
    DefaultIgnoreCondition = JsonIgnoreCondition.WhenWritingNull)]
[JsonSerializable(typeof(ProjectIdentity))]
[JsonSerializable(typeof(ProjectSourceDifference))]
[JsonSerializable(typeof(string[]))]
[JsonSerializable(typeof(ScopeResponse))]
[JsonSerializable(typeof(Snapshot.ReviewRequest))]
[JsonSerializable(typeof(ReviewError))]
internal partial class CommandJson : JsonSerializerContext;
