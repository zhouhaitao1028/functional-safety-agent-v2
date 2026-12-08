---
name: ssr-requirement-rewrite
label: SSR需求描述改写
description: 把上游 TSR（技术安全需求）逐条改写为合规的 SSR（软件安全需求）需求描述并写入示例/正式表格。适用于：用户给一批 TSR ID 要求改写成 SSR、要求按最新规则更新某条 TSR 的 SSR 描述、要求同步到示例文档/正式表、询问 SSR 需求描述格式/激活条件/判据/安全状态写法。核心输出是四层结构需求描述（当〈激活条件〉时，若探测到〈现象〉，则应进入安全状态：判断条件/判据），并落位到 AIPilot / AIParking 等页的表格行（B=YYMMDD-作者首字母新增、C=InReview、D 留空、E=TSR ID、F=需求分类、G/H=章节名称/接口属性必须写（最终版无章节-新/标题-新列）、J=需求描述、K=安全状态、P/Q/R+S~Z 补全）。触发词：TSR、SSR、需求描述改写、改写、AIPilot、AIParking、安全状态、条件判断式。
---

# SSR 需求描述改写

把上游「TSR」逐条改写为合规「SSR」需求描述并写入表格。**全程不看 SSR 正式表的需求描述列内容**（只可读示例文档 A:E 列定位行号、正式表 A 列避免撞号），改写依据只来自上游 TSR 原文与本文档规则。

## 动手前必读

**完整读一遍 `references/ssr_rewrite_rules.md`**（合并版规范，2026-11-20 最新）——含红线、激活条件映射、判据模板、句式、存量冲突、四页写法档案、列规范、**条件判断式格式**、**通讯判据 ACC_51 引用式（2026-11-20 校正）**、**安全状态格式与校验规则（附录E）**、**准入门槛与自评规则（附录G，2026-11-16 rev2274 新增：TSR 准入门槛 17 项、SSR 撰写准入 6 项、自评规则 4 条、跨表写入纪律、标签池 15 列总表、章节标题刷写映射链）**、**格式校正专项流程（附录D 六，2026-11-20）**、**信号查询方法论（附录F 八，2026-11-30 实战沉淀）**。本文件只给流程骨架与关键规则速查。

## 工作流

### 1. 定位上游 TSR 原文

- 从本地数据文件（`pilot_new_batch_full.json` / `parking_all.ndjson` 等）按 TSR ID 提取：desc（原文描述）、safe_state（安全状态记录ID）、PDU（3.0/L3架构）、功能打勾列（All Feature/Pilot/HNP/UNP/ACC）、ASIL、FDTI/FHTI/FRTI、变更记录（change_log）。
- **ASIL / FHTI / FDTI / FRTI 四列完全追溯上游**（2026-11-11 需求方定稿）：不参考标签池、不自定值、不改写，TSR 原文写了什么就照抄什么；TSR 缺失/为空/矛盾时单元格标黄并在格内写疑问（缺哪个字段、为何追溯不到），不编造填充；FHTI/FDTI 是安全时间间隔指标，不得当通讯超时值。
- **没有本地数据时——上游 TSR 输入文档（2026-12-08 需求方指定权威源）**：飞书多维表格《L2域控系统技术安全需求TSR_V1.0》（base_token=`PpSFbBfcQaUXIasm7PocJSJRnvd`，https://xfmkp6q7le.feishu.cn/base/PpSFbBfcQaUXIasm7PocJSJRnvd），按 TSR ID 前缀选表：`TSR_AIPilot_*`→ASW_Pilot_TSR（tblurmw5zMePNojf）、`TSR_AIParking_*`→ASW_Parking_TSR（tblHdp7uenQUJ3vh）、`TSR_AEB_*`/LDP&ELK/AES→对应表（tblzAWIDaNFegm1w / tblR1Bo85G9PODDk / tblb8BOUn7dkdr12）；安全状态对照 Pilot_SafeState（tblifaWWdIVq2kzf）、判据补全可查 L2 ErrorID信号需求列表（tblscr6pqB6bewuA）。读取：`lark-cli base +record-list --base-token PpSFbBfcQaUXIasm7PocJSJRnvd --table-id <tbl> --filter-json '{"logic":"and","conditions":[["TSR ID","contains","<TSR_ID>"]]}' --field-id "TSR ID" --field-id "TSR Description" --field-id "状态" --format ndjson --as user`。关键列：**TSR ID（编号）、TSR Description（需求原文，J 列唯一改写依据）**、状态、ASIL/FDTI/FHTI/FRTI、Safe State（link）、功能打勾列（All Feature/Pilot/HNP/UNP/ACC）、L3架构PDU/3.0架构PDU、TSR变更记录、reference information、备注、FSR backup、Related_FSR。
- 变更记录（change_log/TSR变更记录列）里常有「从SafeStateX变更为SafeStateY」「timeout从X改为Y」等关键信息，**必须读取**——安全状态和判据数值以**最新变更后**为准。

