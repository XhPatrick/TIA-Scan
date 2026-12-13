using System.Xml.Linq;
using static Ss.OfflineDb.NativeIndex;

namespace Ss.OfflineDb;

internal static partial class NativeProject
{
    private sealed partial class InterfaceReader
    {
        private readonly string optimizedV18Family = optimized && projectVersion == V18.Version ? Text(index.Read(cpu), 64, 38) : "";

        private bool optimizedEt200V18 => optimizedV18Family == "ET200SP.CPU";

        private bool optimizedS71500V18 => optimizedV18Family == "S71500.CPU";

        private static readonly Dictionary<string, (string Name, string Class)> V18Communication = new(StringComparer.Ordinal)
        {
            ["_BIVE:TCON_QDN_SEC/1.0.3/3c067667-287e-4855-94b3-3549c8700ec3"] = ("TCON_QDN_SEC", "UDT"),
            ["_BIVE:TCON_QDN/1.0.4/2337fb98-b3af-4be6-ab84-be9ba0ccff4d"] = ("TCON_QDN", "UDT"),
            ["_BIVE:TCON_IP_V4_SEC/1.0.3/0ba99e88-68a2-4726-973b-b94f35918dd1"] = ("TCON_IP_V4_SEC", "UDT"),
            ["_BIVE:TSENDC/3.2.3/4bd2bd2f-d4ec-4014-a708-825610370549"] = ("TSEND_C", "FB"),
            ["_BIVE:T__CON/4.0.3/882fcf07-3dde-4b7d-b067-5b5dc9898641"] = ("T__CON", "FB"),
            ["_BIVE:T_DIAG/1.2.0/a47df020-3a0c-4aea-aa96-828b7a9c2564"] = ("T_DIAG", "FB"),
            ["_BIVE:TDiag_Status/1.0.2/9db0746e-8652-44c5-bbaf-cce052bdb430"] = ("TDiag_Status", "UDT"),
            ["_BIVE:T_DISCON/2.1.11/89532ded-04e8-41c9-ac0e-0ed50a5c06db"] = ("T_DISCON", "FB"),
            ["_BIVE:T__SEND/4.0.1/54124aa6-3b0b-4635-a073-60379296182c"] = ("T__SEND", "FB"),
            ["_BIVE:T_RESET/1.2.0/2af624d6-8611-4585-80d8-1b39f5268c14"] = ("T_RESET", "FB"),
            ["_BIVE:VAREF/1.0.3/b7b28c82-193b-41e2-ad50-cc7ae9fc9320"] = ("VAREF", "UDT"),
            ["_BIVE:T__RCV/4.0.1/1d235d5b-5a99-4c32-bbb2-c1351e731786"] = ("TRCV", "FB")
        };

        private const string RampFunctionRegistration = "_BIVE:RampFunction_FB_1135_S71200/1.0.3/78a5a57b-c805-48b3-b7a3-20e2ce47235a";
        private const string RampFunction1500 = "_BIVE:RampFunction_FB_1135_S71500/1.0.3/78a5a57b-c805-48b3-b7a3-20e2ce47235a";

        private XElement LoadRampFunction(ObjectId block, ObjectId instance, ObjectId fb, ObjectId library, XElement? values)
        {
            var program = index.Read(fb);
            var programLinks = Relations(program, 128);
            var source = index.Read(library);
            var uses = Relations(source, 76);
            if (Text(program, 72, 30) != "RampFunction" || Text(program, 72, 40) != "FB.TO.PID.AuxFct.RampFunction"
                || Text(program, 104, 38) != TypeName(Text(source, 44, 6)) || U32(Segment(program, 104), 33) != 1135
                || One(programLinks, Target) != cpu || One(programLinks, 0x22260c) != library
                || !Relations(program, 132).Contains((0x22048u, block))
                || One(Relations(source, 72), 0x1200c).Type != 0x221608
                || !uses.Contains((0x22260bu, fb)) || !uses.Contains((0x222610u, instance)))
                throw new InvalidDataException($"RampFunction 实例 {instance} 与所属 PLC 或库声明不符。");

            if (s71500V17 && ((source[26], source[27], program[26], program[27]) != (9, 5, 0x17, 5)
                || One(programLinks, Owner) != cpu
                || uses.Where(r => r.Kind == UsedParts && r.Id != default).Select(r => r.Id).ToArray() is not [{ Type: Interface } cycleTime]
                || Text(index.Read(cycleTime), 44, 6) != "_BIVE:AuxFct_CycleTime/1.0.1/81bbd5d3-c7bc-4600-a0a4-51aecc8f4332"))
                throw new InvalidDataException($"RampFunction 实例 {instance} 的周期参数与库版本不符。");
            var root = TechnologyInterface(library, source, sections: true);
            if (values == null) return root;
            var presets = root.Elements("Member").Where(section => (string?)section.Attribute("Name") == "Static")
                .Elements("Member").Where(member => (string?)member.Attribute("RID") == "0x02000008")
                .Select(member => Required(member, "ID")).ToHashSet(StringComparer.Ordinal);
            foreach (var value in values.Elements())
            {
                if (value.Name != values.Name.Namespace + "V" || value.HasElements
                    || value.Attributes().Count() != (value.Attribute("h") == null ? 2 : 3)
                    || value.Attribute("h") is { Value: not "1" }
                    || !presets.Remove(Required(value, "p"))
                    || !float.TryParse((string?)value.Attribute("v"), System.Globalization.NumberStyles.Float,
                        System.Globalization.CultureInfo.InvariantCulture, out _))
                    throw new InvalidDataException($"RampFunction 实例 {instance} 的初值未对应到唯一的静态 Real 成员。");
            }
            return root;
        }
    }
}
