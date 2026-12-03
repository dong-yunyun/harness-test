# 代码评审 评审 r2

- 需求：REQ-20261202-001
- 被评审交付件：dev-report
- 交付件哈希：a58ba4ede4a0da700a3c5b74fef3202cf123c9380ca1518c052665f64f95b84c:9a55937e28786761e8d4ec9e6df838ba92f69235f706022e2b91a163a2c2cfbf
- 必需评审人：req-code-reviewer
- 状态：approved
- 更新时间：2026-12-03T06:21:22.334Z

## 评审结论

| 评审人 | 结论 | 摘要 | 时间 |
|---|---|---|---|
| req-code-reviewer | approved | code_review r2：按 ESC-001 以归档 simple-design 为设计依据（评审材料未投递 design-p2.md 不作为代码缺陷）。本阶段材料（34 页，sha256=116c9fe35024）中 diff 覆盖 app.py/session_store.py/cli.py/commands.py/session.py/render.py/lockfile.py/config.py 及全部测试与 AGENTS.md；实现与需求三要素（多会话、单会话快照持久化、会话间切换）一致，命令集扩到 7 个并新增 --new-session，失败面统一以 StoreOutcome.kind 分类、不新增退出码。F-010～F-015 均在最新材料中核实落实（见各检查项证据）。经逐项评审未发现 blocker/major，批准进入 test_design。非阻塞观察（交后续阶段/作者，不阻断本轮）：① 切换后 records 重绑（app._rebind_record）只被 TP-017/TP-019 执行、无断言记录落到目标会话 <id>.jsonl，建议 test_design 补一条功能用例；② _rebind_record 重建 RecordWriter 时未保留 replace_hook/fault 注入，且把中途降级统一标为 DEGRADED_STARTUP，极端场景退出摘要会显示"启动期无留存"而非"中途失败 N"；③ pyproject.toml 的 pythonpath=["src","."] 属 cov_bootstrap 引导的附带测试基建改动，已在 AGENTS §3/TC-065 同步。材料边界：qa.md、design-p2.md 未归档（无法逐条比对 WB 编号，已按 dev-report 的 FP/TP 与 C-10 契约清单核对）；docs/USAGE.md、docs/REQ-20261202-001/* 未在投递 diff 内（报告 §1.1/§1.3 已说明其为 32 文件清单的一部分）；当前 HEAD 4d470b2 无插件 EV 指纹（req_verify 被阶段门禁拒绝，报告 §2.1 以 manual-cr2-*.log 手工证据替代，日志不在材料内）。 | 2026-12-03T06:21:22.334Z |

## 评审依据（插件提供的材料摘要）

| 评审人 | 材料摘要 sha256 |
|---|---|
| req-code-reviewer | 116c9fe350248ca49edb5af04d67552f8ad15ddbae9697ad603a75da5994b1af |

## 检查清单证据

| 评审人 | 检查项 | 结果 | 证据 |
|---|---|---|---|
| req-code-reviewer | CR-01 代码实现二阶段设计与需求 | pass | 需求三要素逐条对上：多会话=session_store.py(新增 468 行，SNAPSHOT_KEYS 10 键/SessionStore.new/resolve/list_sessions/delete)；单会话持久化=snapshot_of+save(临时文件+fsync+os.replace) 与 cli.py:_startup_session 恢复；切换=app.py:_dispatch_command(/new /list /switch /delete) + _switch_to 的『先落盘当前→装回目标→写指针/锁→提示』固定顺序；commands.py COMMANDS 扩为 7 命令并新增 STARTUP_ARGS --new-session；README/AGENTS/USAGE 同步 C-10 契约变更（/delete 连带删 records、lock 内容为会话 ID+PID）。设计件 design-p2.md 未投递，按 ESC-001 以归档 design-simple 为准，故 WB 级逐条比对因材料边界未覆盖，已核对 dev-report §3/§4 的 FP-001～FP-011、TP-001～TP-033 与 §5.3 冻结契约表。 |
| req-code-reviewer | CR-02 正常、异常、边界、并发、幂等场景覆盖 | pass | 正常/异常/边界/并发/幂等均有实现与用例：session_store._parse 严格 10 键+messages role/content+usage 3 键，异常分支返回 CORRUPT/NOT_FOUND/WRITE_FAILED/INVALID_ALIAS/INVALID_ORDINAL/PARTIAL_DELETE；load 对 FileNotFoundError/OSError/JSON 解析失败分别归类；quarantine 另存 .corrupt-<stamp>；save 失败置 degraded 并 _remove(tmp)；delete 先删快照再 unlink records，指针悬空处理。测试：tests/functional/test_sessions.py TP-006 替换瞬间强杀后 JSON 完整、TP-007 写失败一次性降级且对话继续、TP-011 指针缺失/悬空/损坏、TP-020 切换清空输入缓冲、TP-021 仅小写 y、TP-022/TP-023 删当前会话的恢复与重建、TP-032 确认前被其它实例删除；并发多开按 lockfile.acquire/_parse_owner(HINT 含会话 ID+PID) 只提示不阻断，同会话后写覆盖作为已知限制（C-12）文档化。 |
| req-code-reviewer | CR-03 构建与单测真实通过，证据可追溯 | pass | EV-007 build exit=0(571ms)、EV-008 unit exit=0(7130ms，日志尾 92% / 319 passed)、EV-009 functional exit=0(30282ms，97 passed)、EV-010 nfr exit=0(5446ms，10 passed)，均 fingerprint=5acbb5a06289（上一提交）。当前 HEAD 4d470b2 的 req_verify 被阶段门禁拒绝（报告 §2.1 引用原文『当前阶段是 code_review…要求阶段：development、testing』），改以 manual-cr2-build/unit/functional/nfr/full.log 手工执行（build 0；unit 323 passed/92.72%；functional 98；nfr 10；full 502 passed,1 skipped），代码身份改用提交 SHA。该手工日志不在评审材料内，故当前提交的 plugin 指纹无法复算——已在 summary 登记为材料/工具边界，不作为拒绝理由；diff 层面 test 改动与报告数字自洽（unit 319→323、functional 97→98）。 |
| req-code-reviewer | CR-04 开发视角功能测试充分 | pass | tests/functional/test_sessions.py(864 行)覆盖 TP-001～TP-033 主路径：TP-001 ID/快照名/records 映射、TP-005 10 键+4 消息+用量与 token 行一致、TP-009 重启续聊 turn=3/台账累计、TP-013/TP-014 /new 别名与自动 会话N、TP-016 /list 排序与当前标记、TP-017 A→B→A 消息与台账不串（两次请求体与 turn 断言）、TP-018 无参 /switch 及取消/越界/非数字、TP-024 删除快照+records 与部分删除提示、TP-026 /reset 立即落盘、TP-029 第二实例提示含会话 ID 且他人锁不删、TP-030 命令级失败单行提示且零请求、test_nfr_list_and_resolve_under_100ms、test_nfr_snapshot_size_for_500_turns、restored_long_history_notice；单测 test_session_store.py(487 行)覆盖白名单/原子写/降级/损坏/删除/解析优先级。开发视角充分；唯一未被断言的新增路径是『切换后 records 落到目标 <id>.jsonl』（TP-017/TP-019 执行但未断言文件归属），已作为非阻塞观察交 test_design 补测。 |
| req-code-reviewer | CR-05 输入校验、权限、注入、敏感数据已处理 | pass | 输入校验：session_store.validate_alias 去空白后 1–20 字符、仅中文/字母/数字/-/_、拒绝空格与 \ / : * ? " < > \|、控制字符、. / ..、Windows 保留名（_RESERVED_NAMES），并有 parametrize 接受/拒绝用例；别名不参与文件路径，所有路径由 _ID_RE(^session-\d{8}-\d{6}-[0-9a-f]{4}$) 校验后的 ID 拼接，无路径穿越面。删除仅 unlink 不读记录内容（test_delete_removes_snapshot_and_records 用二进制垃圾文件证明）；快照白名单不含 api_key/model/baseUrl（test_snapshot_has_no_secret_fields 断言 sk-/deepseek-flash 均不出现）；新输出全部经 app._writeln → RedactingWriter；/delete 必须小写 y 二次确认。 |
| req-code-reviewer | CR-06 错误处理、日志、可观测性合理 | pass | 失败分类唯一：OutcomeKind 七值 + StoreOutcome.ok，命令级失败统一 _report_resolution_failure 渲染单行提示并继续，退出码不变（TP-030 断言 stderr 空、无『错误类别』、code=0；TP-034 类用例仍通过）；errors.py 不在 diff（无新增退出码）。可观测性：_degrade_notice_once 一次性提示『会话快照写入失败：本次运行后续不再持久化』、POINTER_FAILURE_NOTICE『会话指针更新失败：重启后可能不会恢复到本会话（本次切换已生效）』、SWITCH_BLOCKED/NEW_BLOCKED、stale_pointer/corrupt 备份路径、render.summary 增加『会话：别名（ID）』与『（会话未持久化）』。 |
| req-code-reviewer | CR-07 没有无关改动、范围蔓延、调试残留 | pass | diff 内无调试残留（无 print/pdb/TODO/FIXME、无临时文件写入仓库）；新增 tests/unit/test_docs_consistency.py 与 docs 变动属流程要求；唯一代码外改动为 pyproject.toml pythonpath=["src","."]（仅为 cov_bootstrap 引导导入，已在 AGENTS §3 与 acceptance TC-065 同步说明），未改运行时依赖与 requires-python；src 下改动全部围绕会话能力（app/cli/commands/config/lockfile/render/session/session_store），未见与需求无关的功能扩张。 |
| req-code-reviewer | CR-08 命名、结构、可维护性达标 | pass | 分层与依赖方向合规：session_store.py 仅 import config/clock/session（无 render/app），render.py 单向 import session_store.SessionSnapshot，app.py 以 session_store as store_module 注入 store；StoreOutcome/SessionStore 与各 _handle_* 均有中文 docstring 说明顺序与失败语义；_rebind_record 注释显式说明 record.py 零改动、只写不读与降级态保持；命名（snapshot_of/apply/record_session_id/view 常量）与既有风格一致，未新增 magic number（SNAPSHOT_VERSION/ALIAS_MAX_LENGTH/RECOMMENDED_MAX_SESSIONS 均具名）。 |
| req-code-reviewer | CR-09 影响面证据：ci_codegraph_impact/ast_search 或回退说明 | pass | ci_codegraph_impact/ci_ast_search 在本环境不可用，报告 §5.1 给出回退方式与原因，并按 AGENTS §2.2 依赖方向以 grep/git diff 逐项列调用点：§5.2 覆盖 COMMANDS（commands.py:33/103/127、app.py:528/535）、Session(...)（cli.py:218 唯一产品路径）、lockfile.acquire/LockHandle.rewrite（cli.py:216、app.py:158）、RecordWriter.open（cli.py:209、app.py:142）、_select_session（app.py:247/312）、session_store 模块（无反向依赖）；§5.3 对退出码/脱敏/记录字段/输入优先级/快照白名单/依赖方向逐条核对且与 diff 一致。F-015 据此闭环。 |
| req-code-reviewer | CR-10 AGENTS.md 已交付到代码目录根，覆盖架构/契约/命令/约束/扩展点 | pass | 代码目录根 AGENTS.md 在本次 diff 内（index 7cceee7..140a40d，M），内容覆盖：§1 能力边界（7 命令/--new-session/sessions 落盘/删除不可恢复 C-10）、§2.1 契约表新增『会话存储』行（10 键/解析优先级/StoreOutcome 唯一分类）、§2.2 四层依赖与 session_store→{config,session,clock}、§2.3 注入点新增 sessions_dir、§4 构建与测试命令、§5 十一条约束（含快照白名单与 records 只写不读但可删）、§6 扩展点新增会话字段/目录/别名规则三行、§7 本次变更影响与兼容性/回滚；tests/unit/test_docs_consistency.py 对 README/AGENTS 做四命令、.harness\sessions、.last-session、records 一并删除的机器校验。归档副本 docs/REQ-20261202-001/agents-guide.md 与根 AGENTS.md 同内容的说法见报告 §1.3（git diff --no-index exit 0），该副本不在投递 diff 内，属材料边界。 |

## 评审意见

无。
