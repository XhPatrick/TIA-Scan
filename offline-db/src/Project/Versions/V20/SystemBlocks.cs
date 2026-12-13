using System.Xml.Linq;
using static Ss.OfflineDb.NativeIndex;

namespace Ss.OfflineDb;

internal static partial class NativeProject
{
    private sealed partial class InterfaceReader
    {
        private const string G2MbDataArea = "_BIVE:MB_DataArea/1.0.4/b8435902-3f2a-4dc8-9ac7-66c753d7f9d1";

        private sealed record V20SystemBlock(string Family, byte Revision, string Fb, uint Number, string Library, int Slots, int Bits, string Kind = "FB");

        private static readonly Dictionary<string, V20SystemBlock> V20SystemBlocks = new(StringComparer.Ordinal)
        {
            ["_BIVE:MB_CLIENT_FB_1084_S71200G2/6.0.56/ca714ae2-9a84-4809-80bb-a01a13c98e7f"] = new("S71200G2.CPU", 3, "MB_CLIENT", 1084, "MB_CLIENT", 28, 2016),
            ["_BIVE:MBSERVER_S71200G2/5.3.18/c0b1504b-5925-4c6d-90e1-81e118ed6fb1"] = new("S71200G2.CPU", 3, "MB_SERVER", 1085, "MBSERVER", 24, 4048),
            ["_BIVE:TSENDC_S71200G2/3.2.4/4bd2bd2f-d4ec-4014-a708-825610370549"] = new("S71200G2.CPU", 3, "TSEND_C", 1030, "TSENDC", 13, 1120),
            ["_BIVE:TSEND_C/3.2.4/4bd2bd2f-d4ec-4014-a708-825610370549"] = new("S71200.CPU", 2, "TSEND_C", 1030, "TSEND_C", 13, 1056),
            ["_BIVE:TRCV_C/3.2.4/108aaffe-e1c5-4a43-bec1-3a31f5e599fd"] = new("S71200.CPU", 2, "TRCV_C", 1031, "TRCV_C", 13, 1184),
            ["_BIVE:Modbus_Comm_Load_FB_640_S71200/5.0.5/0afac2ce-ec4d-4b51-8da0-4de8643b2cb1"] = new("S71200.CPU", 8, "Modbus_Comm_Load", 640, "Modbus_Comm_Load", 15, 4064),
            ["_BIVE:Modbus_Master_FB_641_S71200/5.1.5/6e661051-c5e1-443f-a052-2bbab95edc6d"] = new("S71200.CPU", 8, "Modbus_Master", 641, "Modbus_Master", 24, 2384),
            ["_BIVE:SinaSpeed_FB_301_S71500/1.0.4/6061e352-8d0f-4d7f-8591-3a338d806c23"] = new("S71500.CPU", 5, "SinaSpeed", 301, "SinaSpeed", 0, 320),
            ["_BIVE:SinaSpeed_FB_301_S71200/1.0.4/6061e352-8d0f-4d7f-8591-3a338d806c23"] = new("S71200.CPU", 4, "SinaSpeed", 301, "SinaSpeed", 0, 288),
            ["_BIVE:CTRL_PWM/1.0.2/74eae8ef-34fe-4554-bc61-43827c238bc3"] = new("S71200.CPU", 3, "CTRL_PWM_SFB", 122, "CTRL_PWM", 0, 80, "SFB")
        };

        private static string? V20SocketVersion(string name, string label) => (name, label) switch
        {
            ("T_CON", "_BIVE:T_CON/4.0.4/882fcf07-3dde-4b7d-b067-5b5dc9898641") => "4.0.4",
            ("T_SEND", "_BIVE:T_SEND/4.0.2/54124aa6-3b0b-4635-a073-60379296182c") => "4.0.2",
            ("T_RCV", "_BIVE:T_RCV/4.0.2/1d235d5b-5a99-4c32-bbb2-c1351e731786") => "4.0.2",
            _ => null
        };

