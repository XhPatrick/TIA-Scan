using System.Globalization;
using System.IO.Compression;
using System.Xml;
using System.Xml.Linq;
using static Ss.OfflineDb.NativeIndex;

namespace Ss.OfflineDb;

internal static partial class NativeProject
{
    private sealed partial class InterfaceReader
    {
        private void ReadDeclaration(ObjectId key, byte[] bytes, List<(uint Kind, ObjectId Id)> owners,
            ObjectId[] slots, XElement root, bool compactSystemFb)
        {
            if (root.Name != "Root") throw new InvalidDataException($"接口 {key} 的数据不是根声明。");
            if (slots.Length == 0 && standardV14Family is ("S7300.CPU" or "S71500.CPU")
                && owners.Any(r => r.Kind == UsedByBlock && r.Id.Type == 0x221003)
                && root.Elements("Member").Any(m => m.Attribute("SubPartIndex") != null))
                slots = ReadV14UdtPartSlots(key, bytes, owners, root);
            // A V21 optimized user UDT can keep its STRUCT slot in the part's
            // reverse reference, just like the standard declaration of that UDT.
            bool optimizedUdtParts = optimizedV21 && (bytes[26], bytes[27]) == (0x21, 0x12)
                && owners.Any(r => r.Kind == UsedByBlock && r.Id.Type == 0x221003)
                && Text(index.Read(cpu), 64, 38) == "S71500.CPU" && !root.Elements("Externals").Elements("ExternalType").Any();
            if (slots.Length == 0 && (projectVersion == V19.Version || standardV21S71500 || optimizedUdtParts || HasV16ReverseDeclaration(bytes))
                && owners.Any(r => r.Kind == UsedByBlock && r.Id.Type is (0x221001 or 0x221003))
                && root.Elements("Member").Any(m => m.Attribute("SubPartIndex") != null))
                slots = ReadDeclarationSlots(key, bytes, owners, root);
            var used = new HashSet<int>();
            bool communication = systemTypes.TryGetValue(key, out var currentSystem)
                && (IsCommunicationType(currentSystem) || (optimizedS71500V18 || s71500V17 && optimized) && currentSystem == "TRCV"
                    || currentSystem is "PORT_CFG" or "RCV_PTP");
            bool modbusClient = currentSystem is "MB_CLIENT" or "MB_CLIENT_FB_1084_S71500";
            // MB_CLIENT 3.1.3 indexes its private statics and nested sockets in the DB editor.
            if (currentSystem == "MBSERVER" || modbusClient && projectVersion != V15.Version
                || optimizedS71200V151 && currentSystem == "MB_SERVER" && Text(bytes, 44, 6) == ModbusServerV151)
                SelectModbusMembers(key, root, slots, used, Text(bytes, 44, 6) == CompactModbusServer4);
            if (!optimized && currentSystem == "TCON_IP_v4")
                root.SetAttributeValue("StandardConnectionParameters", true);
            bool serialModbus = currentSystem is "MB_MASTER" or "MB_COMM_LOAD" or "MB_BASE";
            // The active indexes include private byte buffers and internals on these three
            // interfaces. All indexed fields have MFlags bit 2 and no AT overlay.
            if (serialModbus && root.Elements("Member").Elements("Member").Any(m =>
                    m.Attribute("AtMemberID") != null || (((int?)m.Attribute("MFlags") ?? 0) & 4) == 0))
                throw new NotSupportedException("串行 Modbus 声明含未核验的覆盖或不可见成员。");
            bool v21Diagnostic = optimizedV21S71500 && currentSystem != null && V21Diagnostics.ContainsKey(Text(bytes, 44, 6));
            bool getImData = currentSystem == "GET_IM_DATA" || (V19S71500 || standardV21S71500 || v21Diagnostic) && currentSystem == "Get_IM_Data";
            bool setTimeZone = currentSystem == "SET_TIMEZONE";
            bool getPut = currentSystem is "GET_SFB" or "PUT_SFB";
            bool hscExtended = currentSystem == "HSC_SFB_124_S71200";
            bool classicGetPut = currentSystem is "GET_E" or "PUT_E" or "GET_S" or "PUT_S"
                or "GET_SFB_PART_CLASSIC" or "PUT_SFB_PART_CLASSIC";
            bool classicIo = currentSystem is "GETIO_PART_CLASSIC" or "SETIO_PART_CLASSIC";
            bool edge1500 = currentSystem is "R_TRIG_1500" or "F_TRIG_1500";
            bool edgeInterface = currentSystem is "R_TRIG_1200" or "F_TRIG_1200" || edge1500;
            bool recordTransfer = (currentSystem, Text(bytes, 44, 6)) switch
            {
                ("RDREC", V19ReadRecord) => StandardS71500V16 || V19S71500,
                ("WRREC", V19WriteRecord) => V19S71500,
                ("RDREC" or "WRREC", var label) when standardV21S71500 || v21Diagnostic => V21StandardLibraries.ContainsKey(label),
                _ => false
            };
            bool classicSocket = projectVersion is (V14.Version or V16.Version) && !optimized
                && currentSystem is ("TCON" or "TSEND" or "TRCV");
            bool classicSerial = classicS7300V15 && currentSystem is "P_PRINT" or "P_RCV";
            bool classicInline = classicSerial || currentSystem is "CNT2_CHANTYPE" or "RDREC_CLASSIC" or "WRREC_CLASSIC" or "USEND_CLASSIC"
                || compactSystemFb && (projectVersion == V15_1.Version || classicSocket
                    || projectVersion is (V14.Version or V15.Version) && !optimized && currentSystem == "CTU");
            if (classicInline)
            {
                var offsets = root.Element("Offsets");
                bool inlineSlots = currentSystem switch
                {
                    "CNT2RDPN" => slots.Length == 6 && slots.Take(5).All(s => s == default) && slots[5].Type == Interface,
                    "P_PRINT" or "P_RCV" => slots.Length == 8 && slots.Take(7).All(s => s == default) && slots[7].Type == Interface,
                    _ => slots.Length == 0
                };
                if (!inlineSlots || (TypeName(Text(bytes, 44, 6)),
                    (string?)offsets?.Attribute("Flags"), (int?)offsets?.Attribute("stdSize")) is not
                    (("TON", "0x417", 176) or ("CTU" or "CTD", "0x13", 80) or ("USEND_CLASSIC", "0x457", 432)
                     or ("TCON", "0x453", 160) or ("TSEND", "0x453", 176) or ("TRCV", "0x453", 192)
                     or ("CNT2_CHANTYPE", "0x17", 1824) or ("CNT2RDPN", "0x457", 256) or ("RDREC_CLASSIC", "0x457", 224)
                     or ("WRREC_CLASSIC", "0x457", 208) or ("P_PRINT", "0x457", 544) or ("P_RCV", "0x457", 576)))
                    throw new InvalidDataException($"系统接口 {key} 的内嵌声明与标准布局不符。");
            }
            if (edgeInterface && (slots.Length != 0 || (int?)root.Attribute("RIdSlots") != 0
                || (string?)root.Element("Offsets")?.Attribute("Flags") != (edge1500 ? "0x91" : "0x10")))
                throw new InvalidDataException($"触发器接口 {key} 的内嵌声明与库版本不符。");
            string edgeFlags = edge1500 ? "39" : "7";
            if ((edge1500 || currentSystem == "F_TRIG_1200") && !root.Elements("Member").SelectMany(section => section.Elements("Member").Select(m =>
                    ((string?)section.Attribute("Name"), (string?)m.Attribute("Name"), (string?)m.Attribute("RID"), (string?)m.Attribute("MFlags"))))
                .SequenceEqual([("Input", "CLK", "0x02000001", edgeFlags), ("Output", "Q", "0x02000001", edgeFlags),
                                ("Static", "Stat_Bit", "0x02000001", edgeFlags)]))
                throw new InvalidDataException($"触发器接口 {key} 的可见字段不符。");
            if (getImData) RemoveHiddenGetImInstances(root, slots, used, key);
            if (setTimeZone) RemoveHiddenSetTimeZoneInstance(root, slots, used, key);
            (ObjectId Key, XElement Data)? graphStatics = null;
            bool classicGraph = projectVersion == V14.Version && !optimized &&
                root.Elements("Externals").Elements("ExternalType").Select(e => (string?)e.Attribute("Name"))
                    .ToHashSet().SetEquals(["GraphTransition", "GraphStep"]) && Text(index.Read(cpu), 64, 38) == "S7300.CPU";
            if ((optimizedS71500V18
                    || s71500V17 && optimized && (string?)root.Element("Offsets")?.Attribute("Flags") == "0x4DF"
                    || optimizedS71500V151 && (string?)root.Element("Offsets")?.Attribute("Flags") == "0x49F")
                && root.Elements("Member").Any(m => (string?)m.Attribute("Type") == "GRAPH_BASE"))
                graphStatics = VisibleGraphStatics(key, owners, root, slots, used);
            else if (classicGraph)
                graphStatics = VisibleClassicGraphStatics(key, owners, root, slots, used);
            bool graph = graphStatics != null || currentSystem != null && GraphTypeIds.ContainsKey(currentSystem);
            var externals = BindExternalTypes(key, root, slots, used, owners, currentSystem,
                (communication, serialModbus, modbusClient, classicSerial, graph, classicGraph));
            var rootOffsets = root.Element("Offsets");
            string? rootFlags = (string?)rootOffsets?.Attribute("Flags");
            int? standardFbEnd = null;
            bool fiveSectionFb = IsV16FiveSectionFb(slots, rootFlags);
            bool winLcAlarmFb = projectVersion == V17.Version && !optimized && rootFlags == "0x417"
                && Text(index.Read(cpu), 64, 38) == "PC.CPU.WinLC"
                && slots is [var inputSlot, var outputSlot, { Type: Part }, { Type: Part }]
                && inputSlot == default && outputSlot == default;
            if ((projectVersion is V14.Version or V15_1.Version && !optimized && slots.Length is 2 or 4 || fiveSectionFb || winLcAlarmFb)
                && owners.Any(r => r.Kind == UsedByBlock && r.Id.Type == 0x221001)
                && root.Elements("Member").Select(m => (string?)m.Attribute("Name"))
                    .SequenceEqual(["Input", "Output", "InOut", "Static", "Temp", "Constant"]))
            {
                var family = Text(index.Read(cpu), 64, 38);
                bool compactStandard = fiveSectionFb || winLcAlarmFb || (projectVersion, family, rootFlags) is (V15_1.Version, "S7300.CPU", "0x11" or "0x17")
                    || (projectVersion, family, rootFlags) is (V15_1.Version, "S7300.CPU", "0x13")
                        && slots is [{ Type: Part }, { Type: Part }, var inOutSlot, { Type: Part }] && inOutSlot == default
                    || projectVersion == V14.Version && ((family, rootFlags) switch
                    {
                        ("S7300.CPU", "0x13") or ("S71500.CPU", "0x93") =>
                            slots is [{ Type: Part }, { Type: Part }, var emptyInOutSlot, { Type: Part }] && emptyInOutSlot == default,
                        ("S71200.CPU", "0x17") => slots is [{ Type: Part }, { Type: Part }],
                        _ => false
                    });
                if (compactStandard)
                {
                    var program = index.Read(One(owners, UsedByBlock));
                    var fbLinks = Relations(program, 128);
                    if (Text(program, 72, 40) == "FB" && One(fbLinks, CurrentInterface) == key && One(fbLinks, Target) == cpu)
                        standardFbEnd = (int?)rootOffsets?.Attribute("stdSize");
                }
            }
            bool shortUserFbWithParts = (optimizedV18Family is "S71200.CPU" or "S71500.CPU" && rootFlags == "0x417"
                    || projectVersion == V14.Version && optimized
                        && (rootFlags == "0x617" || rootFlags == "0x17" && slots is [{ Type: Part }, { Type: Part }])
                        && (int?)root.Attribute("RIdSlots") == 0 && rootOffsets?.Element("ParamSize") != null
                        && Text(index.Read(cpu), 64, 38) == "S71200.CPU"
                    || projectVersion == V15.Version && optimized
                        && (rootFlags == "0x417" && slots is [{ Type: Part }, { Type: Part }, { Type: 0 }, { Type: Part }]
                            || rootFlags == "0x453" && slots is [{ Type: Part }, { Type: Part }, { Type: 0 }, { Type: 0 }, { Type: Part }])
                        && Text(index.Read(cpu), 64, 38) == "S71200.CPU"
                    || projectVersion == V15_1.Version && optimized && rootFlags == "0x13"
                        && slots is [{ Type: Part }, { Type: Part }] && Text(index.Read(cpu), 64, 38) == "S71200.CPU"
                    || optimizedS71500V151 && rootFlags is ("0x10" or "0x91" or "0x93" or "0x497")
                    || optimizedS71200V17 && (rootFlags is ("0x17" or "0x417") && slots is [{ Type: Part }, { Type: Part }]
                        || rootFlags == "0x13" && slots is [{ Type: 0 }, { Type: Part }]))
                && slots.Length is > 0 and < 6 && (slots[0].Type == Part || optimizedS71500V151
                    || optimizedS71200V17 && rootFlags == "0x13")
                && slots.All(s => s == default || s.Type == Part);
            bool shortUserFb = (shortUserFbWithParts || IsV14EmptyOptimizedFb(root, slots)
                    || IsV20OptimizedIoFb(key, owners, root, slots))
                && externals.Count == 0
                && owners.Any(r => r.Kind == UsedByBlock && r.Id.Type == 0x221001);
            if (shortUserFb)
            {
                var fb = index.Read(One(owners, UsedByBlock));
                var links = Relations(fb, 128);
                shortUserFb = Text(fb, 72, 40) == "FB" && One(links, Target) == cpu && One(links, CurrentInterface) == key;
            }
            MergeMembers(root, "", slots, used, externals, compactSystemFb,
                communication || getImData || setTimeZone || edgeInterface || getPut || classicInline
                    || classicGetPut || classicIo || serialModbus || hscExtended
                    || recordTransfer || (V19S71500 || StandardS71500V16 || standardV21S71500 || v21Diagnostic) && compactSystemFb,
                graphStatics, standardFbEnd, shortUserFb);
            if (externals.Values.Any(e => (bool?)e.Attribute("V20VolatileInstances") == true))
                VerifyV20VolatileParent(root, externals);
            if (externals.Values.Any(v20StandardFbBindings.Contains))
                VerifyV20StandardFb(key, One(owners, UsedByBlock), root, externals);
            if (currentSystem is "GetChecksum" or "GetSMCinfo" or "Get_Name"
                && (v21Diagnostic || optimized && V19S71500 && V19LibraryAlias(currentSystem, "FB", Text(bytes, 44, 6)) != null))
                SelectVisibleDiagnosticMembers(root, currentSystem);
            if (v21Diagnostic)
            {
                foreach (var section in root.Elements("Member").Where(s => (string?)s.Attribute("Name") is "Input" or "InOut"))
                foreach (var field in section.Elements("Member"))
                {
                    if (((string?)field.Attribute("Type"), (string?)field.Attribute("RID")) == ("Variant", "0x0200003F")
                        && (uint?)field.Attribute("SlotNo") < (uint?)root.Element("Offsets")?.Attribute("SlotPointerCount"))
                        field.SetAttributeValue("SymbolicVariant", true);
                    if (currentSystem == "GETATTR" && (Required(field, "Name"), (string?)field.Attribute("Type"), (string?)field.Attribute("RID")) is
                        (("ID", "AOM_IDENT", "0x02000080") or ("AID", "AOM_AID", "0x02000084")))
                        field.SetAttributeValue("DiagnosticIdentifier", true);
                }
            }
            if ((optimizedV21S71500 || optimized && V19S71500) && owners.Any(r => r.Kind == UsedByBlock && r.Id.Type == 0x221001))
                BindOptimizedInOutUdtSlots(root, externals);
            if (winLcAlarmFb && standardFbEnd > 0)
            {
                // The standard WinLC MC7 interface stores C_Alarm_s event identifiers as DWORDs.
                foreach (var member in root.Elements("Member").Where(s => (string?)s.Attribute("Name") == "Static")
                             .Elements("Member").Where(m => (string?)m.Attribute("RID") == "0x020000B1"
                                 && (string?)m.Attribute("Type") == "C_Alarm_s" && m.Attribute("SubPartIndex") == null))
                    member.SetAttributeValue("ClassicAlarmId", true);
            }
            if (!optimized && (V19S71500 || standardV21S71500) && owners.Any(r => r.Kind == UsedByBlock && r.Id.Type == 0x221001))
            {
                BindCompiledStaticInstances(key, One(owners, UsedByBlock), root, slots, externals);
                if (standardV21S71500)
                {
                    var fb = One(owners, UsedByBlock);
                    BindCompiledHardwareInputs(key, fb, root);
                    BindV21InlineHardwareInputs(key, fb, root);
                }
            }
            if (standardV14Family == "S7300.CPU" && (classicGetPut || classicSocket))
            {
                foreach (var descriptor in root.Elements("Member").Where(s => (string?)s.Attribute("Name") == "InOut")
                             .Elements("Member").Where(m => (string?)m.Attribute("RID") == "0x02000016"))
                    descriptor.SetAttributeValue("ClassicFormal", true);
            }
            if (standardV14Family is ("S7300.CPU" or "S71500.CPU")
                && owners.Any(r => r.Kind == UsedByBlock && r.Id.Type == 0x221001))
            {
                BindV14StandardUdtReference(root, slots, externals);
                foreach (var descriptor in root.Elements("Member").Where(s => s.Attribute("RID") == null && (string?)s.Attribute("Name") == "Input")
                             .Elements("Member").Where(m => (string?)m.Attribute("RID") == "0x02000016" && m.Attribute("SubPartIndex") == null))
                    descriptor.SetAttributeValue("ClassicFormal", true);
            }
            if (currentSystem == "RCV_PTP")
            {
                var input = root.Elements("Member").Single(m => (string?)m.Attribute("Name") == "Input");
                var buffer = input.Elements("Member").SingleOrDefault(m => (string?)m.Attribute("Name") == "BUFFER");
                if (buffer == null || (string?)buffer.Attribute("RID") != "0x0200003F" || (int?)buffer.Attribute("SlotNo") != 0
                    || (int?)buffer.Attribute("MFlags") != 1031)
                    throw new InvalidDataException($"点对点接收接口 {key} 的缓冲区引用不符。");
                buffer.SetAttributeValue("SymbolicVariant", true);
            }
            if (currentSystem is "RDREC_CLASSIC" or "WRREC_CLASSIC")
            {
                if (root.Elements("Member").Where(s => (string?)s.Attribute("Name") == "InOut")
                    .Elements("Member").ToArray() is not [var descriptor]
                    || (string?)descriptor.Attribute("Name") != "RECORD" || (string?)descriptor.Attribute("RID") != "0x02000016")
                    throw new InvalidDataException($"系统接口 {key} 的 ANY 参数不符。");
                descriptor.SetAttributeValue("ClassicFormal", true);
            }
            if (currentSystem == "WRREC_CLASSIC")
            {
                var input = root.Elements("Member").Single(s => (string?)s.Attribute("Name") == "Input");
                var hiddenLength = input.Elements("Member").SingleOrDefault(m => (string?)m.Attribute("Name") == "LEN");
                if (hiddenLength?.Elements("LibData").SingleOrDefault(d => (string?)d.Attribute("n") == "S7_Visible")?.Attribute("v")?.Value != "false"
                    || (int?)hiddenLength.Attribute("MFlags") != 2055 || (string?)hiddenLength.Attribute("RID") != "0x02000005"
                    || (int?)hiddenLength.Attribute("StdO") != 64)
                    throw new InvalidDataException($"WRREC 接口 {key} 的隐藏长度参数不符。");
                hiddenLength.Remove();
                input.SetAttributeValue("n", input.Elements("Member").Count());
            }
            if ((projectVersion is V15.Version or V19.Version || standardV21S71500 || s71500V16) && !optimized
                && owners.Any(r => r.Kind == UsedByBlock && r.Id.Type == 0x221001)
                && root.Elements("Member").SingleOrDefault(m => (string?)m.Attribute("Name") == "InOut") is { } inOut
                && inOut.Element("Offsets")?.Attribute("SlotPointerCount") != null)
            {
                if (projectVersion == V19.Version || standardV21S71500 || s71500V16)
                    BindCompiledInOutSlots(inOut, externals);
                else if (Text(index.Read(cpu), 64, 38) == "S71200.CPU")
                    BindStandardInOutSlots(inOut, member => Required(member, "Type").StartsWith("Array[", StringComparison.Ordinal));
            }
            if (optimized && (optimizedS71200V17 || s71500V17)
                && (int?)rootOffsets?.Attribute("SlotPointerCount") is int pointerCount && pointerCount > 0
                && root.Elements("Member").SingleOrDefault(m => (string?)m.Attribute("Name") == "InOut") is { } optimizedInOut)
            {
                if (s71500V17) BindOptimizedInOutUdts(optimizedInOut, pointerCount, externals);
                else BindOptimizedInOutArrays(optimizedInOut, pointerCount);
            }
            bool v16GetPutWrapper = optimizedS71200V16 && externals.Keys.Any(slot =>
                systemTypes.GetValueOrDefault(slots[slot]) is "GET_SFB" or "PUT_SFB");
            if (getPut || v16GetPutWrapper || recordTransfer)
            {
                // The optimized instance stores the communication operands as references.
                foreach (var member in root.Elements("Member").Where(s => (string?)s.Attribute("Name") == "InOut")
                             .Elements("Member").Where(m => (string?)m.Attribute("RID") == "0x02000060"
                                 || (v16GetPutWrapper || recordTransfer) && (string?)m.Attribute("RID") == "0x0200003F"))
                    member.SetAttributeValue("ReferenceParameter", true);
            }
            for (int i = 0; i < slots.Length; i++)
            {
                if (slots[i] == default || used.Contains(i)) continue;
                if (!index.IsInterfaceValuesPart(slots[i], key, projectVersion))
                    throw new NotSupportedException($"接口 {key} 有未识别的成员分片 {i}。");
            }
        }
    }
}