### 2. 确定落位

- 按 TSR ID 前缀与功能打勾列确定落到哪个页、哪个系列：
  - AIPilot 页：ACC 系列 / Pilot 系列（按打勾：All Feature 全勾→「当任一高速CP功能激活时」；Pilot 打勾→「当Pilot及以上功能激活时」；HNP+UNP→「当HNP或UNP功能激活时」）
  - AIParking 页：按 SSR ID 系列（RPA→当RPA激活时、RPALine→当RPALine激活时、LPNP→当LVPCruise激活时、General/全勾→当所有泊车功能激活时）——**不读上游 LPNP 打勾列**
- **编号分配**：查正式表 A 列已占用编号（避免撞号），示例文档已用编号顺延。AIParking 各系列/ AIPilot 各系列分别计数。
- **行位置**：示例文档里新内容与已有内容**隔空一行**（先看已有数据最后一行，空一行再写）。

**G/H 自动匹配（2026-11-30 新增；H 细粒度 2026-12-04 起）**：写 G（章节名称）/ H（接口属性）前，先按「上游 TSR 中的信号名」查 `references/ssr_rewrite_rules.md` 附录F 七「信号→G/H 自动匹配映射表」——命中信号关键词即得 G/H 候选，再按故障类型（有效性/通讯/关联联件/值监控）定 H（**2026-12-04 起 H 按细粒度：接口+故障类型，如 EPS高速反馈接口通讯异常、仪表状态接口异常；新行按细粒度写，存量行粗分类值不动**）；页内既有同故障先例优先沿用，未命中从附录F 二/三标签池归类并在交付说明标注「新增映射」。**G 列选择依据＝需求描述（J 列）故障语义，标签池仅命名分类清单**（2026-12-07 需求方确认）：描述为故障/异常/通讯 → 归「XX系统故障」、系统激活/ODD → 归「SafetyODD XX系统」、预期功能限制/监控 → 归对应类；标签池只管给语义起名分类、不是决策依据，配对表（ConfigCheck BTishc）仅交叉验证归类正确性、不作选择依据。

### 3. 组装 J 列需求描述

按 `references/ssr_rewrite_rules.md` 的四层结构与条件判断式格式组装。关键规则速查：

- **四层结构**：`当〈激活条件〉时，若探测到〈故障现象〉，则应该进入安全状态：` + 判据块
- **条件判断式格式**（上游以「如果〈信号〉指示以下情况…」描述信号取值组合时）：
  ```
  当〈激活条件〉时，若探测到〈现象（自然语言，不含信号名）〉，则应进入安全状态：
  判断"〈现象原文〉"的条件：
  以下情况：
  〈信号名〉 == 〈枚举值〉 &&
  ```
  现象句**不含信号名**；信号表达式 `信号名 == 枚举值` 逐行、行末 `&&`；枚举值用上游原文（如 `1_Normal`、`1_BrakePedalApplied`、`TCSA_1_True`、`TCSOpngSts_2_Fault`）。
