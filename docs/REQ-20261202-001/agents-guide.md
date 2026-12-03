# AGENTS.md — chat-harness 编码指南

> 本文件面向后续 AI 编码/评审者：改动本仓库前先读完本文件。
> 需求：REQ-20261202-001「Harness 多会话与持久化切换」（当前）；基线需求 REQ-20261130-001
> 「可对话 Harness（deepseek-flash 测试）」；设计依据 `simple-design`（REQ-20261202-001）。

## 1. 项目概览

- **定位**：本机终端交互式多轮对话 harness，用于对 `deepseek-flash` 做真实多轮对话观测
  （回答质量、上下文跟随、错误表现、token 消耗）。单机单用户、仅中文、仅 Windows 桌面版。
- **运行时**：Python 3.11+（本机 3.12），**运行期零第三方依赖**（仅标准库）。
- **测试依赖**：`pytest>=7.4,<9`、`pytest-cov>=4.1,<6`（不进运行时）。
- **入口**：`harness.cmd` → `python -m chat_harness`（`src` 布局，包名 `chat_harness`）。
- **当前阶段**：development（REQ-20261202-001：多会话快照、恢复、切换、删除）。
- **能力边界**：七个控制命令 `/help`、`/reset`、`/exit`、`/new`、`/list`、`/switch`、`/delete`；
  会话状态落盘（`sessions\`）并默认恢复上次会话；一个启动参数 `--new-session`；
  无工具调用、无生成参数可调、无记录开关、无非交互模式、无 GUI、无导入/导出、无加密。
  `/delete` 会**连同 records 一并删除**（不可恢复，需二次确认），这是经授权的契约变更（C-10）。

## 2. 架构与插件契约

### 2.1 本项目没有插件机制

本仓库**不实现插件系统**（无 `hooks` / `order` / `dependencies` / `setup` / `teardown`）。
这里的"契约"指**模块接口契约与注入点**——相当于插件边界，改动必须遵守：

| 契约面 | 唯一来源 | 约束 |
|---|---|---|
| 退出码与错误类目 | `src/chat_harness/errors.py` | 8 个非零码 2/3/4/5/6/8/9/10（+ 7 非交互、1 内部）；429 判定必须先于通用 4xx 兜底；`classify` 是唯一分类点；会话命令失败**不新增退出码**（单行提示 + 继续） |
| 脱敏 | `src/chat_harness/redact.py` | 所有输出面（stdout/stderr）必须经 `RedactingWriter`；`sk-` 完整串 → `sk-****`，幂等 |
| 默认值与来源判定 | `src/chat_harness/config.py` | 默认模型/地址/环境变量名/`sessions` 目录名/`.last-session` 文件名只在此处定义 |
| 命令表 | `src/chat_harness/commands.py` | `COMMANDS` 是七个命令的唯一来源，`help_text()` 由表生成；`parse` 支持"命令 + 参数" |
| 记录格式 | `src/chat_harness/record.py` | 字段白名单 `ts/session/role/content/model`（assistant 加 `tokens`/`usageStatus`）；无密钥字段；**只写不读**；可被 `/delete` 物理删除，删除走 `unlink`，不读取内容 |
| 会话存储 | `src/chat_harness/session_store.py` | 快照 10 键白名单、别名解析（ID 精确 → 别名（含纯数字别名、重名按最近使用）→ 数字序号）、指针、删除；`StoreOutcome.kind` 是唯一失败分类（不新增退出码） |
| 输入判定 | `src/chat_harness/input_guard.py` | 优先级：缓冲重提（仅空白输入时）> 空输入 > 超长 4000 > 斜杠命令 > 普通消息 |

### 2.2 四层 + 横切（严格单向依赖）

```
配置层   config
服务层   transport → stream_parser → llm_client        （不感知终端、不写文件、不改会话）
会话层   session / commands / input_guard / record / lockfile / session_store
         （不打印、不组 HTTP；session_store 不 import render）
