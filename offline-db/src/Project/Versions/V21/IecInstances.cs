using System.Xml.Linq;
using static Ss.OfflineDb.NativeIndex;

namespace Ss.OfflineDb;

internal static partial class NativeProject
{
    private sealed partial class InterfaceReader
    {
        private XElement ReadV21IecInstance(ObjectId db, ObjectId instance, ObjectId type, ObjectId target)
        {
            var program = index.Read(type);
            var programLinks = Relations(program, 120);
            var native = index.Read(target);
            string name = Text(program, 100, 38);
            if (Text(index.Read(cpu), 64, 38) != "S71500.CPU" || Text(program, 76, 34) != "SDT"
                || One(programLinks, Target) != cpu || One(programLinks, 0x22260c) != target
                || One(programLinks, 0x1200c) != One(Relations(index.Read(db), 132), 0x1200c)
                || !Relations(program, 124).Contains((0x222017u, db))
                || One(Relations(native, 72), 0x1200c).Type != 0x221608)
                throw new InvalidDataException($"系统类型 {type} 与当前 PLC、实例 DB 或库接口不一致。");

            string label = Text(native, 44, 6);
            var uses = Relations(native, 76);
            if (name == "IEC_TIMER" && label == "_BIVE:IEC_TIMER/1.0.8/b68d17d6-3fcc-4468-818a-b36d847990bb"
                && (native[26], native[27]) == (0x21, 0x12) && U32(native, 76) == 0
                && ObjectVector(native, 152).Contains(instance) && ObjectVector(native, 160).Contains(type))
                return TimerInterface(Load(target));

            if (name == "IEC_COUNTER" && label == "_BIVE:IEC_COUNTER/1.0.2/79cc5f9a-540b-4051-95e8-c97eee64879f"
                && uses.Contains((0x222610u, instance)) && uses.Contains((0x22260bu, type)))
            {
                var declaration = Load(target);
                CheckCounterFields(declaration, "Int");
                return declaration;
            }
            throw new NotSupportedException($"系统类型实例 {instance} 的库版本、可见成员或反向引用尚未核验。");
        }
    }
}
