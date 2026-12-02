# 开发完成报告

需求：REQ-20261202-001「Harness 多会话与持久化切换」
分支：`req/REQ-20261202-001`；base commit：`2c427361a64707060cd4983bc7a22439c282d6c0e1e9003c0bedff955dbc0e23`（`2c42736`，`req_dev_start` 记录）
本阶段交付：代码 + 单测 + 功能测试 + NFR 测试 + AGENTS.md + 本报告
本轮状态：code_review r1 返工（F-010～F-015；**F-009 由主控另行处理，本报告不涉及**）

> 本轮修复提交：`4d470b2163fee790dce19d4b81438e97eeaf0781ca97401af8306f879fbfd5cb`（短号 `4d470b2`）。
> 本报告若在 `4d470b2` 之后单独落库，会额外产生一个 docs 提交；`base..HEAD` 的文件清单不变（本文件已计入新增）。

## 1. 变更文件（与 `git diff --name-status` 逐条对齐）

### 1.1 真实改动清单（base `2c42736`..HEAD `4d470b2`）

命令与输出（本轮据此改写，不再使用估算值）：

```text
$ git diff --name-status 2c427361a64707060cd4983bc7a22439c282d6c0e1e9003c0bedff955dbc0e23..HEAD
M	AGENTS.md
M	README.md
M	docs/REQ-20261202-001/README.md
A	docs/REQ-20261202-001/agents-guide.md
A	docs/REQ-20261202-001/dev-report.md
A	docs/REQ-20261202-001/reviews/code_review-r1.md
M	docs/USAGE.md
M	pyproject.toml
M	src/chat_harness/app.py
M	src/chat_harness/cli.py
M	src/chat_harness/commands.py
M	src/chat_harness/config.py
M	src/chat_harness/lockfile.py
M	src/chat_harness/render.py
M	src/chat_harness/session.py
A	src/chat_harness/session_store.py
M	tests/acceptance/test_acc_b_conversation.py
M	tests/acceptance/test_acc_c_commands_records.py
M	tests/acceptance/test_acc_e_security_nfr.py
M	tests/functional/test_conversation.py
M	tests/functional/test_record_and_exit.py
A	tests/functional/test_sessions.py
M	tests/functional/test_startup.py
M	tests/support/drivers.py
M	tests/unit/test_app.py
M	tests/unit/test_commands.py
A	tests/unit/test_docs_consistency.py
M	tests/unit/test_input_guard.py
M	tests/unit/test_lockfile.py
M	tests/unit/test_render.py
M	tests/unit/test_session.py
A	tests/unit/test_session_store.py
```

计数：**32 个文件 = 7 新增（A）+ 25 修改（M）+ 0 删除（D）**。

- 新增（7）：`src/chat_harness/session_store.py`、`tests/unit/test_session_store.py`、
  `tests/unit/test_docs_consistency.py`、`tests/functional/test_sessions.py`、
  `docs/REQ-20261202-001/agents-guide.md`（流程落库，与代码目录根 `AGENTS.md` 同内容）、
  `docs/REQ-20261202-001/dev-report.md`（本报告）、`docs/REQ-20261202-001/reviews/code_review-r1.md`（评审落库）。
- 修改（25）：`AGENTS.md`、`README.md`、`docs/USAGE.md`、`docs/REQ-20261202-001/README.md`、
  `pyproject.toml`；`src/chat_harness/{app,cli,commands,config,lockfile,render,session}.py`；
  `tests/acceptance/{test_acc_b_conversation,test_acc_c_commands_records,test_acc_e_security_nfr}.py`；
  `tests/functional/{test_conversation,test_record_and_exit,test_startup}.py`；
  `tests/support/drivers.py`；
  `tests/unit/{test_app,test_commands,test_input_guard,test_lockfile,test_render,test_session}.py`。
- 说明：`.requirements/` 被 `.gitignore` 忽略，故本报告与证据日志只在本地控制目录，
  其 git 版本化副本是 `docs/REQ-20261202-001/dev-report.md`（已在上面清单中）。
- 流程生成件（不计为代码改动，但确实在 diff 内）：`docs/REQ-20261202-001/agents-guide.md`、
  `docs/REQ-20261202-001/dev-report.md`、`docs/REQ-20261202-001/reviews/code_review-r1.md`、
  `docs/REQ-20261202-001/README.md`。

