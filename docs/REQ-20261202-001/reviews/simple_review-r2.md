# 简易评审 评审 r2

- 需求：REQ-20261202-001
- 被评审交付件：simple-design
- 交付件哈希：40232566ca5d025a79f157c5050162f1daf9fde19304bb9b589e51218562d513
- 必需评审人：req-quality-reviewer
- 状态：changes_requested
- 更新时间：2026-12-02T16:15:09.473Z

## 评审结论

| 评审人 | 结论 | 摘要 | 时间 |
|---|---|---|---|
| req-quality-reviewer | changes_requested | 第 2 轮复审：以 design-simple.md（sha256=40232566ca5d025a）最新正文独立评审，结论 changes_requested。SM-01/03/04/05/06 通过；SM-02 不通过：`/delete` 二次确认的确认词集合在正文四处分叉——§2 REQ-004 验收标准与 §4.2 步骤 8 写「仅 `y` 确认、其它任何输入视为取消」，而 §4.4 同时给出「输入 `y` 以外任何内容（含空回车、`n`、`yes`、其它字符）→ 取消」与「确认输入 `y`/`Y`/`是` → 执行删除」，§5.1 TP-021 又按 `y`/`Y`/`是` 写；导致 `Y`、`是` 的预期结果既「删除」又「取消」，P0 路径验收不可唯一判定，实现与测试必然分叉。另 1 条 minor：§5.3「写 records 时把前缀去掉传给 RecordWriter，保证 `<id>.jsonl` 文件名与 `session` 字段与现状逐字节一致」中「前缀」指代与同句不变量字面相抵，需写明入参形态（该文件命名/`session` 字段是 §5.3 明列的不变量）。可行性本身成立（零新增依赖、模块/接口/测试资产齐备、工具不可用有回退说明），但按纪律意见须闭环后才可批准，故本轮未置 feasibilityConfirmed=true。说明：本轮材料（requirement.md、design-simple.md、归档状态）不含上一轮 F-001～F-006 原文，无法逐字比对，已按最新正文重新独立评审；当前未闭环意见数 0，本轮新增 1 major + 1 minor。qa.md 未归档但 §1.1.0 以两轮 12 问问答原文承载澄清并归纳 C-01～C-12、未答问题 0，未作为缺陷。 | 2026-12-02T16:15:09.473Z |

## 评审依据（插件提供的材料摘要）

| 评审人 | 材料摘要 sha256 |
|---|---|
| req-quality-reviewer | 25a2ff4f3f19387ab8ff5cb021f5fa38217830eb7ce5b9872ffb45426f3df914 |

## 检查清单证据

