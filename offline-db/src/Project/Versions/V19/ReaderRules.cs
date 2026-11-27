using static Ss.OfflineDb.NativeIndex;

namespace Ss.OfflineDb;

internal static partial class NativeProject
{
    private sealed partial class InterfaceReader
    {
        private const string V19IecTimer = "_BIVE:IEC_TIMER/1.0.7/b68d17d6-3fcc-4468-818a-b36d847990bb";
        private const string V19EdgeTrigger = "_BIVE:R_TRIG_1500/1.0.3/0878877c-7401-11e1-9706-a2f44724019b";

        private readonly bool V19S71500 = projectVersion == V19.Version && Text(index.Read(cpu), 64, 38) == "S71500.CPU";
    }
}
