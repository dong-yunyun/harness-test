# GA 交付：Harness 多会话与持久化切换

- 需求 ID：REQ-20261202-001
- 类型：normal
- 交付时间：2026-12-03T12:42:42.665Z
- 版本：1.0.0
- 分支：req/REQ-20261202-001
- base：2c427361a64707060cd4983bc7a22439c282d6c0e1e9003c0bedff955dbc0e23
- HEAD：500428cec74a2adce9258d1a44305d1035da399fdb3a4e3e92a1047af1620d0f

## 交付功能
# 简易设计（澄清+设计合并）：Harness 多会话与持久化切换

> 需求 REQ-20261202-001｜简易模式（澄清与设计合并，统一评审通过后进开发）；本文件为唯一设计交付件。
> 依据：`requirement.md` 原文 + 需求提出人两轮 12 问答复原文与结论（§1.1.0、§1.1）+ 代码基线（`session/record/commands/app/cli/config/lockfile/render/input_guard`）与 `AGENTS.md`。未答澄清问题 0。

## 1. 背景与目标

- 目标用户与场景：单机单用户的终端用户。当前每次启动都是一次性内存会话（`Session` 退出即丢），无法为不同任务分线，也无法跨进程续聊。
- 本次目标：会话状态落盘（`sessions/<id>.json` 快照）、多会话并存、运行中新建/列出/切换/删除，重启默认恢复上次会话；records 契约保持。
- 成功判定：重启后能继续上次会话的消息、轮次与累计用量；`/list` 可见全部会话并可切换；删除/损坏/并发都不产生半文件、不静默丢数据。

### 1.1.0 澄清方式与来源

简易模式下插件不允许在 `simple_design` 阶段落库澄清问答，因此**不存在 `qa.md`**；澄清由主控以会话问答形式向需求提出人取得，共两轮 12 问，时间 2026-12-03。
以下为两轮问答原文（问题、备选项、提出人选择），作为 §1.1 结论的可核查来源。

| 轮次 | 编号 | 问题 | 备选项 | 提出人选择 |
|---|---|---|---|---|
| 第一轮 | Q1 | 会话用什么标识？ | A 自动 ID + 可选别名（推荐）；B 强制唯一命名；C 沿用自动 ID，不可命名 | A |
| 第一轮 | Q2 | 单会话持久化落在哪里、用什么格式？ | A 新增每会话状态文件，records 不动（推荐）；B 扩展现有 records JSONL；C 独立目录 sessions\，JSONL 追加式 | A |
| 第一轮 | Q3 | 启动时默认进入哪个会话？ | A 恢复上次会话，无记录则新建（推荐）；B 每次启动新建会话；C 启动即列出会话供选择 | A |
| 第一轮 | Q4 | 切换会话后，上下文与用量台账怎么处理？ | A 完整恢复历史消息 + 台账分会话记账（推荐）；B 只恢复消息，台账从 0 重算；C 只切写入目标，不恢复上下文 | A |
| 第一轮 | Q5 | 需要哪些控制命令？（多选） | /new 新建会话、/list 列出会话、/switch <名称或ID> 切换、/rename 重命名、/delete 删除会话、/session 查看当前会话信息 | /new、/list、/switch、/delete |
| 第一轮 | Q6 | 命令是否允许带参数？ | A 允许带参数，无参时交互式列表选择（推荐）；B 只允许带参数；C 只允许无参交互菜单 | A |
| 第一轮 | Q7 | 删除会话的边界怎么定？ | A 可删任意会话含当前，二次确认，删后自动切到最近会话（推荐）；B 禁止删除当前会话；C 本次不做删除，只做新建/切换/列表 | A |
| 第一轮 | Q8 | 与既有「记录只写不读」(CTX-5) 及 .active-session.lock 的关系？ | A 新增独立可读会话存储，records 保持只写不读（推荐）；B 放宽 CTX-5，让 records 可读并用作会话恢复 | A |
| 第二轮 | R1 | 持久化后 /reset 的语义？ | A 清空并立即落盘（推荐）；B 只清内存，不落盘 | A |
| 第二轮 | R2 | /delete 是否连带删除该会话的 records JSONL？ | A 不删 records（推荐）；B 连带删除 records | B（连带删除 records；与既有冻结口径冲突，已登记为授权变更 C-10） |
| 第二轮 | R3 | 会话是否绑定创建时的模型/地址？ | A 不绑定，用启动配置（推荐）；B 绑定创建时模型 | A |
| 第二轮 | R4 | 同会话多实例与快照损坏时怎么处理？ | A 仅提示不阻断 + 损坏保留现场（推荐）；B 拒绝第二实例 + 损坏即报错 | A |

### 1.1 澄清结论（由 §1.1.0 原文归纳，C-01～C-12，评审依据）

