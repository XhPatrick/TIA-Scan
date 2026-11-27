namespace Ss.OfflineDb;

public sealed record DbMember(
    string Section, string Path, string Symbol, string DataType,
    long? LayoutBit, string? Absolute, string AddressStatus)
{
    public bool? HmiAccessible { get; init; }
}
