# Mingcedar Scan · Siemens PLC tag export for TIA Portal and STEP 7 Classic

[**Download v1.0.0 for Windows x64**](https://github.com/XhPatrick/TIA-Scan/releases/download/v1.0.0/Mingcedar-Scan-1.0.0-Windows-x64.zip) · [Latest release](https://github.com/XhPatrick/TIA-Scan/releases/latest) · [简体中文](README.md)

Mingcedar Scan is a standalone desktop tool for extracting Siemens PLC data block (DB) tags from saved engineering projects. Review symbolic names, data types, byte and bit offsets, and verified absolute addresses. Export the results to **Excel, CSV, JSON, or SQLite**. Offline scanning and export work without a PLC connection, TIA Portal installation, or TIA Portal Openness.

![TIA Portal V21 project showing three data blocks, 43 tags, and keyword rules for alarms and trends](docs/images/scan-rules.png)

## Export PLC tags to Excel or CSV

1. Extract the entire ZIP and run `Mingcedar.Scan.exe`. Keep the `runtime` folder beside the executable. Use the language menu at the top right to select English.
2. Click **Open project** or drop the project into the window. If the project contains multiple PLCs, choose one and click **Scan**.
3. Select a DB in the project tree. Press **Ctrl+F** to find a symbol or an address such as `DB1.DBX0.3`. Use **Rules** to flag alarm and trend candidates.
4. Check the rows you need. Choose **Export → Checked** and select a format. **Checked** includes checked tags outside the current filter. Use **Ctrl+S** to save a SQLite session with your selections, rules, and filters.

## Supported projects and DB addresses

| Input | What to open |
| --- | --- |
| TIA Portal V14–V21, including V15.1 | An uncompressed project such as `.ap21`. Restore archives with the corresponding TIA Portal version first. |
| STEP 7 Classic | The `.s7p` file with its original project directories alongside it. |

The scan covers DB tags only. It excludes M, I, Q, and direct peripheral addresses. A layout offset describes a member’s position inside a block. If the project cannot establish a fixed address, **Absolute address** stays blank. Select a warning in the project tree to see why a block was skipped.

## Read live values over S7 or OPC UA

**Online test** is read-only. Use it on equipment you have permission to access.

- **S7 direct** — Copy checked rows with **Ctrl+Shift+C**, switch to **Online test**, check the tag list, and click **Import**. Enter the PLC IPv4 address. For manual entry, pair a DB address with its type, such as `DB1.DBD4` and `Real`.
- **OPC UA** — Enter the server IP to use port 4840, or supply a full endpoint for a custom port or path. Enter the server’s NodeId, such as `ns=2;s=Speed`.

Readable tags on the active PLC refresh in batches, typically once per second. Switching back to **Scan** pauses polling.

[Open project screenshot](docs/images/start.png) · [Online test screenshot](docs/images/online-test.png)

## From tag review to HMI and SCADA

Use the reviewed list to plan screen bindings, alarms, and historical trends. Explore [Mingcedar HMI/SCADA](https://hqxsys.com/) for data acquisition and runtime visualization.

[Windows build instructions in Chinese](README.md#windows-构建) · [GPL-3.0-only license](LICENSE.txt)
