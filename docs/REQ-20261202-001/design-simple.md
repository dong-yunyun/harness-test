# 简易设计（澄清+设计合并）：Harness 多会话与持久化切换

> 需求 REQ-20261202-001｜简易模式（澄清与设计合并，统一评审通过后进开发）；本文件为唯一设计交付件。
> 依据：`requirement.md` 原文 + 需求提出人 12 条澄清结论（§1.1）+ 代码基线（`session/record/commands/app/cli/config/lockfile/render/input_guard`）与 `AGENTS.md`。未答澄清问题 0。

## 1. 背景与目标

- 目标用户与场景：单机单用户的终端用户。当前每次启动都是一次性内存会话（`Session` 退出即丢），无法为不同任务分线，也无法跨进程续聊。
- 本次目标：会话状态落盘（`sessions/<id>.json` 快照）、多会话并存、运行中新建/列出/切换/删除，重启默认恢复上次会话；records 契约保持。
- 成功判定：重启后能继续上次会话的消息、轮次与累计用量；`/list` 可见全部会话并可切换；删除/损坏/并发都不产生半文件、不静默丢数据。

### 1.1 澄清结论（来源：需求提出人，12 条答复 C-01～C-12，评审依据）

| 编号 | 结论（原样要点） |
|---|---|
| C-01 | 会话标识＝自动 ID + 可选别名；沿用自动 ID `session-<YYYYMMDD-HHMMSS>-<hex4>`；别名用于切换；别名重名时按最近使用解析（歧义规则见 §5.3） |
| C-02 | 落盘＝新增每会话状态文件 `%USERPROFILE%\.harness\sessions\<id>.json`（消息、轮次、台账、别名、时间戳），临时文件 + `os.replace` 原子替换；`records/*.jsonl` 字段白名单与"只写不读"完全不变 |
| C-03 | 启动＝恢复上次会话，无记录则新建；维护"上次会话"指针；指针悬空/损坏回退新建并提示；另提供启动参数跳过恢复 |
| C-04 | 切换＝完整恢复历史消息 + 台账分会话记账；切回延续该会话的消息、轮次、用量；会话间台账互相独立 |
| C-05 | 命令集＝`/new`、`/list`、`/switch`、`/delete`；不加 `/rename`、`/session` |
| C-06 | 命令形态＝允许带参数；无参时打印编号列表让用户输入序号；`commands.parse` 从"整行精确匹配"扩展为"命令 + 参数"，保留 `/help` 无参行为 |
| C-07 | 删除边界＝可删任意会话含当前；需二次确认（y/N）；删后自动切到最近使用的其他会话；删到最后一个则自动新建空白会话 |
| C-08 | 冻结口径＝新增独立可读会话存储；records 保持只写不读；`.active-session.lock` 改为指向当前会话 id，仍仅提示不阻断 |
| C-09 | `/reset`＝清空内存上下文后立即把已清空状态落盘（重启不恢复旧历史），records 不动 |
| C-10 | `/delete` 连带删除该会话对应的 records JSONL；与 AGENTS.md"记录无删除入口/只审计留痕"冲突，记为**经需求提出人授权的契约变更**（影响面与同步清单见 §5.3） |
| C-11 | 模型绑定＝不绑定；模型/地址永远取本次启动配置；快照只存消息、轮次、用量等会话状态 |
| C-12 | 并发与损坏＝同会话多实例仅提示不阻断（后写覆盖先写，文档说明）；快照损坏保留现场（另存 `.corrupt`/`.bak` 后新建，启动提示路径） |

> 其余细项（别名合法性、快照字段、写入时机、启动参数、切换细节、轮号、错误呈现、规模、隐私、验收口径）由设计按项目基线最小口径定稿，逐条列入 §7「假设」并给出被推翻时的影响。

## 2. 功能需求

