# S7-1500 标准 DB 的 DTL 字段

**一个 DTL 占 12 字节，含 8 个字段。** 西门子 [WinCC Unified V19 系统手册 §14.2.1.2，第 1436 页](https://support.industry.siemens.com/cs/attachments/109828368/WinCC_VisualizingProcessesUnified_deDE_de-DE.pdf#page=1436)在 S7-1500 通信类型表中列出了总长度。

以下偏移从 DTL 首字节算起。[WinCC Advanced V14 SP1 中文手册 §1.6，第 185 页](https://cache.industry.siemens.com/dl/files/177/109747177/att_918689/v1/WCCA_Comm_zh-CHS.pdf#page=185)与 [STEP 7 V20 的 DTL 定义](https://docs.tia.siemens.cloud/r/en-us/v20/data-types/date-and-time/dtl-s7-1200-s7-1500)给出的字段类型和字节位置一致。

| 字段 | 类型 | 相对字节范围 | 相对起始位 |
| --- | --- | ---: | ---: |
| `YEAR` | `UINT` | 0–1 | 0 |
| `MONTH` | `USINT` | 2 | 16 |
| `DAY` | `USINT` | 3 | 24 |
| `WEEKDAY` | `USINT` | 4 | 32 |
| `HOUR` | `USINT` | 5 | 40 |
| `MINUTE` | `USINT` | 6 | 48 |
| `SECOND` | `USINT` | 7 | 56 |
| `NANOSECOND` | `UDINT` | 8–11 | 64 |

## V19 工程核对范围

按 [STEP 7 V20 的块访问规则](https://docs.tia.siemens.cloud/r/en-us/v20/programming-basics/blocks-in-the-user-program/blocks-with-optimized-access/basics-of-block-access)，标准 DB 有固定地址，优化 DB 只按符号寻址。对标准 DB，若 [Openness 导出](Openness验收.md)只给出 DTL 的起始位 `B`，则各字段的起始位为 `B + 相对起始位`。核对 V19 工程时，这 8 个位置属于依据公开结构表推导的结果，XML 直接证实的只有父项位置。
