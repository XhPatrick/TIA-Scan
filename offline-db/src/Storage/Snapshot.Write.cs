using System.Buffers;
using System.Text;
using System.Text.Encodings.Web;
using System.Text.Json;
using System.Text.RegularExpressions;
using Microsoft.Data.Sqlite;

namespace Ss.OfflineDb;

internal static partial class Snapshot
{
    public static void ReadProject(string input, string output, Filters filter, ProjectScope? scope = null,
        bool initializeReview = false) => ReadProject(OfflineProject.Identify(input), output, filter, scope, initializeReview);

    internal static void ReadProject(ProjectEntry origin, string output, Filters filter, ProjectScope? scope = null,
        bool initializeReview = false)
    {
        CreateOutput(output, destination =>
        {
            using var tx = destination.BeginTransaction();
            Initialize(destination, tx);
            bool readAccess = scope?.HmiOnly == true;
            if (readAccess && origin.Version != V21.Version)
                throw new NotSupportedException("HMI 读取权限目前仅在 V21 工程完成核验。");
            if (readAccess && scope?.StandardOnly != true)
                throw new ArgumentException("HMI/OPC 权限筛选需要选择标准 DB。");
            if (readAccess) Execute(destination, tx, MetadataSchema);
            long allowed = 0, blocked = 0, unknownAccess = 0;
            using var addMetadata = readAccess ? Prepare(destination, tx,
                "INSERT INTO member_metadata(leaf_id,hmi_readable) VALUES(last_insert_rowid(),1)") : null;
            using var addOrigin = Prepare(destination, tx, "INSERT INTO origin VALUES($p,$v,$d,$s)", "$p","$v","$d","$s");
            Bind(addOrigin, origin.DisplayName, origin.Version, filter.Db, filter.Any || scope?.IsSubset == true);
            addOrigin.ExecuteNonQuery();
            if (origin.ConfirmedSource != null)
                StoreEntryName(destination, tx, origin.Name);
            using var addBlock = Prepare(destination, tx,
                "INSERT INTO blocks(plc,db_number,db_name,optimized) VALUES($p,$n,$b,$o) RETURNING id",
                "$p", "$n", "$b", "$o");
            using var addLeaf = Prepare(destination, tx,
                "INSERT INTO leaves VALUES($b,$s,$p,$y,$t,$l,$a,$v)", "$b","$s","$p","$y","$t","$l","$a","$v");
            using var addClassic = origin.Version == ClassicReader.Version ? PrepareClassicInfo(destination, tx) : null;
            bool recoverBlocks = initializeReview && addClassic == null;
            List<ScanFailure> failures = [];
            foreach (var block in OfflineProject.Read(origin, filter, scope, readAccess))
            {
                if (!recoverBlocks)
                {
                    StoreBlock(block);
                    continue;
                }
                tx.Save("reading_db");
                var before = (allowed, blocked, unknownAccess);
                try
                {
                    StoreBlock(block);
                }
                catch (Exception ex) when (ex is InvalidDataException or NotSupportedException
                    or System.Xml.XmlException or FormatException or OverflowException)
                {
                    // A decoder can fail after yielding members. Keep neither those rows nor their HMI metadata.
                    tx.Rollback("reading_db");
                    (allowed, blocked, unknownAccess) = before;
                    failures.Add(new(block.Plc, block.Number, block.Name, block.Optimized, ex.Message));
                }
                tx.Release("reading_db");
            }
            if (failures.Count > 0) StoreFailures(destination, tx, failures);

            void StoreBlock(ProjectBlock block)
            {
                Bind(addBlock, block.Plc, block.Number, block.Name, block.Optimized);
                long id = (long)addBlock.ExecuteScalar()!;
                if (addClassic != null)
                {
                    Bind(addClassic, id, block.NameSource, block.Warning, block.LayoutNote);
                    addClassic.ExecuteNonQuery();
                    if (block.Warning != null) Console.Error.WriteLine($"{block.Plc} DB{block.Number}: {block.Warning}");
                }
                foreach (var row in block.Members)
                {
                    if (readAccess && row.HmiAccessible != true)
                    {
                        if (row.HmiAccessible == false) blocked++;
                        else unknownAccess++;
                        continue;
                    }
                    Bind(addLeaf, id, row.Section, row.Path, row.Symbol, row.DataType, row.LayoutBit, row.Absolute, row.AddressStatus);
                    addLeaf.ExecuteNonQuery();
                    if (addMetadata != null)
                    {
                        allowed++;
                        addMetadata.ExecuteNonQuery();
                    }
                }
            }
            if (readAccess)
            {
                using var saveNote = Prepare(destination, tx, "INSERT INTO metadata_acquisition VALUES($note)", "$note");
                Bind(saveNote, $"原工程读取：HMI 可读 {allowed} 项，禁读 {blocked} 项，权限未确认 {unknownAccess} 项（仅纳入明确可读项）");
                saveNote.ExecuteNonQuery();
            }
            Execute(destination, tx, Indexes);
            if (initializeReview)
            {
                CreateReviewRows(destination, tx);
                if (scope?.RuleProfile is { } profile) ApplyReviewRules(destination, tx, profile, fresh: true);
            }
            tx.Commit();
        });
    }