| ID | 描述 | 验收标准 | 优先级 |
|---|---|---|---|
| REQ-001 | 会话标识与别名解析：自动 ID + 可选别名，别名重名按"最近使用"唯一解析，`/list` 同时显示别名与 ID | 新建得到合法 ID；用别名可切换；构造两个同别名会话时 `/switch <别名>` 命中最近使用的一个，`/list` 能靠 ID 区分；非法别名被拒且给用法 | P0 |
| REQ-002 | 单会话状态持久化：每成功轮、`/reset` 后、切换前、退出时写快照（消息/轮次/台账/别名/时间戳），临时文件 + `os.replace` 原子替换；写失败降级不中断 | 2 轮退出后快照为合法 JSON（10 键白名单）；强杀后仍可解析；写失败一次性提示、对话继续、退出码 0 | P0 |
| REQ-003 | 启动恢复：读"上次会话"指针恢复；无指针/悬空/快照损坏→新建并提示；`--new-session` 跳过恢复 | 重启第 3 轮请求含前 2 轮、`turn=` 连续、累计用量一致；三种异常均新建并提示、原文件保留、退出码 0 | P0 |
| REQ-004 | 多会话命令：`/new`、`/list`、`/switch`、`/delete`；带参或（无参）编号列表 + 序号二次输入；删除含当前、二次确认、删最后自动新建、连带删 records | 四命令有可判定输出；无参 `/switch` 打印编号列表并接受序号，越界/非数字提示且不切换；删当前自动切最近使用的其他会话；删最后得到空白新会话；删除后 `<id>.json` 与 `<id>.jsonl` 均不存在 | P0 |
| REQ-005 | 契约变更与兼容：新增可读会话存储 + records 可被删除；其余口径不变（字段/命名/只写不读、8 个非零退出码、脱敏、单行错误提示）；同步 AGENTS.md 与 README | 快照无密钥字段；records 行字段集合与现状一致；命令错误不改变退出码、不产生请求；§5.3 同步清单逐项完成 | P0 |

## 3. 范围外（明确不做）

- 不做 GUI、不做非交互/管道模式；仍仅 Windows 桌面、仅中文、仅 TTY。
- 不做跨平台（不引入 Linux/macOS 专用行为，不放宽 `requires-python>=3.11`）。
- 不做加密存储、不做多用户/权限隔离（沿用单机单用户；README 警示原文落盘）。
- 不做会话导入/导出（import/export）、不做会话内容搜索、列表不显示正文摘要。
- 不做多进程会话共享写与强一致（不加会话级锁/租约；last-write-wins）。
- 不加 `/rename`、`/session`、`/close`、`/clear` 等命令；命令集固定为 C-05 四条。
- 不改 records 字段白名单、不改 `session-<...>.jsonl` 命名、不读回 records 作对话回放（CTX-5 仅对快照开放）。
- 不引入第三方依赖（运行时仍零依赖）。
- 不做软删除/回收站：删除即物理删除、不可恢复（靠二次确认保障）。
- 不做旧 records 迁移/清理：本需求之前的 records 不被会话列表索引、也不自动删除。
- 不改模型/地址配置与请求链路（C-11）。

## 4. 功能原型

### 4.1 入口与角色

- 角色：本机单用户，终端 TTY、中文界面。
- 入口：`harness.cmd` 启动后在既有 `>` 提示符下新增 4 个命令；新增 1 个启动参数 `--new-session`。
- 并发角色：同一用户可能开第二个实例；lockfile 仅提示不阻断，提示中含占用者会话 ID。
- 数据角色：`sessions/` 存会话快照、`records/` 存审计流水，二者一一对应（`<id>.json` ↔ `<id>.jsonl`）。

### 4.2 操作步骤

1. 启动：读 `.last-session` 恢复并打印会话行；无/失效→新建并提示；`--new-session` 跳过恢复。
2. `/new 工作` 新建并切换（0 轮）；`/new` 无参用自动别名 `会话N`。
3. 对话 2 轮（消息、轮次、用量归属该会话）。
4. `/list` 查看编号、别名、ID、轮次、最近使用时间与当前标记。
5. `/switch 生活` 切换；或 `/switch` 无参→打印编号列表→再输入序号；切换前先落盘当前会话。
6. `/reset` 清空当前会话上下文并立即落盘（重启不恢复旧历史）。
7. `/delete 2` 二次确认后删除该会话与其 records；删当前会自动切走，删最后会自动新建。
8. `/exit` 打印摘要（会话别名/ID、轮数、累计 token、records 路径），退出码 0。

### 4.3 输入/输出示例