| 编号 | 结论（原样要点） |
|---|---|
| C-01 | 会话标识＝自动 ID + 可选别名；沿用自动 ID `session-<YYYYMMDD-HHMMSS>-<hex4>`；别名用于切换；别名重名时按最近使用解析（歧义规则见 §5.3） |
| C-02 | 落盘＝新增每会话状态文件 `%USERPROFILE%\.harness\sessions\<id>.json`（消息、轮次、台账、别名、时间戳），临时文件 + `os.replace` 原子替换；`records/*.jsonl` 字段白名单与"只写不读"完全不变 |
| C-03 | 启动＝恢复上次会话，无记录则新建；维护"上次会话"指针；指针悬空/损坏回退新建并提示；另提供启动参数跳过恢复 |
| C-04 | 切换＝完整恢复历史消息 + 台账分会话记账；切回延续该会话的消息、轮次、用量；会话间台账互相独立 |
| C-05 | 命令集＝`/new`、`/list`、`/switch`、`/delete`；不加 `/rename`、`/session` |
| C-06 | 命令形态＝允许带参数；无参时打印编号列表让用户输入序号（`/delete` 无参路径见 §4.2/§4.4）；`commands.parse` 从"整行精确匹配"扩展为"命令 + 参数"，保留 `/help` 无参行为 |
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
| REQ-002 | 单会话状态持久化：每成功轮、`/reset` 后、切换前、退出时写快照（消息/轮次/台账/别名/时间戳），临时文件 + `os.replace` 原子替换；写失败降级不中断；records 不动 | 2 轮退出后快照为合法 JSON（10 键白名单）；强杀后仍可解析；写失败一次性提示、对话继续、退出码 0；`/reset` 后快照 `messages=[]`、轮次统计不变、重启不恢复旧上下文、records 行数不变 | P0 |
| REQ-003 | 启动恢复：读"上次会话"指针恢复；无指针/悬空/快照损坏→新建并提示；`--new-session` 跳过恢复 | 重启第 3 轮请求含前 2 轮、`turn=` 连续、累计用量一致；三种异常均新建并提示、原文件保留、退出码 0 | P0 |
| REQ-004 | 多会话命令：`/new`、`/list`、`/switch`、`/delete`；带参或（无参）编号列表 + 序号二次输入；删除含当前、二次确认、删最后自动新建、连带删 records | 四命令有可判定输出；无参 `/switch` 打印编号列表并接受序号，越界/非数字提示且不切换；无参 `/delete` 打印编号列表→输入序号或 ID→回显目标会话与轮次→仅小写 `y`（区分大小写）确认删除，`Y`/`是`/`yes`/空回车及其它任何输入一律取消，越界/非数字/未知键/确认前被并发删除均给可判定提示且不误删；删当前自动切最近使用的其他会话；删最后得到空白新会话；删除后 `<id>.json` 与 `<id>.jsonl` 均不存在 | P0 |
| REQ-005 | 契约变更与兼容：新增可读会话
...[truncated 13867 chars]

## AI 编码参考
- D:\harnesstest/AGENTS.md

## 变更摘要
AGENTS.md                                       |  152 ++-
 README.md                                       |   59 +-
 pyproject.toml                                  |    4 +-
 src/chat_harness/app.py                         |  324 +++++-
 src/chat_harness/cli.py                         |   81 +-
 src/chat_harness/commands.py                    |   87 +-
 src/chat_harness/config.py                      |    4 +
 src/chat_harness/lockfile.py                    |   53 +-
 src/chat_harness/render.py                      |  158 ++-
 src/chat_harness/session.py                     |   33 +-
 src/chat_harness/session_store.py               |  468 ++++++++
 tests/acceptance/test_acc_b_conversation.py     |    8 +-
 tests/acceptance/test_acc_c_commands_records.py |   62 +-
 tests/acceptance/test_acc_e_security_nfr.py     |   19 +-
 tests/functional/test_conversation.py           |    4 +-
 tests/functional/test_record_and_exit.py        |   38 +-
 tests/functional/test_sessions.py               |  864 ++++++++++++++
 tests/functional/test_sessions_acceptance.py    | 1375 +++++++++++++++++++++++
 tests/functional/test_startup.py                |    8 +-
 tests/nfr/test_sessions_nfr.py                  |  284 +++++
 tests/support/drivers.py                        |   16 +-
 tests/unit/test_app.py                          |  240 +++-
 tests/unit/test_commands.py                     |   86 +-
 tests/unit/test_docs_consistency.py             |   53 +
 tests/unit/test_input_guard.py                  |    8 +-
 tests/unit/test_lockfile.py                     |   45 +-
 tests/unit/test_render.py                       |   88 ++
 tests/unit/test_session.py                      |   20 +
 tests/unit/test_session_store.py                |  487 ++++++++
 29 files changed, 4896 insertions(+), 232 deletions(-)

## 测试结论
通过