### 1.2 基线提交（base 之前）包含的既有改动

以下改动属于 **base commit `2c42736` 自身**（"开发前基线整理"），不属于本次 `base..HEAD` 的 diff：

```text
$ git show --stat --oneline 2c427361a64707060cd4983bc7a22439c282d6c0e1e9003c0bedff955dbc0e23
2c42736 docs: 收编 docs/USAGE.md 使用手册与 README 链接（开发前基线整理）
 .gitignore                      |   4 +-
 README.md                       |   7 +-
 docs/REQ-20261202-001/README.md |   2 +-
 docs/USAGE.md                   | 370 ++++++++++++++++++++++++++++++++++++++++
 4 files changed, 380 insertions(+), 3 deletions(-)
```

- `.gitignore` 的"忽略 `.requirements/`、`docs/*` 但保留 `docs/REQ-*/` 与 `docs/USAGE.md`"规则
  **是在基线提交里建立的**（该文件最后一次提交就是 `2c42736`），本次需求未再改它。
- `docs/USAGE.md` 在基线提交里**新增**（370 行），本次需求在其上继续修改（见 1.3）。
- `README.md`、`docs/REQ-20261202-001/README.md` 在基线提交里已有小改，本次需求又继续修改。
- 这些"既有改动"不重复计入 §1.1 的 32 个文件；判定依据是 `git diff --name-status base..HEAD`
  （只比较 base 之后）与 `git show --stat base`（只看 base 自身）。

### 1.3 三个被点名文件的归属核验（F-010）

| 文件 | 归属 | 命令证据 |
|---|---|---|
| `.gitignore` | **不在** `base..HEAD`；改动在基线提交 `2c42736` 内 | `git log --oneline -1 -- .gitignore` → `2c42736 docs: 收编 docs/USAGE.md …`；`git diff --name-status base..HEAD -- .gitignore` → 无输出（exit 0，0 行） |
| `docs/USAGE.md` | **在** `base..HEAD`（M）；基线提交新增、本需求修改 | `git diff --name-status base..HEAD -- docs/USAGE.md` → `M docs/USAGE.md`；`git log --oneline -2 -- docs/USAGE.md` → `4d470b2 …`、`de3a2e8 feat(REQ-20261202-001) …` |
| `docs/REQ-20261202-001/agents-guide.md` | **在** `base..HEAD`（A）；流程落库件（`3850d78`/`2ca01ef`），与代码目录根 `AGENTS.md` 逐字同内容 | `git diff --name-status base..HEAD -- docs/REQ-20261202-001/agents-guide.md` → `A …`；`git diff --no-index AGENTS.md docs/REQ-20261202-001/agents-guide.md` → exit 0（无差异） |

结论：评审材料里"26 个文件"与实际 diff 不符；以本节的 32 个为准。`.gitignore` 的归档规则
来自基线提交，`docs/USAGE.md` 与 `agents-guide.md` 确实在本次 diff 内，且内容已核验。

## 2. 构建与验证证据

### 2.1 本轮证据（手工执行，命令与日志均在本地）

`req_verify` 在 **code_review 阶段被插件拒绝**，原文报错：

```text
Error: 当前阶段是 code_review（代码评审），此操作要求阶段：development、testing。
```

因此本轮无法生成新的 `EV-*` 编号；改为用同样的四条命令手工执行并把输出落盘到
`.requirements/REQ-20261202-001/evidence/manual-cr2-*.log`（真实退出码与日志，不做包装）：

| 证据文件 | 命令 | 退出码 | 耗时 | 结果摘要 |
|---|---|---|---|---|
| `manual-cr2-build.log` | `python -m compileall -q src` | 0 | 78ms | 无输出（语法通过） |
| `manual-cr2-unit.log` | `python -m pytest -q tests/unit --cov=chat_harness --cov-fail-under=70` | 0 | 6609ms | **323 passed**，`TOTAL 2074 / 151 未覆盖 / 93%`，实际 **92.72%**（阈值 70%） |
| `manual-cr2-functional.log` | `python -m pytest -q tests/functional` | 0 | 29976ms | **98 passed** |
| `manual-cr2-nfr.log` | `python -m pytest -q tests/nfr` | 0 | 4851ms | **10 passed** |
| `manual-cr2-full.log` | `python -m pytest -q` | 0 | 75287ms | **502 passed, 1 skipped**（acceptance 的交付件扫描因控制目录不可达跳过） |