- **信号语义翻译**（2026-11-09 需求方定稿）：TSR 直接用信号名代替描述时，现象句必须翻译成中文语义——普通描述场景用「**中文语义（信号名）**」（如 `TrShftLvrPos`→「挡位未指示前进（TrShftLvrPos）」），条件判断式场景用纯中文；**绝不裸堆信号名**。
- **通讯/有效性/取值判据**：
  - **AIPilot 页 PDU 通讯异常类：ACC_51 引用式收尾（2026-11-20 需求方校正，默认格式）**——`1）RC、CRC、Timeout故障阈值判断参考SSR_Aurix_APP_ACC_51`，**不写死帧数**；ACC_51 定义：RC/CRC=5帧、Timeout=10帧（≥500ms 则 5帧）。正式表先例 11 行（ACC_02/03/06/08/09/10/11/14/16/18/20_1）；例外：Pilot_12_1 保留英文三行、ACC_91/92/93 带接口描述
  - 三行英文新模板（`Rolling counter: N signal cycles` / `Checksum: N signal cycles` / `Time-out:XXms` 每项一行）**仅 Pilot_12_1 存量沿用**，新产物 AIPilot 页不用
  - 存量 RC/CRC 英文句（`Checksum error for N message cycles; RC error for N message cycles; Timeout for XXms.`）：**存量行保留原样不重写**，新产物不用
  - 超时值以上游原文为准，**不得拿 FHTI/FDTI 当通讯超时**；上游未给时长写「待人工确认」标黄
  - **Debounce 默认值（2026-11-16 rev2274）**：行车通讯校验 Timeout debounce 统一 500ms、RC/CRC 阈值统一 10 帧（新国标 S61D+EREV）；FSR/TSR 已给明确值仍以逐字一致优先（与 ACC_51 5/10 帧基准的关系：ACC_51 为通用阈值基准，Debounce 默认适用于未给明确值的新国标项目）
- **准入门限（2026-11-16 rev2274）**：动手前先按 `附录G` 一/二核对——TSR 与 FSR 一致性（状态/打圈/安全状态/ASIL/FHTI-FDTI-FRTI 且 FDTI+FRTI≤FHTI、诊断类须有 FTTI）、追溯完整、信号释义明确、通讯判据三值齐全；预期功能类不得带时间属性/不分配安全状态；QM 一般不进安全状态；阈值与 FSR 逐字一致；同对手件通讯/有效性/值故障三类齐备；SS 编号与定义匹配（如 052 由 SS13 改 SS20）。**SSR 撰写准入 6 项**：ID 唯一、枚举在池内（字节级）、标签可映射、安全状态可溯源、一行一故障类型（_1 拆分）、占位写「待更新」不写「未提及」
- **信号查询（2026-11-30 实战沉淀，改写先查信号不编造枚举）**：判据枚举/PDU 归属查三级来源——① **信号映射表**（PIE100_PPV2 IPD_SWC 全量矩阵，spreadsheet-token=`UQ8Fs5wCNhimJfth65PcuEPBn5d`、sheet `6973fb`，E 列=信号名、D 列=PDU 记录类型，`lark-cli sheets +cells-search` 按信号名检索）确认信号→PDU 归属；② **正式表存量 SSR 判据**逐字对照取枚举先例（如 DrvrSbltAtc≠1、TrShftLvrPosV==1_Invalid、ChACCAccReqResp_3_ControlNotAllowedForError、ICBVC_20ms_Group03_reserved1==0x0/0x3/0x4 折叠、0x2/0x5/0x6 故障）；③ **TSR 原文阈值 + L2 ErrorID 信号需求列表**（SOC 软件故障走 MD/MFF ErrorID 链路、心跳类 `counter不更新超过500ms`、片间 E2E 用 PpGetMwE2EResult）。能查到→写真实判据去黄；映射表查无+存量无先例+上游未给→保留标黄+格内写疑问；**绝不编造枚举名**。完整规则见 `references/ssr_rewrite_rules.md` 附录F 八。
- **「或」条件**：独立条件拆多行（如 010→ACC_54 故障行 + ACC_54_1 激活行），对齐正式表存量拆分做法
- **LPNP 1.0/2.0**：周期不同（1.0=10、2.0=5）必须分支分开写，K 列标注对应安全状态
- **预期功能类**（上游为「应不响应」）：直接按上游原文转述，不套三段式
- **预期功能限制类（2026-12-04 需求方定稿，不套故障四层结构）**：`当〈激活条件〉时，应对〈执行对象〉下发的〈量〉值进行限制：限制表参考横纵向限制表标定值 高速接口限制-〈接口〉`——阈值不展开、句尾「横纵向限制表标定值」超链接、不标黄；激活条件按圈选（All Feature→「当任一高速CP功能激活时」、Pilot/HNP/UNP→「当Pilot及以上功能激活时」）；正式表先例 ACC_21（动力扭矩→IMCU高速接口）/ACC_22（制动力→IBS高速接口）/Pilot_08（EPS前轮转角→EPS高速接口）；故障类限制（如 NP_16）仍走四层结构+句尾链接，两类都引用标定表不写死阈值

