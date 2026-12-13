[**简体中文**](README.md)　|　**English**

# Mingcedar Scan · Siemens PLC tag export and live monitoring

[**Download the Windows x64 ZIP · v1.0.0**](https://github.com/XhPatrick/TIA-Scan/releases/download/v1.0.0/Mingcedar-Scan-1.0.0-Windows-x64.zip) · [All releases](https://github.com/XhPatrick/TIA-Scan/releases) · [Windows build](#build-on-windows) · [Mingcedar SCADA][scada]

**Mingcedar Scan** is an open-source Windows tool that extracts Siemens PLC data block (DB) tags from **TIA Portal V14–V21** (including V15.1) and **STEP 7 Classic** projects. Review symbols, types, byte and bit offsets, and verified absolute addresses. Export to **Excel, CSV, JSON, or SQLite** without installing TIA Portal, using Openness, or connecting to a PLC.

For a read-only check of live values, use S7 or OPC UA. The screenshots below show the Chinese interface.

**Interface language**　Open the language menu in the top-right corner or press `Alt+L`, then select **English** or **简体中文**.

![Mingcedar Scan showing 13 DBs and 2,836 tags from the TIA Portal V19 project MingT.ap19, with symbols, addresses, offsets, and types](docs/images/v19-db-scan.png)

**TIA Portal V19 example**　Scan found **2,836 tags** across **13 DBs** in this copy of `MingT.ap19`. [See how to select eight tags and read their values over S7](#s7-test-results).

## Export PLC tags to Excel or CSV

1. Extract the entire ZIP and run `Mingcedar.Scan.exe`. Keep the `runtime` folder beside the executable.
2. Click **Open project** or drop the project into the window. If the project contains multiple PLCs, choose one and click **Scan**. To limit the scan to specific program groups or DBs, use **Set scan scope** in the menu next to **Open project**.
3. Select a DB in the project tree. Press **Ctrl+F** to find a symbol or an address such as `DB1.DBX0.3`. Use **Rules** to flag alarm and trend candidates.
4. Check the rows you need. Click **Export**, choose Excel or CSV, and set the scope to **Checked**. This includes checked tags outside the current filter. Press **Ctrl+S** to save a SQLite session with your selections, rules, and filters.

[Open a project or a saved session](docs/images/start.png) · [Alarm and trend rules in a V21 project](docs/images/scan-rules.png)

## Supported projects and DB addresses

| Input | What to open |
| --- | --- |
| TIA Portal V14–V21, including V15.1 | An uncompressed project file such as `.ap17`, `.ap20`, or `.ap21`. Scan lists global, instance, and technology DBs by PLC. |
| TIA Portal archive | Restore the archive in the corresponding TIA Portal version first, then open the restored project. |
| STEP 7 Classic | The `.s7p` file with its original project directories alongside it. |
| Saved results | Open a SQLite subset or session exported by Scan without the original project. |

**Why is the absolute address blank?** A layout offset describes a member’s position inside a block. Optimized DBs and complex `IN_OUT` references may expose only a symbol. Scan leaves **Absolute address** blank unless the project confirms a fixed address. The scan covers DB tags only. It excludes M, I, Q, and direct peripheral addresses.

**How do I read the exported fields?** The original symbol is in `symbolicAddress`. Read `absoluteAddress` together with `dataType` to determine where the value starts and how much data it occupies.

| Absolute address | Data type | Location in DB1 |
| --- | --- | --- |
| `DB1.DBX0.3` | `Bool` | Bit 3 of byte 0 |
| `DB1.DBB8` | `LReal` | Eight bytes starting at byte 8 |
| `DB1.DBB28` | `String[20]` | Header at bytes 28–29, text starting at byte 30 |

**Why did some DBs fail to load?** Select the warning in the project tree to see the reason. The desktop app keeps tags from successful blocks. The CLI commands `read` and `read-scope` require every selected block to pass. If the project and database names differ, verify their origin first. **Open read-only** retains the warning and prevents automatic linking to online tests.

## Read live values over S7 or OPC UA

**Online test** is read-only. Use it on equipment you have permission to access.

- **S7 direct** — Copy checked rows with **Ctrl+Shift+C**, switch to **Online test**, check the tag list, and click **Import**. Enter the PLC IPv4 address. For manual entry, pair a DB address with its type, such as `DB1.DBD4` and `Real`.
- **OPC UA** — Enter the server IP to use port 4840, or supply a full endpoint for a custom port or path. Enter the server’s NodeId, such as `ns=2;s=Speed`.

The test table shows only the tags you add. Readable tags on the active connection refresh in batches, typically once per second. Switching back to **Scan** pauses polling.

Open **Address and paste** to search project symbols or paste several tags. Use **Remove selected** or **Clear all** to edit the current protocol’s test list. [View connection settings](docs/images/online-test.png)

### S7 test results

In the V19 project above, select six tags from DB1 and two from DB2. Right-click and choose **Copy checked rows**, then switch to **Online test**. The preview lists only those **eight tags**. Check the addresses and data types, then click **Import**. Use the address of a PLC you have permission to access. The IP shown here belongs to the test setup.

| 1. Copy the eight checked tags | 2. Review the S7 import |
| --- | --- |
| [![Eight checked rows and the Copy checked rows command with its Ctrl+Shift+C shortcut](docs/images/v19-checked-tags.png)](docs/images/v19-checked-tags.png) | [![S7 import preview listing six tags from DB1 and two from DB2 with their addresses, data types, and symbols](docs/images/s7-import-preview.png)](docs/images/s7-import-preview.png) |

**3. Check the readings**　All eight rows show a value at `10:11:31`. The `Int` at `DB1.DBW2` reads `75`. The last two rows show `True` at `DB2.DBX0.0` and `False` at `DB2.DBX0.1`.

![S7 test results showing symbols, absolute addresses, data types, live values, and read times for all eight tags](docs/images/s7-live-values.png)

## From tag review to HMI and SCADA

For a pump, review the running signal, fault bit, and discharge pressure in Scan. Flag the fault bit for alarms and the pressure for trends. After export, map the fields to the target system’s data acquisition settings.

In [Mingcedar HMI / SCADA][scada], bind the running signal to a status indicator and show the pressure trend alongside the fault history.

[scada]: https://hqxsys.com/en/hqserver?utm_source=github&utm_medium=referral&utm_campaign=tia_scan&utm_content=readme_en

## License

Copyright © 2026 HQ XSYS · MingXu. Mingcedar Scan uses the [GNU GPL v3.0 only](LICENSE.txt) (`GPL-3.0-only`). Each [release](https://github.com/XhPatrick/TIA-Scan/releases) includes the matching source and build scripts under **Source code (zip)**. See the [third-party notices](offline-desktop/Packaging/THIRD_PARTY_NOTICES.txt) for dependency licenses.

## Development and verification

The desktop app uses Python and Qt 6. The offline engine uses C# and SQLite. Live reads use [python-snap7](https://github.com/gijzelaerr/python-snap7) for S7 and [asyncua](https://github.com/FreeOpcUa/opcua-asyncio) for OPC UA.

| Source | Purpose |
| --- | --- |
| [Desktop](offline-desktop/scan_ui) | Project selection, windows, [translations](offline-desktop/scan_ui/i18n), and [results](offline-desktop/scan_ui/results) |
| [Online tags](offline-desktop/scan_ui/online_tags.py) | Per-PLC test lists, [S7](offline-desktop/scan_ui/online_s7.py) and [OPC UA](offline-desktop/scan_ui/online_opc.py) reads |
| [Project versions](offline-db/src/Project/Versions) | TIA Portal version handling and [DB interfaces](offline-db/src/Project/Interfaces) |
| [Decoding](offline-db/src/Decoding) | DB layouts, [tag review and export](offline-db/src/Review), and [SQLite storage](offline-db/src/Storage) |

If a connection drops, Scan clears stale readings and timestamps for that connection and retries from the first batch. After an OPC UA reconnect, Scan resolves saved namespace URIs again so a changed namespace index does not point a tag at the wrong node.

**Further reading in Chinese** · [Reproducible V20 sample](offline-db/tests/fixtures/v20-standard-multi/README.md) · [Architecture and test results](docs/架构与实测.md) · [Openness comparison](docs/Openness验收.md) · [Read-only field checks](docs/现场只读验收.md)

## Build on Windows

On Windows x64, install Python 3.14 x64, the .NET 10 SDK, and Visual Studio 2022 or later with the **Desktop development with C++** workload and Windows SDK. From the repository root, run the [packaging script](offline-desktop/package-windows.ps1).

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\offline-desktop\package-windows.ps1 -OutputDirectory ..\Mingcedar-Release
```

The script builds the engine with .NET Native AOT and the UI extensions with Cython. It extracts the portable ZIP, checks the packaged dependencies and licenses, starts the app, and runs 11 regression tests before replacing the output. Use `-DotNetExecutable` and `-PythonExecutable` to select specific toolchains. For an optional installer, pass `-InnoCompiler` with the path to `ISCC.exe` from Inno Setup 6.3 or a later 6.x release.

To run from source, install [the Python dependencies](offline-desktop/requirements.txt) in a virtual environment. Build `ssdb` for your platform using [the solution](Mingcedar.Scan.slnx) and set `SSDB_EXECUTABLE` to its path. Run `python offline-desktop/main.py` from the repository root. To run the tests, switch to `offline-desktop` and run `python -m unittest discover -s tests`. Protocol tests use local loopback services.