| 评审人 | 检查项 | 结果 | 证据 |
|---|---|---|---|
| req-quality-reviewer | SM-01 功能需求有唯一 REQ ID、描述、可判定的验收标准与优先级；范围外明确列出不做内容且非空 | pass | design-simple.md §2 表：REQ-001～REQ-005 共 5 条，均含「描述/验收标准/优先级」，优先级全部 P0、ID 唯一无重号；每条验收均为可观测断言（如 REQ-002「2 轮退出后快照为合法 JSON（10 键白名单）」「/reset 后快照 messages=[]、轮次统计不变、records 行数不变」）；§3 范围外 11 条非空（GUI/管道、跨平台、加密与多用户、导入导出、多进程强一致、/rename 等、records 白名单、第三方依赖、软删除、旧 records 迁移、模型地址配置），与原文「多会话/持久化/切换」边界一致。REQ-004 的确认词冲突计入 SM-02/F-001，不影响本条结构完整性结论。 |
| req-quality-reviewer | SM-02 功能原型含入口与角色、操作步骤、输入/输出示例、错误与边界示例，验收可判定 | fail | §4.1 入口与角色、§4.2 步骤 1～9、§4.3 输入/输出示例、§4.4 错误与边界示例均齐备（含越界序号、非数字、空别名、损坏快照、指针悬空、并发删除、落盘失败、records 删除部分成功、≥32000 字符恢复等），但确认词自相矛盾：§2 REQ-004「仅 `y` 确认删除、其余输入取消」+ §4.2 步骤 8「要求输入 `y` 确认，其它任何输入视为取消」 vs §4.4「输入 `y` 以外任何内容…→ 已取消删除」与「确认输入 `y`/`Y`/`是` → 执行删除」并存，§5.1 TP-021「`y`/`Y`/`是` 删除、`n`/回车取消」。`Y` 与 `是` 的预期结果不可唯一判定 → 见 F-001。 |
| req-quality-reviewer | SM-03 设计要点含 FP→TP、关键流程/状态（或说明无状态）、模块/文件/接口要点，足以直接编码 | pass | §5.1 FP-001～FP-011 → TP-001～TP-033，每 FP 标注对应 REQ 与测试点；§5.2 给出会话生命周期（新建/当前/非当前/已删除终态）、启动流程（既有顺序不变 + --new-session + 指针加载回退）、切换四步固定顺序（先落盘→再加载→更新指针/锁→重算状态并清缓冲）、删除流程、可写→降级持久化状态与 lockfile 关系；§5.3 逐文件给出改动：新增 session_store.py（SessionSnapshot 字段、StoreOutcome.kind 七类失败分类、SessionStore.new/list_sessions/resolve/load/save/delete/current/set_current/quarantine、validate_alias/snapshot_of/apply、布局与 10 键白名单/编码），commands.py（CommandSpec.accepts_arg/usage、Command.arg、parse 首空白切分）、app.py（Deps.store、_select_session 共用、save 时机、切换清 buffer）、cli.py（--new-session、注入 store）、config.py（目录/文件名常量）、lockfile.py（rewrite）、render.py（7 个渲染函数）、session.py（构造参数恢复）、不改清单与契约同步清单、测试资产与 run_cli 注入 sessions_dir。可直接编码。 |
| req-quality-reviewer | SM-04 NFR ≥4 类，每类有目标值/测量方法/设计措施，不适用项给出理由 | pass | §6 共 6 类：性能/容量、可用性/可靠性、安全、兼容性、可维护性、可测试性；每行均含「指标/目标值/测量方法/设计措施」四列，可核查：性能/容量 ≤100ms（100 会话、≤500 轮，time.monotonic 5 次取中位数）、快照 ≤2MB、会话 ≤100；可用性/可靠性 三种异常形态 100% 可启动、快照任意时刻可解析、写失败退出码 0（断言退出码 + 注入 replace 失败 + json.loads）；安全 0 处完整密钥 + 快照 10 键白名单（secret-scan 扩展）；兼容性 records 文件名/字段/session 值不变、UTF-8 无 BOM、零依赖；可维护性 ≤300 行/依赖方向；可测试性 依赖可注入、覆盖率 ≥70%、文档一致性单测离线。类别名采用 §6 末注声明的插件标准 NFR 目录名（性能/容量、可用性/可靠性 等），与交付件校验器口径一致，上一轮类名口径问题不再成立。 |
| req-quality-reviewer | SM-05 追踪矩阵覆盖 REQ→FP→TP，且与正文一致 | pass | §8 五条映射：REQ-001→FP-001、FP-004→TP-001～004、013～015；REQ-002→FP-002、FP-008→TP-005～008、026；REQ-003→FP-003、FP-009→TP-009～012、027、028；REQ-004→FP-004～FP-007→TP-013～025、032；REQ-005→FP-010、FP-011→TP-029～031、033。与 §5.1 逐 FP 的 TP 列表逐一核对一致（FP-001 001-004、FP-002 005-008、FP-003 009-012、FP-004 013-015、FP-005 016、FP-006 017-020、FP-007 021-025+032、FP-008 026、FP-009 027-028、FP-010 029-031、FP-011 033）；TP-001～033 无跳号、无重复归属，REQ-001～REQ-005 全部有 FP 与 TP 覆盖。 |
| req-quality-reviewer | SM-06 风险/假设已列出，范围冻结声明存在，可行性成立（评审确认） | pass | §7 假设 A-01～A-10（别名合法性、快照字段、写入时机、启动参数、切换细节、轮号与台账、命令错误、规模、隐私、验收与平台），每条均带「若被推翻」的影响与重做范围；风险 1～5（多实例 last-write-wins、连带删 records 不可恢复、磁盘满/断电、别名重名切错、契约变更面广）均有应对（提示含会话 ID + README、二次确认 + 回显待删 jsonl、原子替换 + .corrupt 保留、/list 显示 ID、§5.3 同步清单 + 基线回归 unit 219/functional 48/nfr 10）；§8 末段冻结声明存在（「本简易设计经统一评审（simple_review）通过后冻结；冻结口径＝C-01～C-12 + 4 个命令与用法 + sessions/ 布局与 10 键快照 + .last-session 恢复策略 + --new-session + records 零字段改动并新增删除能力」，变更走 req_change）；可行性成立：零新增运行时依赖，§5.3 全部为既有 session/record/commands/app/cli/config/lockfile/render/input_guard 模块内改动并给出接口签名与测试资产（含 run_cli 注入隔离目录），C-10 越界部分已登记为经提出人授权的契约变更并附同步清单，未做技术栈选型（仅为既有 Python 内的 tmp+fsync+os.replace 等实现手法）。 |