### 4. 确定 K 列安全状态

- **新页（AIParking20261111 / AIPilot20261111）K 列格式以 ConfigCheck 副本为准**（读取基准，禁止写入）：AIPilot 页用胶囊值 `SS<n>-<动作描述>`（选项池 22 项）、AIParking 页用简短 SS 码+文言后缀（选项池 13 项），完整选项存档与校验流程见 `references/ssr_rewrite_rules.md` **附录E**；与示例文档旧值不一致时以 ConfigCheck 为准并在交付说明列出差异。
- **行车安全状态-新国标标签池（25 项，2026-11-19 定稿，见 `references/ssr_rewrite_rules.md` 附录F 四）**：NA + SS1~SS21 + SS100/SS101/SS200；与 ConfigCheck-1111 标签池 G 列及「附CP安全状态-新国标项目」页 SafeState 集合逐字一致（SS20 权威文案含「+抑制变道」）；正式表行车安全状态-新国标标签池以附录F 四为准，示例文档新页 K 列胶囊池仍以 ConfigCheck 副本（附录E 22 项）为准。
- AIPilot 页存量正式表：**简短 SS 编号**（SS1~SS21），编号依据「附CP安全状态」页定义；如 SS1=断纵向RZCU、SS2=缓退1.5s断RZCU、SS4=断EPS、SS5=断纵向&横向、SS7=断RWS、SS10=降级ACC、SS14=限横向加速度、SS16=限纵向减速度。
- AIParking 页：SS 码。
- 上游 safe_state 记录 ID → 查对应 SS 编号（safestate_pilot.ndjson 等本地映射）；**以上游最新 TSR 的 SS 为准**，正式表存量若已演进（如 SS6 智己取消监控）以用户指示为准并提示差异。

### 5. 写入示例文档

