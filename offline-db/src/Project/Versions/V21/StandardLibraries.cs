using System.Xml.Linq;
using static Ss.OfflineDb.NativeIndex;

namespace Ss.OfflineDb;

internal static partial class NativeProject
{
    private sealed partial class InterfaceReader
    {
        // Compiled standard layouts and volatile-only FB layouts in the V21 S7-1500 library.
        // Each declaration must also link back to its consumer; the name alone is ambiguous.
        private static readonly Dictionary<string, (string Name, int Bits, bool Volatile, string Crc)> V21StandardLibraries = new(StringComparer.Ordinal)
        {
            ["_BIVE:TCON_IP_v4/1.0.10/b9e06085-deb7-4f58-8aef-dba917eece22"] = ("TCON_IP_v4", 112, false, "0xEFA819C3"),
            ["_BIVE:IP_V4/1.0.5/f15b07cd-322f-410d-b967-3a660fa81f60"] = ("IP_V4", 32, false, "0xD94246F4"),
            ["_BIVE:TADDR_Param/1.0.4/7775ce31-475e-4def-b6f5-fc0f2841afed"] = ("TADDR_Param", 64, false, "0xE4B1D96A"),
            ["_BIVE:TSENDC/3.2.4/4bd2bd2f-d4ec-4014-a708-825610370549"] = ("TSEND_C", 1120, true, "0xFEC89D82"),
            ["_BIVE:TRCVC/3.2.4/108aaffe-e1c5-4a43-bec1-3a31f5e599fd"] = ("TRCV_C", 1248, true, "0x007DC56D"),
            ["_BIVE:T__CON/4.0.4/882fcf07-3dde-4b7d-b067-5b5dc9898641"] = ("T__CON", 96, true, "0x303C2959"),
            ["_BIVE:T__SEND/4.0.2/54124aa6-3b0b-4635-a073-60379296182c"] = ("T__SEND", 128, true, "0x9E5573BA"),
            ["_BIVE:T__RCV/4.0.2/1d235d5b-5a99-4c32-bbb2-c1351e731786"] = ("T__RCV", 176, true, "0xC2CF1ED2"),
            ["_BIVE:T_DISCON/2.1.12/89532ded-04e8-41c9-ac0e-0ed50a5c06db"] = ("T_DISCON", 80, true, "0xF9BC2FAF"),
            ["_BIVE:T_DIAG/1.2.1/a47df020-3a0c-4aea-aa96-828b7a9c2564"] = ("T_DIAG", 96, true, "0x303C2959"),
            ["_BIVE:T_RESET/1.2.1/2af624d6-8611-4585-80d8-1b39f5268c14"] = ("T_RESET", 96, true, "0x2B342BED"),
            ["_BIVE:VAREF/1.0.4/b7b28c82-193b-41e2-ad50-cc7ae9fc9320"] = ("VAREF", 128, false, "0xC562D0DE"),
            ["_BIVE:TDiag_Status/1.0.3/9db0746e-8652-44c5-bbaf-cce052bdb430"] = ("TDiag_Status", 128, false, "0x37AB6C12"),
            ["_BIVE:RDREC/1.0.4/8c8eef40-7169-43b8-a385-69cbf8c82dce"] = ("RDREC", 160, true, "0x953CFCF8"),
            ["_BIVE:WRREC/1.1.3/bc169451-58cd-44a3-855b-3f78cc0623c8"] = ("WRREC", 144, true, "0xC48C995F"),
            ["_BIVE:IEC_COUNTER/1.0.2/79cc5f9a-540b-4051-95e8-c97eee64879f"] = ("IEC_COUNTER", 48, false, "0x707F06AA"),
            ["_BIVE:IM0_Data/1.0.2/81aea72a-3d59-11e3-b9d7-09256188709b"] = ("IM0_Data", 464, false, "0xC36B71C2"),
            ["_BIVE:IM0_Version/1.0.2/0fee6d5a-3d59-11e3-ac0a-77246188709b"] = ("IM0_Version", 32, false, "0x4BD46209"),
            ["_BIVE:GET_IM_DATA_FB_801_S71500/1.2.11/13295478-9aea-11e3-a56f-64186288709b"] = ("Get_IM_Data", 7008, true, "0xCE7B15C3"),
            ["_BIVE:GETMULTIATTR_FB_65510_S71500/1.1.5/4fbe92e5-1be7-499e-a19f-595eb0da2b68"] = ("GETMULTIATTR_FB_65510_S71500", 96, true, "0x5A996D8D"),
            ["_BIVE:GETATTR/1.1.5/26134f1e-8add-4ae7-a2b3-8128ee36d711"] = ("GETATTR", 176, true, "0xB8840195"),
            ["_BIVE:GetSMCinfo_FB_808_S71500/1.0.2/c4f7c9ef-a8c9-45ad-8a06-ec2bc6b41256"] = ("GetSMCinfo", 496, true, "0x89AEF352"),
        };

