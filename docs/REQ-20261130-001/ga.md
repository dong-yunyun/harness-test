# GA 交付：可对话 Harness（deepseek-flash 测试）

- 需求 ID：REQ-20261130-001
- 类型：normal
- 交付时间：2026-11-30T18:23:12.728Z
- 版本：1.0.0
- 分支：req/REQ-20261130-001
- base：de76cda7d454a39f63121ffde106da3975693bf6
- HEAD：a68659c8db9b58076f03503cd3f87c63dc5e4ef8

## 交付功能
# 需求澄清：可对话 Harness（deepseek-flash 测试）

> 版本：v4（依据澄清评审 r2 的 F-005～F-007 修订；口径基于 Q-001～Q-009 的回答）。

## 1. 背景与目标

- **业务背景**：需要一个能在本机直接与 deepseek-flash 模型对话的工具，用来观察该模型在真实多轮对话中的表现（回答质量、上下文跟随、错误表现、token 消耗），并让同一套操作路径可重复执行。
- **目标用户**：需求提出人本人，仅本机单人使用（Q-009），目标平台为当前 Windows 本机（Q-007）。
- **要解决的问题**：
  1. 目前没有可用入口：代码目录为空项目，只有一次基线提交；
  2. 缺少统一的「密钥 + 模型名 + 服务地址」配置与校验，出错时无法判断是配置问题、网络问题还是服务端问题；
  3. 缺少可判定的边界行为（空输入、超长输入、中断、限流、额度不足）；
  4. 缺少对话成本可见性（每轮与全局 token），而验收周期有费用上限（¥1）。
- **目标**：交付一个终端交互式多轮对话 harness，具备明确入口、可重复操作步骤、可判定错误行为与可核对非功能指标。本文只澄清功能与指标，实现方式留待一阶段设计。

## 2. 功能需求

