# Mingcedar Scan

离线 PLC 点位扫描器。桌面界面使用 Python 和 Qt 6，解析、筛选和导出由 C# 引擎提供。支持 V14–V21（含 V15.1）的未压缩博图工程，以及 STEP 7 Classic 的原生 `.s7p` 工程。

打开 Classic 工程时，请保留与 `.s7p` 同级的完整目录。扫描器按 S7 程序列出 DB，用 DB 编译接口核对具名声明。项目树会显示无法确认布局的块及原因。点位列表和导出统一排除 M、I、Q 区及直接外设输入输出。其余保留的符号只有在可核验的 DB 操作数存在时才显示绝对地址。复杂 `IN_OUT` 引用不作为实例 DB 内的点位。

## 源码目录

| 目录 | 职责 |
| --- | --- |
| `offline-desktop/main.py` | 桌面入口 |
| `offline-desktop/scan_ui` | 主窗、菜单、项目选择、文件读写与主题 |
| `offline-desktop/scan_ui/i18n` | 界面语言、英文文案与语言偏好 |
| `offline-desktop/scan_ui/results` | 虚拟点位表、搜索、条件筛选与勾选 |
| `offline-desktop/scan_ui/dialogs` | 选择扫描范围、读写配置、编辑规则 |
| `offline-desktop/Packaging` | Windows 打包配置及许可 |
| `offline-db/src/Project/Versions` | V14–V21 同级版本目录及版本规则 |
| `offline-db/src/Project/Interfaces` | 工程接口与成员声明 |
| `offline-db/src/Decoding` | DB 布局与地址 |
| `offline-db/src/Review` | 点位筛选、分类及表格导出 |
| `offline-db/src/Storage` | SQLite 快照 |

## Windows 构建

在 Windows x64 上安装 Python 3.14 x64、.NET 10 SDK、Visual Studio 2022 或更高版本的「使用 C++ 的桌面开发」工作负载（含 Windows SDK）。构建将扫描引擎通过 .NET Native AOT 编译为本机程序，Qt 界面模块通过 Cython 编译为原生扩展。产品版本在 `offline-desktop/scan_ui/VERSION` 中维护。构建生成按版本命名的便携 ZIP，临时编译文件在打包完成后清理。

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\offline-desktop\package-windows.ps1 -OutputDirectory ..\Mingcedar-Release
```

如果编译机上安装了多个 SDK 或 Python，可用 `-DotNetExecutable` 和 `-PythonExecutable` 指定相应的可执行文件。

需要同时生成安装版时，给同一条命令加上 `-InnoCompiler "C:\Program Files (x86)\Inno Setup 6\ISCC.exe"`，路径指向本机安装的 Inno Setup 6.3 或更高的 6.x 版本。安装包文件名以 `-Setup.exe` 结尾，内容取自刚生成的便携 ZIP。

打包脚本会检查扫描引擎的 x64 原生文件头和运行模式，核对每个含业务代码的界面模块是否有对应的原生扩展，并检查启动程序内嵌归档及运行库 ZIP 是否夹带 `scan_ui` 源码或业务字节码。检查通过后才会写入最终 ZIP。原生编译提高了还原业务逻辑的成本，发布包中的机器码、界面文本和资源仍可分析。

开发时可在独立 Python 环境安装 `offline-desktop/requirements.txt`，将 `SSDB_EXECUTABLE` 指向为当前系统构建的 `ssdb`，运行 `python offline-desktop/main.py`。离线引擎可通过 `Mingcedar.Scan.slnx` 打开。

在 `offline-desktop` 目录运行 `python -m unittest discover -s tests` 可检查快速连续勾选后立即复制，以及滚动期间的跨页加载。

[界面使用说明](offline-desktop/使用说明.txt) · [许可](LICENSE.txt)