代码指纹：插件 `req_verify` 未执行，故没有新的 `fingerprint`；本轮的代码身份以提交
`4d470b2163fee790dce19d4b81438e97eeaf0781ca97401af8306f879fbfd5cb` 为准（上一轮的
`5acbb5a062…` 已被本提交取代）。

### 2.2 历史证据（上一轮，用于说明回归未退化）

| 证据ID | 命令 | 退出码 | 耗时 | 结果 |
|---|---|---|---|---|
| EV-007 | `python -m compileall -q src` | 0 | 571ms | 通过 |
| EV-008 | `python -m pytest -q tests/unit --cov=chat_harness --cov-fail-under=70` | 0 | 7130ms | 319 passed，92.71% |
| EV-009 | `python -m pytest -q tests/functional` | 0 | 30282ms | 97 passed |
| EV-010 | `python -m pytest -q tests/nfr` | 0 | 5446ms | 10 passed |

本轮在 EV-007～010 基础上新增 4 个单测、1 个功能测试（unit 319→323、functional 97→98），
其余用例全部保持通过，无回归。

## 3. 功能自测（本轮重点）

`tests/functional/test_sessions.py`（离线：进程内假传输 + `FakeClock` + 隔离 `sessions_dir`）：

- **F-014 / TP-019 改成真实 `/switch` 成功路径**：构造会话 A（`工作`）内存里已有 1 轮但
  尚未落盘（`deps.snapshot=A`、`deps.session` 已 `append_turn`），执行 `/switch 生活`：
  ① 用 `store.save` 探针断言**第一次 save 就是 A** 且带着 `["第一问","回复"]`；
  ② 从磁盘读 A 快照，断言已含最新轮（`completedTurns=1`）；
  ③ 断言 `.last-session` 指向 B（`生活`）。失败分支仍由
  `test_tp019_switch_blocked_when_snapshot_write_fails` 覆盖（注入 `save` 失败 → 拒绝切换）。
- **F-011 纯数字别名**：`test_switch_numeric_alias_beats_ordinal` 建 `2`、`会话2`、`会话3`
  三个会话（列表序号 2 指向中间会话），`/switch 2` 命中的是**别名 2**，`.last-session`
  指向别名会话；无同名别名时纯数字仍按序号解析（既有 TP-018 覆盖）。
- **F-013 非法别名零写入**：单测 `test_app_new_invalid_alias_skips_persist_and_timestamps`
  在调用 `_handle_new("有 空格")` 之前把虚拟时钟推进 60 秒，断言：提示"别名不合法…未创建会话"、
  `sessions/` 目录文件集合不变、`deps.snapshot.lastUsedAt` 与磁盘快照 `lastUsedAt` 均不变、
  存储未降级。旧实现会因先 `_persist()` 而刷新时间戳/重写文件，该用例在旧实现上失败。
- **F-012 台账恢复**：单测 `test_usage_ledger_restore_replaces_totals_and_clears_deltas`
  断言 `UsageLedger.restore(120, 340, 2)` 覆盖累计、清空 `deltas`，恢复后继续累加从累计值起算。

其余 FP-001～FP-011 主路径与 §4.4 边界仍由原有用例覆盖（本轮未删改任何断言）。

## 4. code_review r1 意见闭环对照

