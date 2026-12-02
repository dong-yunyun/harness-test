# 简易评审 评审 r1

- 需求：REQ-20261202-001
- 被评审交付件：simple-design
- 交付件哈希：5a7d2375ecc83d39ca02ef7b65cf57964378eda3cf83802d55ae3729cf15225f
- 必需评审人：req-quality-reviewer
- 状态：changes_requested
- 更新时间：2026-12-02T16:03:14.417Z

## 评审结论

| 评审人 | 结论 | 摘要 | 时间 |
|---|---|---|---|
| req-quality-reviewer | changes_requested | 设计整体完成度高：12 条澄清结论基本落实，C-10 已显式登记为经需求提出人授权的契约变更并给出 AGENTS.md/README/测试同步清单，范围外 11 条非空，FP/TP 共 10/31 点，NFR 6 类均有目标/测量/设计措施，可行性成立（既有零依赖基线、sessions_dir/records_dir/clock 可注入、离线测试资产）。但存在 5 项 major（qa.md 溯源缺失、FP-008 追踪错位、C-06 无参 /delete 未定义、REQ-005 的 AGENTS.md 同步无验收、A-07/A-10 缺推翻影响）与 1 项 minor（NFR 类别合并命名），SM-02、SM-05 不予通过；请修正后重新评审。feasibilityConfirmed=true，仅可行性成立，不代表批准。 | 2026-12-02T16:03:14.417Z |

## 评审依据（插件提供的材料摘要）

| 评审人 | 材料摘要 sha256 |
|---|---|
| req-quality-reviewer | e817f1be7fe09c471a9996cd66eed30a035780777c7e26fad271d9dc1e5159df |

## 检查清单证据

| 评审人 | 检查项 | 结果 | 证据 |
|---|---|---|---|
| req-quality-reviewer | SM-01 功能需求有唯一 REQ ID、描述、可判定的验收标准与优先级；范围外明确列出不做内容且非空 | pass | design-simple.md §2 功能需求表：REQ-001～REQ-005 均唯一，含描述、验收标准与优先级（均 P0）；§3 范围外 11 条（不做 GUI/非交互、跨平台、加密/多用户、导入导出/搜索、多进程强一致、/rename 等命令、records 字段/命名、第三方依赖、软删除、旧 records 迁移、模型配置），非空且与原始需求“多会话/持久化/切换”一致。 |
| req-quality-reviewer | SM-02 功能原型含入口与角色、操作步骤、输入/输出示例、错误与边界示例，验收可判定 | fail | design-simple.md §4.1 入口与角色（单用户/TTY/4 命令/--new-session/锁提示）；§4.2 操作步骤 1–8；§4.3 启动恢复、--new-session、/list、/switch 带参与无参、/delete、退出示例；§4.4 错误边界覆盖非法/重名别名、越界序号、取消、删当前/删最后、records 删除失败、损坏快照、指针悬空、落盘失败、多实例、超长历史。缺口：C-06 的“无参→编号列表+序号”只对 /switch 定义（§4.2 步骤 5），/delete 无参路径未定义，REQ-004 验收也只覆盖 /switch 无参，验收不可判定。 |
| req-quality-reviewer | SM-03 设计要点含 FP→TP、关键流程/状态（或说明无状态）、模块/文件/接口要点，足以直接编码 | pass | design-simple.md §5.1 FP-001～FP-010 对应 TP-001～TP-031；§5.2 会话生命周期、启动流程、切换四步、删除流程、持久化可写→降级状态、lockfile 关系；§5.3 session_store.py 的 SessionSnapshot/StoreOutcome/SessionStore 方法、commands/app/cli/config/lockfile/render/session 改动清单、record/errors/input_guard 不改、测试资产。接口与文件边界足够直接编码。 |
| req-quality-reviewer | SM-04 NFR ≥4 类，每类有目标值/测量方法/设计措施，不适用项给出理由 | pass | design-simple.md §6 NFR 表 6 类：性能/容量（/switch、/list ≤100ms，100 会话/500 轮，快照 ≤2MB，time.monotonic 5 次取中位数）、可用性/可靠性（强杀后完整 JSON、损坏 100% 不阻断，replace 失败+强杀钩子后 json.loads）、安全（0 处完整密钥，secret-scan+白名单）、兼容性（Windows/UTF-8/零依赖/records 断言，compileall+全量测试）、可维护性（≤300 行、依赖方向）、可测试性（dirs/clock 注入、覆盖率 ≥70%）；每类均有目标/测量/措施，无 N/A 项。类别名为合并式，见 format finding。 |
| req-quality-reviewer | SM-05 追踪矩阵覆盖 REQ→FP→TP，且与正文一致 | fail | design-simple.md §5.1 FP-008（/reset 立即落盘）对应 REQ-004；但 §2 REQ-004 仅 /new、/list、/switch、/delete 四命令，/reset 不在其中，REQ-002 验收明确含“/reset 后写快照”，§8 又将 FP-008 列入 REQ-002，且 REQ-004→FP-004～FP-008 把 FP-008 纳入，矩阵与正文/自身不一致，TP-026 归属错误。另 REQ-005 验收“§5.3 同步清单逐项完成”含 AGENTS.md §1/§5/§6，§8 REQ-005 的 TP-008、TP-024、TP-029～031 未覆盖该文档同步。 |
| req-quality-reviewer | SM-06 风险/假设已列出，范围冻结声明存在，可行性成立（评审确认） | pass | design-simple.md §7 A-01～A-10 与风险 1～5 均已列并给应对；§8 冻结声明明确冻结口径（C-01～C-12、4 命令、sessions/ 布局、10 键快照、.last-session、--new-session、records 零字段改动新增删除），后续变更走 req_change；可行性：基于既有零依赖基线，目录/时钟可注入，离线测试资产可构造。A-07/A-10 未写“若被推翻”影响，见 major finding。 |

