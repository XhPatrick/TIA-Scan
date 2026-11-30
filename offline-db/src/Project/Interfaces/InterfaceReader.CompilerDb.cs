using System.Text.RegularExpressions;
using System.Xml.Linq;
using static Ss.OfflineDb.NativeIndex;

namespace Ss.OfflineDb;

internal static partial class NativeProject
{
    private sealed partial class InterfaceReader
    {
        private XElement CompilerDbInterface(ObjectId db, ObjectId declaration, byte[] bytes,
            ObjectId[] slots, ObjectId? template, XElement root)
        {
            var data = index.Read(db);
            string name = Text(data, 84, 31);
            bool context = name.EndsWith("_GCTX_DB", StringComparison.Ordinal);
            if ((!context && !Regex.IsMatch(name, @"^DB[0-9]+_C$")) || Text(data, 84, 41) != "DB.Safety")
                return root;
            var links = Relations(data, 132);
            var project = One(links, 0x1200c);
            var folder = One(links, 0x22010);
            var directory = index.ReadProgramFolder(folder, project, cpu, projectVersion);
            if (Text(directory, 60, 18) != "SafetyCompilerBlocksFolder") return root;
            var members = FolderChildren(directory, projectVersion);
            var parents = Relations(directory, 72);
            if (!members.Contains(db) || One(parents, Target) != cpu || One(parents, 0x1200c) != project)
                throw new InvalidDataException($"编译器 DB {name} 与所属程序目录不符。");

            if (template == null)
            {
                string registration = Text(bytes, 44, 6);
                if (!(registration.StartsWith($"_BIVE:{name}/", StringComparison.Ordinal)
                    || registration.StartsWith($"BIVE:{name}/", StringComparison.Ordinal)))
                    throw new InvalidDataException($"编译器 DB {name} 的声明与块名不符。");
                string partOwner = registration[(registration.IndexOf(':') + 1)..];
                var fields = root.Elements("Member").ToArray();
                if (fields.Length == 0 || fields.Any(m => (string?)m.Attribute("MFlags") != "0"))
                    throw new InvalidDataException($"编译器 DB {name} 的私有上下文声明不符。");
                if (context && (fields is not [var array] || array.HasElements
                    || (string?)array.Attribute("Name") != "GCTX_DINT" || (string?)array.Attribute("RID") != "0x02010007"
                    || !Regex.IsMatch((string?)array.Attribute("Type") ?? "", @"^Array\[0\.\.[0-9]+, 0\.\.[0-9]+\] of DInt$")
                    || slots.Length != 1))
                    throw new InvalidDataException($"编译器 DB {name} 的私有上下文声明不符。");
                if (!context && fields.Any(m => !Required(m, "Name").EndsWith("_C", StringComparison.Ordinal)))
                    throw new InvalidDataException($"编译器 DB {name} 的镜像成员与声明不符。");
                if (slots.Length == 0 || slots.Any(s => s.Type != Part))
                    throw new InvalidDataException($"编译器 DB {name} 缺少当前声明的分片。");
                for (int i = 0; i < slots.Length; i++)
                {
                    var part = index.Read(slots[i]);
                    string label = i == slots.Length - 1 ? "Values" : $"Struct{i}";
                    string partName = Text(part, 44, 6);
                    // An edited context can retain its values fragment's older GUID.
                    // Its two object links and its CPU/project ownership identify the current declaration.
                    bool validName = context
                        ? Regex.IsMatch(partName, $@"^BI:Values:{Regex.Escape(name)}/[0-9a-fA-F]{{8}}-(?:[0-9a-fA-F]{{4}}-){{3}}[0-9a-fA-F]{{12}}#[0-9a-fA-F]{{1,8}}\z")
                        : partName.StartsWith($"BI:{label}:{partOwner}#", StringComparison.Ordinal);
                    if (!validName
                        || One(Relations(part, 64), Target) != cpu || One(Relations(part, 64), 0x1200c) != project
                        || One(Relations(part, 68), 0x222610) != declaration)
                        throw new InvalidDataException($"编译器 DB {name} 的分片未指向本 PLC 的当前接口。");
                }
                // A private top-level declaration also hides the elements of its arrays and structures.
                foreach (var field in fields) field.Remove();
                return root;
            }

            if (context) throw new InvalidDataException($"编译器 DB {name} 的上下文不应绑定 FB。");
            if (template is not { Type: 0x221001 } fb) return root;
            var program = index.Read(fb);
            if (!Regex.IsMatch(Text(program, 72, 30), @"^FB[0-9]+_C$") || Text(program, 72, 40) != "FB.Safety")
                return root;
            var fbOwners = Relations(program, 128);
            if (slots is not [{ Type: Interface } definition] || !members.Contains(fb) || One(fbOwners, 0x22010) != folder
                || One(fbOwners, Owner) != cpu || One(fbOwners, 0x1200c) != project
                || !Relations(program, 132).Contains((0x22048u, db)))
                throw new InvalidDataException($"编译器 DB {name} 与安全 FB 镜像的归属不符。");
            return ReadSafetyInstance(declaration, definition, index.Read(definition), fb, system: false);
        }
    }
}
