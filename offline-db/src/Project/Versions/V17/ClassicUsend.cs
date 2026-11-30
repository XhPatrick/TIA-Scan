using System.Xml.Linq;
using static Ss.OfflineDb.NativeIndex;

namespace Ss.OfflineDb;

internal static partial class NativeProject
{
    private sealed partial class InterfaceReader
    {
        private const string ClassicUsend = "_BIVE:USEND_CLASSIC/1.2.1/c63aec57-0228-4b14-a38b-09cf681b0cfd";

        private XElement ReadClassicUsend(ObjectId db, ObjectId instance, ObjectId fb, ObjectId target, byte[] declaration)
        {
            var program = index.Read(fb);
            var links = Relations(program, 128);
            var uses = Relations(declaration, 76);
            if (Text(program, 72, 30) != "USEND_SFB" || Text(program, 72, 40) != "SFB"
                || Text(program, 104, 38) != "USEND_CLASSIC" || U32(Segment(program, 104), 33) != 8
                || One(links, Target) != cpu || One(links, Owner) != cpu || One(links, 0x22260c) != target
                || One(Relations(declaration, 72), 0x1200c).Type != 0x221608
                || !uses.Contains((0x22260bu, fb)) || !uses.Contains((0x222610u, instance)))
                throw new InvalidDataException($"USEND 实例 {instance} 与本 PLC 的 SFB8 或库接口不一致。");

            var block = index.Read(db);
            var dbLinks = Relations(block, 132);
            var binary = One(dbLinks, 0x2204e);
            if (binary.Type != 0x22100b) throw new NotSupportedException("USEND 实例缺少经典 DB 的编译记录。");
            var compiled = index.Read(binary);
            var owners = Relations(compiled, 68);
            var data = Segment(compiled, 48);
            // The compiled MC7 DB contains its data length followed by the SFB8
            // interface descriptor. Each pair is a storage type and a section.
            ReadOnlySpan<byte> descriptor = [
                0x0b, 8, 0, 22, 0, 0, 0,
                1, 1, 4, 1, 6, 1, 1, 2, 1, 2, 4, 2,
                0x16, 3, 0x16, 3, 0x16, 3, 0x16, 3, 4, 4, 0x20];
            if (One(owners, 0x2204b) != db || One(owners, Target) != cpu
                || One(owners, 0x1200c) != One(dbLinks, 0x1200c) || data.Length != 204
                || System.Buffers.Binary.BinaryPrimitives.ReadUInt16LittleEndian(data[46..]) != U32(Segment(block, 108), 33)
                || U32(data, 54) != 54 || U32(data, 58) != descriptor.Length
                || !data[^descriptor.Length..].SequenceEqual(descriptor))
                throw new InvalidDataException($"USEND 实例 {instance} 的 MC7 描述与库接口不符。");

            systemTypes[target] = "USEND_CLASSIC";
            var root = Load(target, compactSystemFb: true);
            var fields = root.Elements("Member").Elements("Member").ToArray();
            var signature = fields.Select(f => (Required(f.Parent!, "Name"), Required(f, "Name"), Required(f, "Type"), (int?)f.Attribute("StdO")));
            if ((string?)root.Element("Offsets")?.Attribute("CRC") != "0x562BCF4A" || !signature.SequenceEqual([
                ("Input","REQ","Bool",0), ("Input","ID","Word",16), ("Input","R_ID","DWord",32),
                ("Output","DONE","Bool",64), ("Output","ERROR","Bool",65), ("Output","STATUS","Word",80),
                ("InOut","SD_1","Any",96), ("InOut","SD_2","Any",176), ("InOut","SD_3","Any",256),
                ("InOut","SD_4","Any",336), ("Static","INDEX","Word",416)]))
                throw new InvalidDataException("USEND 库成员或偏移与 MC7 编译布局不符。");
            foreach (var descriptorField in fields.Where(f => Required(f, "Type") == "Any"))
                descriptorField.SetAttributeValue("ClassicFormal", true);
            return root;
        }
    }
}