| 意见 | 修改位置 | 修改内容 | 验证 |
|---|---|---|---|
| F-010 | 本报告 §1、§1.2、§1.3 | §1 改为 `git diff --name-status` 的实际 32 文件清单（7 A/25 M/0 D）；单列基线提交包含的既有改动；逐文件核验 `.gitignore`（基线）/`docs/USAGE.md`（本次 diff）/`agents-guide.md`（本次 diff，流程落库） | 见 §1 命令输出；`git diff --no-index AGENTS.md docs/.../agents-guide.md` exit 0 |
| F-011 | `session_store.py:287-311`（`resolve`）、`README.md:96-100`、`docs/USAGE.md:300-301`、`AGENTS.md:34` | 采用方案②：保留纯数字别名；实现改为 **ID 精确 → 别名（含纯数字别名）→ 数字序号**，docstring 与顺序一致；README/USAGE/AGENTS 写明解析优先级 | `test_resolve_numeric_alias_beats_ordinal`（单测：别名 2 命中、别名不存在回退序号）、`test_switch_numeric_alias_beats_ordinal`（功能：`/switch 2` 命中别名） |
| F-012 | `session.py:92-103`（`UsageLedger.restore`）、`session_store.py:150-156`（`apply`） | 新增公开方法 `restore(in_total, out_total, unavailable_turns)`，在类内清空 `_deltas`；`apply` 只调用它，跨模块不再访问私有字段 | `test_usage_ledger_restore_replaces_totals_and_clears_deltas`；grep 确认 `src/` 内 `_deltas` 只出现在 `session.py` |
| F-013 | `app.py:179-195`（`_handle_new`） | 非空 `arg` 先 `store_module.validate_alias`，失败立即打印单行提示并 `return`（不落盘、不刷新 `lastUsedAt`、不分配 ID）；校验通过才 `_persist()` + `store.new()` | `test_app_new_invalid_alias_skips_persist_and_timestamps`；原 TP-004/TP-015 仍通过 |
| F-014 | `tests/functional/test_sessions.py:458-513` | 用例改为真实 `/switch` 成功路径（未落盘轮次 → 切换 → 断言 A 快照含最新轮 + `.last-session` 指向 B），并用 `store.save` 探针断言落盘时序；保留落盘失败拒绝切换用例 | `test_tp019_switch_persists_current_first` 通过；失败分支 `test_tp019_switch_blocked_when_snapshot_write_fails` 通过 |
| F-015 | 本报告 §5 | 写明 `ci_codegraph_*`/`ci_ast_search` 不可用与原因，改用 `grep`/`git diff` 按 AGENTS §2.2 依赖方向逐项列出调用点，并核对冻结契约（退出码/脱敏/记录字段/输入优先级/快照白名单） | 见 §5 的 grep/git 输出与结论 |

F-009（评审材料未投递 `design-simple.md`）按主控安排**未改动**，仍由主控处理。

## 5. 影响面分析（回退）

### 5.1 工具可用性与回退方式

- 本环境**未提供** `ci_codegraph_impact` / `ci_ast_search`（调用即报工具不存在），无法生成调用图。
- 回退方式（与设计 §5.3 一致）：按 `AGENTS.md` §2.2 的依赖方向
  （`cli → app → {input_guard, commands, session, session_store, llm_client, record, render, lockfile}`；
  `render → {record, session, session_store}`；`session_store → {config, session, clock}`）
  用 `grep`（按符号名）+ `git diff --name-only`（按文件）逐项核对调用方与测试。
- 工具不可用原因：当前 harness 未挂载 codegraph/AST 检索工具；已在设计 §5.3 与本报告登记为回退。

### 5.2 受影响调用点（grep 实测）

| 符号/模块 | 生产调用点 | 测试引用点 | 判定 |
|---|---|---|---|
| `COMMANDS`（命令表） | `commands.py:33` 定义、`:103` `spec_for`、`:127` `help_text`；`app.py:528/535` 经 `spec_for`/`help_text` 使用 | `tests/unit/test_commands.py:65/83`、`tests/acceptance/test_acc_e_security_nfr.py:347`、`tests/unit/test_docs_consistency.py:13` | 唯一来源未旁路；新增四命令均入表 |
| `Session(...)` 构造 | `cli.py:218`（唯一产品路径，启动新建） | `tests/unit/test_app.py:41`、`test_session_store.py:154/180/204/348/402`、`test_session.py` 多处、`tests/functional/test_sessions.py:466/758/773` | 构造函数仅新增关键字参数，产品调用点未改语义 |
| `lockfile.acquire` / `LockHandle.rewrite` | `cli.py:216`（唯一 acquire）；`app.py:158`（切换改写） | `tests/unit/test_lockfile.py` 多处、`tests/functional/test_sessions.py:636`、`tests/functional/test_record_and_exit.py:210`、`tests/acceptance/test_acc_c_commands_records.py:200` | 锁仍只提示不阻断、只删自建锁；内容改为"会话 ID + PID" |
| `RecordWriter` / `RecordWriter.open` | `cli.py:209`（启动打开）；`app.py:142`（切换/删除后重建写器） | `tests/unit/test_record.py`、`tests/unit/test_app.py:36`、`tests/functional/test_sessions.py:461` | 记录字段/命名/只写不读未变；仅切换时按会话 ID 重绑 |
| `_select_session` | `app.py:247`（`/switch` 无参）、`app.py:312`（`/delete` 无参）；定义在 `app.py:252` | 由 `test_tp018_*`、`test_tp032_*` 覆盖 | 两条无参路径共用同一实现，无第三个调用方 |
| `session_store` 模块 | `app.py:19`、`cli.py:17`（仅呈现/编排层引用） | 单测/功能测试多处 | `session_store` 只 import `config/clock/session`，**未** import `render`/`app`（无反向依赖） |
| `UsageLedger.restore`（本轮新增） | `session_store.py:156`（`apply`，被启动恢复与切换共用） | `tests/unit/test_session.py:90`、`tests/unit/test_session_store.py`（回环） | 私有 `_deltas` 只出现在 `session.py` 内部 |

