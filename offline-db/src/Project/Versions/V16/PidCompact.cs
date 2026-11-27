using System.Xml.Linq;
using static Ss.OfflineDb.NativeIndex;

namespace Ss.OfflineDb;

internal static partial class NativeProject
{
    private sealed partial class InterfaceReader
    {
        private bool BindV16Pid(XElement external, ObjectId owner, ObjectId target, byte[] source, string label) =>
            s71500V16 && label == PidCompact1500 && (string?)external.Attribute("Name") == "PID_Compact"
            && (string?)external.Attribute("BlockClass") == "FB" && Relations(source, 76).Contains((0x222610u, owner))
            && BindLibraryAlias(external, target, "PID_Compact", "PID_Compact", "0x0205046A");

        private ObjectId? FindV16PidInterface(ObjectId consumer, XElement external)
        {
            if (!s71500V16 || (string?)external.Attribute("Name") != "PID_Compact"
                || (string?)external.Attribute("BlockClass") != "FB") return null;
            var matches = index.DeclarationsNamed("PID_Compact_1500").Where(candidate =>
            {
                var declaration = index.Read(candidate);
                return Text(declaration, 44, 6) == PidCompact1500
                    && Relations(declaration, 76).Contains((0x222610u, consumer));
            }).ToArray();
            return matches is [var target] ? target : throw new InvalidDataException("PID_Compact 未关联到唯一的实例接口。");
        }

        private XElement ReadV16PidInterface(ObjectId target, byte[] source, XElement external)
        {
            var registrations = Relations(source, 76).Where(r => r.Kind == 0x22260b && r.Id.Type == 0x221001)
                .Select(r => index.Read(r.Id)).Where(program => Relations(program, 128).Contains((Target, cpu))).ToArray();
            if (registrations is not [var fb] || Text(fb, 72, 30) != "PID_Compact"
                || Text(fb, 72, 40) != "FB.TO.PID.Compact.Compact_2.0" || U32(Segment(fb, 104), 33) != 1130
                || One(Relations(fb, 128), 0x22260c) != target)
                throw new InvalidDataException("PID_Compact 的注册 FB 与当前 PLC 或库声明不符。");
            var layout = Payload(source, true)?.Element("Offsets");
            var instances = external.Parent;
            if (layout?.Attribute("stdSize") != null || (int?)layout?.Attribute("volSize") is not > 0
                || (int?)layout.Attribute("retSize") is not >= 0
                || (int?)instances?.Attribute("MultiFBCount") == 1 &&
                    ((int?)instances.Attribute("MultiFBsVolatileSize") != (int?)layout.Attribute("volSize")
                    || (int?)instances.Attribute("MultiFBsRetainSize") != (int?)layout.Attribute("retSize")))
                throw new InvalidDataException("PID_Compact 的多重实例存储与编译声明不符。");
            var fields = TechnologyInterface(target, source, sections: true);
            fields.SetAttributeValue("SymbolicStorage", true);
            return fields;
        }
    }
}