```text
启动（恢复）：已恢复上次会话：工作（session-20261202-231500-a1b2，4 轮）
启动（新建）：已新建会话：会话1（session-20261202-234900-0c3d，0 轮）
启动（--new-session）：已跳过恢复，新建会话：会话2（session-20261202-235500-1d2e，0 轮）

输入：/list
输出：会话列表（共 2 个，* 为当前）：
        1  * 工作   session-20261202-231500-a1b2  4 轮  2026-12-02T15:20:31Z
        2    生活   session-20261202-230102-77aa  0 轮  2026-12-02T23:01:02Z

输入：/switch 生活
输出：已切换到会话：生活（session-20261202-230102-77aa，0 轮）；上下文与台账已恢复。

输入：/switch                （无参）
输出：会话列表（共 2 个，* 为当前）：
        1  * 工作   session-20261202-231500-a1b2  4 轮  ...
        2    生活   session-20261202-230102-77aa  0 轮  ...
      请输入要切换的序号（回车取消）：
输入：2
输出：已切换到会话：生活（session-20261202-230102-77aa，0 轮）；上下文与台账已恢复。

输入：/delete 2
输出：将删除会话：生活（session-20261202-230102-77aa）及其记录文件 session-20261202-230102-77aa.jsonl；确认删除？(y/N)
输入：y
输出：已删除会话：生活（session-20261202-230102-77aa）；已切换到会话：工作（session-20261202-231500-a1b2，4 轮）

退出：会话结束：4 轮，累计 1234 tokens　会话：工作（session-20261202-231500-a1b2）
      记录文件：C:\Users\<用户>\.harness\records\session-20261202-231500-a1b2.jsonl
```

### 4.4 错误与边界示例

- 别名非法（空名、超 20 字符、含空格或 `\ / : * ? " < > |`、控制字符、`.`/`..`、Windows 保留名）→ 打印用法与规则，未创建、未切换。
- 别名重名（C-01 允许）→ 不报错；`/switch <别名>` 解析到最近使用（`lastUsedAt` 降序，同值按 `updatedAt` 降序，仍同按 ID 升序），切换/删除提示回显目标 ID 以防切错。
- `/switch 9`（越界）→ `序号无效：9（共 2 个）；可用 /list 查看`；`/switch abc`（非数字且非已知 ID/别名）→ `会话不存在：abc`；当前会话均不变。
- 无参 `/switch` 直接回车 → `已取消切换`（不落盘、不切换）。
- `/delete` 确认输入非 `y`/`Y`/`是`（含空回车）→ `已取消删除`。
- 删当前会话 → 自动切到最近使用的其他会话并打印；无其他 → 新建 `会话N` 并提示。
- 删除时 records 删除失败（占用/只读）→ `会话已删除，但记录文件删除失败：<路径>；可稍后手工删除`（部分成功，退出码不变）。
- 快照损坏（截断/非法 JSON）→ 另存 `<id>.json.corrupt-<stamp>` 保留现场，新建会话并打印备份路径；切换指向损坏会话 → `会话快照不可读：<id>（原因）；未切换`。
- 指针悬空（`.last-session` 指向已删会话）或指针文件损坏 → 启动新建并提示，退出码 0。
- 切换前落盘失败 → `当前会话无法持久化，已取消切换`；内存与指针均不变。
- 第二实例同目录/同会话 → 既有提示（含会话 ID），两实例继续运行，后写覆盖先写、不产生半文件。
- 恢复历史 ≥32000 字符 → 启动提示建议 `/reset`；首条新消息按既有"上下文超限"提示，不静默截断。

## 5. 设计要点

### 5.1 FP→TP 简明表

