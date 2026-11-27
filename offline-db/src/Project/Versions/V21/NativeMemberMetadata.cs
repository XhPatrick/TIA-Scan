using System.Xml.Linq;
using static Ss.OfflineDb.NativeIndex;

namespace Ss.OfflineDb;

internal sealed class NativeMemberMetadata
{
    private readonly NativeIndex index;
    private readonly uint? opcProperty;
    private readonly bool propertyMapKnown;
    private readonly Dictionary<ObjectId, bool> supportedCpu = [];

    internal NativeMemberMetadata(NativeIndex index)
    {
        this.index = index;
        try
        {
            foreach (var key in index.Objects(0x70011))
            {
                byte[] map = index.Read(key);
                if (map.Length < 64 || U32(map, 52) != 0x221002) continue;
                if (propertyMapKnown) { propertyMapKnown = false; return; }
                int count = checked((int)U32(map, 60)), position = 64;
                for (int i = 0; i < count; i++)
                {
                    uint number = U32(map, position);
                    position += 4;
                    int length = PackedLength(map, ref position);
                    var name = Slice(map, position, length);
                    position += length;
                    uint type = U32(map, position);
                    position += 4;
                    if (name.SequenceEqual("DBAccessibleFromOPCUA"u8))
                    {
                        if (opcProperty.HasValue || type != 0x80000001) return;
                        opcProperty = number;
                    }
                }
                propertyMapKnown = true;
            }
        }
        catch (Exception e) when (IsUnknown(e)) { propertyMapKnown = false; }
    }

    internal bool? BlockAccess(ObjectId block, ObjectId cpu)
    {
        if (!propertyMapKnown || opcProperty == null) return null;
        try
        {
            if (!supportedCpu.TryGetValue(cpu, out bool known))
                supportedCpu[cpu] = known = Text(index.Read(cpu), 64, 38) is "S71500.CPU" or "S71200.CPU";
            if (!known) return null;
            var segment = Segment(index.Read(block), 104);
            if (U32(segment, 14) != 0x221002) return null;
            int count = checked((int)U32(segment, 8));
            var ids = Slice(segment, 18, checked(count * 4));
            var values = Slice(segment, 18 + ids.Length, ids.Length);
            for (int i = 0; i < count; i++)
                if (U32(ids, 4 * i) == opcProperty)
                    return U32(values, 4 * i) switch { 0 => false, 1 => true, _ => null };
            return null;
        }
        catch (Exception e) when (IsUnknown(e)) { return null; }
    }

    internal static bool? MemberAccess(XElement member)
    {
        // Missing flags and these explicit flag values were checked against the
        // member-level editor/export, independently of writable and visible.
        string? flags = (string?)member.Attribute("MFlags");
        return flags switch
        {
            null or "7" or "13" or "39" or "71" or "77" or "79" or "527" or "591" or "1031" or "4183" => true,
            "14" or "76" => false,
            _ => null
        };
    }

    private static int PackedLength(ReadOnlySpan<byte> data, ref int position)
    {
        uint value = 0;
        for (int shift = 0; shift <= 28; shift += 7)
        {
            byte next = Slice(data, position++, 1)[0];
            value |= (uint)(next & 127) << shift;
            if ((next & 128) == 0) return checked((int)value);
        }
        throw new InvalidDataException("未知的属性长度。");
    }

    private static bool IsUnknown(Exception error) =>
        error is InvalidDataException or NotSupportedException or OverflowException or ArgumentException or IndexOutOfRangeException;
}
