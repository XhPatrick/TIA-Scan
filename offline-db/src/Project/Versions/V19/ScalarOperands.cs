namespace Ss.OfflineDb;

public static partial class DbDecoder
{
    private static DbValueType? ResolveV19Scalar(string name, string? rid, bool symbolicStorage, bool optimized) =>
        (name, rid) switch
        {
            ("Any", "0x02000016") => new(name, 80, null, false),
            ("HW_ANY", "0x02000090") or ("HW_IO", "0x02000095" or "0x02010095") or ("HW_IOSYSTEM", "0x02000091")
                or ("HW_INTERFACE", "0x0200009B") or ("HW_SUBMODULE", "0x02000097")
                or ("CONN_OUC", "0x020000AA") => new(name, 16, "W", false),
            ("HW_DEVICE", "0x02000093" or "0x02010093") => new(name, 16, null, false),
            ("Variant", "0x0200003F") when symbolicStorage => new(name, null, null, false),
            ("AOM_IDENT", "0x02000080") or ("AOM_AID", "0x02000084") when symbolicStorage || optimized
                => new(name, null, null, false),
            _ => null
        };
}
