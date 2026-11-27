using System.Xml.Linq;
using static Ss.OfflineDb.NativeIndex;

namespace Ss.OfflineDb;

internal static partial class NativeProject
{
    private sealed partial class InterfaceReader
    {
        private const string V16IecTimer = "_BIVE:IEC_TIMER/1.0.6/b68d17d6-3fcc-4468-818a-b36d847990bb";

        private bool V16TimerHasUse(byte[] declaration, string label, ObjectId owner) =>
            s71500V16 && label == V16IecTimer && (declaration[26], declaration[27]) == (0x1f, 6)
            && U32(declaration, 76) == 0 && ObjectVector(declaration, 144).Contains(owner);

        private XElement? ReadV16Timer(ObjectId block, ObjectId key, ObjectId target, XElement? presets)
        {
            var declaration = index.Read(target);
            string label = Text(declaration, 44, 6);
            if (!V16TimerHasUse(declaration, label, key)) return null;
            var type = One(Relations(index.Read(block), 132), InstanceOfUdt);
            if (type.Type != 0x221004 || !ObjectVector(declaration, 152).Contains(type)
                || One(Relations(declaration, 72), 0x1200c).Type != 0x221608)
                throw new InvalidDataException($"定时器实例 {key} 与库类型不一致。");
            var registration = index.Read(type);
            var owners = Relations(registration, 120);
            if (One(owners, Target) != cpu || One(owners, 0x22260c) != target
                || !ObjectVector(registration, 252).Contains(block))
                throw new InvalidDataException($"定时器类型未指回当前 PLC 和 DB {block}。");

            if (presets != null)
            {
                var ids = Load(target).Elements("Member").Select(m => Required(m, "ID")).ToHashSet();
                if (presets.Elements().Any(v => v.Name != presets.Name.Namespace + "V" || v.HasElements
                    || v.Attribute("v") == null || !ids.Contains((string?)v.Attribute("p") ?? "")))
                    throw new InvalidDataException($"定时器实例 {key} 的初值与库声明不符。");
            }
            return ReadEarlyIec(target, label);
        }
    }
}
