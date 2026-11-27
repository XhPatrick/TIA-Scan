using System.Buffers.Binary;
using System.Buffers.Text;
using System.Text;

namespace Ss.OfflineDb;

// STEP 7 child references address physical records, including gaps left by deleted rows.
internal sealed class ClassicDbf
{
    private readonly byte[] data;
    private readonly string path;
    private readonly int headerLength, recordLength, count;
    private readonly Dictionary<string, (int Offset, int Length)> fields = new(StringComparer.Ordinal);

    internal ClassicDbf(string path)
    {
        this.path = path;
        data = File.ReadAllBytes(path);
        if (data.Length < 33) throw Invalid("表头被截断");
        count = BinaryPrimitives.ReadInt32LittleEndian(data.AsSpan(4));
        headerLength = BinaryPrimitives.ReadUInt16LittleEndian(data.AsSpan(8));
        recordLength = BinaryPrimitives.ReadUInt16LittleEndian(data.AsSpan(10));
        if (count < 0 || headerLength < 33 || headerLength > data.Length || recordLength < 1 ||
            headerLength + (long)count * recordLength > data.Length)
            throw Invalid("记录区长度错误");
        int descriptor = 32, offset = 1;
        while (descriptor < headerLength && data[descriptor] != 13)
        {
            if (descriptor + 32 > headerLength) throw Invalid("字段说明被截断");
            var name = Encoding.ASCII.GetString(data, descriptor, 11).TrimEnd('\0');
            int length = data[descriptor + 16];
            if (name.Length == 0 || length == 0 || !fields.TryAdd(name, (offset, length)))
                throw Invalid("字段说明无效");
            offset += length;
            descriptor += 32;
        }
        if (descriptor >= headerLength || offset > recordLength) throw Invalid("字段长度错误");
    }

    private InvalidDataException Invalid(string reason) => new($"{path}：{reason}。");

    internal IEnumerable<Row> Active
    {
        get
        {
            for (int i = 1; i <= count; i++)
            {
                var r = Record(i);
                if (r.IsActive) yield return r;
            }
        }
    }

    internal Row Record(int number)
    {
        if (number < 1 || number > count) throw Invalid($"记录号 {number} 超出范围");
        return new Row(this, headerLength + (number - 1) * recordLength);
    }

    internal readonly struct Row(ClassicDbf table, int start)
    {
        internal bool IsActive => table.data[start] switch
        {
            0x20 => true, 0x2a => false, _ => throw table.Invalid("记录状态无效")
        };

        private ReadOnlySpan<byte> Field(string name)
        {
            if (!table.fields.TryGetValue(name, out var field)) throw table.Invalid($"缺少字段 {name}");
            return table.data.AsSpan(start + field.Offset, field.Length);
        }

        internal int Int(string name)
        {
            var field = Field(name).Trim((byte)' ');
            if (field.IsEmpty) return 0;
            if (!Utf8Parser.TryParse(field, out int value, out int consumed) || consumed != field.Length)
                throw table.Invalid($"{name} 整数无效");
            return value;
        }

        internal string Text(string name, Encoding encoding)
        {
            var field = Field(name);
            var end = field.IndexOf((byte)0);
            if (end >= 0) field = field[..end];
            return encoding.GetString(field.TrimEnd((byte)' '));
        }
    }
}

internal sealed class ClassicMemo : IDisposable
{
    private readonly FileStream stream;
    private readonly int blockSize;

    internal ClassicMemo(string path)
    {
        stream = File.OpenRead(path);
        try
        {
            Span<byte> header = stackalloc byte[22];
            stream.ReadExactly(header);
            blockSize = BinaryPrimitives.ReadUInt16LittleEndian(header[20..]);
            if (blockSize < 8) throw Invalid("DBT 块长度无效");
        }
        catch
        {
            stream.Dispose();
            throw;
        }
    }

    private InvalidDataException Invalid(string reason) => new($"{stream.Name}：{reason}。");

    private int Locate(int pointer, int? expected)
    {
        if (pointer < 0 || expected < 0) throw Invalid("负数指针或长度");
        if (pointer == 0)
        {
            if (expected > 0) throw Invalid("数据指针缺失");
            return 0;
        }
        long address = (long)pointer * blockSize;
        if (address > stream.Length - 8) throw Invalid("数据指针超出 DBT");
        stream.Position = address;
        Span<byte> header = stackalloc byte[8];
        stream.ReadExactly(header);
        int stored = BinaryPrimitives.ReadInt32LittleEndian(header[4..]);
        if (BinaryPrimitives.ReadInt32LittleEndian(header) != 0x0008ffff || stored < 8 ||
            stored > stream.Length - address || expected > stored - 8)
            throw Invalid("数据记录头或长度无效");
        return expected ?? stored - 8;
    }

    internal void CheckLength(int pointer, int expected) => Locate(pointer, expected);

    internal byte[] Read(int pointer, int? expected = null)
    {
        int length = Locate(pointer, expected);
        if (length == 0) return [];
        byte[] data = new byte[length];
        stream.ReadExactly(data);
        return data;
    }

    public void Dispose() => stream.Dispose();
}
