# 需求交付文档：可对话 Harness（deepseek-flash 测试）

- 需求 ID：REQ-20261130-001
- 类型：normal
- 阶段：ga（GA 交付）
- 状态：delivered
- 事实源（权威）：`.requirements/REQ-20261130-001/`
- 版本化副本（本目录）：`docs/REQ-20261130-001/`，随代码提交，历史即版本

## 包含文件

| 文件 | 说明 |
|---|---|
| `requirement.md` | 原始需求与提出人信息 |
| `qa.md` | 澄清问答记录 |
| `clarification.md` | 澄清件（范围/验收/约束） |
| `feasibility.md` | 可行性评估 |
| `design-p1.md` | 一阶段（需求分析）设计 |
| `design-p2.md` | 二阶段（详细）设计 |
| `traceability.md` | REQ→FP→TP 追溯矩阵 |
| `dev-report.md` | 开发完成报告（含验证证据） |
| `agents-guide.md` | AI 编码参考（同步到代码库根 AGENTS.md） |
| `test-plan.md` | 测试计划 |
| `test-report.md` | 测试报告 |
| `ga.md` | GA 交付文档 |
| `reviews/clarification_review-r1.md` | 评审记录 |
| `reviews/clarification_review-r2.md` | 评审记录 |
| `reviews/clarification_review-r3.md` | 评审记录 |
| `reviews/code_review-r1.md` | 评审记录 |
| `reviews/design_p1_review-r1.md` | 评审记录 |
| `reviews/design_p1_review-r2.md` | 评审记录 |
| `reviews/design_p1_review-r3.md` | 评审记录 |
| `reviews/design_p1_review-r4.md` | 评审记录 |
| `reviews/design_p2_review-r1.md` | 评审记录 |
| `reviews/design_p2_review-r2.md` | 评审记录 |
| `reviews/design_p2_review-r3.md` | 评审记录 |
| `reviews/test_code_review-r1.md` | 评审记录 |
| `reviews/test_code_review-r2.md` | 评审记录 |

## 版本说明

本目录是需求文档的**版本化交付副本**：`.requirements/REQ-20261130-001/` 是插件写入的事实源，
插件在每次交付件提交、评审提交与 GA 交付时把文档导出到这里并提交
（`docs(<需求ID>): <原因>` 形式的 commit）。查看文档演进用 `git log -- docs/REQ-20261130-001`。

`state.json`、`events.jsonl`、`scope-baseline.json`、`evidence/**` 是运行状态与证据日志，
不是文档资产，只存在于事实源目录，不进入版本库。
