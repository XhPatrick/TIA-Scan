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
        private Dictionary<int, XElement> BindExternalTypes(ObjectId key, XElement root, ObjectId[] slots,
            HashSet<int> used, List<(uint Kind, ObjectId Id)> owners, string? currentSystem,
            (bool communication, bool serialModbus, bool modbusClient, bool classicSerial, bool graph, bool classicGraph) flags)
        {
            var (communication, serialModbus, modbusClient, classicSerial, graph, classicGraph) = flags;
            var externals = new Dictionary<int, XElement>();
            foreach (var external in root.Elements("Externals").Elements("ExternalType"))
            {
                int slot = Slot(external, slots);
                ObjectId target = slots[slot];
                string name = Required(external, "Name");
                if (target.Type != Interface)
                    throw new InvalidDataException($"外部类型 {name} 与接口 {key} 的引用不符。");
                var referenced = index.Read(target);
                string label = Text(referenced, 44, 6);
                var referencedOwners = Relations(referenced, 72);
                bool system = One(referencedOwners, 0x1200c).Type == 0x221608;
                if (optimizedS71200V14 && !system && external.Attribute("BlockClass") == null
                    && external.Elements("Usage").Any(u => (string?)u.Attribute("Section") == "InOut")
                    && referencedOwners.Any(r => r.Kind == UsedByBlock && r.Id.Type == 0x221003))
                {
                    var udt = index.Read(One(referencedOwners, UsedByBlock));
                    var links = Relations(udt, 124);
                    if (Text(udt, 80, 41) == "UDT" && TypeName(label) == name
                        && One(links, CurrentInterface) == target && One(links, Target) == cpu
                        && Relations(referenced, 76).Contains((0x222610u, key)))
                        external.SetAttributeValue("InOutUdtNumber", U32(Segment(udt, 104), 33));
                }
                bool v20Serial = v20SerialDeclarations.Contains(key);
                if (v20Serial)
                    BindV20SerialType(key, target, referenced, label, external, system);
                else if (p2pDefinitions.Contains(key))
                    BindV14P2pType(key, target, referenced, label, external, system);
                else if (optimizedS71200V14 && system && currentSystem is ("USS_DRV" or "USS_Drive_Control_FB_631_S71200" or "P2P_USS_BASE"))
                    BindV14UssType(key, currentSystem, external, target, referenced);
                if (system && (name == "TO_PositioningAxis" || SmcV6.ContainsKey(label))
                    && BindMotionExternal(key, target, referenced, root, external, name, label))
                {
                    if (!used.Add(slot) || !externals.TryAdd(slot, external))
                        throw new InvalidDataException($"接口 {key} 多次声明同一运动类型分片。");
                    continue;
                }
                bool publishedFb = optimizedS71200V17 && !system && (string?)external.Attribute("BlockClass") == "FB"
                    && label.StartsWith($"xBIVE:{name}/", StringComparison.Ordinal);
                string nativeName = publishedFb ? name : TypeName(label);
                if (optimizedS71200V14 && system && (name, label) is
                    (("HSC_Count", "_BIVE:HSC_Count/1.0.2/44122886-626d-11e3-bb28-e4786188709b")
                     or ("HSC_Period", "_BIVE:HSC_Period/1.0.2/52f3c474-6266-11e3-ae84-91716188709b")
                     or ("HSC_Frequency", "_BIVE:HSC_Frequency/1.0.2/25579044-6267-11e3-8d04-25726188709b")))
                {
                    if (external.Attribute("BlockClass") != null || !Relations(referenced, 76).Contains((0x222610u, key)))
                        throw new InvalidDataException($"高速计数类型 {name} 与当前接口的库引用不符。");
                    systemTypes[target] = name;
                }
                if (system && name == "TimeTransformationRule" && (optimizedS71200V14 || projectVersion == V17.Version && optimized))
                {
                    if (label != "_BIVE:TimeTransformationRule/1.0.2/3d2a0650-76ef-4d03-b60e-b7799ce11801"
                        || (string?)external.Attribute("BlockClass") != (optimizedS71200V14 ? null : "UDT")
                        || !Relations(referenced, 76).Contains((0x222610u, key)))
                        throw new InvalidDataException($"时区规则 {target} 与当前接口的库引用不符。");
                    systemTypes[target] = name;
                }
                if (serialModbus)
                {
                    if (!system || name != "MB_BASE" || currentSystem == "MB_BASE"
                        || label != "_BIVE:MB_BASE/1.0.2/fc16b4a1-9ce3-4342-ba14-056d6cfa9606"
                        || (string?)external.Attribute("BlockClass") != (optimizedS71200V14 ? null : "FB")
                        || !Relations(referenced, 76).Contains((0x222610u, key)))
                        throw new InvalidDataException($"串行 Modbus 接口 {key} 的基类绑定与库登记不符。");
                    systemTypes[target] = name;
                    external.SetAttributeValue("ModbusOperand", "0x0204043B");
                }
                if (system && (optimizedV18Family == "S71200.CPU" && currentSystem is ("MB_SERVER" or "T_CON" or "T_SEND" or "T_RCV")
                    || projectVersion == V15.Version && optimized && currentSystem is ("MB_SERVER" or "MB_CLIENT" or "T_CON" or "T_SEND" or "T_RCV")))
                    BindS71200ModbusType(key, target, currentSystem, label, referenced, external);
                if (graph && GraphTypeIds.ContainsKey(name))
                {
                    bool graphRegistrationMatches = classicGraph
                        ? external.Attribute("BlockClass") == null && (name, label) is
                            (("GraphTransition", "_BIVE:GraphTransition/1.0.1/ae562a06-e1a1-35ee-1ce1-21f2f3133fbb")
                            or ("GraphStep", "_BIVE:GraphStep/1.0.1/ae3b3033-91f4-033b-5134-66e8c687a416"))
                        : (string?)external.Attribute("BlockClass") == "UDT"
                            && label.StartsWith($"_BIVE:{name}/1.0.1/", StringComparison.Ordinal);
                    if (!system || !graphRegistrationMatches || !Relations(referenced, 76).Contains((0x222610u, key)))
                        throw new InvalidDataException($"GRAPH 类型 {name} 与当前接口的库引用不符。");
                    systemTypes[target] = name;
                }
                bool edge = extendedInterface && optimized && system && name == "R_TRIG"
                    && nativeName is "R_TRIG_1200" or "R_TRIG_1500";
                bool v19Edge = projectVersion == V19.Version && system && name == "R_TRIG" && label == V19EdgeTrigger
                    && (string?)external.Attribute("BlockClass") == "FB" && V19S71500;
                if (v19Edge) systemTypes[target] = nativeName;
                bool standardV21Edge = standardV21S71500 && system && name == "R_TRIG" && label == V21EdgeTrigger
                    && (string?)external.Attribute("BlockClass") == "FB";
                bool nestedEdge = system && ((optimizedEt200V18 || optimizedEt200V16 || optimizedS71500V18 && name == "F_TRIG"
                        || s71500V16 && optimized) && (string?)external.Attribute("BlockClass") == "FB"
                    || s71500V17 && name == "R_TRIG" && (string?)external.Attribute("BlockClass") == "FB"
                        && (int?)external.Parent?.Attribute("MultiFBsVolatileSize") > 0
                    || optimizedS71500V14 && name == "R_TRIG" && (string?)external.Attribute("IsMultiFB") == "1")
                    && (name, label) is (("R_TRIG", "_BIVE:R_TRIG_1500/1.0.3/0878877c-7401-11e1-9706-a2f44724019b")
                        or ("F_TRIG", "_BIVE:F_TRIG_1500/1.0.4/46299997-2808-49e3-8cef-766e6677a0d8"));
                if ((optimizedV18Family == "S71200.CPU" || optimizedS71200V17 || projectVersion == V15.Version && optimized
                    && Text(index.Read(cpu), 64, 38) == "S71200.CPU") && system
                    && ((name, label) == ("R_TRIG", "_BIVE:R_TRIG_1200/1.0.3/0878877c-7401-11e1-9706-a2f44724019b")
                        || projectVersion == V17.Version
                        && (name, label) == ("F_TRIG", "_BIVE:F_TRIG_1200/1.0.4/46299997-2808-49e3-8cef-766e6677a0d8"))
                    && (string?)external.Attribute("BlockClass") == "FB")
                    nestedEdge = true;
                bool optimizedV20FTrig = projectVersion == V20.Version && optimized && system && name == "F_TRIG"
                    && (string?)external.Attribute("BlockClass") == "FB" && (Text(index.Read(cpu), 64, 38), label) is
                        (("S71500.CPU", "_BIVE:F_TRIG_1500/1.0.5/46299997-2808-49e3-8cef-766e6677a0d8")
                        or ("S71200.CPU", "_BIVE:F_TRIG_1200/1.0.5/46299997-2808-49e3-8cef-766e6677a0d8"));
                nestedEdge |= standardV21Edge || optimizedV20FTrig;
                if (nestedEdge)
                {
                    var owner = One(owners, UsedByBlock);
                    var program = index.Read(owner);
                    var ownerLinks = Relations(program, 128);
                    var bindings = Relations(referenced, 76);
                    var namedBlocks = bindings.Where(r => r.Kind == 0x22260b && r.Id.Type == 0x221001)
                        .Select(r => index.Read(r.Id)).Where(fb => Text(fb, 72, 30) == name
                            && Relations(fb, 128).Contains((Target, cpu))).ToArray();
                    if (standardV21Edge)
                    {
                        // V21's CPU-local alias has number zero. Its library FB carries
                        // number 1001 and points at the same published interface.
                        var native = bindings.Where(r => r.Kind == 0x22260b && r.Id.Type == 0x221001)
                            .Select(r => index.Read(r.Id)).Where(fb => Text(fb, 72, 30) == nativeName
                                && Text(fb, 72, 40) == "FB" && Text(fb, 104, 38) == nativeName
                                && U32(Segment(fb, 104), 33) == 1001 && One(Relations(fb, 128), 0x1200c).Type == 0x22101a
                                && One(Relations(fb, 128), 0x22260c) == target);
                        if (native.Count() != 1) throw new InvalidDataException($"触发器 {name} 缺少唯一的编译库 FB。");
                    }
                    if (owner.Type != 0x221001 || Text(program, 72, 40) != "FB"
                        || One(ownerLinks, CurrentInterface) != key || One(ownerLinks, Target) != cpu
                        || !bindings.Contains((0x222610u, key)) || namedBlocks is not [var fb]
                        || Text(fb, 104, 38) != nativeName || Text(fb, 72, 40) != "FB"
                        || U32(Segment(fb, 104), 33) != (standardV21Edge ? 0u : name == "R_TRIG" ? 1001u : 1002u)
                        || One(Relations(fb, 128), 0x22260c) != target)
                        throw new InvalidDataException($"触发器 {name} 与当前 PLC 的 FB 和库接口不符。");
                    systemTypes[target] = nativeName;
                }
                bool communicationAlias = optimizedV21 && system && IsCommunicationInterface(label)
                    && (name, nativeName) is (("TRCV_C", "TRCVC") or ("TSEND_C", "TSENDC"));
                string? blockClass = (string?)external.Attribute("BlockClass");
                if (projectVersion == V20.Version && !optimized && !system && blockClass == "UDT")
                {
                    // The member RID and BlockClass both come from the caller. Cross-check the
                    // referenced declaration with its current PLC type before using its offsets.
                    var owner = One(referencedOwners, UsedByBlock);
                    if (owner.Type != 0x221003)
                        throw new InvalidDataException($"V20 标准接口将 {name} 声明为 UDT，但其当前所有者不是 PLC 数据类型。");
                    var udt = index.Read(owner);
                    var links = Relations(udt, 124);
                    if (One(links, CurrentInterface) != target || One(links, Target) != cpu
                        || One(links, 0x1200c) != One(referencedOwners, 0x1200c)
                        || referencedOwners.Any(r => r.Kind == 0x22260d && r.Id != owner)
                        || Text(udt, 80, 41) != "UDT" || Text(udt, 80, 31) != name)
                        throw new InvalidDataException($"V20 标准 UDT {name} 与当前 PLC 的类型声明不符。");
                }
                bool counterSlot = standardV21S71500 && name == "IEC_COUNTER" && blockClass == null
                    && (string?)external.Attribute("OffsetCRC") == "0x896C2E50";
                bool standardLibrary = system && IsV21StandardLibrary(key, referenced, label, name, counterSlot ? "UDT" : blockClass);
                bool diagnostic = system && BindV21Diagnostic(key, target, referenced, label, name, external);
                if (diagnostic) name = Required(external, "Name");
                if (standardLibrary)
                {
                    if (counterSlot)
                    {
                        blockClass = "UDT";
                        external.SetAttributeValue("BlockClass", blockClass);
                    }
                    communicationAlias |= name is "TSEND_C" or "TRCV_C";
                    systemTypes[target] = name;
                    if (blockClass == "FB") external.SetAttributeValue("VerifiedVolatileFb", true);
                }
                bool recordTransfer = system && blockClass == "FB" && (V19S71500 && (name, label) is
                    (("RDREC" or "8C8EEF40-7169-43B8-A385-69CBF8C82DCE", V19ReadRecord) or ("WRREC", V19WriteRecord))
                    || standardLibrary && nativeName is ("RDREC" or "WRREC") || diagnostic && name == "RDREC"
                    || IsV16ReadRecord(name, label) && Relations(referenced, 76).Contains((0x222610u, key)));
                if (recordTransfer)
                {
                    name = nativeName;
                    external.SetAttributeValue("Name", name);
                    systemTypes[target] = name;
                }
                bool pidCompact = system && BindV16Pid(external, key, target, referenced, label);
                bool safetyAlias = system && BindOptimizedSafetyType(key, target, referenced, label, external);
                bool libraryAlias = safetyAlias || diagnostic || system && (V19S71500 || standardLibrary || (s71500V16 && name == "GEOADDR" || StandardS71500V16 && IsV16DiagnosticType(name))
                    && Relations(referenced, 76).Contains((0x222610u, key)))
                    && TryBindLibraryAlias(external, label, target, name);
                bool v19Communication = system && IsV19Communication(name, blockClass, label);
                bool s71200Socket = system && BindS71200Socket(key, target, referenced, currentSystem, name, blockClass, label);
                if (s71200Socket || system && IsV16SocketType(name, blockClass, label) && Relations(referenced, 76).Contains((0x222610u, key)))
                {
                    name = nativeName;
                    external.SetAttributeValue("Name", name);
                    systemTypes[target] = name;
                }
                if (v19Communication)
                {
                    systemTypes[target] = name;
                    communicationAlias = name != nativeName;
                }
                if (system && ((optimizedS71500V18 || s71500V17 && optimized && (currentSystem == "TSEND_C" || name is "TRCV" or "TSEND_C"))
                        && V18Communication.TryGetValue(label, out var registered) && registered == (name, blockClass)
                    || (optimizedS71200V17 && currentSystem is ("TSEND_C" or "TRCV_C")
                        || optimizedS71200V16 && currentSystem == "TRCV_C") && IsV17ConnectionChild(label, name, blockClass))
                    && Relations(referenced, 76).Contains((0x222610u, key)))
                {
                    systemTypes[target] = name;
                    communicationAlias = name != nativeName;
                }
                if (optimizedEt200V18 && system && name == "TCON_Param"
                    && label == "_BIVE:TCON_Param/1.0.4/74f83f3a-0b64-4f9f-bd53-107a5fbb0c1a"
                    && (string?)external.Attribute("BlockClass") == "UDT"
                    && Relations(referenced, 76).Contains((0x222610u, key)))
                    systemTypes[target] = name;
                bool getImAlias = optimizedV21 && system && name == "GET_IM_DATA" && nativeName == "GET_IM_DATA_FB_801_S71500";
                bool nestedTon = projectVersion == V14.Version && !optimized && system && name == "TON_SFB"
                    && nativeName == "TON" && (string?)external.Attribute("IsMultiFB") == "1";
                bool nestedGetPut = (optimizedS71500V18 || optimizedS71200V16) && system
                    && (string?)external.Attribute("BlockClass") == "FB"
                    && (name, nativeName) is (("GET_SFB", "GET_SFB_PART") or ("PUT_SFB", "PUT_SFB_PART"));
                bool classicAlias = !optimized && system && name == nativeName
                    && (projectVersion == V16.Version
                        && nativeName is ("GET_E" or "PUT_E" or "GET_SFB_PART_CLASSIC" or "PUT_SFB_PART_CLASSIC")
                        || standardV14Family == "S7300.CPU" && currentSystem is ("GET_E" or "PUT_E" or "GET_S" or "PUT_S")
                        && nativeName is ("GET_SFB_PART_CLASSIC" or "PUT_SFB_PART_CLASSIC"));
                if (classicAlias)
                {
                    name = BindClassicGetPut(key, target, label, referenced, external);
                    external.SetAttributeValue("Name", name);
                }
                if (nestedTon || nestedGetPut)
                {
                    CheckNestedSystemFb(key, owners, target, referenced);
                    systemTypes[target] = name;
                    name = name[..^"_SFB".Length];
                    external.SetAttributeValue("Name", name);
                }
                if (nativeName != name && !edge && !v19Edge && !libraryAlias && !pidCompact && !nestedEdge && !nestedGetPut && !classicAlias && !communicationAlias && !getImAlias)
                    throw new InvalidDataException($"外部类型 {name} 与接口 {key} 的引用不符。");
                if (optimizedS71200V151 && system && label == ModbusServerV151)
                {
                    if (blockClass != "FB") throw new InvalidDataException($"Modbus 接口 {target} 的块类别不符。");
                    CheckNestedSystemFb(key, owners, target, referenced);
                    external.SetAttributeValue("ModbusOperand", "0x0205043D");
                }
                if (currentSystem == "CNT2RDPN" || classicSerial)
                {
                    string recordBlock = currentSystem == "P_PRINT" ? "WRREC" : "RDREC";
                    if (!system || slot != (classicSerial ? 7 : 5) || name != recordBlock + "_CLASSIC"
                        || (string?)external.Attribute("BlockClass") != "FB")
                        throw new InvalidDataException($"系统接口 {key} 的 {recordBlock} 引用不符。");
                    var programs = Relations(referenced, 76).Where(r => r.Kind == 0x22260b && r.Id.Type == 0x221001
                        && Relations(index.Read(r.Id), 128).Contains((Target, cpu))).ToList();
                    CheckSystemFb(key, target, referenced, One(programs, 0x22260b), nested: true);
                    name = recordBlock;
                    external.SetAttributeValue("Name", name);
                }
                bool v14IpParameter = optimizedS71200V14 && blockClass == null && IsV14ConnectionType(currentSystem, name, label);
                if (system && (v14IpParameter || blockClass == "UDT"
                    && (name, label) is
                        (("TCON_IP_v4", ConnectionIpV4)
                        or ("IP_V4", "_BIVE:IP_V4/1.0.4/f15b07cd-322f-410d-b967-3a660fa81f60"))
                    && (s71500V16 || projectVersion == V19.Version && V19S71500
                        || projectVersion == V15.Version && optimized && currentSystem == "TCON_IP_v4" && name == "IP_V4"
                        || optimizedS71200V151 || optimizedS71200V16 && currentSystem == "TCON_IP_v4" && name == "IP_V4"
                        || (projectVersion, optimized, Text(index.Read(cpu), 64, 38)) is
                        ((V18.Version, _, "S71200.CPU") or (V17.Version, true, "S71200.CPU")
                        or (V17.Version or V18.Version, true, "S71500.CPU")))))
                {
                    if (projectVersion != V19.Version && !Relations(referenced, 76).Contains((0x222610u, key)))
                        throw new InvalidDataException($"通信类型 {name} 的库声明未指回引用接口 {key}。");
                    if (v14IpParameter) external.SetAttributeValue("BlockClass", "UDT");
                    systemTypes[target] = name;
                }
                bool standardV14MultiFb = !system && standardV14Family is ("S7300.CPU" or "S71500.CPU")
                    && blockClass == null && (string?)external.Attribute("IsMultiFB") == "1";
                bool volatileV20Fb = !system && blockClass == "FB" && V20VolatileParent(root, owners)
                    && external.Elements("Usage").Any(u => (long?)u.Attribute("volStart") is > 0);
                bool standardV20Fb = projectVersion == V20.Version && !optimized && !system && blockClass == "FB"
                    && Text(index.Read(cpu), 64, 38) == "S71500.CPU" && (long?)root.Element("Offsets")?.Attribute("stdSize") > 0
                    && (int?)external.Parent?.Attribute("MultiFBCount") > 0 && owners.Any(r => r.Kind == UsedByBlock && r.Id.Type == 0x221001);
                bool checkedUserFb = !system && (projectVersion == V19.Version || standardV21S71500 || volatileV20Fb || standardV20Fb) && blockClass == "FB";
                bool numberedFb = OptimizedNumberedFb || optimizedS71500V151
                    && (string?)root.Element("Offsets")?.Attribute("Flags") == "0x497"
                    && (int?)external.Parent?.Attribute("MultiFBCount") > 0;
                // The verified V20 edge binding must retain the CPU-specific FB name for operand checks.
                if (extendedInterface && system && !standardLibrary && !diagnostic && !safetyAlias && !optimizedV20FTrig && !s71200Socket && !v20Serial)
                {
                    if (optimizedG2V20 && name is ("TCON_IP_v4" or "DTL"))
                        CheckRegisteredType(key, target, referenced);
                    if (projectVersion == V20.Version && optimized && name == "IEC_TIMER" && blockClass == "UDT"
                        && (referenced[26], referenced[27]) == (9, 4) && Text(index.Read(cpu), 64, 38) == "S71200.CPU"
                        && label == "_BIVE:IEC_TIMER/1.0.8/b68d17d6-3fcc-4468-818a-b36d847990bb")
                    {
                        CheckRegisteredType(key, target, referenced);
                        external.SetAttributeValue("V20PulseTimer", true);
                    }
                    string version = name switch
                    {
                        "IEC_TIMER" => "1.0.8",
                        "IEC_COUNTER" => "1.0.2",
                        "IEC_DCOUNTER" when projectVersion == V20.Version && optimized && label == V20Dcounter
                            && blockClass == "UDT" && Text(index.Read(cpu), 64, 38) == "S71500.CPU"
                            && Relations(referenced, 76).Contains((0x222610u, key)) => "1.0.2",
                        "R_TRIG" when edge || standardV21Edge => "1.0.4",
                        "DTL" when !optimizedG2V20 || blockClass == "UDT"
                            && label == "_BIVE:DTL/1.0.3/e1abdd20-c0b2-41a8-b93b-3eb5dce20d6b" => "1.0.3",
                        _ when projectVersion == V20.Version && graph && GraphTypeIds.ContainsKey(name)
                            && name.EndsWith("_V2", StringComparison.Ordinal) => "1.0.1",
                        "TCON_IP_v4" when optimizedG2V20 && blockClass == "UDT" && label == V20Connection => "1.0.10",
                        "TCON_IP_v4" when optimizedV21 => "1.0.10",
                        "TADDR_Param" when optimizedV21 => "1.0.4",
                        "IP_V4" when v20S71200Connection && currentSystem == "TCON_IP_v4" && blockClass == "UDT"
                            && label == "_BIVE:IP_V4/1.0.5/f15b07cd-322f-410d-b967-3a660fa81f60"
                            && Relations(referenced, 76).Contains((0x222610u, key)) => "1.0.5",
                        "IP_V4" when optimizedV21 => "1.0.5",
                        "GET_IM_DATA" when getImAlias && Relations(referenced, 76).Contains((0x222610u, key)) => "1.3.7",
                        "MB_DataArea" when optimizedG2V20 && currentSystem == "MBSERVER" && blockClass == "UDT"
                            && label == G2MbDataArea && Relations(referenced, 76).Contains((0x222610u, key)) => "1.0.4",
                        _ when optimizedS71200V20 && currentSystem is ("TSEND_C" or "TRCV_C") && blockClass == "FB"
                            && V20SocketVersion(name, label) is { } socketVersion && Relations(referenced, 76).Contains((0x222610u, key))
                            => socketVersion,
                        _ when v20S71200Connection && communication && IsCommunicationInterface(label)
                            && V21StandardLibraries.ContainsKey(label) && Relations(referenced, 76).Contains((0x222610u, key))
                            => CommunicationVersions[nativeName],
                        "IM0_Data" or "IM0_Version" when optimizedV21 && Relations(referenced, 76).Contains((0x222610u, key)) => "1.0.2",
                        _ when optimizedV21 && (communication || name is "TRCV_C" or "TSEND_C")
                            && IsCommunicationInterface(label) && Relations(referenced, 76).Contains((0x222610u, key))
                            => CommunicationVersions[nativeName],
                        _ => throw new NotSupportedException($"尚未核验系统类型 {name} 的可见成员。")
                    };
                    if ((!optimized && name is not ("DTL" or "IEC_TIMER") && !standardV21Edge)
                        || !label.StartsWith($"_BIVE:{nativeName}/{version}/", StringComparison.Ordinal))
                        throw new NotSupportedException($"尚未核验系统类型 {name} 的此版本或标准布局。");
                    systemTypes[target] = standardV21Edge ? nativeName : name;
                }
                else if (standardV14MultiFb || checkedUserFb || !system && (extendedInterface && optimized || numberedFb)
                    && blockClass == "FB")
                {
                    var fbOwner = One(referencedOwners, publishedFb ? 0x22260du : UsedByBlock);
                    if (fbOwner.Type != 0x221001)
                        throw new InvalidDataException($"嵌套类型 {name} 未指向用户 FB。");
                    var fb = index.Read(fbOwner);
                    var fbLinks = Relations(fb, 128);
                    if (publishedFb)
                        CheckPublishedFb(key, target, referenced, referencedOwners, fbOwner);
                    else if (One(fbLinks, CurrentInterface) != target)
                        throw new InvalidDataException($"嵌套 FB {name} 的当前接口与声明不一致。");
                    if (standardV14MultiFb || checkedUserFb || numberedFb)
                    {
                        if (One(fbLinks, Target) != cpu || (!publishedFb && Text(fb, 72, 30) != name) || Text(fb, 72, 40) != "FB"
                            || !checkedUserFb && !Relations(referenced, 76).Contains((0x222610u, key)))
                            throw new InvalidDataException($"嵌套 FB {name} 与当前 PLC 或引用接口不符。");
                        external.SetAttributeValue("UserFbNumber", U32(Segment(fb, 104), 33));
                    }
                    nestedFbs.Add(target);
                }
                // Some optimized FBs retain the IEC_TIMER slot and Usage without BlockClass.
                bool earlyNestedIec = system && ((projectVersion, blockClass) is
                        ((V14.Version or V19.Version, null) or (V15.Version or V15_1.Version or V16.Version or V17.Version or V18.Version or V19.Version, "UDT"))
                        || blockClass == null && (s71500V16 && optimized && label == V16IecTimer
                            || optimizedV18Family == "S71200.CPU" && label == V19IecTimer))
                    && owners.Any(r => r.Kind == UsedByBlock &&
                        (projectVersion, r.Id.Type, optimized, Text(index.Read(cpu), 64, 38), name) is
                            ((V14.Version, 0x221001, true, "S71200.CPU", "IEC_TIMER" or "IEC_COUNTER")
                            or (V14.Version, 0x221001, _, "S71500.CPU", "IEC_TIMER")
                            or (V14.Version, 0x221001, true, "S71500.CPU", "IEC_COUNTER")
                            or (V15.Version, 0x221001, _, "S71200.CPU", "IEC_TIMER")
                            or (V15_1.Version, 0x221001, true, "S71200.CPU", "IEC_TIMER")
                            or (V15_1.Version, 0x221001, true, "S71500.CPU", "IEC_TIMER" or "IEC_COUNTER")
                            or (V16.Version, 0x221001, _, "S71500.CPU", "IEC_TIMER")
                            or (V16.Version, 0x221001, true, "ET200SP.CPU", "IEC_TIMER")
                            or (V16.Version, 0x221001, true, "S71500.CPU", "IEC_COUNTER")
                            or (V16.Version or V17.Version, 0x221001, true, "S71200.CPU", "IEC_TIMER")
                            or (V17.Version, 0x221001, true, "S71500.CPU", "IEC_TIMER" or "IEC_COUNTER")
                            or (V18.Version, 0x221001, true, "S71200.CPU", "IEC_TIMER" or "IEC_COUNTER")
                            or (V18.Version, 0x221001, _, "S71500.CPU", "IEC_TIMER")
                            or (V19.Version, 0x221001, _, "S71500.CPU", "IEC_TIMER" or "IEC_COUNTER")
                            or (V18.Version, 0x221001, true, "ET200SP.CPU", "IEC_TIMER")
                            or (V18.Version, 0x221003, _, "S71200.CPU", "IEC_TIMER" or "IEC_COUNTER")));
                if (earlyNestedIec)
                {
                    var owner = One(owners, UsedByBlock);
                    var program = index.Read(owner);
                    bool udt = owner.Type == 0x221003;
                    var parentLinks = Relations(program, udt ? 124 : 128);
                    if ((udt ? Text(program, 80, 41) != "UDT" : Text(program, 72, 40) != "FB")
                        || One(parentLinks, CurrentInterface) != key || One(parentLinks, Target) != cpu
                        || !(projectVersion == V19.Version &&
                            (label == V19IecTimer || label == "_BIVE:IEC_COUNTER/1.0.1/79cc5f9a-540b-4051-95e8-c97eee64879f"))
                            && !Relations(referenced, 76).Contains((0x222610u, key))
                            && !V16TimerHasUse(referenced, label, key))
                        throw new InvalidDataException($"IEC 类型 {name} 与当前 PLC 的接口引用不符。");
                    systemTypes[target] = name;
                }
                if (system && optimizedS71200V14 && blockClass == null && name == "IEC_TIMER"
                    && owners.Any(r => r.Kind == UsedByBlock && r.Id.Type == Db))
                {
                    if (!Relations(referenced, 76).Contains((0x222610u, key)))
                        throw new InvalidDataException($"IEC_TIMER 未指回全局 DB 接口 {key}。");
                    systemTypes[target] = name;
                    earlyNestedIec = true;
                }
                bool clientTimer = (modbusClient || p2pDefinitions.Contains(key)) && name == "IEC_TIMER";
                XElement child;
                if (safetyAlias && blockClass == "FB")
                    child = VisibleSafetyInterface(target, referenced, true);
                else if (pidCompact)
                    child = ReadV16PidInterface(target, referenced, external);
                else if (optimizedS71500V18 && system && MotionV2Numbers.TryGetValue(name, out uint motionNumber))
                {
                    child = ReadMotionV2(key, target, external, referenced, motionNumber);
                    systemTypes[target] = name;
                }
                else
                    child = earlyNestedIec || clientTimer && !optimizedV21 && !optimizedG2V20
                        ? ReadEarlyIec(target, label) : Load(target, compactSystemFb: nestedTon || libraryAlias);
                if ((standardV14MultiFb || checkedUserFb) && (One(referencedOwners, Target) != cpu
                    || (string?)child.Element("Offsets")?.Attribute("CRC") != Required(external, "OffsetCRC")))
                    throw new InvalidDataException($"嵌套 FB {name} 与标准实例编译布局不符。");
                if (volatileV20Fb)
                    BindV20VolatileInstances(key, One(owners, UsedByBlock), One(referencedOwners, UsedByBlock), external, child);
                if (standardV20Fb)
                {
                    var bindings = child.Elements("Externals").Elements("ExternalType").ToDictionary(e => (int)e.Attribute("SubPartIndex")!);
                    VerifyV20StandardFb(target, One(referencedOwners, UsedByBlock), child, bindings);
                    v20StandardFbBindings.Add(external);
                }
                if (nestedTon && (string?)child.Element("Offsets")?.Attribute("stdSize") != "176")
                    throw new InvalidDataException($"嵌套 TON 接口 {target} 的编译尺寸不符。");
                if (standardV21Edge && (child.Element("Offsets") is not { } edgeLayout
                    || edgeLayout.Attribute("stdSize") != null || (uint?)edgeLayout.Attribute("volSize") != 80
                    || (string?)edgeLayout.Attribute("CRC") != "0xA3F166BE"))
                    throw new InvalidDataException($"触发器接口 {target} 的易失布局与编译声明不符。");
                if (standardV21Edge || standardV21S71500 && checkedUserFb
                    && child.Element("Offsets") is { } childLayout && childLayout.Attribute("stdSize") == null
                    && (long?)childLayout.Attribute("volSize") is > 0 && external.Elements("Usage").Any()
                    && external.Elements("Usage").All(u => (long?)u.Attribute("volStart") is >= 0))
                {
                    external.SetAttributeValue("VerifiedVolatileFb", true);
                }
                if ((bool?)external.Attribute("VerifiedVolatileFb") == true)
                {
                    child.SetAttributeValue("VerifiedVolatileFb", true);
                    child.SetAttributeValue("SymbolicStorage", true);
                }
                if (extendedInterface && system && name == "IEC_DCOUNTER")
                    CheckCounterFields(child, "DInt");
                if (v20S71200Connection && system && name == "IP_V4")
                    CheckV20Address(child);
                if (extendedInterface && system && name == "IEC_TIMER")
                {
                    child = TimerInterface(child);
                    if (projectVersion == V21.Version && !optimized)
                        external.SetAttributeValue("SystemArrayType", name);
                }
                if ((v19Edge || standardV21Edge || recordTransfer || libraryAlias || v19Communication && blockClass == "FB") && !optimized
                    && child.Element("Offsets") is { } layout && layout.Attribute("stdSize") == null
                    && layout.Attribute("volSize") != null)
                    child.SetAttributeValue("SymbolicStorage", true);
                parts.TryAdd(target.ToString(), child);
                var link = new XElement("External", new XAttribute("Name", name), new XAttribute("Key", target));
                if (optimizedV21 && system && name == "DTL" && blockClass == "UDT"
                    && Text(index.Read(cpu), 64, 38) == "S71500.CPU"
                    && label == "_BIVE:DTL/1.0.3/e1abdd20-c0b2-41a8-b93b-3eb5dce20d6b"
                    && Relations(referenced, 76).Contains((0x222610u, key))
                    && (string?)child.Element("Offsets")?.Attribute("CRC") == "0x41BDC97D")
                    external.SetAttributeValue("OptimizedDtlFields", true);
                if (system && name == "DTL" &&
                    ((((projectVersion, optimized, Text(index.Read(cpu), 64, 38)) is
                        (V15.Version, false, "S71200.CPU") or (V14.Version or V17.Version or V18.Version, true, "S71200.CPU")
                        or (V19.Version, false, "S71500.CPU"))
                        && label == "_BIVE:DTL/1.0.2/e1abdd20-c0b2-41a8-b93b-3eb5dce20d6b"
                        && Relations(referenced, 76).Contains((0x222610u, key)))
                    || (projectVersion == V19.Version && optimized
                        && label.StartsWith("_BIVE:DTL/1.0.2/", StringComparison.Ordinal))
                    || (projectVersion == V21.Version && !optimized
                        && label.StartsWith("_BIVE:DTL/1.0.3/", StringComparison.Ordinal))))
                    link.SetAttributeValue("ExpandValueAtSlot", slot);
                root.Add(link);
                if (!used.Add(slot) || !externals.TryAdd(slot, external))
                    throw new InvalidDataException($"接口 {key} 多次声明同一外部类型分片。");
            }
            return externals;
        }
    }
}