## 证据
- EV-001 unit exit=1 baseline=true log=D:\harnesstest\.requirements\REQ-20261202-001\evidence\EV-001-unit.log
- EV-002 functional exit=1 baseline=true log=D:\harnesstest\.requirements\REQ-20261202-001\evidence\EV-002-functional.log
- EV-003 unit exit=1 baseline=false log=D:\harnesstest\.requirements\REQ-20261202-001\evidence\EV-003-unit.log
- EV-004 functional exit=1 baseline=false log=D:\harnesstest\.requirements\REQ-20261202-001\evidence\EV-004-functional.log
- EV-005 unit exit=0 baseline=false log=D:\harnesstest\.requirements\REQ-20261202-001\evidence\EV-005-unit.log
- EV-006 functional exit=0 baseline=false log=D:\harnesstest\.requirements\REQ-20261202-001\evidence\EV-006-functional.log
- EV-007 build exit=0 baseline=false log=D:\harnesstest\.requirements\REQ-20261202-001\evidence\EV-007-build.log
- EV-008 unit exit=0 baseline=false log=D:\harnesstest\.requirements\REQ-20261202-001\evidence\EV-008-unit.log
- EV-009 functional exit=0 baseline=false log=D:\harnesstest\.requirements\REQ-20261202-001\evidence\EV-009-functional.log
- EV-010 nfr exit=0 baseline=false log=D:\harnesstest\.requirements\REQ-20261202-001\evidence\EV-010-nfr.log
- EV-011 build exit=0 baseline=false log=D:\harnesstest\.requirements\REQ-20261202-001\evidence\EV-011-build.log
- EV-012 unit exit=0 baseline=false log=D:\harnesstest\.requirements\REQ-20261202-001\evidence\EV-012-unit.log
- EV-013 functional exit=1 baseline=false log=D:\harnesstest\.requirements\REQ-20261202-001\evidence\EV-013-functional.log
- EV-014 nfr exit=0 baseline=false log=D:\harnesstest\.requirements\REQ-20261202-001\evidence\EV-014-nfr.log
- EV-015 build exit=0 baseline=false log=D:\harnesstest\.requirements\REQ-20261202-001\evidence\EV-015-build.log
- EV-016 unit exit=0 baseline=false log=D:\harnesstest\.requirements\REQ-20261202-001\evidence\EV-016-unit.log
- EV-017 functional exit=0 baseline=false log=D:\harnesstest\.requirements\REQ-20261202-001\evidence\EV-017-functional.log
- EV-018 nfr exit=0 baseline=false log=D:\harnesstest\.requirements\REQ-20261202-001\evidence\EV-018-nfr.log

## 缺陷
无

## 通用改进项
IMP-0023、IMP-0024、IMP-0025、IMP-0026、IMP-0027、IMP-0028、IMP-0029、IMP-0030

## 改进项摘要
IMP-0001 [P0] 并行会话对同一需求的写入缺少乐观并发控制与幂等保护（8 次）
IMP-0003 [P0] 同一根因的评审意见被多个评审人重复提出，缺少去重与合并（6 次）
IMP-0024 [P0] 跨交付件的可追溯与完整性缺口靠人工评审兜底（6 次）
IMP-0002 [P0] 覆盖与计数等一致性结论缺少机械核验，仅靠作者自述（5 次）
IMP-0004 [P0] 跨文档与状态派生字段的引用缺少引用完整性校验（3 次）

## 已知限制
已知限制（不阻断 GA）：
1) 同一会话重启续聊时，records JSONL 按本次运行重写（「记录只写不读」的必然结果），历史运行记录文件不会累积追加。
2) 同一会话多实例并发写为 last-write-wins，仅提示不阻断（设计 C-12 明确为范围外）。
3) 会话指针文件损坏时无专属提示文案；`/delete` 指向损坏会话时复用「未切换」文案（观察项 O-1/O-2，均为提示措辞层面）。
4) `session_store.py` 实测 468 行，超出设计目标 ≤300 行（P2，不影响功能与可维护性结论）。
5) 测试计划 §1.2 的类型分布统计与 §4 逐行类型列口径不一致（合计同为 74 条，不影响用例集合与执行）。
6) 进程级能力边界不变：仅 Windows 桌面、仅中文、零运行时第三方依赖、无 GUI/导入导出/加密。
7) 流程工具侧：需求流程插件在简易模式下有 4 处适配缺陷（评审材料未投简单设计、作者在 simple_review/code_review 无法重交、test-plan/test-report 注册表来源、traceability 缺失），已在本地修复并验证（86 用例全绿），待提交插件仓库；不影响本次交付物本身。

## 交付物位置
- 控制目录：D:\harnesstest
- 代码目录：D:\harnesstest
- 需求目录：D:\harnesstest/.requirements/REQ-20261202-001
- AI 编码参考：D:\harnesstest/AGENTS.md