| ID | 名称 | 对应REQ | 测试点 |
|---|---|---|---|
| FP-001 | 会话标识与别名解析（ID 格式、可选别名、重名按最近使用） | REQ-001 | TP-001 新建得到 `session-<stamp>-<hex4>` 且快照名一致；TP-002 用别名切换成功；TP-003 两个同名别名时解析到最近使用者且提示回显 ID；TP-004 非法/超长别名拒绝、重名别名允许 |
| FP-002 | 快照持久化（每轮/`/reset`/切换/退出；原子写与降级） | REQ-002 | TP-005 2 轮退出后快照 10 键、4 条消息、用量与 token 行一致；TP-006 替换瞬间强杀后快照仍为完整 JSON；TP-007 写失败→一次性降级提示、对话继续、退出码 0；TP-008 records 字段与命名与现状逐字段一致 |
| FP-003 | 启动恢复与指针（含 `--new-session`） | REQ-003 | TP-009 重启续聊：请求含前 2 轮、`turn=` 连续、台账累计一致；TP-010 无记录首启新建；TP-011 指针悬空/缺失/损坏→新建+提示+原文件保留；TP-012 `--new-session` 跳过恢复并新建 |
| FP-004 | `/new` 新建并切换 | REQ-004 | TP-013 带别名新建成功、当前标记移动、0 轮；TP-014 无参 `/new` 自动别名 `会话N`；TP-015 非法别名拒绝且状态不变 |
| FP-005 | `/list` 列出 | REQ-004 | TP-016 编号/当前标记/最近使用排序/别名与 ID/轮次/时间/0 轮显示均正确 |
| FP-006 | `/switch`（带参与无参编号列表） | REQ-004 | TP-017 带参切换恢复消息、轮次、台账，A→B→A 不串；TP-018 无参打印编号列表→输序号切换成功，回车取消，非数字/越界提示且不切换；TP-019 切换先落盘（切走后原会话快照含最新轮）且落盘失败时拒绝切换；TP-020 切换清空未发送输入缓冲，超长暂存不跨会话重提 |
| FP-007 | `/delete`（二次确认、删当前、删最后、连带 records） | REQ-004 | TP-021 `y`/`Y`/`是` 删除、`n`/回车取消；TP-022 删当前自动切到最近使用的其他会话；TP-023 删最后一个自动新建空白会话；TP-024 删除后 `<id>.json` 与 `<id>.jsonl` 均不存在，records 删除失败时给部分成功提示；TP-025 删非当前不影响其他会话与记录 |
| FP-008 | `/reset` 立即落盘 | REQ-004 | TP-026 `/reset` 后快照 `messages=[]`、轮次统计不变、重启不恢复旧上下文、records 行数不变 |
| FP-009 | 损坏快照与指针悬空恢复 | REQ-003 | TP-027 损坏文件另存 `.corrupt-<stamp>`、原内容仍在、新建并提示路径、退出码 0；TP-028 指针悬空启动新建并提示 |
| FP-010 | 多实例提示、命令错误呈现与帮助同步 | REQ-005 | TP-029 两实例同目录/同会话：第二实例提示含会话 ID、不阻断、均退出码 0、无半文件；TP-030 命令错误单行提示、不退出、不产生请求、不新增错误类目；TP-031 `/help`、`--help`、README 同源含 4 命令与 `--new-session`，`/help extra` 提示不接受参数 |

### 5.2 关键流程与状态

- 会话生命周期：`新建`（分配 ID → 写快照 → 写指针 → 更新锁内容）→ `当前`（可对话；每成功轮与 `/reset` 后落盘）→ `非当前`（快照保留、不再写入）→ 切回 `当前`；`当前` 与 `非当前` 均可 `已删除`（终态：快照与 records 一并删除、不可恢复）。
- 启动流程：既有顺序（解析→`--help` 短路→配置校验→TTY 守卫→记录探测与锁）不变 → `--new-session` 则直接新建；否则读 `.last-session` 加载快照；失败（缺失/悬空/损坏）回退新建并提示 → 打印启动块与会话行 → 进入循环。
- 切换流程（固定顺序）：① **先落盘**当前快照，失败→提示并终止（内存与指针不变）；② **再加载**目标（ID 精确→别名最近使用→数字序号），不存在/损坏→提示并保留当前；③ **更新指针/锁**（原子写 `.last-session`，锁内容改写为当前会话 ID，失败仅提示）；④ **重算状态**：把消息/轮次/台账装回 `Session`/`UsageLedger`，清空输入缓冲与流式降级标记，打印切换提示。
- 删除流程：解析目标 → 二次确认 → 删除快照 → 删除 `<id>.jsonl`（失败记部分成功）→ 若删的是当前：切到最近使用的其他会话，无则新建 → 更新指针与锁。
- 持久化状态：`可写` → 任一次写失败 → `降级`（本次运行后续不写、提示一次、内存继续）→ 退出摘要标注"未持久化"；下次启动按磁盘上最后完整快照恢复。
- 与 lockfile：锁以记录目录为单位、仅提示不阻断；内容改为"当前会话 ID + PID"；切换时改写；仍只删自建锁。