呈现层   render / app / cli                            （只做格式化和 I/O）
横切     redact（所有输出面唯一出口）、errors（所有失败唯一分类点）
```

依赖方向：`cli → app → {input_guard, commands, session, session_store, llm_client, record,
render, lockfile}`；`render → {record, session, session_store}`；`session_store → {config,
session, clock}`；`llm_client → {transport, stream_parser, clock, errors}`。
**禁止反向依赖**（例如 `session_store` 不得 import `render`/`app`），也不得让服务层感知终端。

### 2.3 注入点（测试钩子，非产品配置）

产品**不提供任何开关/环境变量**；以下全部是构造函数参数或函数关键字参数：

1. HTTP 传输：`cli.main(transport=...)`、`llm_client.complete_turn(transport=...)`
2. 时钟：`clock=Clock()/FakeClock()`（`sleep`/`monotonic`/`now` 全部经它；快照时间戳同源）
3. 标准输入输出：`cli.main(stdin=, stdout=, stderr=)`；`app.AppIO`
4. 记录目录与写入钩子：`record_dir=`、`RecordWriter.open(replace_hook=, fault=)`
5. 会话目录：`cli.main(sessions_dir=)`（缺省 `record_dir.parent / "sessions"`）
6. 配置来源：`env=`、`config_path=`
7. 桩与驱动（仅测试资产）：`tests/support/stub_server.py`、`tests/support/drivers.py`

### 2.4 数据流（单轮）

`stdin → input_guard → commands → session.build_messages → llm_client.complete_turn
→ transport.post_json → stream_parser(SSE/JSON) → on_delta 渲染 → UsageLedger.add
→ session.append_turn → record.record_turn（临时文件+原子替换）
→ session_store.save（快照临时文件+fsync+os.replace）→ render.event_line → render.token_line`

启动：`parse_argv → --help 短路 → 配置校验 → TTY 守卫 → SessionStore 恢复（无则新建）
→ RecordWriter.open → lockfile.acquire → app.run`；`--new-session` 跳过恢复。
切换固定顺序：**先落盘当前 → 再装回目标 → 更新指针/锁 → 清缓冲/流式标记 → 打印提示**。

## 3. 目录与入口

```
harness.cmd                       启动器：设 PYTHONPATH=%~dp0src，透传退出码
pyproject.toml                    零运行时依赖、pytest pythonpath=src,.（含 cov_bootstrap 引导）、coverage omit 入口文件
README.md                         中文使用说明（命令表/多会话/持久化/错误/记录）
AGENTS.md                         本文件
.gitignore                        忽略 .requirements/、docs/*（保留 docs/REQ-*/、docs/USAGE.md）与缓存
src/chat_harness/
  __init__.py                     仅版本号
  __main__.py                     python -m chat_harness
  cli.py            MOD-001       参数解析、--help 短路、TTY 守卫、启动恢复、编排、退出码
  config.py         MOD-002       四来源配置 + 默认常量唯一来源（含 SESSIONS_DIRNAME）
  redact.py         MOD-003       sk- 脱敏与跨块脱敏写入器
  errors.py         MOD-004       错误类目/退出码/三段式文案/判定优先级
  transport.py      MOD-005       HTTP + 10s/60s/30s 三超时，归一为 TransportError
  stream_parser.py  MOD-006       形态判定、SSE 增量解析、整段 JSON 解析
  llm_client.py     MOD-007       单轮编排、重试、降级、用量、X21 参数兼容降级
  session.py        MOD-008       内存上下文、轮次计数、用量台账（构造关键字参数支持恢复）
  commands.py       MOD-009       命令表唯一来源 + 中文帮助（命令 + 参数）
  input_guard.py    MOD-010       输入守卫与输入缓冲（判定优先级）
  record.py         MOD-011       JSONL 记录、原子替换、三态降级（只写不读）
  render.py         MOD-012       事件行/token 行/错误块/摘要/启动块/会话行与列表
  app.py            MOD-013       交互循环、会话状态机、四命令分发、快照落盘时机
  clock.py          MOD-014       Clock / FakeClock
  lockfile.py       MOD-015       .active-session.lock（会话 ID + PID；仅提示、只删自建锁）
  session_store.py  MOD-016       会话快照/指针/别名解析/删除（不打印、不组 HTTP）
tests/
  conftest.py                     sys.path 注入 tests/、桩/时钟/记录目录夹具
  unit/                           16 个单测文件（含 test_session_store.py、test_docs_consistency.py）
  functional/                     4 个功能测试文件（含 test_sessions.py；TP-001～TP-033 主路径）
  nfr/                            2 个 NFR 文件（延迟/用量/费用 + 三类密钥扫描）
  acceptance/                     既有验收测试（REQ-20261130-001 口径，已按新契约同步）
  support/stub_server.py          本地桩（SSE/JSON/错误/延迟/截断/缺 usage）
  support/drivers.py              脚本化输入、假传输、记录解析、run_cli(sessions_dir=)
