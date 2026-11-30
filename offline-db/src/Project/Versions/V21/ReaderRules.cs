using System.Xml.Linq;
using static Ss.OfflineDb.NativeIndex;

namespace Ss.OfflineDb;

internal static partial class NativeProject
{
    private sealed partial class InterfaceReader
    {
        private const string V21EdgeTrigger = "_BIVE:R_TRIG_1500/1.0.4/0878877c-7401-11e1-9706-a2f44724019b";
        private readonly bool optimizedV21 = optimized && projectVersion == V21.Version;
    }
}
