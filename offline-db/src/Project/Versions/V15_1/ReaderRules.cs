using System.Xml.Linq;
using static Ss.OfflineDb.NativeIndex;

namespace Ss.OfflineDb;

internal static partial class NativeProject
{
    private sealed partial class InterfaceReader
    {
        private readonly bool optimizedS71500V151 = optimized && projectVersion == V15_1.Version && Text(index.Read(cpu), 64, 38) == "S71500.CPU";

        private readonly bool optimizedS71200V151 = optimized && projectVersion == V15_1.Version && Text(index.Read(cpu), 64, 38) == "S71200.CPU";

        private bool HasV151TimerVectors(byte[] declaration, string label) =>
            optimizedS71500V151 && U32(declaration, 76) == 0 && (declaration[26], declaration[27]) == (0x20, 5)
            && label == "_BIVE:IEC_TIMER/1.0.6/b68d17d6-3fcc-4468-818a-b36d847990bb";
    }
}
