**简体中文**　|　[**English**](README.en.md)

# Mingcedar Scan · 西门子 PLC 点位提取与在线测试

[**下载 Windows x64 便携版 · v1.0.0**](https://github.com/XhPatrick/TIA-Scan/releases/download/v1.0.0/Mingcedar-Scan-1.0.0-Windows-x64.zip) · [所有版本](https://github.com/XhPatrick/TIA-Scan/releases) · [使用说明](offline-desktop/使用说明.txt) · [Mingcedar SCADA][scada]

**Mingcedar Scan** 是一款开源 Windows 桌面工具，可以从西门子博图（TIA Portal V14–V21，含 V15.1）和 STEP 7 Classic 工程中批量提取 DB 数据块变量，查看符号地址、数据类型、字节与位偏移、可核验的绝对地址，并导出 **Excel、CSV、JSON 或 SQLite**。离线扫描和导出无需安装博图、调用 TIA Portal Openness 或连接 PLC。

Extract Siemens PLC tags from TIA Portal and STEP 7 Classic projects offline. Export DB addresses to Excel or CSV, then check live values over S7 or OPC UA. [Read the English guide](README.en.md)

**界面语言**　点击右上角的语言菜单或按 `Alt+L`，选择「简体中文」或「English」。

![Mingcedar Scan 扫描博图 V19 工程 MingT.ap19，项目树列出 13 个 DB，结果表显示 2,836 个点位的符号、地址、偏移量和类型](docs/images/v19-db-scan.png)

**TIA Portal V19 实测**　这次扫描在 `MingT.ap19` 中识别出 **13 个 DB，共 2,836 个点位**。[查看如何只读取勾选的 8 个点位](#s7-实测)。

## 如何把博图 DB 变量导出到 Excel？

1. 完整解压 Windows ZIP，双击 `Mingcedar.Scan.exe`。将 `runtime` 文件夹保留在程序旁。
2. 将工程文件拖入窗口，或点击「打开工程」。多台 PLC 的工程可选择目标 PLC，也可在「设置扫描范围」中指定程序组和 DB。
3. 点击项目树中的 DB，按 `Ctrl+F` 搜索符号名或 `DB1.DBX0.3` 等地址。用「规则」批量标记报警和趋势候选点。
4. 勾选需要的行，点击「导出」，选择 **Excel → 已勾选**。该范围包含当前筛选条件之外的已勾选点位。要保存规则、筛选和勾选状态，按 `Ctrl+S` 保存 SQLite 会话。

[打开工程或加载结果](docs/images/start.png) · [V21 示例中的报警与趋势规则](docs/images/scan-rules.png)

## 支持哪些工程和地址？

| 输入 | 打开方式与范围 |
| --- | --- |
| TIA Portal V14–V21 | 打开未压缩工程的入口文件，例如 `.ap17`、`.ap20`、`.ap21`。按 PLC 列出普通 DB、实例 DB 和工艺 DB。 |
| 博图归档文件 | 先在对应版本的博图中恢复工程，再打开恢复出的工程。 |
| STEP 7 Classic | 打开 `.s7p` 文件，保留同级工程目录。按 S7 程序列出 DB。 |
| 扫描结果 | 打开 Scan 导出的 SQLite 点位子集或已保存的会话，可脱离原工程查看。 |

**为什么有偏移量，绝对地址却为空？** 偏移量描述成员在块内的位置。优化访问的 DB 或复杂的 `IN_OUT` 引用可能只有符号信息。只有从工程中核实了固定地址，Scan 才会填写绝对地址。扫描和导出范围限于 DB，排除 M、I、Q 区和直接外设地址。

**如何看懂导出字段？** `symbolicAddress` 保留原始符号。读取一个值需要知道起始地址 `absoluteAddress` 和数据类型 `dataType`。

| 绝对地址 | 数据类型 | 读取位置 |
| --- | --- | --- |
| `DB1.DBX0.3` | `Bool` | DB1 第 0 字节的第 3 位 |
| `DB1.DBB8` | `LReal` | 从第 8 字节开始，连续读取 8 字节 |
| `DB1.DBB28` | `String[20]` | 第 28 和 29 字节是字符串头，正文从第 30 字节开始 |

**部分 DB 无法读取怎么办？** 点击项目树的警告标记查看具体原因。桌面端保留成功读取的点位和各块失败原因，命令行 `read` 和 `read-scope` 要求所选范围全部通过。工程入口与数据库名称不一致时，先核对来源。「只读查看」会保留来源提示，并关闭该工程与在线测试的自动关联。

## 如何在线查看 PLC 实时值？

在获得授权的设备上打开「在线测试」。测试表默认只显示已加入的点位。当前连接下的可读点位自动分批刷新，通常约一秒一轮。切回「工程扫描」时暂停读取。

| 方式 | 连接与选点 |
| --- | --- |
| **S7 直连** | 在扫描页按 `Ctrl+Shift+C` 复制已勾选行，切到测试页确认导入，输入 PLC 的 IPv4 地址。也可手动输入 `DB1.DBD4` 并选择 `Real`。 |
| **OPC UA** | 输入服务器 IP 即使用默认端口 4840。自定义端口或路径可填完整端点。读取时使用服务器提供的 NodeId，例如 `ns=2;s=Speed`。 |

点击「地址与粘贴」可以搜索工程符号或批量粘贴点位。用「移除所选」或「一键清空」整理当前协议的测试表。[连接设置截图](docs/images/online-test.png) · [操作说明](offline-desktop/使用说明.txt)

### S7 实测

在上面的 V19 工程中，勾选 DB1 的 6 项和 DB2 的 2 项。右键选择「复制已勾选行」，切换到「在线测试」。导入预览只列出这 **8 个点位**。核对地址和数据类型后，点击「确认导入」。图中的 IP 仅用于本次测试，请填写你有权访问的 PLC 地址。

| 1. 复制已勾选的 8 项 | 2. 核对 S7 直连导入预览 |
| --- | --- |
| [![扫描结果中勾选了 8 项，右键菜单显示复制已勾选行和快捷键 Ctrl+Shift+C](docs/images/v19-checked-tags.png)](docs/images/v19-checked-tags.png) | [![S7 导入预览列出 DB1 的 6 项和 DB2 的 2 项，包含绝对地址、数据类型和符号地址](docs/images/s7-import-preview.png)](docs/images/s7-import-preview.png) |

**3. 查看读数**　测试表中的 8 行都有读数，读取时间均为 `10:11:31`。其中 `DB1.DBW2`（`Int`）的值为 `75`，最后两行 `DB2.DBX0.0` 和 `DB2.DBX0.1`（`Bool`）分别为 `True` 和 `False`。

![S7 直连测试表显示 8 个点位的符号、绝对地址、类型、读数和读取时间](docs/images/s7-live-values.png)

## 从点位表到 HMI / SCADA

调试一台泵时，可以先在 Scan 中核对运行反馈、故障位和出口压力，把故障位标记为报警候选，把出口压力标记为趋势候选。导出后按目标系统的字段要求配置采集、画面绑定、报警和历史趋势。

在 [Mingcedar HMI / SCADA][scada] 中，你可以把运行反馈绑定到泵的状态指示灯，在同一张画面上查看出口压力曲线和故障记录。

[scada]: https://hqxsys.com/hqserver?utm_source=github&utm_medium=referral&utm_campaign=tia_scan&utm_content=readme_zh

## 开源许可

Copyright © 2026 HQ XSYS · MingXu。Mingcedar Scan 按 [GNU GPL v3.0 only](LICENSE.txt)（`GPL-3.0-only`）发布。各版本的对应源码和构建脚本可从 [Releases](https://github.com/XhPatrick/TIA-Scan/releases) 中的 **Source code (zip)** 下载。第三方组件适用各自的许可，见[第三方声明](offline-desktop/Packaging/THIRD_PARTY_NOTICES.txt)。

## 开发与验证

桌面端使用 Python 和 Qt 6，离线引擎使用 C# 和 SQLite。S7 驱动采用 [python-snap7](https://github.com/gijzelaerr/python-snap7)，OPC UA 驱动采用 [asyncua](https://github.com/FreeOpcUa/opcua-asyncio)。

[可复建的 V20 多实例样例](offline-db/tests/fixtures/v20-standard-multi/README.md) · [架构与实测](docs/架构与实测.md) · [Openness 对照](docs/Openness验收.md) · [现场只读验收](docs/现场只读验收.md)

### 源码目录

| 目录 | 职责 |
| --- | --- |
| `offline-desktop/main.py` | 桌面入口 |
| `offline-desktop/scan_ui` | 主窗、菜单、项目选择、文件读写与主题 |
| `offline-desktop/scan_ui/i18n` | 界面语言、英文文案与语言偏好 |
| `offline-desktop/scan_ui/results` | 虚拟点位表、搜索、条件筛选与勾选 |
| `offline-desktop/scan_ui/online_tags.py` | 按 PLC 和协议归属监测点，关联手输地址、扫描来源和最近的读数 |
| `offline-desktop/scan_ui/online_s7.py`、`online_opc.py` | 连接测试、批量读取和逐点结果 |
| `offline-desktop/scan_ui/dialogs` | 选择扫描范围、读写配置、编辑规则 |
| `offline-desktop/Packaging` | Windows 打包配置及许可 |
| `offline-db/src/Project/Versions` | V14–V21 同级版本目录及版本规则 |
| `offline-db/src/Project/Interfaces` | 工程接口与成员声明 |
| `offline-db/src/Decoding` | DB 布局与地址 |
| `offline-db/src/Review` | 点位筛选、分类及表格导出 |
| `offline-db/src/Storage` | SQLite 快照 |

桌面通过引擎的 `review-session` 请求当前窗口的点位。对于可解析的 DB 地址前缀，引擎先从快照的地址索引定位候选，再按精确命中、PLC、块和声明顺序返回。监测列表独立于搜索结果，同一 PLC 点位从手输地址补全为工程符号时保留读数。

S7 驱动按协商的报文大小分组，由 Snap7 合并组内相邻地址。点位异常只在出错组内逐点核实。S7 或 OPC UA 会话中断时，列表清除当前连接下所有在读点位的旧值和时间，约一秒后从第一批重试。

OPC UA 点位首次读取成功时，程序记录当前端点的命名空间 URI。重连后按 URI 重新查找索引。服务器调整命名空间顺序后，同一行继续读取原节点。找不到唯一对应的 URI 时，该行显示错误。更换端点会清除原绑定。

## Windows 构建

在 Windows x64 上安装 Python 3.14 x64、.NET 10 SDK、Visual Studio 2022 或更高版本的「使用 C++ 的桌面开发」工作负载（含 Windows SDK）。构建将扫描引擎通过 .NET Native AOT 编译为本机程序，Qt 界面模块通过 Cython 编译为原生扩展。产品版本在 `offline-desktop/scan_ui/VERSION` 中维护。构建生成按版本命名的便携 ZIP，临时编译文件在打包完成后清理。

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\offline-desktop\package-windows.ps1 -OutputDirectory ..\Mingcedar-Release
```

如果编译机上安装了多个 SDK 或 Python，可用 `-DotNetExecutable` 和 `-PythonExecutable` 指定相应的可执行文件。

需要同时生成安装版时，给同一条命令加上 `-InnoCompiler "C:\Program Files (x86)\Inno Setup 6\ISCC.exe"`，路径指向本机安装的 Inno Setup 6.3 或更高的 6.x 版本。安装包文件名以 `-Setup.exe` 结尾，内容取自刚生成的便携 ZIP。

打包脚本先解压临时 ZIP，核对 x64 原生引擎、界面扩展、协议依赖、第三方许可和可替换库，检查启动程序及运行库 ZIP 是否夹带 `scan_ui` 源码或业务字节码。脚本启动解压后的程序，核对从中文路径打开的 SQLite 快照，再用构建环境的 Python 加载包内界面扩展与引擎，执行 11 项回归。协议测试只访问 `127.0.0.1` 临时服务。检查通过后才会替换输出目录的成品。

开发时可在独立 Python 环境安装 `offline-desktop/requirements.txt`，将 `SSDB_EXECUTABLE` 指向为当前系统构建的 `ssdb`，运行 `python offline-desktop/main.py`。离线引擎可通过 `Mingcedar.Scan.slnx` 打开。

设置好 `SSDB_EXECUTABLE` 后，在 `offline-desktop` 目录运行 `python -m unittest discover -s tests`。测试覆盖勾选和复制、分页、跨工程切换、读数刷新及异常恢复。协议测试在本机回环地址启动临时服务。
