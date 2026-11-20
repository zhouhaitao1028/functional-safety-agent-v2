---
name: stage-sw-safety-analysis
description: 软件安全分析环节的工程师经验 skill：声明本环节用到的指南模板、易错点与跨环节跳转参考。由软件安全分析工程师维护。
stage: sw-safety-analysis
---

# 软件安全分析 Skill

> 本 skill 由软件安全分析一线工程师维护，harness 在执行 FMEA/FTA/DFA 分析任务前按本声明检索材料并注入子 Agent。

## 用到的指南模板

- `gd-sw-safety-analysis` 软件安全分析方法指南（主指南，FMEA/FTA/DFA 选型与执行按第 2 节执行）
- `tp-sw-safety-analysis` 软件安全分析报告模板（产出物格式，安全机制必须回填需求编号）
- `tp-sw-requirements-list` 软件安全需求清单模板（输入物，核对需求状态必须为已批准）

## 易错点

- 只做 FMEA 不做 DFA：共因失效（同一时钟、电源、内存分区、调度）漏分析是最常见审核发现。
- 安全机制写了但没回填软件安全需求编号：机制成「无源之水」，测试也无从验证。
- ASIL 分解缺独立性论证：直接把 ASIL D 拆成两个 ASIL B 而不给免于干涉证据，评审必挂。
- 分析对象与架构版本不一致：架构更新后分析报告必须重新评审，禁止沿用旧版本结论。

## 跳转参考

- 当 DFA 发现共因无法消除 → 回跳软件安全需求（`sw-safety-requirements`）新增安全机制需求，禁止只在分析报告里写结论。
- 当涉及要素共存或 ASIL 分解 → 按 ISO 26262-9 §6/§7 执行，证据登记到 DFA 表与架构 FFI 章节。
- 当顶事件来自安全目标 → 与 TSR 层 FTA 衔接，软件层割集必须落在软件可控制的基事件上。
