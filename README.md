# Mingcedar Scan

离线 PLC 点位扫描器。桌面界面使用 Python 和 Qt 6，解析、筛选和导出由 C# 引擎提供。支持 V14–V21（含 V15.1）的未压缩博图工程，以及 STEP 7 Classic 的原生 `.s7p` 工程。

「在线测试」默认只列出已加入的点位。在「地址与粘贴」中搜索符号、输入地址，或在扫描页复制已勾选行后确认导入。当前连接下的可读点位自动分批刷新，切回工程扫描时暂停。可用「移除所选」或「一键清空」整理当前协议的测试表。导入选项与连接示例见[使用说明](offline-desktop/使用说明.txt)。

S7 直连模式按 DB 操作数和数据类型读取，采用 [python-snap7](https://github.com/gijzelaerr/python-snap7)。OPC UA 可直接输入服务器 IP，默认端口为 4840，按服务器的 NodeId 读取，采用 [asyncua](https://github.com/FreeOpcUa/opcua-asyncio)。切换页面会保留当前表格和测试输入。

博图工程按 PLC 列出普通 DB、实例 DB 和工艺 DB。个别块无法核验时，桌面保留已读点位，项目树显示已读数量和逐块原因。保存会话后可以重新查看。命令行 `read` 和 `read-scope` 要求所选范围全部通过。

入口 XML 与同目录数据库中的工程名不同时，桌面会先显示两个名称和路径。核对来源后可选「只读查看」。项目树、会话和导出保留来源提示，在线测试不自动关联这些点位。再次扫描需要重新确认。命令行严格读取仍拒绝异名工程。对于归档文件，请先用对应版本的博图恢复工程。

打开 Classic 工程时，请保留与 `.s7p` 同级的完整目录。扫描器按 S7 程序列出 DB，用 DB 编译接口核对具名声明。项目树会显示无法确认布局的块及原因。点位列表和导出统一排除 M、I、Q 区及直接外设输入输出。其余保留的符号只有在可核验的 DB 操作数存在时才显示绝对地址。复杂 `IN_OUT` 引用不作为实例 DB 内的点位。

## 源码目录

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

[界面使用说明](offline-desktop/使用说明.txt) · [架构与实测](docs/架构与实测.md) · [Openness 对照](docs/Openness验收.md) · [现场只读验收](docs/现场只读验收.md) · [许可](LICENSE.txt)
