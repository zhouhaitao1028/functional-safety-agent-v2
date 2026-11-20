---
name: stage-sw-integration-testing
description: 软件集成测试环节的工程师经验 skill：声明本环节用到的指南模板、易错点与跨环节跳转参考。由软件测试工程师维护。
stage: sw-integration-testing
---

# 软件集成测试 Skill

> 本 skill 由软件测试一线工程师维护，harness 在执行集成测试任务前按本声明检索材料并注入子 Agent。

## 用到的指南模板

- `gd-sw-integration-testing` 软件集成测试指南（主指南，接口/安全机制/时序/资源四类用例按第 2 节执行）
- `tp-sw-integration-test` 软件集成测试用例模板（产出物格式，时序资源用例必须标注目标环境）
- `tp-sw-architecture-spec` 软件安全架构设计规范模板（输入物，被测集成层与接口按架构规范）

## 易错点

- 只测功能不测安全机制的诊断覆盖：故障注入用例缺失是集成层最大缺口。
- 时序用例在宿主机跑：结论不能代表目标环境，必须目标机实测。
- E2E 保护只验证正向：错误计数、CRC 错误的负向用例必须覆盖。
- 资源实测与预算脱节：无余量结论的占用数据视为无效。

## 跳转参考

- 当接口测试发现接口定义缺陷 → 回跳软件安全架构（`sw-safety-architecture`）并同步软件接口总览表。
- 当安全机制在集成层失效 → 通知软件安全分析（`sw-safety-analysis`）复核 DFA 结论。
- 当本层全部通过 → 进入合格测试（`sw-qualification-testing`）。
