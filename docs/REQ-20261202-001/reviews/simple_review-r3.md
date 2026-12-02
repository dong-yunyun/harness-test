# 简易评审 评审 r3

- 需求：REQ-20261202-001
- 被评审交付件：simple-design
- 交付件哈希：330e3edf24b9c7f9ac8c252018f3f88e45626f57026bac4c82234b2d824faed5
- 必需评审人：req-quality-reviewer
- 状态：approved
- 更新时间：2026-12-02T16:18:59.134Z

## 评审结论

| 评审人 | 结论 | 摘要 | 时间 |
|---|---|---|---|
| req-quality-reviewer | approved | 第 3 轮简易评审通过（材料 sha256=6df98b189f32，4/4 页、design-simple.md sha256=330e3edf24b9c7f9 已被完整评审）。SM-01～SM-06 全部 pass，未发现 blocker/major，也未发现影响可判定性的新缺口；上轮 F-007 与 F-008 已真正闭环：F-007 的 `/delete` 确认词在 §2 REQ-004、C-07、§4.2 步骤 8、§4.3 示例、§4.4（三条）、§5.1 FP-007/TP-021、TP-032、§5.3 `delete_confirm_prompt`/`_select_session` 共 9 处均为「仅小写 y（区分大小写），Y/是/yes/空回车/其它输入一律取消」，全文一处口径；F-008 的 records 前缀定义在 §5.3 首项自洽（ID=session-<stamp>-<hex4> 含字面量前缀 → 写 records 剥离前缀→文件名=session-+余项+.jsonl=id+.jsonl，行 session 字段=去前缀），与 §4.1「<id>.json↔<id>.jsonl」、§5.3 delete 的 unlink 路径一致。可行性成立：零第三方依赖的 stdlib 实现（tmp+fsync+os.replace 原子替换、目录/时钟/记录目录全部可注入、run_cli 注入 sessions_dir 隔离真实 ~/.harness），§5.3 已给出 C-10 契约变更的逐文件同步清单与回归基线（unit 219/functional 48/nfr 10），编码可直接落地。残余风险（均不阻塞、不改变验收语义）：① qa.md 未归档，12 问 12 答原文内嵌于 §1.1.0 作为可核查来源，属简易模式下的合理处置；② §4.3 `/list` 示例两行时间戳基准不一致（工作 2026-12-02T15:20:31Z 与 生活 23:01:02Z 一个似 UTC、一个似本地带 Z），但排序规则已由 §5.3 last_used_at 降序唯一确定，TP-016 断言排序，显示时区仅属呈现细节；③ §5.1 把 TP-013～015 只挂 FP-004（REQ-004），§8 追踪行又把 FP-004 同时归到 REQ-001，属追溯表述重叠，TP-001～033 覆盖完整、无孤儿 REQ/TP。另 C-10（/delete 连带删除 records）与 AGENTS.md 冻结口径的冲突已作为需求提出人授权的契约变更在 §1.1.0 R2、C-10、§5.3 清单与 REQ-005 中显式登记，属本需求初始范围而非冻结后变更，故无需 req_change。 | 2026-12-02T16:18:59.134Z |

## 评审依据（插件提供的材料摘要）

| 评审人 | 材料摘要 sha256 |
|---|---|
| req-quality-reviewer | 6df98b189f32a6c9b79c535e5753bd3f093852183eaace0647b4e8edbbe362b0 |

## 检查清单证据

