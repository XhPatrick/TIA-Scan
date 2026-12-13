using System.Globalization;
using System.IO.Compression;
using System.Xml;
using System.Xml.Linq;
using static Ss.OfflineDb.NativeIndex;

namespace Ss.OfflineDb;

internal static partial class NativeProject
{
    private sealed partial class InterfaceReader(NativeIndex index, ObjectId cpu,
        Dictionary<uint, string> operandTypes, Dictionary<string, XElement> parts, string projectVersion, bool optimized)
    {
        private readonly bool extendedInterface = projectVersion is V20.Version or V21.Version;
        private readonly bool standardV21S71500 = projectVersion == V21.Version && !optimized
            && Text(index.Read(cpu), 64, 38) == "S71500.CPU";
        private readonly bool optimizedV21S71500 = projectVersion == V21.Version && optimized
            && Text(index.Read(cpu), 64, 38) == "S71500.CPU";
        private readonly HashSet<ObjectId> visiting = [];
        private readonly Dictionary<ObjectId, XElement> complete = [];
        private readonly Dictionary<ObjectId, string> systemTypes = [];
        private readonly HashSet<ObjectId> nestedFbs = [];
        private const string CounterChannelV2 = "_BIVE:CNT2_CHANTYPE/2.0.4/d246c3bc-8dcd-4e59-89ae-63023b7059ea";
        private const string ConnectionIpV4 = "_BIVE:TCON_IP_v4/1.0.9/b9e06085-deb7-4f58-8aef-dba917eece22";
        private const string ClassicPrint = "_BIVE:P_PRINT/2.1.0/ea726e1d-2b31-4536-b57b-59760e22bc37";

        private static readonly Dictionary<string, string> CommunicationVersions = new(StringComparer.Ordinal)
        {
            ["TRCVC"] = "3.2.4", ["TSENDC"] = "3.2.4", ["T__CON"] = "4.0.4",
            ["T_DIAG"] = "1.2.1", ["TDiag_Status"] = "1.0.3", ["T__RCV"] = "4.0.2",
            ["T__SEND"] = "4.0.2", ["T_DISCON"] = "2.1.12", ["T_RESET"] = "1.2.1", ["VAREF"] = "1.0.4"
        };

        private static readonly Dictionary<string, string> GraphTypeIds = new(StringComparer.Ordinal)
        {
            ["GraphTransition"] = "0x02080003", ["GraphStep"] = "0x02080001",
            ["G7_RTDataPlus_V2"] = "0x0208004B", ["G7_TransitionPlus_V2"] = "0x02080047",
            ["G7_StepPlus_V2"] = "0x02080046", ["G7_MOPPlus_V2"] = "0x0208004D",
            ["G7_SQFlagsPlus_V2"] = "0x0208004C", ["G7_OffsetsPlus_V2"] = "0x0208004F",
            ["G7_RTDataPlus_V6"] = "0x02080088", ["G7_TransitionPlus_V6"] = "0x0208008B",
            ["G7_StepPlus_V6"] = "0x0208008A", ["G7_MOPPlus_V6"] = "0x02080085",
            ["G7_SQFlagsPlus_V6"] = "0x02080089", ["G7_OffsetsPlus_V6"] = "0x02080086",
            ["G7_GCFlagsPlus_V6"] = "0x02080082"
        };

        private static bool IsCommunicationInterface(string label)
        {
            if (!label.StartsWith("_BIVE:", StringComparison.Ordinal)) return false;
            var parts = label[6..].Split('/');
            return parts.Length == 3 && CommunicationVersions.GetValueOrDefault(parts[0]) == parts[1];
        }

        internal XElement Load(ObjectId key, ObjectId? block = null, ObjectId? template = null, bool compactSystemFb = false)
        {
            if (key.Type != Interface) throw new NotSupportedException($"未知的 DB 接口对象 {key}。");
            if (complete.TryGetValue(key, out var prior)) return prior;
            if (!visiting.Add(key)) throw new InvalidDataException($"接口 {key} 循环引用。");
            var bytes = index.Read(key);
            var owners = Relations(bytes, 72);
            if (block.HasValue && One(owners, UsedByBlock) != block.Value)
                throw new InvalidDataException($"当前接口 {key} 未指回其 DB。");
            CheckTarget(owners, block.HasValue);
            var slots = Relations(bytes, 76).Where(r => r.Kind == UsedParts).Select(r => r.Id).ToArray();
            bool standardShortGlobal = projectVersion is V15.Version or V16.Version
                && !optimized && block is { Type: 0x221002 } && template == null
                && (slots.Length == 0 || slots.Length == 1 && slots[0] == default)
                && (projectVersion, Text(index.Read(cpu), 64, 38)) is
                    ((V15.Version, "S71200.CPU") or (V16.Version, "S7300.CPU"));
            bool safetyGlobal = optimizedS71200V20 && block is { Type: Db } global && template == null
                && slots.Length == 0 && Text(index.Read(global), 84, 41) == "DB.Safety";
            var root = Payload(bytes, true, standardShortGlobal || safetyGlobal);
            if (safetyGlobal && root is { HasElements: false })
                CheckEmptySafetyDb(block!.Value, key);
            var instance = ReadInstance(key, block, template, slots, root);
            if (instance != null)
                root = instance;
            else
            {
                if (template != null)
                    throw new NotSupportedException($"实例 DB 接口 {key} 含尚未核验的自有声明。");
                ReadDeclaration(key, bytes, owners, slots, root!, compactSystemFb);
                if (projectVersion == V16.Version && !optimized && block is { Type: Db } standardDb && slots.Length == 0)
                    CheckV16ScalarAddresses(standardDb, root!);
            }
            if (optimized && block is { Type: Db } dataBlock && projectVersion is (V18.Version or V19.Version or V20.Version or V21.Version)
                && Text(index.Read(cpu), 64, 38) is ("S71200.CPU" or "S71500.CPU"))
                root = CompilerDbInterface(dataBlock, key, bytes, slots, template, root!);
            visiting.Remove(key);
            complete.Add(key, root!);
            return root!;
        }
    }
}
