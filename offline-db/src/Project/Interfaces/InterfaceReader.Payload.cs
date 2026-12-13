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
        private static string TypeName(string raw)
        {
            if (!raw.StartsWith("_BIVE:", StringComparison.Ordinal) || raw.IndexOf('/') < 7)
                throw new NotSupportedException("无法识别引用类型的原生名称。");
            return raw[6..raw.IndexOf('/')];
        }

        private static string Required(XElement el, string name) =>
            (string?)el.Attribute(name) ?? throw new InvalidDataException($"接口声明缺少 {name}。");

        private static XElement RequiredSection(XElement root, string name) =>
            root.Elements("Member").Where(m => Required(m, "Name") == name).ToArray() switch
            {
                [var section] => section,
                [] => throw new InvalidDataException($"接口声明缺少 {name} 分区。"),
                _ => throw new InvalidDataException($"接口声明包含重复的 {name} 分区。")
            };

        private XElement? Payload(byte[] bytes, bool isRoot, bool allowShortGlobal = false)
        {
            var segment = Segment(bytes, isRoot ? 64 : 60);
            int header = checked((int)U32(segment, 4));
            if (header != (extendedInterface ? 24 : 22)) throw new NotSupportedException("原生接口头与工程版本不一致。");
            int packet = header + 46;
            bool v14Constant = projectVersion == V14.Version && optimized && !isRoot && segment[9] == 39;
            bool shortGlobal = allowShortGlobal && segment[9] == 2;
            if (v14Constant || shortGlobal)
            {
                int prefix = checked((int)U32(segment, extendedInterface ? 16 : 14));
                if (prefix == header + 44 && segment[prefix] < 128 && segment[prefix] == segment.Length - prefix)
                {
                    packet = prefix + 1;
                    if (shortGlobal)
                    {
                        var empty = ReadPagedXml(segment[packet..]);
                        bool validShape = projectVersion == V15.Version
                            ? empty.Nodes().ToArray() is [XElement extension] && extension.Name == "ExtensionMemory"
                                && !extension.HasAttributes && !extension.Nodes().Any()
                                && (string?)empty.Attribute("RIdSlots") == "0" && empty.Attributes().Count() == 2
                            : !empty.Nodes().Any() && (optimizedS71200V20
                                ? empty.Attributes().Count() == 2 && (string?)empty.Attribute("RIdSlots") == "0"
                                : empty.Attributes().Count() == 1);
                        if (empty.Name != "Root" || !validShape
                            || !Guid.TryParseExact((string?)empty.Attribute("InterfaceGuid"), "D", out _))
                            throw new NotSupportedException("尚未核验的 DB 短接口。");
                        return empty;
                    }
                }
            }
            int length = checked((int)U32(segment, packet + 1));
            if (length == 0)
            {
                if (segment[9] != 100) throw new InvalidDataException("声明接口缺少 XML 数据。");
                return null;
            }
            return ReadPagedXml(segment[packet..]);
        }

        private static XElement ReadPagedXml(ReadOnlySpan<byte> segment)
        {
            int length = checked((int)U32(segment, 1));
            byte encoding = Slice(segment, 0, 1)[0];
            var data = Slice(segment, 24, segment.Length - 24);
            if (encoding == 0 && data.Length == length)
            {
                using var xml = new MemoryStream(data.ToArray(), false);
                return XElement.Load(xml);
            }
            if (encoding != 1) throw new NotSupportedException("未知的原生接口数据编码或长度。");
            int pages = checked((int)U32(segment, 15));
            // Each set bit denotes an inline page. The V18 elevator DBs use six.
            if (pages is < 1 or > 32 || pages != (length - 1) / 4096 + 1
                || segment[19] != pages || U32(segment, 20) != uint.MaxValue >> (32 - pages))
                throw new NotSupportedException("未知的原生接口压缩页表。");
            int pageTableBytes = (pages - 1) * 4;
            if (Slice(data, 0, pageTableBytes).IndexOfAnyExcept((byte)0) >= 0)
                throw new NotSupportedException("原生接口包含未经支持的压缩页引用。");
            using var source = new MemoryStream(data[pageTableBytes..].ToArray(), false);
            using var reader = new BinaryReader(source);
            using var expanded = new MemoryStream(pages * 4096);
            for (int page = 0; page < pages; page++)
            {
                int count = reader.Read7BitEncodedInt();
                if (count <= 0 || count > source.Length - source.Position) throw new InvalidDataException("压缩接口分片长度无效。");
                using var chunk = new MemoryStream(reader.ReadBytes(count), false);
                using var zlib = new ZLibStream(chunk, CompressionMode.Decompress);
                long before = expanded.Length;
                zlib.CopyTo(expanded);
                if (expanded.Length - before != 4096)
                    throw new InvalidDataException("原生接口的解压页长度不一致。");
            }
            if (source.Position != source.Length)
                throw new InvalidDataException("解压后的接口长度不一致。");
            expanded.SetLength(length);
            expanded.Position = 0;
            return XElement.Load(expanded);
        }
    }
}
