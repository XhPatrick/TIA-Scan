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
        private static void CheckClassicTimerLayout(XElement root)
        {
            if ((int?)root.Element("Offsets")?.Attribute("stdSize") != 176
                || !root.Elements("Member").SelectMany(s => s.Elements("Member").Select(m =>
                    (Required(s, "Name"), Required(m, "Name"), Required(m, "RID"), (int?)m.Attribute("StdO"))))
                .SequenceEqual([("Input", "IN", "0x02000001", 0), ("Input", "PT", "0x0200000B", 16),
                    ("Output", "Q", "0x02000001", 48), ("Output", "ET", "0x0200000B", 64),
                    ("Static", "STATE", "0x02000002", 96), ("Static", "STIME", "0x0200000B", 112),
                    ("Static", "ATIME", "0x0200000B", 144)]))
                throw new InvalidDataException("S7-300 定时器的系统声明与编译布局不符。");
        }

        private void RemoveHiddenGetImInstances(XElement root, ObjectId[] slots, HashSet<int> used, ObjectId owner)
        {
            if (root.Elements("Member").Where(s => (string?)s.Attribute("Name") == "Static").ToArray() is not [var section])
                throw new InvalidDataException("Get_IM_Data 缺少唯一的静态分区。");
            var all = section.Elements("Member").ToArray();
            var hidden = all.Where(m => (string?)m.Attribute("MFlags") == "0").ToArray();
            if ((int?)section.Attribute("n") != all.Length || (int?)section.Attribute("Hidden") != hidden.Length
                || hidden.Length != 2)
                throw new InvalidDataException("Get_IM_Data 的静态隐藏成员数不一致。");
            foreach (var member in hidden)
            {
                int slot = Slot(member, slots);
                var matches = root.Elements("Externals").Elements("ExternalType").Where(e => Slot(e, slots) == slot).ToArray();
                if (matches is not [var binding] || binding.Elements("Usage").ToArray() is not [var usage])
                    throw new InvalidDataException("Get_IM_Data 的隐藏成员与接口用途不唯一。");
                string nativeName = ((string?)member.Attribute("Type"), (string?)member.Attribute("RID")) switch
                {
                    ("GETATTR", "0x0203FFDC") => "GETATTR",
                    ("GETMULTIATTR", "0x0203FFE6") => "GETMULTIATTR_FB_65510_S71500",
                    _ => throw new NotSupportedException("未知的 Get_IM_Data 隐藏类型。")
                };
                var target = index.Read(slots[slot]);
                if (slots[slot].Type != Interface || !used.Add(slot) || (string?)binding.Attribute("BlockClass") != "FB"
                    || Required(binding, "Name") != nativeName || Required(usage, "Path") != Required(member, "ID")
                    || usage.Attribute("Name") != null || usage.Attribute("volStart") == null
                    || One(Relations(target, 72), 0x1200c).Type != 0x221608
                    || !Relations(target, 76).Contains((0x222610u, owner))
                    || !Text(target, 44, 6).StartsWith($"_BIVE:{nativeName}/{(V19S71500 || StandardS71500V16 ? "1.1.4" : "1.1.5")}/", StringComparison.Ordinal))
                    throw new InvalidDataException("Get_IM_Data 的隐藏成员与库声明不一致。");
                binding.Remove();
                member.Remove();
            }
            section.SetAttributeValue("n", all.Length - hidden.Length);
        }

        private void RemoveHiddenSetTimeZoneInstance(XElement root, ObjectId[] slots, HashSet<int> used, ObjectId owner)
        {
            var section = root.Elements("Member").Single(s => (string?)s.Attribute("Name") == "Static");
            var fields = section.Elements("Member").ToArray();
            if ((int?)section.Attribute("Hidden") != 1 || (int?)section.Attribute("n") != fields.Length
                || fields.Where(m => (int?)m.Attribute("MFlags") == 0).ToArray() is not [var hidden]
                || ((string?)hidden.Attribute("Type"), (string?)hidden.Attribute("RID")) != ("SETATTR", "0x0203FFDD"))
                throw new InvalidDataException("SET_TIMEZONE 的隐藏实例与静态分区声明不符。");
            int slot = Slot(hidden, slots);
            var binding = root.Elements("Externals").Elements("ExternalType").Single(e => Slot(e, slots) == slot);
            if (slots[slot].Type != Interface || !used.Add(slot) || (string?)binding.Attribute("Name") != "SETATTR"
                || (int?)binding.Attribute("IsMultiFB") != 1 || binding.Elements("Usage").ToArray() is not [var usage]
                || (string?)usage.Attribute("Path") != Required(hidden, "ID") || usage.Attribute("Name") != null)
                throw new InvalidDataException("SET_TIMEZONE 的隐藏实例用途不符。");
            var target = index.Read(slots[slot]);
            if (Text(target, 44, 6) != "_BIVE:SETATTR/1.0.3/becb33ba-7027-41f1-a288-f4b02e48ae50"
                || One(Relations(target, 72), 0x1200c).Type != 0x221608 || !Relations(target, 76).Contains((0x222610u, owner)))
                throw new InvalidDataException("SET_TIMEZONE 的隐藏实例与库声明不符。");
            binding.Remove();
            hidden.Remove();
            section.SetAttributeValue("n", fields.Length - 1);
        }

        private const string EarlyIecCounter = "_BIVE:IEC_COUNTER/1.0.1/79cc5f9a-540b-4051-95e8-c97eee64879f";

        private XElement ReadEarlyIec(ObjectId declaration, string label)
        {
            string family = Text(index.Read(cpu), 64, 38);
            string revision = (projectVersion, family) switch
            {
                (V14.Version, "S71500.CPU") => "1.0.5",
                (V14.Version, "S71200.CPU") when optimized || p2pDefinitions.Contains(declaration) => "1.0.5",
                (V15_1.Version, "S71200.CPU") when optimized && label is
                    "_BIVE:IEC_TIMER/1.0.6/b68d17d6-3fcc-4468-818a-b36d847990bb" or EarlyIecCounter => "1.0.6",
                (V15.Version or V15_1.Version, "S71500.CPU") when optimized => "1.0.6",
                (V16.Version, "S71500.CPU") when label == V16IecTimer
                    || optimized && label == EarlyIecCounter => "1.0.6",
                (V16.Version, "ET200SP.CPU") when optimized && label == V16IecTimer
                    && systemTypes.GetValueOrDefault(declaration) == "IEC_TIMER" => "1.0.6",
                (V15.Version or V16.Version, "S71200.CPU") => "1.0.6",
                (V18.Version, "S71200.CPU" or "S71500.CPU") => "1.0.7",
                (V19.Version, "S71500.CPU") => "1.0.7",
                (V17.Version, "S71200.CPU" or "S71500.CPU") when optimized => "1.0.7",
                (V18.Version, "ET200SP.CPU")
                    when optimized && systemTypes.GetValueOrDefault(declaration) == "IEC_TIMER" => "1.0.7",
                _ => throw new NotSupportedException($"尚未核验 {family} 在 {projectVersion} 的 IEC 系统实例。")
            };
            if (label == $"_BIVE:IEC_TIMER/{revision}/b68d17d6-3fcc-4468-818a-b36d847990bb")
            {
                var timer = Load(declaration);
                if (!optimized && ((int?)timer.Element("Offsets")?.Attribute("stdSize") != 128
                    || !timer.Elements("Member").Select(m => (int?)m.Attribute("StdO"))
                        .SequenceEqual([0, 32, 64, 96, 97, 98])))
                    throw new InvalidDataException("IEC_TIMER 的标准编译尺寸或成员偏移不符。");
                return TimerInterface(timer, revision == "1.0.7" ? "4112" : "4096");
            }
            bool dcounter = (optimizedS71500V18 || s71500V17 && optimized)
                && label == "_BIVE:IEC_DCOUNTER/1.0.1/fa91776b-f569-44f9-9e13-8904465237dd";
            if (dcounter || (projectVersion != V18.Version || family == "S71200.CPU" || optimizedS71500V18)
                && label == EarlyIecCounter)
            {
                var counter = Load(declaration);
                string countType = dcounter ? "DInt" : "Int";
                CheckCounterFields(counter, countType);
                if (!optimized && ((int?)counter.Element("Offsets")?.Attribute("stdSize") != 48
                    || !counter.Elements("Member").Select(m => (int?)m.Attribute("StdO"))
                        .SequenceEqual([0, 1, 2, 3, 4, 5, 16, 32])))
                    throw new InvalidDataException("IEC_COUNTER 的标准编译尺寸或成员偏移不符。");
                return counter;
            }
            throw new NotSupportedException($"尚未核验 IEC 系统实例 {label} 的可见成员。");
        }

        private const string V20Dcounter = "_BIVE:IEC_DCOUNTER/1.0.2/fa91776b-f569-44f9-9e13-8904465237dd";

        private static void CheckCounterFields(XElement counter, string countType)
        {
            var fields = counter.Elements("Member").Select(f =>
                ((string?)f.Attribute("Name"), (string?)f.Attribute("Type"), (string?)f.Attribute("MFlags")));
            if (!fields.SequenceEqual([("CU", "Bool", "7"), ("CD", "Bool", "7"), ("R", "Bool", "7"),
                ("LD", "Bool", "7"), ("QU", "Bool", "7"), ("QD", "Bool", "7"), ("PV", countType, "7"), ("CV", countType, "7")]))
                throw new NotSupportedException("未知的 IEC_COUNTER 系统接口。");
        }

        private static XElement TimerInterface(XElement native, string hiddenFlags = "4112", string timeType = "Time")
        {
            // V21 exports PT, ET, IN and Q. The implementation also stores ST and RU.
            var fields = native.Elements("Member").ToArray();
            string[] names = ["ST", "PT", "ET", "RU", "IN", "Q"];
            string[] types = [timeType, timeType, timeType, "Bool", "Bool", "Bool"];
            if (!fields.Select(f => (string?)f.Attribute("Name")).SequenceEqual(names) ||
                !fields.Select(f => (string?)f.Attribute("Type")).SequenceEqual(types) ||
                (string?)fields[0].Attribute("MFlags") != hiddenFlags || (string?)fields[3].Attribute("MFlags") != hiddenFlags)
                throw new NotSupportedException("未知的 IEC_TIMER 系统接口。");
            // Keep the compiled extent, including the hidden state and trailing padding.
            return new XElement("Root", fields.Where(f => (string?)f.Attribute("Name") is "PT" or "ET" or "IN" or "Q"),
                native.Element("Offsets"));
        }
    }
}