- 工具：`lark-cli sheets +cells-set --spreadsheet-token <token> --writes @<payload>.json`
- 示例表格：spreadsheet-token=ThN8sKgd6hf0MFtaGcQcAogKnLd；AIParking sheet_id=QSrLA9、AIPilot sheet_id=0349fc
- 写入格式：每项 `{"sheet_id": ..., "range": "A21:Z40", "cells": [[...]]}`，range 矩形边界行列数严格一致
- 列顺序：A=SSR ID、B=`YYMMDD-作者首字母: 变更内容`（如 `261111-zyl: 新增`，2026-11-11 统一新格式；历史 8/6 位混用不追溯）、C=InReview（上游已废弃写「废弃」）、D=''、E=TSR ID、F=需求分类（功能性）、**G=章节名称（必须写）、H=接口属性（必须写）**（2026-11-12 需求方定稿：最终版无「章节-新/标题-新」列；取值按故障语义从规范附录F 二/三标签池归类，页内既有同故障先例优先沿用，不新造值）、I=严重度（SHALL）、J=需求描述、K=安全状态
- **架构执行主体与追溯列（必写，勿漏）**：P/Q/R=架构执行主体 PIE060/070/210（AIPilot 以规范附录F 五节定稿池为准：PIE060 NA/CI/Safe-VMSS/Safe-AEB/Adp-VMS/Adp-SM/Adp-DDM/Adp-ADAS/BSW/空、PIE070 NA/CI/Safe-DC/Safe-AEB/Safe-VMS/Safe-SM/Safe-DDM/Adp-ADAS/BSW/空、PIE210 NA/CI/FMB-DCL/FMB-EAM/FM-FCA/FM-ACM/MCF-SM/FM-DDM/MCF-ADAS/FM-HMIM/FM-VMP/BSW/空（2026-11-30 按 ConfigCheck-1111 标签池 J 列对齐：FM-FCA/FM-ACM 独立、含 BSW）；继承正式表同一 TSR 存量行归类值，不新造值）、S=3.0架构新国标（继承存量为主＋上游矩阵交叉校验＋矛盾标黄写疑问，三层口径见规范五·补）、T/U/V=3.0/L3/1.0架构PDU/RTE（以上游 TSR 为准，缺失/为空标黄写疑问）、W/X/Y/Z=ASIL/FHTI/FDTI/FRTI（完全追溯上游原文，见规范「五·补」）；AA~AF 功能画圈按该页存量行惯例（示例页存量行留空则不写）
- 需要插行时用 `lark-cli sheets +dim-insert`（position 为插入位置，新行落在该位置前）
- **标签池引用与下拉校验（2026-12-04 需求方确认）**：凡有相关标签池的列（C 需求状态/F 需求分类/I 严重度/G 章节名称/H 接口属性/K 安全状态/P/Q/R 架构执行主体等）取值**必须依据标签池现有标签**——页内先例优先 → 附录F 二/三/四/五归类 → 附录F 七信号映射命中 → 均无则标黄写疑问，**不新造标签**；带标签池的列**一律做成下拉框**（池引用下拉默认胶囊高亮）；写入后立即重挂下拉并做逐片段字节级审计 + dropdown-get 抽验（0 无效才可交付）。完整总则见 `references/ssr_rewrite_rules.md` 附录F 〇
- **池引用与下拉校验·操作五步法（2026-12-04 实操沉淀）**：① **建池列**——标签池 sheet 列尾追加（实案 G 章节名称→P2:P217 共 216 项、H 接口属性→**Q2:Q122 共 121 项＝细粒度 112 项[接口+故障类型，2026-12-04 起] + 存量粗分类 9 项[兼容存量，不增不删]**；**2026-12-07 起 G/H 改挂「章节名称-新」C 列 C2:C47 共 46 项 /「接口属性-新」D 列 D2:D128 共 127 项，P/Q 旧池废弃**），选项集=页内既有取值 ∪ 附录F 二/三标签池去重并集、**只取既有标签禁新造**；`+cells-set --range` + `--cells @file`（二维数组）写入，写后 csv-get 逐项比对 + 回读既有池列确认 0 破坏；② **挂池引用**——`+dropdown-set` **2026-12-07 起** G→`--source-range "'标签池'!C2:C47"`（单选 46 色）、H→`--source-range "'标签池'!D2:D128"`（多选 127 色；旧写法 P2:P217/Q2:Q122 废弃），单选不传 `--multiple`、多选传 `--multiple`，**默认胶囊高亮禁 `--highlight=false`**，重挂只改验证规则不改值；**C/F/I/P/Q/R 六列（2026-12-08 起）**——C 需求状态→`'标签池'!A2:A6`（单选 5 色）、F 需求分类→`'标签池'!B2:B3`（单选 2 色）、I 严重度→`'标签池'!E2:E4`（单选 3 色）、P PIE060→`'标签池'!H2:H10`（多选 9 色）、Q PIE070→`'标签池'!I2:I10`（多选 9 色）、R PIE210→`'标签池'!J2:J13`（多选 12 色），标签池 sheet 的 A/B/E/H/I/J 列与 ConfigCheck-1111 同布局无需新建池列，挂接范围=整列全部数据行、表行数变化时同步扩展（实案 2026-12-08 AIPilot20261207 页 dK0Vgl）；③ **单格抽验**——`+dropdown-get` 或 `+cells-get --include data_validation` 验 type=listFromRange + range 指向新池；④ **审计**——逐片段字节级 ∈ 池（禁 strip、'NA'≠'NA '）+ enable_highlight=true 且 highlight_colors 数=池项数 + 重挂前后值基线 0 差异；⑤ **交付前复核**——全量审计 TOTAL_INVALID=0 + `+changeset-get` 复核改动范围。**坑点**：listFromRange 回读 range 不带 sheet 前缀（写回须补 `'标签池'!`）、全区域 dropdown-get 易截断（216 色×28 格）须用单格、listFromRange items 可能为空（选项集以回源表 csv-get 为准）、写池列超物理行数自动 addRow 属正常、多选列写值须 multiple_values 数组禁逗号拼接、changeset-get 大载荷不支持 `--output-path` 须 stdout 重定向。完整命令形态见 `references/ssr_rewrite_rules.md` 附录F 〇·一
- **写入后必须回读验证**（`+csv-get` 读回该区域），确认行列数、值、空行隔开均正确

