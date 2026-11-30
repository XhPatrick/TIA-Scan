using System.Xml.Linq;
using static Ss.OfflineDb.NativeIndex;

namespace Ss.OfflineDb;

internal static partial class NativeProject
{
    private sealed partial class InterfaceReader
    {
        private const string V21ModbusClient = "_BIVE:MB_CLIENT_FB_1084_S71500/4.1.15/9ca4e87a-e4ac-40dd-90d2-99fec5e6de6c";
        private readonly record struct DiagnosticType(string External, string Operand, string Rid, string Class, string? Program, string Crc);
        private static readonly Dictionary<string, DiagnosticType> V21Diagnostics = new(StringComparer.Ordinal)
        {
            ["_BIVE:FB_806_S71500/1.3.4/dab43ef8-e544-4dd0-ba99-0108c2526583"] = new("Get_Name", "Get_Name", "0x02050326", "FB", "Get_Name", "0xB98E9664"),
            ["_BIVE:GetChecksum_FB_807_S71500/1.0.12/bf497715-4763-4407-bfe8-db293bb1c7f1"] = new("GetChecksum", "GetChecksum", "0x02050327", "FB", "GetChecksum", "0x1CE2BA1D"),
            ["_BIVE:GetSMCinfo_FB_808_S71500/1.0.2/c4f7c9ef-a8c9-45ad-8a06-ec2bc6b41256"] = new("GetSMCinfo", "GetSMCinfo", "0x02050328", "FB", "GetSMCinfo", "0x89AEF352"),
            ["_BIVE:GET_IM_DATA_FB_801_S71500/1.2.11/13295478-9aea-11e3-a56f-64186288709b"] = new("Get_IM_Data", "Get_IM_Data", "0x02050321", "FB", "GET_IM_DATA", "0xCE7B15C3"),
            ["_BIVE:GETATTR/1.1.5/26134f1e-8add-4ae7-a2b3-8128ee36d711"] = new("GETATTR", "GETATTR", "0x0203FFDC", "SFB", "GETATTR_SFB", "0xB8840195"),
            ["_BIVE:GETMULTIATTR_FB_65510_S71500/1.1.5/4fbe92e5-1be7-499e-a19f-595eb0da2b68"] = new("GETMULTIATTR_FB_65510_S71500", "GETMULTIATTR", "0x0203FFE6", "SFB", "GETMULTIATTR_SFB", "0x5A996D8D"),
            ["_BIVE:RDREC/1.0.4/8c8eef40-7169-43b8-a385-69cbf8c82dce"] = new("8C8EEF40-7169-43B8-A385-69CBF8C82DCE", "RDREC", "0x02030034", "SFB", "RDREC_SFB", "0x953CFCF8"),
            ["_BIVE:GEOADDR/1.0.3/88228fa0-6cf6-4169-9875-fd3a23c4eb23"] = new("GEOADDR", "GEOADDR", "0x02000105", "SDT", "GEOADDR", "0x7D291EED"),
            ["_BIVE:DIS/1.0.3/58ed7916-0f36-4f15-885d-0c5d2fd741ef"] = new("DIS", "DIS", "0x02000106", "SDT", "DIS", "0xD4184D69"),
            ["_BIVE:DNN/1.0.3/9293605f-b276-4007-9f99-77d5b69dc642"] = new("DNN", "DNN", "0x02000108", "SDT", "DNN", "0x4D8BF03E"),
            ["_BIVE:AssocValue_0/1.0.5/ad7a868a-84f2-4c21-90ae-2d1e6a2b1a45"] = new("AssocValue_0", "AssocValue_0", "0x02000113", "SDT", "AssocValue_0", "0x0DCFBA70"),
            ["_BIVE:Program_Alarm/1.0.10/9428800d-ffd6-4a3f-88f0-00d65c564f0c"] = new("9428800D-FFD6-4A3F-88F0-00D65C564F0C", "Program_Alarm", "0x020502BC", "FB", "Program_Alarm", "0xB89E8677"),
            ["_BIVE:Event_ID/1.0.2/c7a9b5d8-6b91-4979-a9e7-27eb8f5008e1"] = new("Event_ID", "Event_ID", "0x02000110", "SDT", "Event_ID", "0x8275DEB9"),
            ["_BIVE:ALARM_BASE/1.0.4/2c70d989-7282-4768-b229-c3a97412905e"] = new("ALARM_BASE", "ALARM_BASE", "0x0204021C", "FB", null, "0x40A61C1D"),
        };

