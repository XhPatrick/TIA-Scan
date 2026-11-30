# V20 标准访问的重复 FB 多实例

STEP 7 Professional V20 在 CPU 1513-1 PN 上全量重编本用例，0 错误、0 警告。实例 DB1 中两个标准子 FB 分别始于字节 6、22，后继 DWord 位于字节 38。已从 TIA 实例 DB 界面记录 17 个位置，与当次保存的原生编译记录逐项核对。[实测偏移和工程哈希](tia-offsets.cpu1513-1pn.json)

子 FB 含输入、输出、具名 UDT 的 IN_OUT、两个相邻 Bool 和一个 DInt。父 FB 依次声明前置 DWord、实际参数 `SharedValue`、两个相同类型的子实例和后继 DWord。两个调用都把 `SharedValue` 传给 `Shared`。

## 生成 V20 工程

1. 在 STEP 7 Professional V20 创建独立的测试工程，添加 S7-1500 CPU，例如 CPU 1511-1 PN。从该 CPU 的常规“外部源文件”文件夹添加 `standard_multi.scl`。
2. 在外部源文件上选择“从源生成块”。PLC 数据类型中应出现 `MC20_SharedData`，程序块中应出现 `MC20_Child`、`MC20_Parent` 和实例数据块 `MC20_Instance`。检查两个 FB 的“属性 → 属性 → 优化的块访问”均已关闭。实例 DB 继承父 FB 的访问方式。
3. 对 PLC 执行“编译 → 软件（全部重新编译）”，确认错误数为零并保存工程。到此即可核对离线布局，无需连接 PLC 或运行 OB1。

## 记录独立偏移

1. 打开实例 DB `MC20_Instance`，展开 `FirstChild` 和 `SecondChild`，显示“名称、数据类型、偏移量”三列。保留能看到 PLC、DB 编号、两个实例和后继字段的截图，以及编译结果和 V20 更新号。
2. 复制同目录的 `tia-offsets.template.json`。将工程树中的 PLC 名和 DB 编号填入 `plc` 和 `db_number`。从**该实例 DB** 的偏移列逐行抄录两个实例起点和全部 13 个值字段，按 `字节.位` 填写。两组字段均应从各自的展开行读取。
3. 在 `in_out_slots` 中记录 `FirstChild.Shared` 和 `SecondChild.Shared` 两个 IN_OUT 形式参数本行的偏移。TIA 确实未显示槽偏移时填 JSON 的 `null`，并保留相应截图。两者都引用 `SharedValue`，其成员 `SharedValue.Token` 单独占表中一行。脚本要求两个引用的绝对目标地址为空。
4. 运行下列 PowerShell 命令，将保存后的工程数据文件 SHA-256 填入 `pedata_plf_sha256`，使记录与此次工程保存对应。归档该工程和已填写的 JSON 时一并保留截图。

```powershell
Get-FileHash '.\V20-Test\System\PEData.plf' -Algorithm SHA256
```

## 与扫描结果比对

从 `offline-db/tests` 运行，替换三个参数为实际路径。脚本需要 Python 3.11 或更高版本。

```powershell
python verify_v20_standard_multi.py --engine 'C:\Scan\ssdb.exe' --project '.\V20-Test\V20-Test.ap20' --reference '.\tia-offsets.json'
```

脚本核对工程版本、PLC、块号和标准访问属性，按 TIA 偏移生成值字段的 DBX、DBW 或 DBD 操作数，再对导出的 SQLite 重开复核。两个 IN_OUT 参数分别核对数据类型、间接状态与已取证的槽偏移，结果会报告可独立确认的偏移数。出现 `FirstChild.Shared.Token` 或 `SecondChild.Shared.Token` 等展开目标时回归失败。两次均用第二个子实例的 `NextBit` 绝对地址搜索，检查命中的符号。空白取证表会被拒绝。

西门子文档说明了多实例的存放位置、实例 DB 的访问方式、结构化参数的传递及外部源导入方法。[V20 多实例](https://docs.tia.siemens.cloud/r/en-us/v20/programming-basics/block-calls/instances/multi-instances) · [V20 块访问设置](https://docs.tia.siemens.cloud/r/en-us/v20/programming-basics/blocks-in-the-user-program/blocks-with-optimized-access/setting-up-block-access) · [V20 传值与指针](https://docs.tia.siemens.cloud/r/en-us/v20/programming-basics/block-calls/parameter-transfer-at-block-call/transfer-parameter-as-copy-or-as-pointer) · [V20 从外部源生成块](https://docs.tia.siemens.cloud/r/en-us/v20/creating-and-managing-blocks/using-external-source-files-for-stl-and-scl/generating-blocks-from-external-source-files)
