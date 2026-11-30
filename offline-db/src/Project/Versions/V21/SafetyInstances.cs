using System.Xml.Linq;
using static Ss.OfflineDb.NativeIndex;

namespace Ss.OfflineDb;

internal static partial class NativeProject
{
    private sealed partial class InterfaceReader
    {
        private static bool IsV21SafetyInstance(string label) => IsV19SafetyLibrary(label) || IsSharedSafetyRuntime(label)
            || label == "_BIVE:F_CTRL1_12001500_FB_135_S71500/2.3.87/2663a1da-0f14-44a5-b4c2-667d83ce56a9";

        private static bool IsSharedSafetyRuntime(string label) => label is
            "_BIVE:F_CTRLD_12001500_FB_137_S71500/1.4.10/b81f17d7-d3af-4ff9-ba43-87865c0808e6"
            or "_BIVE:F_CTRL2_12001500_FB_136_S71500/1.4.22/35426667-37da-46f8-b61f-0db37b170e22"
            or "_BIVE:F_ETLI_12001500_FB_1214_S71500/2.0.23/48343f23-7092-40e3-9ce5-94a73faaa328"
            or "_BIVE:F_CTRLRT_12001500_FB_138_S71500/1.3.10/8e9ac5e8-72ef-49ae-8f7c-7583c6cae3c7";

        private bool BindOptimizedSafetyType(ObjectId consumer, ObjectId target, byte[] record, string label, XElement external)
        {
            if (!optimizedV21S71500 && !optimizedV20SafetyCpu && !(optimized && V19S71500)) return false;
            string name = Required(external, "Name");
            string? kind = (string?)external.Attribute("BlockClass");
            (string Operand, string Rid)? matched = V19S71500
                ? name is ("F_ACK_GL" or "FDBACK" or "F_FDBACK" or "ESTOP1" or "F_ESTOP1" or "F_MUT_P")
                    ? V19LibraryAlias(name, kind, label) : null
                : optimizedV20SafetyCpu ? V20SafetyAlias(name, kind, label) : (name, kind, label) switch
            {
                ("F_SYSINFO", "UDT", "_BIVE:F_SYSINFO/1.1.1/8ae3a0ea-81c5-4856-bca8-b7df61226898") => ("F_SYSINFO", "0x02080022"),
                ("F_ACK_GL", "FB", "_BIVE:F_ACK_GL_12001500_FB_219_S71500/1.3.16/670a766b-d8f5-41fc-acf6-e6e078ad92e7") => ("ACK_GL", "0x020500DB"),
                ("FDBACK" or "F_FDBACK", "FB", "_BIVE:F_FDBACK_12001500_FB_216_S71500/1.5.15/3be61f26-059d-4c53-836b-ec7e5e25945f") => ("FDBACK", "0x020500D8"),
                ("ESTOP1" or "F_ESTOP1", "FB", "_BIVE:F_ESTOP1_12001500_FB_215_S71500/1.5.11/b462d525-15d4-4611-92c9-e378aae8e44e") => ("ESTOP1", "0x020500D7"),
                ("F_MUT_P", "FB", "_BIVE:F_MUT_P_12001500_FB_212_S71500/1.4.15/809af308-8506-4570-aeef-cf2b9dc5bdad") => ("MUT_P", "0x020500D4"),
                _ => null
            };
            if (matched is not { } type) return false;
            var back = Relations(record, 76);
            var owner = One(Relations(index.Read(consumer), 72), UsedByBlock);
            if (owner.Type != 0x221001) return false;
            var fb = index.Read(owner);
            var links = Relations(fb, 128);
            if (Text(fb, 72, 40) != (kind == "FB" ? "FB.Safety" : "FB")) return false;
            if (One(links, Target) != cpu || One(links, CurrentInterface) != consumer || !back.Contains((0x222610u, consumer)))
                throw new InvalidDataException($"安全类型 {name} 未双向绑定当前 PLC 的接口 {consumer}。");
            if (kind == "FB")
            {
                var bound = back.Where(r => r.Kind == 0x22260b && r.Id.Type == 0x221001).Select(r => index.Read(r.Id))
                    .Where(p => Relations(p, 128).Contains((Target, cpu))).ToArray();
                if (bound is not [var program] || Text(program, 72, 40) != "FB.Safety"
                    || Text(program, 104, 38) != TypeName(label) || One(Relations(program, 128), 0x22260c) != target)
                    throw new InvalidDataException($"安全类型 {name} 未绑定当前 PLC 的库 FB。");
            }
            return BindLibraryAlias(external, target, name, type.Operand, type.Rid);
        }
    }
}
