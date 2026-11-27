using static Ss.OfflineDb.NativeIndex;

namespace Ss.OfflineDb;

internal static partial class NativeProject
{
    private sealed partial class InterfaceReader
    {
        private readonly bool classicS7300V15 = !optimized && projectVersion == V15.Version && Text(index.Read(cpu), 64, 38) == "S7300.CPU";

    }
}