### 5.3 冻结契约核对（本次 diff 是否触碰）

| 契约 | 冻结口径 | 本次 diff 核对结果 |
|---|---|---|
| 退出码与错误类目 | 8 个非零码（2/3/4/5/6/8/9/10）+ 7 非交互/1 内部；会话命令失败不新增退出码 | `git diff --name-only base..HEAD -- src/chat_harness/errors.py` 为空；命令失败仍走单行提示、退出码 0（`test_tp030`） |
| 脱敏 | 所有输出面经 `RedactingWriter`，`sk-****` | `redact.py` 未改；快照 10 键无密钥（`test_snapshot_has_no_secret_fields`） |
| 记录字段/命名 | `ts/session/role/content/model`（assistant 加 `tokens`/`usageStatus`）；`<id>.jsonl` | `record.py` 未改；`test_tp005`/`test_tp008` 断言字段集合与命名 |
| 输入判定优先级 | 缓冲重提 > 空输入 > 超长 4000 > 斜杠命令 > 普通消息 | `input_guard.py` 未改；`tests/unit/test_input_guard.py` 通过 |
| 快照白名单 | 10 键 + `messages[]` 仅 `role/content` + `usage` 仅 3 键 | `session_store.py:33-49` 常量与 `test_tp005`/`test_snapshot_has_no_secret_fields` 断言 |
| 依赖方向 | `session_store` 不 import `render`/`app` | `session_store.py:26-28` 只 import `config/clock/session` |

## 6. 已知限制

1. **`req_verify` 在 code_review 阶段不可用**（插件阶段门禁），本轮证据为手工执行 + 日志落盘，
   无新 `EV-*` 编号与插件指纹；代码身份用提交 SHA 标识。该限制已如实登记，未伪造 EV。
2. **同一会话重启续聊时 records 文件按本次运行重写**：`record.py` "只写不读"契约不变，
   历史记录无法续写；会话内容由快照完整保留（README/AGENTS/USAGE 已明示）。
3. **多实例后写覆盖先写**（设计 C-12 范围外）：同会话多开只提示不阻断，提示含会话 ID 与 PID。
4. 快照写失败后本次运行不再持久化，摘要标注"（会话未持久化）"；下次启动按磁盘最后完整快照恢复。
5. 切换时 `app._rebind_record` 重建 `RecordWriter`（record.py 零改动、`<id>.json ↔ <id>.jsonl`
   一一对应的必然结果）；降级状态在同一次运行内延续。
6. `tests/acceptance` 不在四类配置命令内，随 `pytest` 全量回归覆盖；本轮全量 502 passed / 1 skipped。

## 7. 提交/版本

- 本轮代码提交：`4d470b2163fee790dce19d4b81438e97eeaf0781ca97401af8306f879fbfd5cb`
  （`fix(REQ-20261202-001): code_review r1 返工 F-011~F-014（解析优先级/台账恢复/别名前置校验/TP-019）`）。
- 实现提交链：`de3a2e8`（实现）→ `468dae9`（测试基础设施）→ `4d470b2`（本轮返工）。
- 工作区：提交 `4d470b2` 后 `git status --porcelain` 为空；本报告若单独落库会再产生一个 docs 提交，
  最终 HEAD 以 `git log --oneline -1` 为准。
- 版本：`0.1.0`（未改版本号；本需求为功能增量）。