```

运行期数据（不在仓库内）：
`%USERPROFILE%\.harness\sessions\<session-YYYYMMDD-HHMMSS-hex4>.json` 与会话指针
`.last-session`；`%USERPROFILE%\.harness\records\<同名>.jsonl`；可选
`%USERPROFILE%\.harness\config.json`。默认落盘位置 = `%USERPROFILE%\.harness\sessions\`，
与 records 同级；`sessions\.last-session` 决定启动时恢复哪个会话。

## 4. 构建与测试

```bat
python -m compileall -q src
python -m pytest -q tests/unit --cov=chat_harness --cov-fail-under=70
python -m pytest -q tests/functional
python -m pytest -q tests/nfr
python -m pytest -q                     :: 全量（含 acceptance）
```

- 全部用例**离线**（本地桩/进程内假传输），不需要密钥、不产生费用；
  测试通过 `sessions_dir=` 注入隔离目录，**不得写入真实 `%USERPROFILE%\.harness`**。
- 覆盖率口径：`--cov=chat_harness --cov-fail-under=70`；`omit` 仅排除
  `__main__.py` 与 `__init__.py`。当前约 93%。
- 失败排查顺序：①`compileall` 语法 → ②单测定位模块 → ③功能测试看桩侧请求/事件行 →
  ④NFR 看延迟与密钥扫描。日志与证据由需求流程 `req_verify` 落盘。

## 5. 编码约束

1. **不改内核领域逻辑**：验证语义（7 类错误 / 8 个非零退出码、4000/32000 字符、
   10s/60s/30s、1s→2s 退避、`sk-****`、JSONL 字段）来自澄清件与设计，冻结口径，
   改动必须走需求变更。会话命令失败**不是**新的错误类目：单行提示 + 继续 + 退出码不变。
2. **不绕过契约**：新增输出必须经 `RedactingWriter`；新增失败必须经 `errors.classify`
   （不得自行 `sys.exit` 或拼错误文案）；新增命令必须进 `COMMANDS` 表否则会被判为未定义命令。
3. **错误处理**：`AppError` 携带退出码/类目/原因/下一步；重试只对 `retryable` 且
   `attempt < 2`；失败轮**不写记录、不追加快照、不追加上下文、不留半条回复**。
4. **零明文密钥**：密钥只在 `EffectiveConfig.api_key`（内存）；不得打印、不得写记录/快照、
   不得拼进错误文案；错误体只取摘要（≤200 字符），不回显全文。
5. **安全边界**：用户输入原样进入 `messages[].content`（不转义、不改写、不截断）；
   禁止引入 `subprocess`/`os.system`/`os.popen`/`eval`/`exec`（N7，有测试守护）。
6. **原子性**：记录与快照都只允许"临时文件 + `os.replace`"整份替换；失败保旧、不重试、
   不产生半行/半文件；`finalize()` 三态文案区分（可写 / 启动期无留存 / 中途失败 N）；
   快照写失败一次性提示并降级为"本次运行不持久化"。
7. **records 只写不读，但可被删除**：`/delete` 由 `session_store.delete` 直接 `unlink`
   `<id>.json` 与 `<id>.jsonl`，**不得读取记录内容**；删除不可恢复，必须先二次确认
   （仅小写 `y`）。同一会话重启续聊时记录文件按本次运行重写（只写不读的必然结果）。
8. **快照白名单**：10 键 `version/sessionId/alias/createdAt/updatedAt/lastUsedAt/turnNo/
   completedTurns/messages/usage`；`messages[]` 仅 `role/content`；`usage` 仅
   `in/out/unavailableTurns`；不含密钥与模型/地址（C-11）；UTF-8 无 BOM、`newline="\n"`、`indent=2`。
9. **无颜色**：终端输出只用文字标注，不加 ANSI 颜色码（N12，有测试守护）。
10. **兼容性**：Windows 路径与 UTF-8（stdout/stderr 启动即 `reconfigure(encoding="utf-8")`）；
    不得引入 Linux/macOS 专用行为；不得放宽 `requires-python = ">=3.11"`。
11. **文档同步**：改参数/命令/目录时必须同步 `commands.py`、`README.md`、本文件；
    `tests/unit/test_commands.py::test_wb035_readme_covers_same_parameters` 与
    `tests/unit/test_docs_consistency.py`（四命令、`sessions\`、records 一并删除）会校验口径。

## 6. 扩展点与常见修改路径

| 想做的事 | 改哪里 | 同步更新 |
|---|---|---|
| 换默认模型名/服务地址 | 只改 `config.py` 的 `DEFAULT_MODEL`/`DEFAULT_BASE_URL` | README；无需改会话/呈现 |
| 新增启动参数 | `cli.parse_argv` + `cli.Options` + `config.load_config` | `commands.STARTUP_ARGS`、README、`test_commands.py` |
| 新增控制命令 | `commands.COMMANDS`（唯一来源）→ `app._dispatch_command` 分发分支 | `help_text` 自动跟随；`test_commands.py`、`test_app.py`、README、本文件 |
| 新增/修改会话字段 | `session_store.SNAPSHOT_KEYS` + `_payload`/`_parse` + `SessionSnapshot` | `test_session_store.py` 的 10 键断言、NFR 安全项、README |
| 调整会话目录/指针名 | `config.SESSIONS_DIRNAME` / `config.LAST_SESSION_FILENAME` | 仅此一处；`session_store` 已引用 |
| 改别名规则（长度/字符集） | `session_store.validate_alias` + `ALIAS_MAX_LENGTH` | `test_session_store.py`、README 别名说明 |
| 调整超时/退避/上限常量 | `transport.Timeouts` / `errors.MAX_RETRIES` `BACKOFF_SECONDS` / `input_guard.LIMITS` | 属冻结数值，须走变更；测试中按常量断言 |
| 新增一种错误类目 | `errors.py`（新增退出码常量 + `classify` 分支 + 三段式文案） | 设计文档、README 七类表、`test_errors.py`、事件行断言 |
| 改进流式解析（新帧形态） | `stream_parser.py`（保持 `parse_sse` 事件契约：Delta/Usage/Finish/Done） | `test_stream_parser.py` |
| 改记录字段 | `record.serialize_line` 字段白名单 | `test_record.py`、`test_secret_scan.py`、README |
| 新增桩场景 | `tests/support/stub_server.StubTurn`（状态码/延迟/段数/usage/截断） | 对应 DTC 功能测试 |
| 加"记录读取/导入"能力 | **禁止**：违反 CTX-5「记录只写不读」，属范围外 | 需需求变更 |

## 7. 本次变更影响（REQ-20261202-001）

- **新增**：`src/chat_harness/session_store.py`（MOD-016）、
  `tests/unit/test_session_store.py`、`tests/unit/test_docs_consistency.py`、
  `tests/functional/test_sessions.py`。
- **修改**：`commands.py`（命令 + 参数、四命令入表、帮助文本）、`app.py`（四命令分发、
  `_select_session` 共用、快照落盘时机、切换清缓冲）、`cli.py`（`--new-session`、
  `sessions_dir`、启动恢复）、`config.py`（`SESSIONS_DIRNAME`/`LAST_SESSION_FILENAME`）、
  `lockfile.py`（会话 ID + PID、`rewrite`）、`render.py`（会话行/列表/切换/删除/损坏/
  降级/摘要）、`session.py`（构造关键字参数支持恢复）；`tests/support/drivers.py`
  （`run_cli(sessions_dir=)`）；`README.md`、`docs/USAGE.md`、本文件。
- **契约变更（C-10 授权）**：命令集由 3 个扩到 7 个；`/delete` 连带删除该会话的 records
  （不可恢复）；`.active-session.lock` 内容改为"会话 ID + PID"；启动默认恢复上次会话。
  records 的**字段白名单、文件名格式、`session` 字段值、8 个非零退出码、脱敏口径均不变**。
- **兼容性**：旧 records 不参与会话索引、不被自动删除；`--new-session` 可回到"每次启动新建"
  的旧行为。回滚 = `git revert` 本需求提交。
- **回归点**：`tests/**` 全量；任何触碰退出码、脱敏、记录原子替换、快照白名单、
  输入判定优先级的改动都必须先跑全量。
- 后续需求变更请更新本文件第 6、7 节（保持"扩展点—改哪—同步什么"三列可用）。

<!-- generated-by: opencode-requirement-plugin -->
