# 用 TIA Portal Openness 核对工程快照

**MingT V19 的 12 个 DB 共 284 个成员全部核对一致。** 2026 年 12 月 12 日重新扫描原件，按两批历史 XML 核对 260 条声明，另按西门子标准布局复算 24 个 DTL 子字段。成员比对没有冲突。工程身份仍缺同次采集的 Openness 清单。

## 在 Windows 采集

在授权的 Windows x64 测试机上安装与工程同版本的 TIA Portal 和 Openness，使用有 Openness 访问权限的账户。支持该采集脚本的目标版本为 V17 至 V20。准备同一次保存的完整工程副本。对于归档，先用相应版本博图[恢复到独立目录](https://docs.tia.siemens.cloud/r/en-us/v20/tia-portal-openness-api-for-automation-of-engineering-workflows/tia-portal-openness-api/functions-for-projects-and-project-data/archiving-and-retrieving-a-project)，关闭编辑会话后对恢复件进行核对。记录归档内原始入口和恢复件的名称差异。不要改名、升级、编译或保存副本来消除差异。

从仓库根目录使用 Windows PowerShell 5.1 x64 运行，三个路径分别指向工程副本、尚不存在的采集目录和完整快照。采集目录与快照均放在工程目录外。

```powershell
$entry = 'D:\TIA-check\copy\Bench\Bench.ap20'
$reference = 'D:\TIA-check\capture-v20'
$snapshot = 'D:\TIA-check\bench.sqlite'

powershell.exe -NoProfile -File .\offline-db\tests\capture_openness.ps1 -ProjectCopy $entry -OutputDirectory $reference
if ($LASTEXITCODE) { throw 'Openness capture failed' }
```

[采集器](../offline-db/tests/capture_openness.ps1)从本机对应版本的 PublicAPI 加载 `Siemens.Engineering.dll`。非默认安装可通过 `-EngineeringDll` 指定[已安装版本](https://docs.tia.siemens.cloud/r/en-us/v20/tia-portal-openness-api-for-automation-of-engineering-workflows/tia-portal-openness-api/general-functions/information-about-installed-tia-portal-openness-versions)的 DLL。首次访问按本机授权流程审核申请。无需将 Siemens DLL 复制到仓库或随产品分发。

采集固定使用 [ProjectOpenMode.Secondary](https://docs.tia.siemens.cloud/r/en-us/v20/tia-portal-openness-api-for-automation-of-engineering-workflows/tia-portal-openness-api/functions-for-projects-and-project-data/opening-a-project)，发现主工程即终止。遍历设备、设备组和 PLC 的程序块用户组，为各 DB 组合 [WithDefaults 和 WithReadOnly](https://docs.tia.siemens.cloud/r/en-us/v20/tia-portal-openness-api-for-automation-of-engineering-workflows/export/import/overview/exporting-configuration-data) 导出接口。完成后写入 `openness.xml`，包含[工程属性](https://docs.tia.siemens.cloud/r/en-us/v21/tia-portal-openness-api-for-automation-of-engineering-workflows/tia-portal-openness-api/functions-for-projects-and-project-data/read-project-related-attributes)、API 版本、PLC、块号、块名、导出文件名和逐块失败原因。导出含本地路径及工程内容，按工程原件的权限保管。

## 核对快照

使用同一个副本生成完整快照。普通工程可以运行 `& 'D:\Mingcedar\ssdb.exe' read $entry $snapshot`。入口与库内名称不同时，在桌面确认实际来源后保存完整会话，并使用该快照。不要以筛选结果、部分扫描或另一版工程生成的快照代替。

```powershell
python .\offline-db\tests\verify_openness.py --project $entry --snapshot $snapshot --capture $reference
```

[比对器](../offline-db/tests/verify_openness.py)使用 Python 3.10 及以上版本的标准库，只读访问快照。输出 JSON，`differences` 表示明确冲突，`incomplete` 表示缺少独立证据。程序退出码为 0 时本次范围已核对，1 表示冲突，2 表示证据不足或输入无效。输入无效时在标准错误流输出原因。

- 工程路径按 Openness 打开的副本路径核对。XML 入口名称与快照的入口名比较，Openness 工程名与快照库内名比较。保留项目的 Version 属性，另核对 PublicAPI 主版本、入口扩展名、兼容版本与 DB XML 工程版本。
- 按 PLC、DB 编号、块名、访问模式、接口分区和成员路径核对类型。对标准块使用导出的 `Offset` 与数组 `PaddedSize` 核对起始位，再独立构造 Mingcedar 约定的 DB 操作数。布尔二维数组按行补齐字节。优化块检查仅符号状态。缺失偏移不以相邻成员推算。
- 仅在标准块有可核对的 DTL 父项地址时，比对器才校验已经展开的子字段。按[西门子 DTL 定义](DTL字段依据.md)分别核对八个字段的类型、相对位置、操作数和地址状态。结果计入 `dtl_components`，与 XML 的 `paths_and_types`、`offsets` 和 `operands` 分开。标准 DTL 数组有显式步长时须为 96 位。
- 针对 Water Control、Bedienpult 和两版 Beleuchtungsanlage 逐份保存采集记录，核对恢复时工程名是否改变。Temp_Control 入口 XML 在解析阶段失败时保留原始错误，单独记录博图对该副本的打开结果。

## 重放历史 XML

对单个 PLC 的独立 DB XML 目录使用以下命令。目录中每个 DB 限一份导出。缺少 Openness 工程清单时，即使全部可比成员吻合，仍返回 2。

```sh
python3 offline-db/tests/verify_openness.py --project "$PROJECT" --snapshot "$SNAPSHOT" --xml-dir "$EXPORT" --plc HQScan_TestPLC
python3 offline-db/tests/test_verify_openness.py
```

MingT V19 的本地样本在 `ss/.tmp/v19-readonly-export-fixture` 下，入口为 `project/MingT.ap19`。重新整读得到 12 个 DB、284 个成员。以下两组历史导出有重叠，各自单独核对。

| 导出目录 | 覆盖 DB | 声明路径与类型 | 固定位置与操作数 | 仅符号 | 另核 DTL 子字段 | 冲突 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `raw-export-capture-fast` | 11 | 255 | 255 | 0 | 24 | 0 |
| `evidence/tia_export/xml` | 11 | 239 | 0 | 5 | 0 | 0 |
| 第一组加第二组的 DB9 | 12 | 260 | 255 | 5 | 24 | 0 |

第三行只用第二组的 `BLOCK_0009_HQScan_OptimizedNegative.xml` 补齐第一组缺少的优化块。复验时将第一组所有 DB XML 和此文件放入同一临时目录，使用上方 `--xml-dir` 命令。每个 DB 只计一次。

### 24 个展开字段的依据

| 位置 | V19 XML 起始位 | 首字段 YEAR | 末字段 NANOSECOND | 紧随其后的起点 |
| --- | ---: | --- | --- | ---: |
| DB4 `CalendarStruct` | 208 | `DB4.DBW26` | `DB4.DBD34` | `After` 在字节 38 |
| DB11 `DTLs[0]` | 1952 | `DB11.DBW244` | `DB11.DBD252` | 第二个元素在字节 256 |
| DB11 `DTLs[1]` | 1952 + 96 | `DB11.DBW256` | `DB11.DBD264` | `After` 在字节 268 |

V19 XML 给出父项起点和数组步长。直接读取原工程数据库，两处声明的类型槽均指向系统 DTL 接口，反向引用也对应。接口的 `StdO` 与 `Offsets` 表逐项符合公开布局。另将升级件 V21 的 DB4、DB11 编辑器记录与快照对照，86 行的分区、路径、类型、位置及换算操作数全部一致。其中包含上述 24 行，不重复计数。

[专项回归](../offline-db/tests/verify_mingt_v19.py)在临时目录重建快照，合并 12 份 XML，核对原生索引、历史扫描报告的目录以及 V21 编辑器记录。将 `SC` 指向本地参考资料目录，`ENGINE` 指向本机编译的引擎。

```sh
python3 offline-db/tests/verify_mingt_v19.py --engine "$ENGINE" \
  --fixture "$SC/ss/.tmp/v19-readonly-export-fixture" --editor "$SC/ss/docs/mingt-v21-editor"
```

专项回归要求 284 个成员均吻合，且历史 XML 仍报告缺少工程身份。另在原件生成的快照副本中改错类型、位偏移和操作数，删除一个子字段，比对器准确定位全部 4 处差异，返回 1。

## 已知限制

- 第一组缺少 DB9，第二组缺少 DB12 且 234 个标准成员没有独立偏移。合并后 `verify_openness.py` 仅保留一项缺口，返回 2。两批历史文件无法证明同一次只读打开时的工程名称、完整路径和 PLC 归属。历史扫描报告和 V21 编辑器记录仅作交叉核对。现场可读性需另验。
- 采集范围为 PLC 程序块根和子组中可导出的 DB。软件单元、工艺对象及系统目录中未由该范围导出的块均需另核。快照额外成员、缺少 XML、无法导出及无 DB 的 PLC 不计作完整核验。未展开的复杂接口可能需要人工比对。
- 当前 Linux 上通过了 PowerShell 和嵌入 C# 语法检查，以及[合成对照测试](../offline-db/tests/test_verify_openness.py)。本机没有已安装的 TIA Portal，未进行 Siemens DLL 绑定编译、V17/V19/V20 现场采集或博图归档恢复验证。