### 6. 交付

- **改写完的 SSR 以表格形式输出（2026-12-08 需求方定稿）**：产物落位到飞书电子表格目标页表格行（列规范见 `references/ssr_rewrite_rules.md` 附录A）；交付汇报同样以表格呈现（每行一条：TSR ID→SSR ID、写入行号、需求描述摘要、安全状态、处理说明），不以叙述性段落替代表格。
- 汇报：每条 TSR → SSR ID 映射、写入行号、关键处理说明（拆行/废弃/待确认/存量冲突）
- 明示发现的问题：上游与正式表存量不一致、枚举值格式差异、待人工确认项

## 红线（速查，详见规范）

- 不改写过程中看 SSR 正式表的需求描述内容（只读 A 列避撞号、示例 A:E 列定位行号）
- 不虚构输入中没有依据的信息；无法确认写「待人工确认」标黄
- **上游问题一律标黄＋写疑问**（2026-11-06 需求方定稿）：数据矛盾/缺失/不清或改不成要求格式时，对应单元格标黄并在格内写清疑问，便于拿去找 TSR 上游
- 超时值以上游原文为准，不用 FHTI/FDTI 当通讯超时
- **AIPilot 页通讯异常类判据用 ACC_51 引用式、不写死帧数**（2026-11-20 校正）；三行英文仅 Pilot_12_1 存量沿用
- 存量行（正式表既有英文句/旧格式）保留原样不重写
- G/H 必须写（2026-11-12 需求方定稿：最终版无「章节-新/标题-新」列；G=章节名称、H=接口属性，取值按故障语义从规范附录F 二/三标签池归类，页内既有同故障先例优先沿用）；D 列保持清空
- 安全状态/判据数值以**上游最新变更**为准；与正式表存量冲突时提示用户定夺
- **准入门限不通过不硬改**（2026-11-16 rev2274）：TSR 与 FSR 一致性/追溯/释义/判据三值、预期功能 vs 故障诊断、QM 口径、阈值逐字一致、三类齐备、SS 编号匹配——不过则退回或标黄写疑问；占位字段统一「待更新」不写「未提及」

## Resources

- `references/ssr_rewrite_rules.md`：完整规范（红线、激活映射、判据模板、条件判断式格式、四页档案、列规范、存量冲突、**附录G 准入门槛与自评规则、附录F 八 信号查询方法论**）——**动手前必读**
- `scripts/`：14 个可执行脚本 + 4 份配套说明/快照 + `config.json`（**2026-12-08 起并入技能包**），供批量写入/回读/审计/下拉挂接/自评/对账使用。首看 `scripts/00_存档说明.md`（脚本↔Skill 规则映射与已知坑）；**所有轮次参数集中在 `scripts/config.json`**——agent 调用脚本前必须按当前轮次核对并改写该文件（workbook_token / workbook_main_token / pool_sheet_name / target_sheet_name / target_sheet_id / target_last_row / review_sheet_id / sheets 四表 id+last_row；**upstream 上游 TSR 输入文档**：tsr_base_token/tsr_base_name/tsr_base_url/tables 各功能域表 id/tsr_id_field/tsr_desc_field；换工作簿/新表时用 `lark-cli drive +search` 取 token、`lark-cli sheets +workbook-info` 取 sheet_id），**不要改脚本代码**；01/03/07/09 依赖中间文件无硬编码，05 的 JOBS 池引用范围与池列布局强相关需人工核对。脚本经 `lark-cli` 调飞书表格（`+cells-set` / `+csv-get` / `+dropdown-update` 等），运行前提是当前 agent 具备对应表格读写权限。