        private bool IsV21StandardLibrary(ObjectId consumer, byte[] record, string label, string name, string? blockClass)
        {
            if (!standardV21S71500 || !V21StandardLibraries.TryGetValue(label, out var layout)
                || blockClass != (layout.Volatile ? "FB" : "UDT")
                || !(name == layout.Name || layout.Name == "RDREC" && name == "8C8EEF40-7169-43B8-A385-69CBF8C82DCE"))
                return false;
            var owners = Relations(record, 72);
            if (!owners.Any(r => r.Kind == 0x1200c && r.Id.Type == 0x221608)
                || !Relations(record, 76).Contains((0x222610u, consumer)))
                return false;
            var offsets = Payload(record, true)?.Element("Offsets");
            return (string?)offsets?.Attribute("CRC") == layout.Crc
                && (int?)offsets?.Attribute(layout.Volatile ? "volSize" : "stdSize") == layout.Bits
                && (!layout.Volatile || offsets!.Attribute("stdSize") == null);
        }

        // An inline input structure has a separate TypeInfo table within its FB.
        // The parent operand carries the owning FB number and the child table number.
        private void BindV21InlineHardwareInputs(ObjectId key, ObjectId owner, XElement root)
        {
            var input = root.Elements("Member").SingleOrDefault(m => (string?)m.Attribute("Name") == "Input");
            if ((long?)input?.Attribute("StdO") is not long section || section < 0) return;
            foreach (var group in input.Elements("Member").Where(m => (string?)m.Attribute("Type") == "Struct"))
            {
                var fields = group.Elements("Member").Where(m => (string?)m.Attribute("Type") == "HW_ANY"
                    && (string?)m.Attribute("RID") == "0x02000090" && m.Attribute("AtMemberID") == null).ToArray();
                if (fields.Length == 0 || group.Attribute("AtMemberID") != null || (uint?)group.Attribute("LID") is not uint lid
                    || (string?)group.Attribute("RID") is not { Length: 10 } rid || !rid.StartsWith("0x93", StringComparison.Ordinal)
                    || !rid.EndsWith("0000", StringComparison.Ordinal)
                    || !byte.TryParse(rid.AsSpan(4, 2), System.Globalization.NumberStyles.HexNumber, null, out byte subtype) || subtype == 0
                    || (long?)group.Attribute("StdO") is not long start || start < 0 || (section + start) % 8 != 0
                    || (long?)group.Element("Offsets")?.Attribute("stdSize") is not long size) continue;
                var fbNumber = U32(Segment(index.Read(owner), 104), 33);
                var parent = CompiledFbOperands(key, owner);
                if (fbNumber > ushort.MaxValue || !parent.TryGetValue(Required(group, "Name"), out var entry)
                    || entry.Type != (0x93000000u | (uint)subtype << 16 | fbNumber)
                    || entry.Lid != lid || entry.Byte != (section + start) / 8) continue;
                var children = CompiledFbOperands(key, owner, subtype);
                foreach (var field in fields)
                    if ((long?)field.Attribute("StdO") is long bit && bit >= 0 && bit % 8 == 0 && bit <= size - 16
                        && children.TryGetValue(Required(field, "Name"), out var child)
                        && child.Lid == (uint?)field.Attribute("LID") && child.Type == 0x02000090 && child.Byte == bit / 8)
                        field.SetAttributeValue("StoredHardwareWord", true);
            }
        }
    }
}