### 5.3 模块/文件与接口要点

- 新增 `src/chat_harness/session_store.py`（MOD-016，会话层：快照/指针/别名解析/删除；不打印、不组 HTTP）：
  - `SessionSnapshot(session_id, alias, created_at, updated_at, last_used_at, turn_no, completed_turns, messages, in_total, out_total, unavailable_turns)`
  - `StoreOutcome(kind, snapshot=None, reason=None, next_step=None)`；`kind ∈ {ok, not_found, invalid_alias, invalid_ordinal, corrupt, write_failed, partial_delete}`——唯一失败分类，不新增退出码。
  - `SessionStore(sessions_dir, records_dir, clock)`：`new(alias=None)`、`list_sessions()`（`last_used_at` 降序）、`resolve(key)`（ID→别名→序号）、`load(id)`、`save(snapshot)`（`<id>.json.<pid>.tmp` + `fsync` + `os.replace`）、`delete(id)`（`unlink` 快照与 `<id>.jsonl`，不读取内容）、`current()`、`set_current(id)`、`quarantine(id)`（另存 `.corrupt-<stamp>`）。
  - `validate_alias(raw)`（纯函数）、`snapshot_of(session, ledger, ...)`、`apply(snapshot, session, ledger)`。
  - 布局：`<records 同级>/sessions/<id>.json` 与 `.last-session`（单行 ID）；ID 带 `session-` 前缀；写 records 时把前缀去掉传给 `RecordWriter`，保证 `<id>.jsonl` 文件名与 `session` 字段与现状逐字节一致。
  - 快照 10 键白名单：`version/sessionId/alias/createdAt/updatedAt/lastUsedAt/turnNo/completedTurns/messages/usage`；`messages[]` 仅 `role/content`；`usage` 仅 `in/out/unavailableTurns`；UTF-8 无 BOM、`newline="\n"`、`indent=2`；不含密钥与模型/地址（C-11）。
- 改动 `commands.py`：`CommandSpec` 增 `accepts_arg`/`usage`，`Command` 增 `arg`；`parse` 改为首个空白切分（兼容全角空格），四命令入 `COMMANDS`，`/help` 无参行为不变，`help_text()` 仍由表生成。
- 改动 `app.py`：`Deps` 增 `store`；新增 4 个薄分发函数与 `_select_session()`（打印编号列表并读一行序号）；`handle_turn` 成功后 `save`；`/reset` 清空后立即 `save`；`_finish` 先 `save` 再摘要；切换清空 `buffer` 与流式降级标记；命令失败只打印单行提示并 `continue`。
- 改动 `cli.py`：`main(..., sessions_dir=None)`；`Options.new_session` 与 `parse_argv` 接受 `--new-session`；启动恢复/新建；注入 `Deps.store`。
- 改动 `config.py`：`SESSIONS_DIRNAME = "sessions"`、`LAST_SESSION_FILENAME = ".last-session"`（默认值唯一来源）。
- 改动 `lockfile.py`：内容改为当前会话 ID + PID；新增 `rewrite(session_id)`；提示文案含会话 ID；仍只删自建锁、仅提示不阻断。
- 改动 `render.py`：`session_line()`、`sessions_table()`、`switch_notice()`、`delete_confirm_prompt()`、`delete_result()`、`corrupt_notice()`、`snapshot_degrade_notice()`；`summary()` 增会话行；全部经 `RedactingWriter`。
- 改动 `session.py`：仅加构造关键字参数（`messages/turn_no/completed_turns`）以支持恢复，方法签名不变；`UsageLedger` 用 dataclass 构造恢复累计。
- 不改：`record.py`（字段/命名/只写不读不变；删除由 `session_store` 直接 `unlink`，不读取内容）、`errors.py`（不新增类目/退出码）、`input_guard.py`（判定优先级不变）、`llm_client/transport/stream_parser`。
- **契约变更清单（C-10 授权）**：① `AGENTS.md` §1（能力边界：命令数与"无删除入口"）、§5（编码约束：records 只写不读 → 补"可被 `/delete` 物理删除、删除不读取内容"）、§6（扩展点表：新增命令/会话存储/删除语义）；② `README.md`（命令表、`--new-session`、快照位置、别名与重名规则、删除不可恢复、多开风险警示）；③ 测试：`tests/unit/test_commands.py`（三命令断言、`/help extra`、无删除命令断言）、`tests/functional/test_record_and_exit.py`（"重启不恢复"→恢复、"两实例独立"→同会话提示）、`tests/unit/test_lockfile.py`（锁内容为会话 ID）、`tests/acceptance/test_acc_c_commands_records.py`（文件名正则不变、会话字段断言复核）；④ 不变量：records 行字段集合、文件名格式、`session` 字段值、8 个非零退出码、脱敏口径。
- 测试资产：新增 `tests/unit/test_session_store.py`、`tests/functional/test_sessions.py`（TP-001～031 主路径）；`tests/support/drivers.py::run_cli` 增 `sessions_dir=`（默认由 `record_dir` 派生，隔离真实 `~/.harness`）。
- 工具回退：本环境未提供 `ci_codegraph_*`/`ci_ast_search`，调用链与既有断言改用 `read`/`grep`/`glob` 顺序核对（`cli → app → {commands, session} → {record, lockfile}` 与 `tests/**`），原因：工具不可用。