    private static void CopySnapshot(string input, SqliteConnection destination)
    {
        using var source = OpenSnapshot(input, projectOperands: false);
        using var inspect = source.CreateCommand();
        inspect.CommandText = """
            SELECT EXISTS(SELECT 1 FROM pragma_table_info('review_rows') WHERE name='scan_ms')
                OR EXISTS(SELECT 1 FROM pragma_table_info('member_metadata') WHERE name='comment')
                OR EXISTS(SELECT 1 FROM leaves WHERE absolute_address >= '%DB' AND absolute_address < '%DC')
            """;
        if ((long)inspect.ExecuteScalar()! == 0 && OperandLeaves(source, "main") == "main.leaves")
        {
            source.BackupDatabase(destination);
            return;
        }

        // Rebuild old sessions into a fresh file so only current fields reach the user's new copy.
        using var attach = destination.CreateCommand();
        attach.CommandText = "ATTACH DATABASE $source AS src";
        attach.Parameters.AddWithValue("$source", FileUri(Path.GetFullPath(input)) + "?mode=ro");
        attach.ExecuteNonQuery();
        using var tx = destination.BeginTransaction(deferred: true);
        Initialize(destination, tx);
        string leaves = OperandLeaves(destination, "src", tx);
        Execute(destination, tx, $"""
            INSERT INTO main.origin SELECT project_name,project_version,read_db,is_subset FROM src.origin;
            INSERT INTO main.blocks SELECT id,plc,db_number,db_name,optimized FROM src.blocks;
            INSERT INTO main.leaves(rowid,block_id,section,path,symbol,data_type,layout_bit,absolute_address,address_status)
                SELECT {StoredLeaves} FROM {leaves} l JOIN src.blocks b ON b.id=l.block_id;
            """);
        using var state = Prepare(destination, tx,
            "SELECT EXISTS(SELECT 1 FROM src.sqlite_master WHERE type='table' AND name='review_rows')");
        if ((long)state.ExecuteScalar()! != 0)
        {
            Execute(destination, tx, ReviewSchema);
            using var hasDeadband = Prepare(destination, tx,
                "SELECT EXISTS(SELECT 1 FROM pragma_table_info('review_rows','src') WHERE name='original_deadband')");
            string bands = (long)hasDeadband.ExecuteScalar()! != 0 ? "deadband,original_deadband" : "0,0";
            Execute(destination, tx, $"""
                INSERT INTO main.review_rows(id,active,picked,alarm,trend,original_alarm,original_trend,deadband,original_deadband)
                    SELECT r.id,active,picked,alarm,trend,original_alarm,original_trend,{bands} FROM src.review_rows r
                    JOIN main.leaves l ON l.rowid=r.id;
                INSERT INTO main.review_profile(id,settings) SELECT id,settings FROM src.review_profile;
                """);
        }
        using var view = Prepare(destination, tx,
            "SELECT EXISTS(SELECT 1 FROM src.sqlite_master WHERE type='table' AND name='review_view')");
        if ((long)view.ExecuteScalar()! != 0)
        {
            Execute(destination, tx, """
                CREATE TABLE main.review_view(id INTEGER PRIMARY KEY CHECK(id=1), settings TEXT NOT NULL);
                INSERT INTO main.review_view SELECT id,settings FROM src.review_view WHERE id=1;
                """);
        }
        CopyMetadata(destination, tx);
        CopyFailures(destination, tx);
        Execute(destination, tx, Indexes);
        tx.Commit();
    }

    public static void Export(string input, string output, Filters filters)
    {
        CreateOutput(output, destination =>
        {
            if (!filters.Any)
            {
                CopySnapshot(input, destination);
                return;
            }

            using (var attach = destination.CreateCommand())
            {
                attach.CommandText = "ATTACH DATABASE $source AS src";
                var path = FileUri(Path.GetFullPath(input)) + "?mode=ro";
                attach.Parameters.AddWithValue("$source", path);
                attach.ExecuteNonQuery();
            }
            using var tx = destination.BeginTransaction(deferred: true);
            CheckFormat(destination, "src", tx);
            Initialize(destination, tx);
            using var copy = destination.CreateCommand();
            copy.Transaction = tx;
            string where = Where(copy, filters);
            // A block-only filter includes empty DBs within its scope.
            string leaves = OperandLeaves(destination, "src", tx);
            string members = $"src.blocks b JOIN {leaves} l ON l.block_id=b.id";
            string blocks = filters.ByMember ? members : "src.blocks b";
            copy.CommandText = $"""
                INSERT INTO main.origin SELECT project_name,project_version,read_db,1 FROM src.origin;
                INSERT INTO main.blocks SELECT DISTINCT b.id,b.plc,b.db_number,b.db_name,b.optimized
                    FROM {blocks}{where};
                INSERT INTO main.leaves(rowid,block_id,section,path,symbol,data_type,layout_bit,absolute_address,address_status)
                    SELECT {StoredLeaves} FROM {members}{where};
                """;
            copy.ExecuteNonQuery();
            CopyMetadata(destination, tx);
            Execute(destination, tx, Indexes);
            tx.Commit();
        });
    }
}