## 评审意见

| ID | 级别 | 类别 | 位置 | 描述 | 建议 | 负责人 | 状态 | 闭环说明 |
|---|---|---|---|---|---|---|---|---|
| F-007 | major | ambiguity | design-simple.md#4.4 错误与边界示例（并涉及 §2 REQ-004 验收标准、§4.2 步骤 8、§5.1 TP-021） | `/delete` 二次确认的确认词集合在正文互相矛盾，导致 P0 路径验收不可唯一判定：①§2 REQ-004 验收标准写「回显目标会话与轮次→仅 `y` 确认删除、其余输入取消」；②§4.2 步骤 8 写「要求输入 `y` 确认，**其它任何输入视为取消**」；③§4.4 写「无参 `/delete` 在确认提示处输入 `y` 以外任何内容（含空回车、`n`、`yes`、其它字符）→ 已取消删除」；④§4.4 又写「`/delete` 确认输入 `y`/`Y`/`是` → 执行删除」；⑤§5.1 TP-021 写「`y`/`Y`/`是` 删除、`n`/回车取消」。按 ①③，`Y` 与 `是` 应视为取消；按 ④⑤，`Y` 与 `是` 应执行删除。同一文档对同一输入给出两种预期结果，实现者与测试者会分叉，且这是删除当前会话/连带删除 records 这一不可恢复动作的唯一保护闸门。 | 在 §2 REQ-004 确定唯一的确认词集合（例如「仅 `y`，大小写不敏感」或「`y`/`Y`/`是`」），并同步改写 §4.2 步骤 8、§4.4 的两条相邻示例（把「`y` 以外任何内容」改为「确认词以外任何输入」并按最终集合列举 `n`/`yes`/空回车的取消行为）与 §5.1 TP-021，保证四处逐字一致；若采用「仅 `y`」，需把 §4.4 与 TP-021 中的 `Y`、`是` 移入取消用例。 | req-designer-p2 | open |  |
| F-008 | minor | wording | design-simple.md#5.3 模块/文件与接口要点（session_store 布局段「写 records 时把前缀去掉传给 RecordWriter」） | 「写 records 时把前缀去掉传给 `RecordWriter`，保证 `<id>.jsonl` 文件名与 `session` 字段与现状逐字节一致」一句中「前缀」指代不明，且与同句不变量字面相抵：§4.1 已定义 `<id>.json` ↔ `<id>.jsonl` 一一对应且 `<id>` 形如 `session-<stamp>-<hex4>`，若传给 RecordWriter 时去掉 `session-` 前缀，则落盘名与「与现状逐字节一致」冲突；若 RecordWriter 内部补前缀，则「去掉前缀」纯属多余表述。而 records 文件名与 `session` 字段被 §5.3 明列为不变量、TP-008/TP-024/TP-033 均据此断言，措辞歧义有被实现误读的风险。 | 改写为可直接编码的表述：明确传给 `RecordWriter` 的 sid 是否为完整 `session-<stamp>-<hex4>`、最终落盘路径为 `records/session-<stamp>-<hex4>.jsonl`、`session` 字段取值与现状一致；若 RecordWriter 内部补前缀，则删除「把前缀去掉」的表述，避免与「逐字节一致」相抵。 | req-designer-p2 | open |  |