| ID | 功能描述 | 验收标准 | 优先级 |
|---|---|---|---|
| REQ-001 | 启动自检与配置：密钥从固定环境变量 `DEEPSEEK_API_KEY`（或本地未入库配置）读取；模型名与模型服务地址可经**启动参数或固定环境变量 `DEEPSEEK_MODEL`、`DEEPSEEK_BASE_URL`** 覆盖，默认值为 `deepseek-flash` 与服务方默认地址（环境变量名为需求侧固定接口，命令行参数名由设计阶段确定）；启动时校验并打印生效配置（不回显密钥） | 未设置密钥时立即失败，提示「缺少 DEEPSEEK_API_KEY」+ 下一步建议，退出码非 0；正常工作启动后打印：生效模型名、服务地址及其来源（默认/启动参数/环境变量/本地配置）、**记录状态（固定为「默认开启」，无开关项）**、`/help` 提示，且不出现密钥明文；用 `DEEPSEEK_MODEL`、`DEEPSEEK_BASE_URL` 覆盖后，启动输出随之变化、来源标注为「环境变量」，且请求确实发往新地址（用桩地址可观察） | P0 |
| REQ-002 | 单轮对话：用户输入一条消息，系统调用模型，显示回复 | 输入一条中文问题，界面出现与问题相关的回复正文，非空，并标注生效模型名 | P0 |
| REQ-003 | 多轮上下文：同一会话内保留历史，后续请求携带历史，支持指代式追问；上下文仅在内存，进程退出后不保留、不恢复 | 第 1 轮告知「我的名字是 A」，第 2 轮问「我叫什么」，回复包含 A；`/reset` 后再问同样问题，回复不再断言 A；重启进程后同样问题不再断言 A | P0 |
| REQ-004 | 会话控制命令，仅三个：`/help`（列出全部命令与参数）、`/reset`（清空上下文并确认）、`/exit`（正常退出，退出码 0） | 三个命令各有确定行为并可观察；`/help` 输出含这三个命令及启动参数说明；`/reset` 后上下文清空；`/exit` 打印会话摘要并以 0 退出；不存在其他斜杠命令 | P1 |
| REQ-005 | 流式增量输出；若服务端不支持流式，自动降级为整段输出并在界面明确提示降级 | 正常情况可观察到回复内容分段先后出现**至少两段**，且相邻两段到达时间戳不同（可由运行日志或桩记录核对，用于证明非一次性输出）；首段到达时间单独记录用于延迟统计；强制不支持流式时恰好出现一次降级提示「已降级为整段输出」，且回复完整 | P1 |
| REQ-006 | 错误分类与可读诊断：区分「缺配置、鉴权失败、限流、网络不可达/超时、模型名不被服务端接受、服务端错误」，每类含原因 + 下一步建议 | 逐类构造场景（见 6.4），提示文本包含错误类别与建议且不含密钥明文；各类退出码稳定可区分（限流重试成功除外） | P0 |
| REQ-007 | 有限重试：限流、超时、5xx 在上限内重试（上限 2 次，间隔递增）；耗尽后明确失败 | 注入 429 后首次成功时不产生重复记录；连续 429 超上限时停止并提示，不产生半条回复 | P1 |
| REQ-008 | 用量可见：每轮回复后显示本轮输入/输出 token 与本次会话累计；`/exit` 的会话摘要显示总轮数与累计 token；不做独立 `/usage` 命令 | 每轮后可见本轮与累计两组数值；**服务端未返回用量的轮次按 0 计入累计，退出摘要标注「部分轮次用量不可用」，逐轮求和只统计可见数值**；无缺失用量的会话中，退出摘要数值等于逐轮可见值之和；服务端未返回用量时对话不中断 | P1 |
| REQ-009 | 会话记录落盘可回看：记录默认开启写入本地文件（会话之间可区分），每条含时间、角色、完整消息文本、模型名、用量；会话结束时打印记录文件路径；**不提供关闭记录的开关，也不提供删除/清理命令**（清理由使用者在文件系统层面自行处理）；记录不用于恢复上下文、不导出、不提供检索；记录目录不可写时按只读记录模式降级（会话继续、无留存） | 记录文件含上述字段且逐行可解析；结束时会话打印的路径真实存在且可读；重启后不把记录加载进上下文；记录不含密钥；启动输出中不存在记录开关项，`/help` 中不存在记录/删除相关命令；记录目录只读时输出降级提示且退出码为 0（见 6.4） | P1 |
| REQ-010 | 密钥与敏感信息保护：密钥只从环境变量或本地未入库配置读取；产出物与运行输出不含完整密钥；`sk-` 前缀串输出时脱敏为 `sk-****` | **扫描口径明确为三类，均须 0 处完整密钥**：①代码仓库（`D:\codetest\chat-harness`）全部受版本控制文件；②本需求全部交付件（`clarification.md`、`feasibility.md`、README 及后续设计/测试文档）；③运行输出（标准输出/错误、日志、会话记录、界面回显）。允许出现 `sk-****` 脱敏形态；**`.requirements\REQ-20261130-001\` 与 `docs\REQ-20261130-001\` 中的需求原文复本（`requirement.md`、`state.json`）不计入本需求验收范围，其处置结论在冻结记录中单独登记**（见第 11 节）。错误回显被注入敏感片段时输出为 `sk-****` | P0 |
| REQ-011 | 中文帮助与使用说明：`--help` 以中文列出命令与参数；README 以中文说明环境变量、首次使用步骤、错误含义 | 新用户仅按 README 即可完成 6.2 步骤 1～6；`--help` 覆盖全部参数且为中文；文档不出现密钥明文 | P1 |

已删除两条 v1 草案需求并记录原因：单条非交互调用（Q-001 只要求交互式聊天，验收的真实冒烟亦以交互式单轮完成）；会话记录作为下次上下文种子（Q-003 明确不要求恢复）。

## 3. 范围内

- REQ-001 启动自检、密钥来源、可配置模型名与服务地址（固定环境变量接口）、打印记录状态（Windows 单机）
- REQ-002 / REQ-003 单轮对话与内存内多轮上下文（含 `/reset`）
- REQ-004 三个控制命令 `/help`、`/reset`、`/exit`
- REQ-005 流式增量输出与降级提示
- REQ-006 / REQ-007 错误分类诊断与有限重试
- REQ-008 token 用量可见（每轮 + 退出摘要，缺失用量按 0 并标注）
- REQ-009 会话记录默认开启落盘、可回看（不恢复上下文、不导出、无开关、无删除命令；目录不可写时只读降级）
- REQ-010 密钥零明文与脱敏（扫描口径见 REQ-010）
- REQ-011 中文帮助与使用说明

## 4. 范围外（明确不做）

- 不做工具调用 / 函数调用 / 多轮工具循环 / 本地文件读写执行 / 命令执行（Q-002 明确不做）。
- 不做会话内多模型切换与多模型对比（Q-008 明确不做）。
- 不做温度、最大输出长度等生成参数的可调（Q-008 明确不做，仅使用内置默认值）。
- 不做会话记录的上下文种子恢复、会话分文件、导出、全文检索（Q-003 明确不要求）。
- **不做记录开关与删除/清理入口**：记录默认开启，不提供关闭记录的命令、参数或配置项，也不提供删除/清理命令（F-001 处置：不扩范围，清理由使用者在文件系统层面自行处理）。
- 不做英文界面、双语界面、多语言切换（Q-009 明确只中文）。
- 不做独立 `/usage` 命令及除 `/help`、`/reset`、`/exit` 外的其他斜杠命令（Q-002）。
- 不做非交互式单条调用、批量脚本调用、提示词批量跑批（Q-001 只要求交互式聊天）。
- 不做批量评测报告、指标打分、模型对比排行（Q-001 选 (a) 交互式聊天）。
- 不做图形界面 / 浏览器界面 / 桌面应用。
- 不做多人、多租户、账号与权限体系；不做公网部署。
- 不做 Linux、macOS 支持（Q-007 仅要求
...[truncated 10888 chars]

## AI 编码参考
- D:\codetest\chat-harness/AGENTS.md

## 变更摘要
.gitignore                                      |  24 ++
 AGENTS.md                                       | 164 +++++++++
 README.md                                       | 108 ++++++
 cov_bootstrap.py                                |  30 ++
 harness.cmd                                     |   6 +
 pyproject.toml                                  |  44 +++
 src/chat_harness/__init__.py                    |  10 +
 src/chat_harness/__main__.py                    |  11 +
 src/chat_harness/app.py                         | 322 ++++++++++++++++++
 src/chat_harness/cli.py                         | 194 +++++++++++
 src/chat_harness/clock.py                       |  63 ++++
 src/chat_harness/commands.py                    |  85 +++++
 src/chat_harness/config.py                      | 192 +++++++++++
 src/chat_harness/errors.py                      | 263 +++++++++++++++
 src/chat_harness/input_guard.py                 | 131 ++++++++
 src/chat_harness/llm_client.py                  | 314 +++++++++++++++++
 src/chat_harness/lockfile.py                    |  64 ++++
 src/chat_harness/record.py                      | 271 +++++++++++++++
 src/chat_harness/redact.py                      | 100 ++++++
 src/chat_harness/render.py                      | 175 ++++++++++
 src/chat_harness/session.py                     |  92 +++++
 src/chat_harness/stream_parser.py               | 195 +++++++++++
 src/chat_harness/transport.py                   | 200 +++++++++++
 tests/acceptance/conftest.py                    |  29 ++
 tests/acceptance/test_acc_a_startup.py          | 282 ++++++++++++++++
 tests/acceptance/test_acc_b_conversation.py     | 301 +++++++++++++++++
 tests/acceptance/test_acc_c_commands_records.py | 305 +++++++++++++++++
 tests/acceptance/test_acc_d_errors_retry.py     | 409 ++++++++++++++++++++++
 tests/acceptance/test_acc_e_security_nfr.py     | 429 ++++++++++++++++++++++++
 tests/conftest.py                               | 109 ++++++
 tests/functional/test_conversation.py           | 425 +++++++++++++++++++++++
 tests/functional/test_record_and_exit.py        | 232 +++++++++++++
 tests/functional/test_startup.py                | 215 ++++++++++++
 tests/nfr/test_latency_and_cost.py              | 184 ++++++++++
 tests/nfr/test_secret_scan.py                   | 188 +++++++++++
 tests/support/acceptance.py                     | 317 +++++++++++++++++
 tests/support/drivers.py                        | 254 ++++++++++++++
 tests/support/live_smoke.py                     | 163 +++++++++
 tests/support/stub_server.py                    | 282 ++++++++++++++++
 tests/unit/test_app.py                          | 307 +++++++++++++++++
 tests/unit/test_commands.py                     |  86 +++++
 tests/unit/test_config.py                       | 203 +++++++++++
 tests/unit/test_errors.py                       | 140 ++++++++
 tests/unit/test_input_guard.py                  | 111 ++++++
 tests/unit/test_llm_client.py                   | 404 ++++++++++++++++++++++
 tests/unit/test_lockfile.py                     |  46 +++
 tests/unit/test_record.py                       | 198 +++++++++++
 tests/unit/test_redact.py                       |  83 +++++
 tests/unit/test_render.py                       | 205 +++++++++++
 tests/unit/test_session.py                      |  86 +++++
 tests/unit/test_stream_parser.py                | 171 ++++++++++
 tests/unit/test_transport.py                    | 186 ++++++++++
 52 files changed, 9408 insertions(+)

## 测试结论
通过

## 证据
- EV-001 build exit=0 baseline=true log=D:\codetest\.requirements\REQ-20261130-001\evidence\EV-001-build.log
- EV-002 unit exit=1 baseline=true log=D:\codetest\.requirements\REQ-20261130-001\evidence\EV-002-unit.log
- EV-003 functional exit=1 baseline=true log=D:\codetest\.requirements\REQ-20261130-001\evidence\EV-003-functional.log
- EV-004 nfr exit=1 baseline=true log=D:\codetest\.requirements\REQ-20261130-001\evidence\EV-004-nfr.log
- EV-005 build exit=0 baseline=false log=D:\codetest\.requirements\REQ-20261130-001\evidence\EV-005-build.log
- EV-006 unit exit=1 baseline=false log=D:\codetest\.requirements\REQ-20261130-001\evidence\EV-006-unit.log
- EV-007 functional exit=1 baseline=false log=D:\codetest\.requirements\REQ-20261130-001\evidence\EV-007-functional.log
- EV-008 nfr exit=1 baseline=false log=D:\codetest\.requirements\REQ-20261130-001\evidence\EV-008-nfr.log
- EV-009 build exit=0 baseline=false log=D:\codetest\.requirements\REQ-20261130-001\evidence\EV-009-build.log
- EV-010 unit exit=1 baseline=false log=D:\codetest\.requirements\REQ-20261130-001\evidence\EV-010-unit.log
- EV-011 functional exit=1 baseline=false log=D:\codetest\.requirements\REQ-20261130-001\evidence\EV-011-functional.log
- EV-012 nfr exit=1 baseline=false log=D:\codetest\.requirements\REQ-20261130-001\evidence\EV-012-nfr.log
- EV-013 nfr exit=1 baseline=false log=D:\codetest\.requirements\REQ-20261130-001\evidence\EV-013-nfr.log
- EV-014 nfr exit=1 baseline=false log=D:\codetest\.requirements\REQ-20261130-001\evidence\EV-014-nfr.log
- EV-015 nfr exit=1 baseline=false log=D:\codetest\.requirements\REQ-20261130-001\evidence\EV-015-nfr.log
- EV-016 nfr exit=1 baseline=false log=D:\codetest\.requirements\REQ-20261130-001\evidence\EV-016-nfr.log
- EV-017 nfr exit=1 baseline=false log=D:\codetest\.requirements\REQ-20261130-001\evidence\EV-017-nfr.log
- EV-018 build exit=0 baseline=false log=D:\codetest\.requirements\REQ-20261130-001\evidence\EV-018-build.log
- EV-019 unit exit=0 baseline=false log=D:\codetest\.requirements\REQ-20261130-001\evidence\EV-019-unit.log
- EV-020 functional exit=0 baseline=false log=D:\codetest\.requirements\REQ-20261130-001\evidence\EV-020-functional.log
- EV-021 nfr exit=0 baseline=false log=D:\codetest\.requirements\REQ-20261130-001\evidence\EV-021-nfr.log
- EV-022 build exit=0 baseline=false log=D:\codetest\.requirements\REQ-20261130-001\evidence\EV-022-build.log
- EV-023 unit exit=0 baseline=false log=D:\codetest\.requirements\REQ-20261130-001\evidence\EV-023-unit.log
- EV-024 functional exit=0 baseline=false log=D:\codetest\.requirements\REQ-20261130-001\evidence\EV-024-functional.log
- EV-025 nfr exit=0 baseline=false log=D:\codetest\.requirements\REQ-20261130-001\evidence\EV-025-nfr.log

## 缺陷
无

## 通用改进项
IMP-0019、IMP-0020、IMP-0021、IMP-0022

## 改进项摘要
IMP-0001 [P0] 并行会话对同一需求的写入缺少乐观并发控制与幂等保护（8 次）
IMP-0003 [P0] 同一根因的评审意见被多个评审人重复提出，缺少去重与合并（6 次）
IMP-0002 [P0] 覆盖与计数等一致性结论缺少机械核验，仅靠作者自述（5 次）
IMP-0004 [P0] 跨文档与状态派生字段的引用缺少引用完整性校验（3 次）
IMP-0005 [P0] 范围外条目只声明“不做”而未声明测试口径，导致未冻结行为被硬断言（3 次）

## 已知限制
已知限制：1) 人工项「干净环境 ≤15 分钟演练」未执行（无独立用户环境，已由自动用例等效覆盖）；2) 首字延迟/单轮耗时真实样本仅 2 组（分位/中位数由 10/5 组离线判定）；3) 旧 API key 被提出人标记为稍后轮换（冻结前置已登记，不阻塞交付）；4) X21「去参重发后服务端仍返回 usage」组合未构造（主流分支已由 TC-055 覆盖）。

## 交付物位置
- 控制目录：D:\codetest
- 代码目录：D:\codetest\chat-harness
- 需求目录：D:\codetest/.requirements/REQ-20261130-001
- AI 编码参考：D:\codetest\chat-harness/AGENTS.md