| 评审人 | 检查项 | 结果 | 证据 |
|---|---|---|---|
| req-quality-reviewer | SM-01 功能需求有唯一 REQ ID、描述、可判定的验收标准与优先级；范围外明确列出不做内容且非空 | pass | design-simple.md §2 功能需求表：REQ-001～REQ-005 五个唯一 ID，逐条含描述、验收标准、优先级（全 P0）；验收可判定，如 REQ-003「重启第 3 轮请求含前 2 轮、turn= 连续、累计用量一致；三种异常均新建并提示、原文件保留、退出码 0」、REQ-004「仅小写 y（区分大小写）确认删除，Y/是/yes/空回车及其它任何输入一律取消」。§3 范围外 11 条非空且具体（不做 GUI/管道、不做跨平台、不做加密与多用户、不做导入导出与内容搜索、不做多进程强一致、不加 /rename-/session-/close-/clear、不改 records 字段与命名、不引第三方依赖、不做软删除、不做旧 records 迁移、不改模型地址配置）。 |
| req-quality-reviewer | SM-02 功能原型含入口与角色、操作步骤、输入/输出示例、错误与边界示例，验收可判定 | pass | §4.1 入口与角色（本机单用户 TTY 中文；harness.cmd 后 4 条命令 + --new-session；并发角色 lockfile 仅提示含会话 ID；数据角色 sessions/<id>.json ↔ records/<id>.jsonl）。§4.2 操作步骤 1～9（启动恢复/--new-session、/new、对话、/list、/switch 带参与无参、/reset、/delete 带参、/delete 无参「打印列表→输入序号或 ID→回显目标与轮次→仅小写 y 确认，Y/是/yes/空回车一律取消」、/exit 摘要含退出码 0）。§4.3 输入/输出示例覆盖三类启动块与 /list、/switch、无参 /delete 全流程、退出摘要。§4.4 错误与边界 14 条（非法别名、别名重名按 lastUsedAt→updatedAt→ID 解析、/switch 越界与非数字、无参回车取消、/delete 越界/非数字/y 以外输入、确认前被并发删除、records 删除失败部分成功、快照损坏 .corrupt-<stamp>、指针悬空、切换前落盘失败拒绝切换、双实例提示、恢复历史 ≥32000 字符）。 |
| req-quality-reviewer | SM-03 设计要点含 FP→TP、关键流程/状态（或说明无状态）、模块/文件/接口要点，足以直接编码 | pass | §5.1 FP-001～FP-011 逐项给出 TP-001～TP-033 与对应 REQ（如 FP-007 覆盖 TP-021～025、TP-032）。§5.2 给出会话生命周期四态（新建→当前→非当前→已删除终态）、启动流程、切换流程固定四步（①先落盘失败即终止②再加载③更新指针/锁④重算 Session/UsageLedger 并清输入缓冲与流式降级标记）、删除流程、持久化状态机（可写→降级）。§5.3 给出 MOD-016 session_store.py 的类/函数签名（SessionSnapshot 10 字段、StoreOutcome kind ∈ {ok,not_found,invalid_alias,invalid_ordinal,corrupt,write_failed,partial_delete}、new/list_sessions/resolve(load)/save(<id>.json.<pid>.tmp+fsync+os.replace)/delete/current/set_current/quarantine、validate_alias 纯函数）、10 键快照白名单与序列化参数、records 前缀剥离规则，以及 commands/app/cli/config/lockfile/render/session 的逐文件改动点与「不改 record/errors/input_guard/llm_client」清单；足以直接编码。 |
| req-quality-reviewer | SM-04 NFR ≥4 类，每类有目标值/测量方法/设计措施，不适用项给出理由 | pass | §6 六类（性能/容量、可用性/可靠性、安全、兼容性、可维护性、可测试性），每类均含目标值+测量方法+设计措施：性能 /switch、/list ≤100ms（100 会话、单会话 ≤500 轮）、快照 ≤2MB、会话数 ≤100 超限仅提示，测量用 time.monotonic() 5 次中位数与 500 轮/100 会话构造；可靠性三种异常形态 100% 可启动、强杀后 json.loads 可解析、写失败不中断且退出码 0；安全 0 处完整密钥、快照 10 键白名单、输出统一经 RedactingWriter；兼容性 文件名纯 ASCII、UTF-8 无 BOM、newline="\n"、requires-python>=3.11 不变、records 字段与 session 值一致；可维护性 session_store.py ≤300 行、依赖方向不反；可测试性目录/时钟可注入、覆盖率 ≥70%、test_docs_consistency 离线可跑。类别名严格取自插件标准 NFR 目录并已说明命名约束。 |
| req-quality-reviewer | SM-05 追踪矩阵覆盖 REQ→FP→TP，且与正文一致 | pass | §8 追踪：REQ-001→FP-001、FP-004→TP-001～004、TP-013～015；REQ-002→FP-002、FP-008→TP-005～008、TP-026；REQ-003→FP-003、FP-009→TP-009～012、TP-027、TP-028；REQ-004→FP-004～FP-007→TP-013～025、TP-032；REQ-005→FP-010、FP-011→TP-029～031、TP-033。与 §5.1 表核对：FP-001=TP001-004、FP-002=TP005-008、FP-003=TP009-012、FP-004=TP013-015、FP-005=TP016、FP-006=TP017-020、FP-007=TP021-025+032、FP-008=TP026、FP-009=TP027-028、FP-010=TP029-031、FP-011=TP033，TP 编号 001～033 连续无缺口、无孤儿 REQ/TP，5 个 REQ 均被覆盖。 |
| req-quality-reviewer | SM-06 风险/假设已列出，范围冻结声明存在，可行性成立（评审确认） | pass | §7 假设 A-01～A-10（别名合法性、快照 10 键、写入时机、--new-session、切换细节、轮号与台账、命令错误、规模、隐私、验收与平台）均给出被推翻时的具体影响面；风险 1～5（多实例 last-write-wins、连带删 records 不可恢复、磁盘满/断电、别名重名切错、契约变更面大）均有应对。§8 冻结声明存在：冻结口径＝C-01～C-12 + 4 命令与用法 + sessions/ 布局与 10 键快照 + .last-session 恢复策略 + --new-session + records 零字段改动并新增删除能力，后续变更走 req_change。可行性经评审确认：§5.3 方案为纯 stdlib（tmp+fsync+os.replace、无第三方依赖），目录/时钟/记录目录可注入、run_cli 增 sessions_dir 隔离真实 ~/.harness，C-10 契约变更已列逐文件同步清单与测试资产（test_session_store/test_docs_consistency/test_sessions + 既有用例修订）及回归基线（unit 219/functional 48/nfr 10），编码可直接落地。 |

## 评审意见

无。