        private bool BindV21Diagnostic(ObjectId consumer, ObjectId target, byte[] record, string label, string name, XElement external)
        {
            if (!optimizedV21S71500 || !V21Diagnostics.TryGetValue(label, out var type)) return false;
            if (!(name == type.External || type.Operand == "RDREC" && name == "RDREC")) return false;
            var refs = Relations(record, 76);
            bool data = type.Class == "SDT";
            if ((string?)external.Attribute("BlockClass") != (data ? "UDT" : "FB")
                || One(Relations(record, 72), 0x1200c).Type != 0x221608 || !refs.Contains((0x222610u, consumer))
                || (string?)Payload(record, true)?.Element("Offsets")?.Attribute("CRC") != type.Crc)
                throw new InvalidDataException($"诊断类型 {name} 的接口类别、校验码或反向引用不符。");
            if (type.Program != null)
            {
                int fields = data ? 100 : 104, relations = data ? 120 : 128;
                var programs = refs.Where(r => r.Kind == 0x22260b && r.Id.Type == (data ? 0x221004u : 0x221001u))
                    .Select(r => index.Read(r.Id)).Where(p => Relations(p, relations).Contains((Target, cpu))
                        && Text(p, data ? 76 : 72, 30) == type.Program).ToArray();
                if (programs is not [var program] || Text(program, data ? 76 : 72, data ? 34 : 40) != type.Class
                    || Text(program, fields, 38) != TypeName(label) || U32(Segment(program, fields), 33) != Convert.ToUInt32(type.Rid[6..], 16)
                    || One(Relations(program, relations), Owner) != cpu || One(Relations(program, relations), 0x22260c) != target)
                    throw new InvalidDataException($"诊断类型 {name} 与当前 PLC 的注册程序不一致。");
            }
            // The internal ALARM_BASE has no CPU-local program object.
            else if (type.Operand != "ALARM_BASE" || !systemTypes.ContainsKey(consumer)
                || Text(index.Read(consumer), 44, 6) != "_BIVE:Program_Alarm/1.0.10/9428800d-ffd6-4a3f-88f0-00d65c564f0c")
                throw new InvalidDataException($"诊断类型 {name} 的引用来源不符。");
            if (type.Operand == "RDREC") external.SetAttributeValue("Name", type.Operand);
            return BindLibraryAlias(external, target, Required(external, "Name"), type.Operand, type.Rid);
        }

        // The editor omits implementation instances and optional pins counted in
        // each section's Hidden total. Check their identities before pruning.
        private static void SelectVisibleDiagnosticMembers(XElement root, string library)
        {
            foreach (var section in root.Elements("Member").Where(s => (int?)s.Attribute("Hidden") > 0))
            {
                var fields = section.Elements("Member").ToArray();
                string[] expected = (library, Required(section, "Name")) switch
                {
                    ("GetChecksum", "Input") => ["Range", "Subrange"],
                    ("GetChecksum", "Static") => ["GMA"],
                    ("Get_Name", "Static") => ["GETATTR_Instance"],
                    ("GetSMCinfo", "Static") => ["GA1", "GA2"],
                    _ => throw new NotSupportedException($"尚未核验诊断库 {library} 的隐藏分区。")
                };
                var hidden = fields.Where(f => (string?)f.Attribute("MFlags") is "0" or "16").ToArray();
                if (hidden.Length != (int?)section.Attribute("Hidden") || fields.Length != (int?)section.Attribute("n")
                    || !hidden.Select(f => Required(f, "Name")).SequenceEqual(expected))
                    throw new InvalidDataException($"诊断库 {library} 的隐藏字段和分区计数不一致。");
                foreach (var field in hidden) field.Remove();
                section.SetAttributeValue("n", fields.Length - hidden.Length);
            }
        }
    }
}
