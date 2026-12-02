# 开发完成报告

需求：REQ-20261202-001「Harness 多会话与持久化切换」
分支：`req/REQ-20261202-001`；base commit：`2c42736`（req_dev_start 记录）
本阶段交付：代码 + 单测 + 功能测试 + AGENTS.md + 本报告

## 1. 变更文件

### 新增
- `src/chat_harness/session_store.py`（MOD-016：快照/指针/别名解析/删除，`SessionSnapshot`、`StoreOutcome`、`SessionStore`、`validate_alias`、`snapshot_of`、`apply`）
- `tests/unit/test_session_store.py`（存储层单测：别名/ID/快照 10 键/原子写降级/损坏隔离/删除/指针/序号解析）
- `tests/unit/test_docs_consistency.py`（TP-033：README/AGENTS 四命令、`sessions\`、records 一并删除、`--new-session`）
- `tests/functional/test_sessions.py`（TP-001～TP-033 主路径 + §4.4 边界 + NFR 规模项）
- `docs/REQ-20261202-001/agents-guide.md`（由流程落库，与代码目录根 `AGENTS.md` 同内容）

### 修改（运行时代码）
- `src/chat_harness/commands.py`：`CommandSpec.accepts_arg/usage`、`Command.arg`、`parse` 改为"命令 + 参数"（首个空白/全角空格切分）、四会话命令入 `COMMANDS`、`help_text` 由表生成、新增 `spec_for`
- `src/chat_harness/app.py`：`Deps` 增 `store/snapshot/startup_notices/snapshot_notice_shown`；`_select_session()` 由 `/switch` 与 `/delete` 无参共用；`_dispatch_command` 四命令薄分发；`/new`、`/switch`、`/delete`、`/list`、`/reset` 处理；每成功轮与 `/reset` 落盘快照；切换先落盘、清缓冲与流式降级标记；删除二次确认（仅小写 `y`）、删当前切最近其他/删最后新建；坏快照/坏指针/写失败一次性提示；恢复历史超长提示；会话数超建议值提示；命令级失败单行提示不退出
- `src/chat_harness/cli.py`：`parse_argv` 支持 `--new-session`、`main(..., sessions_dir=None)`、启动恢复/新建（指针缺失/悬空/损坏回退）、注入 store/snapshot/startup_notices
- `src/chat_harness/config.py`：`SESSIONS_DIRNAME`、`LAST_SESSION_FILENAME`（默认值唯一来源）
- `src/chat_harness/lockfile.py`：锁内容改为"会话 ID + PID"、新增 `rewrite()`（只改自建锁）、提示含会话 ID 与 PID
- `src/chat_harness/render.py`：会话行/列表/切换/删除确认与结果/部分删除/损坏/降级/指针失败/别名非法/序号越界/会话不存在/长历史/会话数提示；`summary` 增会话行与"未持久化"标注
- `src/chat_harness/session.py`：构造关键字参数 `messages/turn_no/completed_turns`（支持恢复），方法签名不变

### 修改（测试与工程）
- `tests/support/drivers.py`：`run_cli(sessions_dir=)`（缺省由 `record_dir` 派生，测试不写真实 `%USERPROFILE%\.harness`）
- 契约变更同步：`tests/unit/test_commands.py`（七命令 + `/help extra`）、`tests/unit/test_input_guard.py`（`/delete` 已合法）、`tests/unit/test_app.py`（Deps 注入 store + 会话命令单测）、`tests/unit/test_lockfile.py`（锁内容）、`tests/unit/test_render.py`（新增文案）、`tests/functional/test_conversation.py`、`tests/functional/test_startup.py`、`tests/functional/test_record_and_exit.py`（恢复/两实例/重启语义）、`tests/acceptance/test_acc_b_conversation.py`、`test_acc_c_commands_records.py`、`test_acc_e_security_nfr.py`（按设计 §5.3 契约变更清单）
- `pyproject.toml`：`pythonpath = ["src", "."]` —— 本环境 `req_verify` 以裸 `pytest`（Scripts 下的 console script）运行，cwd 不在 `sys.path`，导致 `-p cov_bootstrap` 导入失败（基线 EV-001/002 与 EV-003/004 均因此 exit=1）；增加仓库根后裸 `pytest` 可加载该引导插件。仅测试基础设施，不影响运行期零依赖
- 文档：`README.md`（七命令/`--new-session`/快照位置与别名规则/删除不可恢复/多开风险）、`AGENTS.md`（§1/§2/§3/§4/§5/§7）、`docs/USAGE.md`（命令/规则/快照/FAQ 同步）
- `docs/REQ-20261202-001/README.md`（阶段更新，流程生成）

## 2. 构建与单测证据

| 证据ID | 命令 | 退出码 | 耗时 | 日志 |
|---|---|---|---|---|
| EV-005 | `pytest`（req_verify `unit`，实际执行全量 497 用例） | 0 | 75.9s | `.requirements/REQ-20261202-001/evidence/EV-005-unit.log` |
| EV-006 | `pytest`（req_verify `functional`，实际执行全量 497 用例） | 0 | 74.2s | `.requirements/REQ-20261202-001/evidence/EV-006-functional.log` |
| 手工-构建 | `python -m compileall -q src` | 0 | 0.06s | 无输出（`-q`）；`req_verify` 未配置 `build` 命令，故未落证据文件 |
| 手工-单测覆盖率 | `python -m pytest -q tests/unit --cov=chat_harness --cov-fail-under=70` | 0 | 6.3s | 319 passed；`TOTAL 2070 语句 / 151 未覆盖 / 93%`（实际 **92.71%**，阈值 70%） |
| 手工-全量 | `python -m pytest -q` | 0 | 74.7s | 497 passed, 1 skipped（`test_acc_e` 交付件扫描因控制目录不可达跳过） |
| 手工-NFR 子集 | 含在"手工-全量"内（`tests/nfr` 2 个文件全部通过） | 0 | — | — |

> EV-001/EV-002 是 `req_dev_start` 的基线证据（exit=1），与本次代码无关：两者与 EV-003/EV-004 同为
> 裸 `pytest` 无法导入 `cov_bootstrap` 的环境问题；EV-003/EV-004 已定位并修复（`pyproject.toml`
> `pythonpath` 增加 `.`），EV-005/EV-006 为修复后重跑结果。
> 注：本环境自动探测的 `unit`/`functional` 命令均为裸 `pytest`，因此两类证据都覆盖 `testpaths=tests`
> 全量（unit + functional + acceptance + nfr）。

## 3. 功能自测

`tests/functional/test_sessions.py`（离线、进程内假传输 + `FakeClock`、`sessions_dir` 隔离）覆盖
FP-001～FP-011 主路径：

- FP-001/TP-001～004：ID 格式与快照/记录映射、别名切换、同名别名按最近使用、非法/超长别名拒绝且状态不变、重名允许
- FP-002/TP-005～008：2 轮后快照 10 键/4 条消息/用量与 token 行一致、替换瞬间强杀后目标仍为完整 JSON、写失败一次性降级且退出码 0、records 字段/命名/`session` 值与现状一致
- FP-003/TP-009～012：重启续聊（前 2 轮、`turn=3`、累计 9/12）、首启新建、指针缺失/悬空/损坏与快照损坏（`.corrupt-<stamp>` 备份原文保留）均新建并提示、`--new-session` 跳过恢复
- FP-004～006/TP-013～020：`/new` 带参/无参自动别名/非法别名；`/list` 排序与当前标记；`/switch` 带参与无参编号列表、回车取消、越界/非数字提示不切换、A→B→A 消息/轮次/台账不串、切换先落盘（落盘失败拒绝切换见 `test_app` 单测）、切换清空输入缓冲
- FP-007/TP-021～025、TP-032：仅小写 `y` 删除（`Y/是/yes/n/空回车/尾随空格/全角Ｙ` 均取消）、删当前切最近使用、删最后新建空白会话、`<id>.json` 与 `<id>.jsonl` 同时删除、records 删除失败给"部分成功"提示、删非当前不影响其他、无参列表→序号→回显轮次→确认、越界/非数字/未知键/确认前被并发删除均提示且不误删
- FP-008/TP-026：`/reset` 后快照 `messages=[]`、轮次统计不变、重启不恢复旧上下文、records 行数不变
- FP-009/TP-027：损坏快照备份路径打印、原内容保留、退出码 0
- FP-010/TP-029～031：两实例同目录同会话提示含会话 ID 且不阻断、无半文件；命令级错误单行提示/不退出/不产生请求/无错误类目；`/help`、`--help`、README 同源含四命令与 `--new-session`，`/help extra` 提示不接受参数
- FP-011/TP-033：`tests/unit/test_docs_consistency.py` 断言 README/AGENTS 四命令、`.harness\sessions`、records 一并删除、`--new-session`
- 设计 §4.4/§6 边界：恢复历史 ≥32000 字符启动提示建议 `/reset`；会话数 >100 仅提示不拒绝；NFR：100 会话 `/list`+解析中位数 <100ms、500 轮快照 <2MB
- 全量回归：`pytest` 497 passed / 1 skipped（见 EV-005/EV-006）；覆盖率 92.71%（EV 手工命令）

## 4. 已知问题

1. **`build` 证据缺失（流程/环境，非产品缺陷）**：本需求自动探测的命令只有 `unit`/`functional`（均为裸 `pytest`），`req_verify(names=["build"])` 报"未配置 build 命令，请由主控调用 req_config"。开发侧已用 `python -m compileall -q src` 验证通过（exit=0），但该结果无法写入插件证据表。需主控 `req_config` 增加 build（例：`python -m compileall -q src`）后重新 `req_verify`。
2. **`unit`/`functional` 命令口径**：自动探测均为裸 `pytest`，实际执行全量用例；单测覆盖率只能以手工命令测得（92.71%，高于阈值 70%，基线 93.82% 基本持平）。建议主控把命令细化为 `python -m pytest -q tests/unit --cov=chat_harness --cov-fail-under=70` 与 `python -m pytest -q tests/functional`。
3. **同一会话重启续聊时 records 文件按本次运行重写**：`record.py` 契约"只写不读"不变，所以无法在重启后把历史记录行续写到同一文件；会话内容本身由快照完整保留。已在 README §运行期行为/多会话与持久化、AGENTS §5.7、USAGE §8.3 明示；需要每次一份完整流水时用 `--new-session`（设计授权范围内，未改 record 契约）。
4. **多实例后写覆盖先写**（设计 C-12 范围外）：同会话多开只提示不阻断，最后写入者的快照生效；提示含占用者会话 ID 与 PID。
5. 快照写失败后本次运行不再持久化（设计 §5.2"降级后不再写"），摘要标注"（会话未持久化）"；下次启动按磁盘最后完整快照恢复。
6. 会话切换时 `app._rebind_record` 重建 `RecordWriter`（因为 `record.py` 零改动，且 `<id>.json ↔ <id>.jsonl` 必须一一对应）；降级状态在同一次运行内延续。

## 5. 代码指纹

- 分支 HEAD：`2ca01ef12b99ed03ba0983f6d2ff24bf0ac8a0a4183a7487cc403cedc25e6e9c`
- base..HEAD 提交：
  - `de3a2e8` feat(REQ-20261202-001): 多会话与持久化切换（快照/恢复/切换/删除）
  - `468dae9` test: 裸 pytest 在仓库根可加载 cov_bootstrap（pythonpath 增加仓库根）
  - `2ca01ef` docs(REQ-20261202-001): agents-guide v2
  - （`3850d78` 为流程生成的 agents-guide v1 文档提交）
- 变更规模：`git diff --stat 2c42736..HEAD` = 29 个文件（4 新增、25 修改），+约 1400 行
- 证据指纹：EV-005/EV-006 `fingerprint=5acbb5a062`（本次验证时的代码指纹；之后仅 agents-guide 文档提交）

## 6. 提交/版本

- 代码提交：`de3a2e8`（实现）、`468dae9`（测试基础设施修复）；HEAD=`2ca01ef`
- 工作区：`git status --porcelain` 为空（干净）
- 版本：`0.1.0`（未改版本号；本需求为功能增量）