        private XElement ReadV20SystemBlock(ObjectId db, ObjectId instance, ObjectId target, byte[] source,
            ObjectId fb, V20SystemBlock spec)
        {
            if (Text(index.Read(cpu), 64, 38) != spec.Family || optimized == (spec.Library == "Modbus_Master")
                || source[27] != spec.Revision || !SystemRegistrations(instance, source).Contains(fb))
                throw new InvalidDataException($"系统库 {target} 的型号、修订或反向引用与实例 {instance} 不符。");
            var program = index.Read(fb);
            var links = Relations(program, 128);
            if ((program[26], program[27]) != (0x17, spec.Revision) || Text(program, 72, 40) != spec.Kind
                || Text(program, 72, 30) != spec.Fb || U32(Segment(program, 104), 33) != spec.Number
                || Text(program, 104, 38) != TypeName(Text(source, 44, 6))
                || One(links, Target) != cpu || One(links, Owner) != cpu || One(links, 0x22260c) != target
                || One(links, 0x1200c) != One(Relations(index.Read(db), 132), 0x1200c)
                || !Relations(program, 132).Contains((0x22048u, db)))
                throw new InvalidDataException($"系统块 {fb} 与当前 PLC、实例 DB 或库注册不符。");
            systemTypes[target] = spec.Library;
            if (spec.Library is "Modbus_Comm_Load" or "Modbus_Master") v20SerialDeclarations.Add(target);
            return Load(target);
        }

        private ObjectId[] V20BlockSlots(byte[] source, XElement root, ObjectId[] slots, V20SystemBlock spec)
        {
            if (U32(source, 76) == 0) slots = ObjectVector(source, 160).ToArray();
            string[] sections = ["Input", "Output", "InOut", "Static", "Temp", "Constant"];
            if (slots.Length != spec.Slots || slots.Take(6).Any(o => o != default)
                || (int?)root.Element("Offsets")?.Attribute("volSize") != spec.Bits
                || !root.Elements("Member").Select(m => Required(m, "Name"))
                    .SequenceEqual(sections.Take(spec.Slots == 0 ? 5 : 6)))
                throw new InvalidDataException("系统库的引用向量或编译分区不符。");
            if (spec.Slots == 0)
            {
                var inputs = root.Elements("Member").First().Elements("Member").ToArray();
                var ids = inputs.Where(m => Required(m, "RID") is "0x02000095" or "0x02000099").ToArray();
                (string, string, int?)[] expected = spec.Library == "CTRL_PWM"
                    ? [("PWM", "0x02000099", 0)]
                    : [("HWIDSTW", "0x02000095", 96), ("HWIDZSW", "0x02000095", 112)];
                if ((spec.Library == "CTRL_PWM" ? operandTypes.GetValueOrDefault(0x99u) != "HW_PWM" : operandTypes.GetValueOrDefault(0x95u) != "HW_IO")
                    || !ids.Select(m => (Required(m, "Name"), Required(m, "RID"), (int?)m.Attribute("StdO"))).SequenceEqual(expected))
                    throw new InvalidDataException("驱动或脉冲输出的硬件标识与库版本不符。");
                foreach (var id in ids) id.SetAttributeValue("OptimizedHardwareId", true);
            }
            return slots;
        }

        private void CheckV20DriveArray(ObjectId key, byte[] source, XElement root, ObjectId[] slots)
        {
            // The entire standard portion of Static is an array of 33 records.
            // The communication offsets of the other statics do not belong to that array.
            var statics = RequiredSection(root, "Static");
            var input = RequiredSection(root, "Input");
            if ((source[26], source[27]) != (9, 8)
                || (int?)statics.Element("Offsets")?.Attribute("stdSize") != 33 * 112
                || statics.Elements("Member").Where(m => (string?)m.Attribute("RID") == "0x9B010000").ToArray() is not [var array]
                || (int?)array.Attribute("StdO") != 0 || (int?)array.Element("Offsets")?.Attribute("stdSize") != 112
                || !Relations(index.Read(slots[Slot(array, slots)]), 68).Contains((0x222610u, key))
                || !array.Elements("Member").Select(m => (Required(m, "RID"), (int?)m.Attribute("StdO"))).SequenceEqual([
                    ("0x02000004", 0), ("0x02000005", 16), ("0x02000004", 32), ("0x02000004", 48),
                    ("0x02000004", 64), ("0x02000005", 80), ("0x02000005", 96)])
                || input.Elements("Member").FirstOrDefault() is not { } port
                || (Required(port, "RID"), Required(port, "Type"), (int?)port.Attribute("StdO")) != ("0x020000AD", "PORT", 0)
                || (int?)input.Element("Offsets")?.Elements("o").FirstOrDefault()?.Attribute("o") != 0)
                throw new InvalidDataException($"接口 {key} 的驱动数组、串口或编译尺寸不符。");
            port.SetAttributeValue("OptimizedHardwareId", true);
        }
    }
}
