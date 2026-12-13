using System.Text.Json;

namespace Ss.OfflineDb;

internal static class DesktopProjectCommands
{
    internal static ProjectEntry ForSelection(string path, string[] options)
    {
        var entry = OfflineProject.Identify(path);
        if (options.Length == 0) return entry;
        if (options is not ["--confirmed-source", var json] || entry.Version == ClassicReader.Version)
            throw new ArgumentException("工程来源参数无效。");
        var source = JsonSerializer.Deserialize(json, CommandJson.Default.ProjectSourceDifference)
            ?? throw new InvalidDataException("请先核对工程名。");
        return entry with { ConfirmedSource = source };
    }

    internal static bool TryRun(string[] args)
    {
        switch (args)
        {
            case ["identify-project", var input]:
                var entry = OfflineProject.Identify(input, desktop: true);
                bool native = entry.Version != ClassicReader.Version;
                bool supported = !native || NativeProject.CanScanDesktop(entry.Version);
                var difference = native && supported ? NativeProject.InspectSource(entry) : null;
                var identity = new ProjectIdentity(entry.Path, entry.Name, entry.Version,
                    supported, entry.Version == V21.Version, difference);
                Console.WriteLine(JsonSerializer.Serialize(identity, CommandJson.Default.ProjectIdentity));
                return true;
            case ["project-plcs", var project, .. var options]:
                var controllers = OfflineProject.Controllers(ForSelection(project, options));
                Console.WriteLine(JsonSerializer.Serialize(controllers, CommandJson.Default.StringArray));
                return true;
            default:
                return false;
        }
    }
}
