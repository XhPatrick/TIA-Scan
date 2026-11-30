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
        private bool IsFbValueList(XElement root, ObjectId? template) =>
            (s71500V16 || projectVersion == V19.Version) && template is { Type: 0x221001 }
            && root.Elements().All(value => value.Name == root.Name.Namespace + "V" && !value.HasElements
                && value.Attribute("p") != null && value.Attribute("v") != null);

        private XElement? ReadInstance(ObjectId key, ObjectId? block, ObjectId? template, ObjectId[] slots, XElement? root)
        {
            if (optimizedV21 && template is { Type: 0x221004 } systemType && block is { } systemDb)
            {
                if (root != null || slots is not [{ Type: Interface } declaration])
                    throw new NotSupportedException($"系统类型实例 {key} 缺少唯一的无覆盖接口。");
                return ReadV21IecInstance(systemDb, key, systemType, declaration);
            }
            XName instanceValues = XName.Get("Values", "http://schemas.siemens.com/Simatic/ES/11/BlockInterface/Values/V11_01.xsd");
            if (s71500V16 && optimized && template == null && block is { } timerDb
                && (root == null || root.Name == instanceValues) && slots is [{ Type: Interface } timer]
                && ReadV16Timer(timerDb, key, timer, root) is { } timerMembers)
                return timerMembers;
            // These V17 S7-300 instances store a preset for PT, with the member layout
            // in the linked SFB. An instance's initial value does not change its address.
            bool presetOnly = projectVersion == V17.Version && !optimized && root?.Name == instanceValues
                && root.Elements().ToArray() is [var preset] && preset.Name == instanceValues.Namespace + "V"
                && !preset.HasElements && (string?)preset.Attribute("p") == "52" && preset.Attribute("v") != null;
            bool v14TimerValues = projectVersion == V14.Version && !optimized && root?.Name == instanceValues
                && template is { Type: 0x221001 } && Text(index.Read(cpu), 64, 38) == "S7300.CPU";
            bool classicPrintValues = classicS7300V15 && root?.Name == instanceValues && template is { Type: 0x221001 }
                && slots is [{ Type: Interface } print] && Text(index.Read(print), 44, 6) == ClassicPrint;
            bool tconParameterValues = projectVersion is (V14.Version or V16.Version) && !optimized && root?.Name == instanceValues
                && template == null && block is { } dataBlock && Text(index.Read(cpu), 64, 38) == "S7300.CPU"
                && Relations(index.Read(dataBlock), 132).Any(r => r.Kind == InstanceOfUdt)
                && slots is [var parameterType] && parameterType.Type == Interface
                && Text(index.Read(parameterType), 44, 6) == "_BIVE:TCON_PAR/1.0.3/3001e676-17f3-4885-90fd-79ebf520ff47";
            bool optimizedS71500V15 = projectVersion == V15.Version && optimized && block.HasValue
                && Text(index.Read(cpu), 64, 38) == "S71500.CPU";
            bool connectionValues = (optimizedS71500V15 || (optimizedS71200V14 || optimizedS71200V17) && block.HasValue)
                && root?.Name == instanceValues && template == null
                && slots is [{ Type: Interface } connectionType] && Text(index.Read(connectionType), 44, 6) == ConnectionIpV4;
            bool et200UdtInstance = optimizedEt200V18 && template is { Type: 0x221003 };
            bool initializedSafety = (optimizedS71500V18 && root?.Name == instanceValues
                    || (optimized && V19S71500 || optimizedV20SafetyCpu || optimizedV21S71500) && (root == null || root.Name == instanceValues))
                && template is { Type: 0x221001 } initializedFb && Text(index.Read(initializedFb), 72, 40) == "FB.Safety"
                && (optimizedS71500V18 || IsGeneratedSafetyName(Text(index.Read(initializedFb), 72, 30)));
            bool directIecValues = projectVersion == V17.Version && optimized && template == null && !connectionValues
                && block.HasValue && root?.Name == instanceValues;
            var realPreset = optimizedV18Family == "S71200.CPU" && template is { Type: 0x221001 }
                && root?.Name == instanceValues && root.Elements().ToArray() is [var value]
                && value.Name == instanceValues.Namespace + "V" && !value.HasElements && value.Attribute("p") != null
                && (value.Attributes().Count() == 2
                    || value.Attributes().Count() == 3 && (string?)value.Attribute("h") == "1")
                && float.TryParse((string?)value.Attribute("v"), NumberStyles.Float, CultureInfo.InvariantCulture, out _)
                ? (string?)value.Attribute("p") : null;
            if (optimizedV18Family == "S71200.CPU" && root?.Name == instanceValues
                && block is { } rampDb && template is { Type: 0x221001 } rampFb
                && slots is [{ Type: Interface } rampLibrary]
                && Text(index.Read(rampLibrary), 44, 6) == RampFunctionRegistration)
                return LoadRampFunction(rampDb, key, rampFb, rampLibrary, root);
            if (root == null || presetOnly || v14TimerValues || classicPrintValues || tconParameterValues || connectionValues || initializedSafety || directIecValues || realPreset != null
                || root.Name == instanceValues && (extendedInterface || et200UdtInstance || IsFbValueList(root, template)))
            {
                if (!block.HasValue || slots.Length != 1 || slots[0].Type != Interface)
                    throw new NotSupportedException($"数据库接口 {key} 无法解析到唯一的实例声明。");
                var target = slots[0];
                var declaration = index.Read(target);
                var fbOwners = Relations(declaration, 72);
                bool system = !fbOwners.Any(r => r.Kind == UsedByBlock);
                if (classicPrintValues && !system)
                    throw new InvalidDataException($"打印实例 {key} 的初值未关联到系统库接口。");
                if (v14TimerValues && (!system || Text(declaration, 44, 6) != "_BIVE:TON/1.0.2/b966b86b-3345-49ba-8b4b-c930e1b67fde"))
                    throw new NotSupportedException($"V14 实例 {key} 的初值未关联到已核验的 SFB4 声明。");
                if (realPreset != null && system)
                    throw new NotSupportedException($"V18 初值接口 {key} 未关联到用户 FB。");
                if (presetOnly && !system)
                    throw new NotSupportedException($"V17 实例 {key} 的初值未关联到已核验的系统定时器声明。");
                if (directIecValues && !system)
                    throw new NotSupportedException($"V17 实例 {key} 的初值未关联到 IEC 系统类型。");
                bool v15SerialCandidate = projectVersion == V15.Version && optimized && system && root == null
                    && template is { Type: 0x221001 } && Text(index.Read(cpu), 64, 38) == "S71200.CPU";
                bool v16ClassicCandidate = system && root == null && template is { Type: 0x221001 }
                    && projectVersion == V16.Version && !optimized && Text(index.Read(cpu), 64, 38) == "S7300.CPU";
                bool v14DirectSystemCandidate = optimizedS71200V14 && system && root == null && template is { Type: 0x221001 };
                string libraryLabel = v16ClassicCandidate || system && optimized && (optimizedV21 || optimizedV20SafetyCpu || v14DirectSystemCandidate
                    || v15SerialCandidate || optimizedS71500V15 || s71500V16 || projectVersion is V17.Version or V18.Version or V19.Version)
                    ? Text(declaration, 44, 6) : "";
                bool early1500Library = system && optimized && (optimizedS71500V18
                    || projectVersion == V17.Version && Text(index.Read(cpu), 64, 38) == "S71500.CPU");
                (string Name, uint Number)? directSystem = (optimizedEt200V18 || optimizedS71500V15 && root == null && system)
                    && V18Communication.ContainsKey(libraryLabel)
                    ? TypeName(libraryLabel) switch
                    {
                        "T__CON" => ("TCON", 109), "T__SEND" => ("TSEND", 150),
                        "T_DISCON" => ("T_DISCON", 103), "T__RCV" => ("TRCV", 151), _ => null
                    } : v14DirectSystemCandidate ? libraryLabel switch
                    {
                        "_BIVE:T_CON/4.0.3/882fcf07-3dde-4b7d-b067-5b5dc9898641" => ("TCON", 109),
                        "_BIVE:T_SEND/4.0.1/54124aa6-3b0b-4635-a073-60379296182c" => ("TSEND", 150),
                        "_BIVE:T_RCV/4.0.1/1d235d5b-5a99-4c32-bbb2-c1351e731786" => ("TRCV", 151),
                        "_BIVE:HSC_SFB_124_S71200/1.0.2/a778fd9a-468c-445b-87ad-49c29bbba7b1" => ("HSC", 124),
                        _ => null
                    } : v15SerialCandidate ? libraryLabel switch
                    {
                        "_BIVE:PORT_CFG/1.0.0/0d2aa116-212d-4d5b-83f1-6cb200fb81a4" => ("PORT_CFG_SFB", 110),
                        "_BIVE:RCV_PTP/1.0.0/31f922cb-76d0-4c4d-8c6e-554027141692" => ("RCV_PTP_SFB", 114),
                        _ => null
                    } : null;
                string? libraryFb = libraryLabel switch
                {
                    "_BIVE:GETIO_PART_CLASSIC/1.2.1/5b03a2eb-fe5f-4331-89fd-79ee8d50dcaa" or
                    "_BIVE:SETIO_PART_CLASSIC/1.2.1/1bb29800-e402-4b06-aade-46cd5e9def57"
                        when v16ClassicCandidate => TypeName(libraryLabel),
                    "_BIVE:MB_MASTER/2.2.3/c6306c5a-ddfd-4cd0-87f0-d5994e5e5395" or
                    "_BIVE:MB_COMM_LOAD/2.1.3/9a60aec8-6ae2-4d4f-8009-34966b2015a2"
                        when v15SerialCandidate => TypeName(libraryLabel),
                    "_BIVE:MB_SERVER/3.1.5/55cd53f5-18f1-406b-9ccf-241aa7bbbbf6"
                        when v15SerialCandidate || optimizedV18Family == "S71200.CPU" => "MB_SERVER",
                    "_BIVE:MB_CLIENT/3.1.3/727fd772-8898-4e8b-bc29-3d137ba8e5f4"
                        when v15SerialCandidate => "MB_CLIENT",
                    "_BIVE:SET_TIMEZONE/1.1.4/97aacdd3-e679-4036-b39a-8dd5a2b15290"
                        when v14DirectSystemCandidate => "SET_TIMEZONE",
                    CompactModbusServer4 or "_BIVE:MB_SERVER/5.3.17/c0b1504b-5925-4c6d-90e1-81e118ed6fb1"
                        when optimizedV18Family == "S71200.CPU" => "MB_SERVER",
                    "_BIVE:MBSERVER/5.3.17/c0b1504b-5925-4c6d-90e1-81e118ed6fb1"
                        when early1500Library => "MBSERVER",
                    "_BIVE:MB_CLIENT_FB_1084_S71500/6.0.55/ca714ae2-9a84-4809-80bb-a01a13c98e7f"
                        when early1500Library && projectVersion == V17.Version => "MB_CLIENT_FB_1084_S71500",
                    V21ModbusClient when optimized && V19S71500 || optimizedV21S71500 && root == null
                        && (string?)Payload(declaration, true)?.Element("Offsets")?.Attribute("CRC") == "0x576CD5DC"
                        => "MB_CLIENT_FB_1084_S71500",
                    "_BIVE:MB_CLIENT/6.0.55/ca714ae2-9a84-4809-80bb-a01a13c98e7f"
                        when projectVersion is V17.Version or V18.Version && Text(index.Read(cpu), 64, 38) == "S71200.CPU" => "MB_CLIENT",
                    "_BIVE:R_TRIG_1200/1.0.3/0878877c-7401-11e1-9706-a2f44724019b"
                        when optimizedV18Family == "S71200.CPU" => "R_TRIG_1200",
                    "_BIVE:R_TRIG_1500/1.0.3/0878877c-7401-11e1-9706-a2f44724019b"
                        when early1500Library || s71500V16 && optimized => "R_TRIG_1500",
                    "_BIVE:TSEND_C/3.2.3/4bd2bd2f-d4ec-4014-a708-825610370549" or
                    "_BIVE:TRCV_C/3.2.3/108aaffe-e1c5-4a43-bec1-3a31f5e599fd"
                        when optimizedS71200V17 && root == null => TypeName(libraryLabel),
                    _ when optimizedV21 && IsCommunicationInterface(libraryLabel) => TypeName(libraryLabel),
                    _ => null
                };
                if (projectVersion == V18.Version && !optimized && system && root == null
                    && template is { Type: 0x221001 } classicFb && Text(index.Read(cpu), 64, 38) == "S7300.CPU"
                    && Text(declaration, 44, 6) == ClassicModbusPn)
                    root = ClassicModbusInterface(target, key, classicFb);
                else if ((optimizedS71500V18 || optimized && V19S71500 || initializedSafety
                        || system && (optimizedV21S71500 && IsV21SafetyInstance(libraryLabel) || optimizedV20SafetyCpu && IsV20SafetyInstance(libraryLabel)))
                    && template is { Type: 0x221001 } safetyFb
                    && (initializedSafety || system && libraryLabel.StartsWith("_BIVE:F_", StringComparison.Ordinal)
                        && Text(index.Read(safetyFb), 72, 40) == "FB.Safety"))
                {
                    if (root?.Name == instanceValues && (optimizedV21S71500 || optimizedV20SafetyCpu || V19S71500) && root.Elements().Any(v =>
                            v.Name != instanceValues.Namespace + "V" || v.HasElements || v.Attribute("p") == null || v.Attribute("v") == null))
                        throw new InvalidDataException($"安全实例 {key} 的初值含未知声明。");
                    root = ReadSafetyInstance(key, target, declaration, safetyFb, system);
                }
                else if (directSystem is { } registered && template is { Type: 0x221001 } systemFb)
                {
                    var program = index.Read(systemFb);
                    var links = Relations(program, 128);
                    var uses = Relations(declaration, 76);
                    string library = TypeName(libraryLabel);
                    if (One(fbOwners, 0x1200c).Type != 0x221608 || One(links, Target) != cpu
                        || (optimizedS71500V15 || v14DirectSystemCandidate || v15SerialCandidate) && One(links, Owner) != cpu
                        || Text(program, 72, 40) != "SFB" || Text(program, 72, 30) != registered.Name
                        || U32(Segment(program, 104), 33) != registered.Number || Text(program, 104, 38) != library
                        || One(links, 0x22260c) != target || !uses.Contains((0x22260bu, systemFb))
                        || !uses.Contains((0x222610u, key)))
                        throw new InvalidDataException($"通信实例 {key} 与所属 SFB 或库注册不一致。");
                    systemTypes[target] = library;
                    root = Load(target);
                }
                else if ((v15SerialCandidate || v14DirectSystemCandidate) && template is { } motionFb
                    && (MotionV6.TryGetValue(libraryLabel, out var motion)
                        || v14DirectSystemCandidate && V14MotionV6.TryGetValue(libraryLabel, out motion)))
                    root = ReadMotionV6(key, target, declaration, motionFb, motion);
                else if (connectionValues && system)
                {
                    var type = One(Relations(index.Read(block.Value), 132), InstanceOfUdt);
                    var program = index.Read(type);
                    var links = Relations(program, 120);
                    var uses = Relations(declaration, 76);
                    if (type.Type != 0x221004 || Text(program, 76, 34) != "SDT" || Text(program, 100, 38) != "TCON_IP_v4"
                        || One(links, Target) != cpu || One(links, Owner) != cpu || One(links, 0x22260c) != target
                        || !Relations(program, 124).Contains((0x222017u, block.Value))
                        || One(fbOwners, 0x1200c).Type != 0x221608
                        || !uses.Contains((0x22260bu, type)) || !uses.Contains((0x222610u, key)))
                        throw new InvalidDataException($"连接参数接口 {key} 与本 PLC 的系统类型不一致。");
                    systemTypes[target] = "TCON_IP_v4";
                    var values = root!;
                    root = Load(target);
                    var valuePaths = root.Elements("Member").Select(m => Required(m, "ID")).ToHashSet();
                    if (optimizedS71200V14 || optimizedS71200V17)
                    {
                        var address = root.Elements("Member").Single(m => (string?)m.Attribute("Name") == "RemoteAddress"
                            && (string?)m.Attribute("Type") == "IP_V4");
                        var ipRef = root.Elements("External").Single(e => (string?)e.Attribute("Name") == "IP_V4");
                        var octets = parts[Required(ipRef, "Key")].Elements("Member").Single(m => (string?)m.Attribute("Name") == "ADDR"
                            && (string?)m.Attribute("Type") == "Array[1..4] of Byte");
                        string prefix = Required(address, "ID") + ":" + Required(octets, "ID");
                        for (int i = 1; i <= 4; i++) valuePaths.Add($"{prefix}[{i}]");
                    }
                    if (values.Elements().Any(v => v.Name != instanceValues.Namespace + "V" || v.HasElements
                        || v.Attribute("v") == null || !valuePaths.Contains((string?)v.Attribute("p") ?? "")))
                        throw new InvalidDataException($"连接参数接口 {key} 的初值与声明不一致。");
                }
                else if (libraryFb != null && template is { Type: 0x221001 } fb
                    && libraryFb is ("R_TRIG_1200" or "R_TRIG_1500" or "TRCVC" or "TSENDC" or "TRCV_C" or "TSEND_C"
                        or "MBSERVER" or "MB_SERVER" or "MB_CLIENT" or "MB_CLIENT_FB_1084_S71500" or "MB_MASTER" or "MB_COMM_LOAD" or "GETIO_PART_CLASSIC" or "SETIO_PART_CLASSIC" or "SET_TIMEZONE"))
                {
                    var program = index.Read(fb);
                    var links = Relations(program, 128);
                    var uses = Relations(declaration, 76);
                    if (One(fbOwners, 0x1200c).Type != 0x221608 || One(links, Target) != cpu
                        || Text(program, 72, 40) != "FB" || Text(program, 104, 38) != libraryFb
                        || (libraryFb is "GETIO_PART_CLASSIC" or "SETIO_PART_CLASSIC"
                            && (Text(program, 72, 30) != (libraryFb == "GETIO_PART_CLASSIC" ? "GETIO_PART" : "SETIO_PART")
                                || U32(Segment(program, 104), 33) != (libraryFb == "GETIO_PART_CLASSIC" ? 22u : 23u)))
                        || (libraryFb is "MB_MASTER" or "MB_COMM_LOAD" && (Text(program, 72, 30) != libraryFb
                            || U32(Segment(program, 104), 33) != (libraryFb == "MB_MASTER" ? 1081u : 1080u)))
                        || (libraryFb is "MBSERVER" or "MB_SERVER" && (Text(program, 72, 30) != "MB_SERVER"
                            || U32(Segment(program, 104), 33) != 1085))
                        || (libraryFb is "MB_CLIENT" or "MB_CLIENT_FB_1084_S71500" && (Text(program, 72, 30) != "MB_CLIENT"
                            || U32(Segment(program, 104), 33) != 1084 || optimizedV21S71500 && One(links, Owner) != cpu))
                        || (libraryFb is "R_TRIG_1200" or "R_TRIG_1500" && (Text(program, 72, 30) != "R_TRIG"
                            || U32(Segment(program, 104), 33) != 1001 || One(links, 0x12003) != cpu))
                        || (libraryFb is "TSEND_C" or "TRCV_C" && (Text(program, 72, 30) != libraryFb
                            || U32(Segment(program, 104), 33) != (libraryFb == "TSEND_C" ? 1030u : 1031u)))
                        || libraryFb == "SET_TIMEZONE" && (Text(program, 72, 30) != libraryFb
                            || U32(Segment(program, 104), 33) != 804 || One(links, Owner) != cpu)
                        || One(links, 0x22260c) != target || !uses.Contains((0x22260bu, fb))
                        || !uses.Contains((0x222610u, key)))
                        throw new InvalidDataException($"库实例接口 {key} 与所属 FB 不一致。");
                    systemTypes[target] = libraryLabel is CompactModbusServer4 or "_BIVE:MB_SERVER/5.3.17/c0b1504b-5925-4c6d-90e1-81e118ed6fb1"
                        ? "MBSERVER" : libraryFb;
                    root = Load(target);
                }
                else if (system && optimized && template == null &&
                    (extendedInterface || projectVersion is V14.Version or V15.Version or V15_1.Version or V16.Version or V17.Version or V18.Version or V19.Version))
                {
                    string label = Text(declaration, 44, 6);
                    var uses = Relations(declaration, 76);
                    bool separateUses = HasV151TimerVectors(declaration, label)
                        || U32(declaration, 76) == 0 && (projectVersion, declaration[26], declaration[27])
                            is (V17.Version, 0x20, 3) or (V19.Version, 0x20, 0x10)
                        && label == "_BIVE:IEC_TIMER/1.0.7/b68d17d6-3fcc-4468-818a-b36d847990bb";
                    bool pointsToInstance = separateUses
                        ? ObjectVector(declaration, 148).Contains(key)
                        : uses.Contains((0x222610u, key));
                    if (One(fbOwners, 0x1200c).Type != 0x221608 || !pointsToInstance)
                        throw new InvalidDataException($"系统类型未指回实例接口 {key}。");
                    if (projectVersion is V15_1.Version or V19.Version || optimizedS71500V15
                        && label == "_BIVE:IEC_TIMER/1.0.6/b68d17d6-3fcc-4468-818a-b36d847990bb")
                    {
                        var type = One(Relations(index.Read(block.Value), 132), InstanceOfUdt);
                        if (type.Type != 0x221004 || !(separateUses
                            ? ObjectVector(declaration, 156).Contains(type)
                            : uses.Contains((0x22260bu, type))))
                            throw new InvalidDataException($"IEC 实例 {key} 与 PLC 的类型对象不符。");
                        var program = index.Read(type);
                        var typeLinks = Relations(program, 120);
                        if (One(typeLinks, Target) != cpu || One(typeLinks, 0x22260c) != target
                            || !Relations(program, 124).Contains((0x222017u, block.Value)))
                            throw new InvalidDataException($"IEC 实例 {key} 的类型对象未指回当前 PLC 和 DB。");
                    }
                    if (!extendedInterface)
                    {
                        var values = directIecValues ? root : null;
                        root = ReadEarlyIec(target, label);
                        if (values != null && values.Elements().Any(v => v.Name != instanceValues.Namespace + "V"
                            || v.HasElements || v.Attribute("v") == null || v.Attribute("p") is not { } id
                            || !root.Elements("Member").Any(m => (string?)m.Attribute("ID") == id.Value)))
                            throw new InvalidDataException($"IEC 实例 {key} 的初值与成员声明不符。");
                    }
                    else if (label.StartsWith("_BIVE:IEC_TIMER/1.0.8/", StringComparison.Ordinal))
                        root = TimerInterface(Load(target));
                    else if (label.StartsWith("_BIVE:IEC_COUNTER/1.0.2/", StringComparison.Ordinal))
                        root = Load(target);
                    else
                        throw new NotSupportedException($"尚未核验优化系统实例 {label} 的可见成员。");
                }
                else if (system && root == null && !optimized && projectVersion == V17.Version
                    && Text(declaration, 44, 6) == ClassicUsend && template is { Type: 0x221001 } usend
                    && Text(index.Read(cpu), 64, 38) is "PC.CPU.WinLC" or "S7400.CPU.Unspecific")
                    root = ReadClassicUsend(block.Value, key, usend, target, declaration);
                else if (et200UdtInstance && system && template is { } userType)
                    root = ReadBoundUdtCopy(key, target, userType, declaration, fbOwners);
                else if ((optimizedS71500V18 || optimizedS71200V17 && libraryLabel.StartsWith("xBIVE:", StringComparison.Ordinal))
                    && system && root == null && template is { Type: 0x221001 } userFb
                    && fbOwners.Contains((0x22260du, userFb)))
                {
                    // An instance may still reference the published FB interface after a declaration edit.
                    CheckPublishedFb(key, target, declaration, fbOwners, userFb);
                    root = Load(target);
                }
                else if (system && (tconParameterValues || !optimized && template == null && root == null && projectVersion == V15_1.Version
                    && Text(declaration, 44, 6) is ("_BIVE:CNT_CHANTYPE1/1.0.4/c52f6728-e0d7-4415-acf9-73c22a4e7f89" or CounterChannelV2)))
                {
                    var udt = One(Relations(index.Read(block.Value), 132), InstanceOfUdt);
                    var program = index.Read(udt);
                    var links = Relations(program, 124);
                    var uses = Relations(declaration, 76);
                    if (udt.Type != 0x221003 || Text(index.Read(cpu), 64, 38) != "S7300.CPU"
                        || Text(program, 80, 41) != "UDT" || Text(program, 104, 38) != TypeName(Text(declaration, 44, 6))
                        || One(links, Target) != cpu || One(links, 0x22260c) != target
                        || tconParameterValues && !Relations(program, 128).Contains((0x222017u, block.Value))
                        || One(fbOwners, 0x1200c).Type != 0x221608
                        || !uses.Contains((0x22260bu, udt)) || !uses.Contains((0x222610u, key)))
                        throw new InvalidDataException($"系统数据块接口 {key} 与当前 UDT 声明不一致。");
                    if (Text(declaration, 44, 6) == CounterChannelV2) systemTypes[target] = "CNT2_CHANTYPE";
                    root = Load(target);
                }
                else
                {
                    if (system)
                        CheckSystemFb(key, target, declaration, template);
                    else
                    {
                        var owner = One(fbOwners, UsedByBlock);
                        if (owner != template || owner.Type is not (0x221001 or 0x221003))
                            throw new InvalidDataException($"实例 DB 接口 {key} 与模板声明不一致。");
                        // FB and UDT headers store their current-interface relation in different fields.
                        var program = index.Read(owner);
                        var ownerLinks = Relations(program, owner.Type == 0x221003 ? 124 : 128);
                        if (One(ownerLinks, CurrentInterface) != target)
                            throw new InvalidDataException($"实例 DB 接口 {key} 与模板当前接口不一致。");
                        if (owner.Type == 0x221003)
                        {
                            CheckTarget(ownerLinks, true);
                            if (standardV21S71500 && (Text(program, 80, 41) != "UDT"
                                || !Relations(program, 128).Contains((0x222017u, block.Value))
                                || !Relations(declaration, 76).Contains((0x222610u, key))))
                                throw new InvalidDataException($"标准 UDT {owner} 未绑定当前 DB 及其实例接口。");
                            if (et200UdtInstance && !Relations(declaration, 76).Contains((0x222610u, key)))
                                throw new InvalidDataException($"UDT 当前接口 {target} 未指回数据块接口 {key}。");
                        }
                        CheckTarget(fbOwners, true);
                        if (realPreset != null)
                        {
                            if (Text(program, 72, 40) != "FB" || One(ownerLinks, Target) != cpu
                                || !Relations(declaration, 76).Contains((0x222610u, key)))
                                throw new InvalidDataException($"初值接口 {key} 未绑定到本 PLC 的 FB 声明。");
                            string section = root!.Elements().Single().Attribute("h") == null ? "Static" : "Input";
                            root = Load(target);
                            if (root.Elements("Member").Where(s => (string?)s.Attribute("Name") == section)
                                .Elements("Member").Count(m => (string?)m.Attribute("ID") == realPreset
                                    && (string?)m.Attribute("RID") == "0x02000008") != 1)
                                throw new NotSupportedException($"V18 的初值 {realPreset} 没有对应到 {section} 中唯一的 Real 成员。");
                        }
                        if (projectVersion == V21.Version && owner.Type == 0x221001 && U32(program, 104) != 0
                            && U32(Segment(program, 104), 5) == 500)
                        {
                            if (!optimized || root != null || Text(program, 72, 40) != "FB" || One(ownerLinks, Target) != cpu)
                                throw new NotSupportedException("尚未核验此 ProDiag 实例的布局、覆盖或 FB 类型。");
                            root = ReadEmptyProDiag(owner, ownerLinks, target, declaration);
                        }
                    }
                    if (root == null || root.Name == instanceValues)
                    {
                        var values = root;
                        root = Load(target, compactSystemFb: system);
                        if (verifiedV20StandardFbs.Contains(target))
                            VerifyV20InstanceImage(block.Value, root);
                        if (projectVersion == V20.Version && (bool?)root.Attribute("V20CompactIo") == true
                            && !Relations(declaration, 76).Contains((0x222610u, key)))
                            throw new InvalidDataException($"优化 FB 声明未指回当前实例 {key}。");
                        if (classicPrintValues) CheckPrintValues(values!, root);
                        if (v14TimerValues)
                        {
                            var fields = root.Elements("Member").Elements("Member")
                                .Select(m => Required(m, "ID")).ToHashSet(StringComparer.Ordinal);
                            foreach (var item in values!.Elements())
                                if (item.Name != instanceValues.Namespace + "V" || item.HasElements
                                    || item.Attributes().Count() != 2 || item.Attribute("v") == null
                                    || item.Attribute("p") is not { } id || !fields.Remove(id.Value))
                                    throw new InvalidDataException($"实例 {key} 的初值记录与 SFB4 成员不符。");
                        }
                    }
                }
                return root;
            }
            return null;
        }
    }
}