## 6. NFR 与设计响应

| 类别 | 指标 | 目标值 | 测量方法 | 设计措施 |
|---|---|---|---|---|
| 性能/容量 | 会话命令响应、列表耗时 | `/switch`、`/list` 单次 ≤100ms（100 会话、单会话 ≤500 轮）；快照 ≤2MB | 功能测试内 `time.monotonic()` 计时（5 次取中位数）+ 手工复核 | 单 JSON 文件读写、无网络、切换只做内存搬运；列表只读快照元数据字段 |
| 可用性/可靠性 | 强杀后快照完整性、损坏恢复 | 快照任意时刻为完整可解析 JSON；损坏 100% 不阻断启动 | 注入 `replace` 失败 + 强杀钩子后 `json.loads`；启动覆盖指针缺失/悬空/损坏三形态 | `tmp + fsync + os.replace` 整份替换；损坏另存 `.corrupt-<stamp>` 并保留现场；写失败降级不中断对话 |
| 安全 | 零明文密钥（程序字段与输出面） | 仓库/文档/运行输出 0 处完整密钥；快照 10 键不含密钥字段 | 沿用既有 secret-scan 口径并扩展到快照字段白名单断言 | 输出统一经 `RedactingWriter`；快照白名单；提示只给原因/下一步；用户原文口径与 records 一致（README 警示） |
| 兼容性 | Windows 路径、UTF-8、零依赖、既有 records 断言 | 文件名纯 ASCII、内容 UTF-8 无 BOM、`newline="\n"`；`requires-python>=3.11` 不变；records 文件名/字段/`session` 值与现状一致 | `compileall` + 全量测试 + 中文别名手工用例 + records 字段断言 | 别名不落文件名；显式 `encoding="utf-8"`；ID 去前缀传给 `RecordWriter`；不引入第三方库 |
| 可维护性 | 模块边界与文案单源 | `session_store.py` ≤300 行、纯校验函数独立；命令分发薄；依赖方向不反 | 代码评审核对 import 方向与职责 | 新增独立 MOD-016，会话层不 import 呈现层；`StoreOutcome` 单一失败分类；`record.py`/`errors.py` 零改动 |
| 可测试性 | 可注入依赖、离线可测 | `sessions_dir`/`records_dir`/`clock` 全部可注入；覆盖率沿用 ≥70% | 单元测试离线运行、覆盖率命令 | 快照读写不依赖真实时钟；`run_cli` 注入隔离目录；错误分支可用只读目录/损坏文件构造 |

## 7. 假设、风险与应对