## 评审意见

| ID | 级别 | 类别 | 位置 | 描述 | 建议 | 负责人 | 状态 | 闭环说明 |
|---|---|---|---|---|---|---|---|---|
| F-001 | major | traceability | 评审材料·归档状态（qa.md 未归档）/ design-simple.md §1.1 | design-simple.md §1.1 以“需求提出人 12 条答复 C-01～C-12”为评审依据，但材料中 qa.md 不存在（归档状态：未归档），仅有设计侧转述的“原样要点”；无法核对 12 条结论的原文、答复人与授权边界，追踪链不完整。 | 归档 qa.md（12 条问答原文、提问/答复时间与答复人），或在 §1.1 逐条标注可核查的记录来源；若 simple 模式的澄清记录就是 §1.1，请在文首明确该口径并由需求提出人确认。 | req-designer-p2 | open |  |
| F-002 | major | traceability | design-simple.md §5.1 FP→TP 简明表（FP-008 行）、§8 追踪 | FP-008（/reset 立即落盘）在 §5.1 的“对应REQ”标为 REQ-004，但 REQ-004 只定义 /new、/list、/switch、/delete 四命令，不含 /reset；REQ-002 验收明确包含“/reset 后写快照”，§8 又把 FP-008 列入 REQ-002，且 REQ-004→FP-004～FP-008 将其纳入，矩阵与正文不一致，TP-026 归属错误。 | 将 FP-008 的对应 REQ 改为 REQ-002，§8 中 REQ-004 的 FP 范围改为 FP-004～FP-007，REQ-002 的 TP 列表保留 TP-026；若确需双挂，明确标注主/次关系并保持 §5.1 与 §8 一致。 | req-designer-p2 | open |  |
| F-003 | major | ambiguity | design-simple.md §1.1 C-06、§4.2 步骤 5/7、§4.4、§2 REQ-004 验收 | C-06 要求“无参时打印编号列表让用户输入序号”，但 §4.2/§4.3/§4.4 只定义 /switch 无参路径；/delete 无参行为（打印列表、报用法错误还是直接二次确认）未定义，`_select_session()` 是否复用于 /delete 未说明。实现者需猜测，REQ-004 验收也只覆盖 /switch 无参。 | 在 §4.2/§4.4 明确 /delete 无参路径（复用 `_select_session()` 打印编号列表→输入序号→二次确认），同步 REQ-004 验收与 TP（如 TP-021/TP-022 增补），并明确 /list 带多余参数、/new 多参数的用法错误口径。 | req-designer-p2 | open |  |
| F-004 | major | testability | design-simple.md §5.3 契约变更清单①、§8 REQ-005、§2 REQ-005 验收 | REQ-005 验收要求“§5.3 同步清单逐项完成”，清单①包含 AGENTS.md §1/§5/§6；但 §8 REQ-005 的 TP-008、TP-024、TP-029～031 均未覆盖 AGENTS.md 同步，测试资产也未列出文档检查项。该验收条款无判定方法，开发完成后无法证明完成。 | 新增可核查验收项（自动化文档断言或明确的手工检查单，如 TP-032 核对 AGENTS.md §1/§5/§6 与 README 的关键句），并在 §8 REQ-005 行补入该 TP 及检查方式。 | req-designer-p2 | open |  |
| F-005 | major | completeness | design-simple.md §7 A-07、A-10 | §1.1 承诺 10 条假设“逐条列入 §7 并给出被推翻时的影响”，但 A-07（命令错误）与 A-10（验收与平台）没有“若被推翻”的影响说明，与其余 8 条不一致；A-07/A-10 属实质内容缺失，按 major 提出。 | 补 A-07/A-10 的推翻影响（如命令错误改非零退出码需新增错误类目与测试；跨平台或非 TTY 需重做路径与终端检测），或将 A-10 改为基线声明而非假设。 | req-designer-p2 | open |  |
| F-006 | minor | format | design-simple.md §6 NFR 表 | 类别名“性能/容量”“可用性/可靠性”为合并式，不是标准单类名；与自评“6 类标准类别”不完全一致，类别统计口径不清。每类均有目标/测量/措施，覆盖本身满足 ≥4 类；此属表达/格式问题。 | 拆为标准单类名（性能、容量、可用性、可靠性，或采用性能效率/可靠性），分别给目标、测量方法与设计措施；若坚持合并，请在表头说明合并口径。 | req-designer-p2 | open |  |
