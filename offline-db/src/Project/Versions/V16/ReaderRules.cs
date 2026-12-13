using System.Xml.Linq;
using static Ss.OfflineDb.NativeIndex;

namespace Ss.OfflineDb;

internal static partial class NativeProject
{
    private sealed partial class InterfaceReader
    {
        private readonly bool optimizedS71200V16 = optimized && projectVersion == V16.Version && Text(index.Read(cpu), 64, 38) == "S71200.CPU";
        private readonly bool optimizedEt200V16 = optimized && projectVersion == V16.Version && Text(index.Read(cpu), 64, 38) == "ET200SP.CPU";

        private readonly bool s71500V16 = projectVersion == V16.Version && Text(index.Read(cpu), 64, 38) == "S71500.CPU";

        private bool StandardS71500V16 => s71500V16 && !optimized;

        private bool IsV16ReadRecord(string name, string label) =>
            StandardS71500V16 && name == "RDREC_SFB" && label == V19ReadRecord;

        private bool HasV16ReverseDeclaration(byte[] record) =>
            s71500V16 && (record[26], record[27]) == (0x1F, 6);

        private bool IsV16FiveSectionFb(ObjectId[] slots, string? flags) =>
            StandardS71500V16 && flags == "0x97" && slots is
                [{ Type: Part }, { Type: Part }, var emptyInOut, { Type: Part }, { Type: Part }] && emptyInOut == default;
    }
}