- 假设 A-01（别名合法性）：去首尾空白后 1–20 字符，允许中文/字母/数字/`-`/`_`，不允许空格与 `\ / : * ? " < > |`、控制字符、`.`/`..`、Windows 保留名；大小写敏感；无别名或 `/new` 无参时自动别名 `会话N`（最小未占用正整数）。若被推翻（如允许空格）：`commands.parse` 需引号/转义，错误文案与用例重做。
- 假设 A-02（快照字段）：10 键白名单，消息原文原样落盘（与 records 同口径）。若要求加密或保存模型名：需新增字段与密钥管理，与"零密钥/零依赖"冲突，需重新选型。
- 假设 A-03（写入时机）：每成功轮 + `/reset` + 切换前 + 退出时；`fsync` + `os.replace`；崩溃最多丢当前一轮。若改为仅退出时写：恢复承诺降级为"正常退出可恢复"。
- 假设 A-04（启动参数）：只加 `--new-session`（跳过恢复）；不提供 `--session`/`--list`（启动后用 `/switch`、`/list`）。若要求 `--session`：需参数校验、与恢复优先级定义、`STARTUP_ARGS`/README/测试同步。
- 假设 A-05（切换细节）：先落盘、失败拒绝切换；切回恢复历史与台账；清空输入缓冲与流式降级标记。若允许落盘失败仍切换：会丢内存轮次，提示须升级为警告。
- 假设 A-06（轮号与台账）：`turn=` 与 `completedTurns` 跨恢复连续；台账分会话独立、互不加总；摘要只显示当前会话。若要求全局累计：摘要与事件行口径需重算。
- 假设 A-07（命令错误）：单行提示 + 继续，不新增退出码、不计入 7 类统计、不产生事件行。
- 假设 A-08（规模）：≤100 会话、单会话 ≤500 轮、快照 ≤2MB；超限提示建议 `/reset` 或 `/delete`，不硬拒绝。若要求硬上限：需新增超限拒绝路径与文案。
- 假设 A-09（隐私）：快照原样存原文；`/list` 只显示别名/ID/轮次/时间，不显示正文；README 警示勿粘贴密钥。若要求列表显示摘要：需定义脱敏与截断规则。
- 假设 A-10（验收与平台）：成功判定＝重启能续聊 + 快照可解析 + `/list` 可见；离线桩可测；沿用仅 Windows 桌面、仅中文、零运行时依赖。
- 风险 1：多实例 last-write-wins 丢轮次（C-12）。应对：提示含会话 ID + README"同一会话勿多开"；强一致属范围外。
- 风险 2：连带删除 records 不可恢复（C-10）。应对：二次确认 + 提示回显待删 `<id>.jsonl` + README/AGENTS 明示误删不可恢复。
- 风险 3：磁盘满/断电导致快照损坏。应对：原子替换；`.corrupt-<stamp>` 保留现场，启动不阻断并打印路径。
- 风险 4：别名重名解析可能切错。应对：`/list` 显示 ID、切换/删除提示回显目标 ID。
- 风险 5：契约变更面较大（命令集、删除 records、lockfile 内容、启动恢复）。应对：按 §5.3 清单逐项同步并跑全量回归（基线 unit 219 + functional 48 + nfr 10）。

## 8. 追踪与冻结声明

- REQ-001 → FP-001、FP-004 → TP-001～004、TP-013～015。
- REQ-002 → FP-002、FP-006、FP-008、FP-009 → TP-005～008、TP-017～020、TP-026、TP-027。
- REQ-003 → FP-003、FP-009 → TP-009～012、TP-027、TP-028。
- REQ-004 → FP-004～FP-008 → TP-013～026。
- REQ-005 → FP-010（含 §5.3 契约变更清单）→ TP-008、TP-024、TP-029～031。
- 冻结声明：本简易设计经统一评审（simple_review）通过后冻结；冻结口径＝C-01～C-12 + 4 个命令与用法 + `sessions/` 布局与 10 键快照 + `.last-session` 恢复策略 + `--new-session` + records 零字段改动并新增删除能力；后续任何变更走 `req_change`。
- 自评：SM-01 REQ 唯一且范围外非空 ✓；SM-02 入口/步骤/示例/错误边界齐 ✓；SM-03 FP→TP、生命周期与切换流程、模块接口齐 ✓；SM-04 NFR 6 类标准类别 ✓；SM-05 追踪与正文一致 ✓；SM-06 假设/风险/冻结声明/可行性 ✓。
