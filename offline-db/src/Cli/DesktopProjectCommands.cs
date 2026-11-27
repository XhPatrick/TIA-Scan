using System.Text.Json;

namespace Ss.OfflineDb;

internal static class DesktopProjectCommands
{
    internal static bool TryRun(string[] args)
    {
        switch (args)
        {
            case ["identify-project", var input]:
                var entry = OfflineProject.Identify(input, desktop: true);
                var identity = new ProjectIdentity(entry.Path, entry.Name, entry.Version,
                    entry.Version == ClassicReader.Version || NativeProject.CanScanDesktop(entry.Version), entry.Version == V21.Version);
                Console.WriteLine(JsonSerializer.Serialize(identity, CommandJson.Default.ProjectIdentity));
                return true;
            case ["project-plcs", var project]:
                var controllers = OfflineProject.Controllers(OfflineProject.Identify(project));
                Console.WriteLine(JsonSerializer.Serialize(controllers, CommandJson.Default.StringArray));
                return true;
            default:
                return false;
        }
    }
}
