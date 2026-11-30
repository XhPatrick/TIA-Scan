using System.Xml.Linq;

namespace Ss.OfflineDb;

internal static partial class NativeProject
{
    private sealed partial class InterfaceReader
    {
        private bool TryBindLibraryAlias(XElement external, string label, ObjectId target, string name)
        {
            string? kind = (string?)external.Attribute("BlockClass");
            (string Operand, string Rid)? alias = (name, kind, label) switch
            {
                ("GEOADDR", "UDT", "_BIVE:GEOADDR/1.0.2/88228fa0-6cf6-4169-9875-fd3a23c4eb23") => ("GEOADDR", "0x02000105"),
                ("GETATTR", "FB", "_BIVE:GETATTR/1.1.4/26134f1e-8add-4ae7-a2b3-8128ee36d711") => ("GETATTR", "0x0203FFDC"),
                ("GETMULTIATTR_FB_65510_S71500", "FB", "_BIVE:GETMULTIATTR_FB_65510_S71500/1.1.4/4fbe92e5-1be7-499e-a19f-595eb0da2b68")
                    => ("GETMULTIATTR", "0x0203FFE6"),
                ("IM0_Data", "UDT", "_BIVE:IM0_Data/1.0.1/81aea72a-3d59-11e3-b9d7-09256188709b") => ("IM0_Data", "0x02080323"),
                ("IM0_Version", "UDT", "_BIVE:IM0_Version/1.0.1/0fee6d5a-3d59-11e3-ac0a-77246188709b") => ("IM0_Version", "0x02080324"),
                ("GETATTR", "FB", "_BIVE:GETATTR/1.1.5/26134f1e-8add-4ae7-a2b3-8128ee36d711") when standardV21S71500
                    => ("GETATTR", "0x0203FFDC"),
                ("GETMULTIATTR_FB_65510_S71500", "FB", "_BIVE:GETMULTIATTR_FB_65510_S71500/1.1.5/4fbe92e5-1be7-499e-a19f-595eb0da2b68") when standardV21S71500
                    => ("GETMULTIATTR", "0x0203FFE6"),
                _ when V19S71500 || standardV21S71500 && name is ("GetSMCinfo" or "Get_IM_Data") => V19LibraryAlias(name, kind, label),
                _ when StandardS71500V16 => V16DiagnosticOperand(name, kind, label),
                _ => null
            };
            return alias is { } matched && BindLibraryAlias(external, target, name, matched.Operand, matched.Rid);
        }

        private bool BindLibraryAlias(XElement external, ObjectId target, string name, string operand, string rid)
        {
            // Generated safety variants share operand spellings with the user-facing FB.
            // Keep each definition separately addressable in a declaration that uses both.
            external.SetAttributeValue("LibraryType", operand);
            external.SetAttributeValue("LibraryRID", rid);
            if ((optimizedV21S71500 || optimized && V19S71500) && operand == "Program_Alarm" && rid == "0x020502BC"
                && (string?)external.Attribute("OffsetCRC") == "0x169C937B")
                external.SetAttributeValue("SystemAlarmInstance", true);
            systemTypes[target] = name;
            return true;
        }

        private static bool BindLibraryMember(XElement member, string name, string path, XElement binding)
        {
            string operand = Required(binding, "LibraryType");
            if (Required(member, "RID") != Required(binding, "LibraryRID") || Required(member, "Type") != operand
                || !binding.Elements("Usage").Any(usage => (string?)usage.Attribute("Path") == path
                    && ((string?)usage.Attribute("Name") ?? name) == name))
                throw new InvalidDataException($"库成员 {name} 与编译类型用途不符。");
            member.SetAttributeValue("Type", Required(binding, "Name"));
            if ((bool?)binding.Attribute("SystemAlarmInstance") == true && (int?)member.Attribute("MFlags") == 526)
                member.SetAttributeValue("SystemAlarmInstance", true);
            return true;
        }
    }
}
