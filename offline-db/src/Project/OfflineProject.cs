namespace Ss.OfflineDb;

internal sealed record ProjectBlock(string Plc, int Number, string Name, bool Optimized,
    IEnumerable<DbMember> Members, string? NameSource = null, string? Warning = null, string? LayoutNote = null);

internal static class OfflineProject
{
    internal static ProjectEntry Identify(string input, bool desktop = false)
    {
        if (ClassicReader.EntryPath(input) is { } classic) return ClassicProjectFiles.Identify(classic);
        return desktop ? NativeProject.IdentifyForDesktop(input) : NativeProject.Identify(input);
    }

    internal static string[] Controllers(ProjectEntry entry) => entry.Version == ClassicReader.Version
        ? ClassicProjectFiles.ListProgramNames(entry.Path)
        : NativeProject.ControllerNames(entry);

    internal static IEnumerable<ScopeBlock> Inventory(ProjectEntry entry) => entry.Version == ClassicReader.Version
        ? ClassicReader.Read(entry, null, null, null).Select(b => new ScopeBlock(b.Plc, b.Number, b.Name, false, [], b.Warning))
        : NativeProject.Inventory(entry).Select(b => new ScopeBlock(b.Plc, b.Number, b.Name, b.Optimized,
            b.Folder, b.UnsupportedReason));

    internal static IEnumerable<ProjectBlock> Read(ProjectEntry entry, Filters filters, ProjectScope? scope, bool access)
    {
        var plc = scope?.Plc ?? filters.Plc;
        if (entry.Version == ClassicReader.Version) return ClassicReader.Read(entry, filters.Db, plc, scope);
        return NativeProject.Open(entry, filters.Db, plc, scope, access)
            .Select(b => new ProjectBlock(b.Plc, b.Number, b.Name, b.Optimized, DbDecoder.Read(b)));
    }
}
