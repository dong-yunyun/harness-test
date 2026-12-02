# 代码评审 评审 r1

- 需求：REQ-20261202-001
- 被评审交付件：dev-report
- 交付件哈希：06bd58df5b757eccf8eaad348ed2989e15351adb71a3524c908be8c878332eff:5acbb5a06289fff95667984c90cd291b79a3d56b9ea0101e878e3fc45bc247ee
- 必需评审人：req-code-reviewer
- 状态：changes_requested
- 更新时间：2026-12-02T16:59:30.534Z

## 评审结论

| 评审人 | 结论 | 摘要 | 时间 |
|---|---|---|---|
| req-code-reviewer | changes_requested | 代码主体实现与开发报告自述基本一致：session_store 的 10 键白名单、原子写+fsync+os.replace、损坏隔离、仅小写 y 删除、切换先落盘且落盘失败拒绝、命令失败单行提示不新增退出码，均能在 diff 中找到对应实现并有对应测试；EV-007~010 退出码 0 且 fingerprint 一致。但不批准，主要因为两条硬性材料问题：① 简易模式的实现依据（simple-design.md，hash 5a7d2375ecc8）没有进入评审材料，评审输入按 design-p2.md 取件并报告「不存在」，导致 dev-report 引用的 §4.4/§5.1(FP-001~011)/§5.2/§5.3 无法逐条核对，CR-01 证据不足；② diff 只覆盖 26 个文件，而 dev-report §5 声称 29 个（5 新增/24 修改），docs/USAGE.md、.gitignore、docs/REQ-20261202-001/agents-guide.md 未在 diff 中，文档同步与 .gitignore 口径无法核验。另有 5 条实质问题按 major 提交：数字别名被序号解析遮蔽且 resolve docstring 与实现相反、apply 触碰 ledger._deltas、/new 先落盘再校验别名、TP-019 名不副实、CR-09 影响面证据缺失。 | 2026-12-02T16:59:30.533Z |

## 评审依据（插件提供的材料摘要）

| 评审人 | 材料摘要 sha256 |
|---|---|
| req-code-reviewer | 70097c7d64b8a8dbe6a5004cfe31945fec68634d2700919d607a55d2045b8ebe |

## 检查清单证据

| 评审人 | 检查项 | 结果 | 证据 |
|---|---|---|---|
| req-code-reviewer | CR-01 代码实现二阶段设计与需求 | fail | 评审输入第 1 页『二阶段设计（实现依据）（design-p2.md）：（该来源不存在）』；归档状态 design-p2.md 未归档；req_status 显示设计件为 .requirements/REQ-20261202-001/design-simple.md(5a7d2375ecc8)，但材料未含其正文。dev-report 反复引用『设计 §4.4/§5.1 FP-001~011/§5.2 降级后不再写/§5.3 契约变更清单/C-10、C-11、A-01、A-08』，这些原文均不可见，无法逐条比对实现与测试，也无法确认 diff 是否夹带范围外行为。 |
| req-code-reviewer | CR-02 正常、异常、边界、并发、幂等场景覆盖 | pass | tests/functional/test_sessions.py：test_tp006（store_module.os.replace 第 2 次替换抛 Killed 后目标快照仍可完整解析）、test_tp007（sessions_dir 指向普通文件→写失败一次性提示、退出码 0、records 不受影响）、test_tp024_partial_delete_when_records_locked（记录路径被目录占用→PARTIAL_DELETE 提示）、test_tp032_target_deleted_before_confirm（确认前被并发删除→不误删并刷新列表）、test_tp011_corrupt_snapshot_quarantined_and_new_session（`.corrupt-<stamp>` 保留原文）；app.py `_switch_to` 中 `if not _persist(...): SWITCH_BLOCKED_NOTICE; return False` 对应『先落盘后加载』。 |
| req-code-reviewer | CR-03 构建与单测真实通过，证据可追溯 | pass | EV-007 build exit=0 571ms；EV-008 unit exit=0 7130ms（覆盖率表 app.py 83%/cli.py 85%，命令含 --cov-fail-under=70）；EV-009 functional exit=0，日志『97 passed in 29.44s』；EV-010 nfr exit=0，『10 passed in 4.62s』；EV-007~010 fingerprint 均为 5acbb5a06289fff9…247ee，与 dev-report §5『代码未再变化』一致。EV-003/004 exit=1 fingerprint=a8076b2a75f7 为基线环境问题，dev-report §2 已说明且随后 EV-005/006 exit=0。 |
| req-code-reviewer | CR-04 开发视角功能测试充分 | pass | tests/functional/test_sessions.py 793 行覆盖 TP-001~TP-033 与 §4.4/NFR：100 会话 list+resolve 中位数 <100ms、500 轮快照 <2MB、恢复历史 32001/32000 字符提示、会话数 101 只提示；tests/unit/test_session_store.py 覆盖白名单/损坏变体/删除不读记录。仅 TP-019 命名与断言不符（见 findings）。 |
| req-code-reviewer | CR-05 输入校验、权限、注入、敏感数据已处理 | pass | session_store.py：`_ID_RE` 先校验再拼路径（load/current/resolve），`.last-session` 非法值返回 None，避免路径穿越；别名只做字符集校验、从不作文件名；`_payload` 固定 10 键、无 model/baseUrl/apiKey，test_snapshot_has_no_secret_fields 断言无 'sk-' 与 'deepseek-flash'；validate_alias 拒绝控制字符/`.`/`..`/Windows 保留名。diff 内无 subprocess/os.system/eval/exec，pyproject 运行期 dependencies 未变（仅 pytest pythonpath 增 '.'）。 |
| req-code-reviewer | CR-06 错误处理、日志、可观测性合理 | pass | StoreOutcome.kind 七值（OK/NOT_FOUND/INVALID_ALIAS/INVALID_ORDINAL/CORRUPT/WRITE_FAILED/PARTIAL_DELETE）是唯一失败分类，未新增退出码；app.py `_degrade_notice_once` + `snapshot_notice_shown` 保证降级提示一次；`_report_resolution_failure` 逐类渲染单行提示；test_tp030 断言 stderr==''、stdout 无『错误类别』、exit 0、transport.calls==[]；`_finish` 用 try/except 包 record.finalize 不改变退出码。 |
| req-code-reviewer | CR-07 没有无关改动、范围蔓延、调试残留 | fail | diff 改动文件清单为 26 个，而 dev-report §5 写『git diff --name-status 2c42736..HEAD = 29 个文件（5 新增、24 修改）』；docs/USAGE.md（dev-report §1 称已同步命令/规则/快照/FAQ）、.gitignore（AGENTS §3 称改为忽略 docs/* 保留 docs/REQ-*/、docs/USAGE.md）、docs/REQ-20261202-001/agents-guide.md 均不在 diff 内，无法确认这些文件没有无关改动或调试残留。 |
| req-code-reviewer | CR-08 命名、结构、可维护性达标 | pass | session_store.py 为 MOD-016 单职责且只 import config/clock/session（与 AGENTS §2.2『session_store 不 import render』一致）；render.py 新增文案集中、app.py 只做分发与时机；diff 内无 print 调试残留、无 ANSI 颜色、无新增第三方依赖。两处可维护性瑕疵已单列 findings（resolve 文档/实现顺序、ledger._deltas 私有访问）。 |
| req-code-reviewer | CR-09 影响面证据：ci_codegraph_impact/ast_search 或回退说明 | fail | 材料内没有任何 ci_codegraph_impact / ast_search 结果，也没有『影响面分析不可用』的回退说明；dev-report §5 只有 git diff --name-status 的文件计数与自述回归点，不能替代影响面证据。 |
| req-code-reviewer | CR-10 AGENTS.md 已交付到代码目录根，覆盖架构/契约/命令/约束/扩展点 | pass | AGENTS.md diff：§1 改为『七个控制命令』并写明『/delete 会连同 records 一并删除（不可恢复）』；§2.1 新增『会话存储 \| session_store.py \| 快照 10 键白名单…不新增退出码』；§2.3 增 `cli.main(sessions_dir=)`；§2.4 给出启动/切换固定顺序；§3 目录含 session_store.py 与 `%USERPROFILE%\.harness\sessions\`、`.last-session`；§5.7/5.8 记录可删但不读、10 键白名单；§6 扩展点三列更新；§7 本次变更影响。tests/unit/test_docs_consistency.py 对 README.md 与 AGENTS.md 断言四命令、`.harness\sessions`/.last-session、『records 一并删除』『不可恢复』、--new-session。 |

## 评审意见

| ID | 级别 | 类别 | 位置 | 描述 | 建议 | 负责人 | 状态 | 闭环说明 |
|---|---|---|---|---|---|---|---|---|
| F-009 | major | completeness | 评审输入『二阶段设计（实现依据）』/ 归档状态 docs/REQ-20261202-001/ | 本需求是简易模式，设计依据应是 .requirements/REQ-20261202-001/design-simple.md（req_status 显示 hash 5a7d2375ecc8），但评审输入按 design-p2.md 取件并报告该来源不存在，归档状态也只有 design-p2.md『未归档』。dev-report 引用的 §4.4、§5.1（FP-001~FP-011/TP-001~TP-033）、§5.2、§5.3 契约变更清单、C-10/C-11/A-01/A-08 全部无法核对，CR-01『实现设计』在本轮评审中没有可验证依据。 | 请主控把 simple-design.md 纳入评审材料（或明确简易模式下 design-p2 的等价件并归档到 docs/REQ-20261202-001/），至少提供 FP/TP 清单与接口/异常/契约变更章节原文；材料补齐后重新取材料评审。作者可在 dev-report 中补一份『FP/TP → 实现位置 → 测试用例』对照表，减少对设计原文的依赖。 | req-developer | open |  |
| F-010 | major | completeness | diff 改动文件清单（26 个）/ dev-report §1 文档清单、§5 文件规模 | dev-report §5 声称 base..HEAD 为 29 个文件（5 新增、24 修改），但本轮 diff 只覆盖 26 个：docs/USAGE.md、.gitignore、docs/REQ-20261202-001/agents-guide.md 未出现在 diff 中。其中 USAGE.md 被声称为命令/规则/快照/FAQ 同步，.gitignore 被 AGENTS §3 声称改为『忽略 docs/*，保留 docs/REQ-*/、docs/USAGE.md』——这两处都直接关系文档一致性与归档可靠性，却无法核验。 | 请补齐这三个文件的 diff（尤其 .gitignore 与 docs/USAGE.md），并在 dev-report 中把『改动文件数』与 git diff --name-status 的实际输出对齐；若 agents-guide.md 属流程生成件，明确标注为流程落库、不计入代码改动。 | req-developer | open |  |
| F-011 | major | maintainability | src/chat_harness/session_store.py::resolve / validate_alias | resolve 的 docstring 写『ID → 别名（最近使用）→ 序号』，实现却是 `_ID_RE` → `text.isdigit()` 走序号 → 别名，顺序与文档相反；同时 validate_alias 允许纯数字别名（字母数字均放行），于是 `/new 2` 能创建别名『2』，而 `/switch 2`、`/delete 2` 会被序号分支截走，可能指向另一个会话；因为删除还有二次确认回显 ID 才未造成事故，但行为与文档/直觉不一致。 | 二选一并写进 README/AGENTS：① validate_alias 拒绝纯数字别名（给明确原因），resolve 顺序与 docstring 统一；② 保留纯数字别名，则先按别名精确匹配、无匹配再按序号，并把 docstring 改成实现真实顺序，同时在 /list 中对数字别名给出提示。 | req-developer | open |  |
| F-012 | major | maintainability | src/chat_harness/session_store.py::apply | `apply()` 直接执行 `ledger._deltas.clear()`，跨模块访问 UsageLedger 的私有属性；注释已说明『逐轮增量不跨进程保存』，但接口层面没有公开的清理入口，后续改 UsageLedger 内部结构会静默破坏恢复逻辑。 | 在 session.py 的 UsageLedger 上新增公开方法（如 `reset_deltas()` 或 `restore_totals(in_total, out_total, unavailable_turns)`），由 session_store 调用；test_save_and_load_roundtrip 已断言 `restored_ledger.deltas == ()`，可继续守护。 | req-developer | open |  |
| F-013 | major | reliability | src/chat_harness/app.py::_handle_new | _handle_new 先 `_persist()` 落盘当前会话，再 `deps.store.new(arg)` 才校验别名。于是非法别名（如 `/new 有 空格`）也会把当前会话快照重写一次、刷新 updatedAt/lastUsedAt，改变 /list 的『最近使用』排序；若此时落盘已坏，`/new <非法别名>` 先报『当前会话无法持久化，已取消新建』而不是别名错误。dev-report 的『非法/超长别名拒绝且状态不变』与快照时间戳被刷新的实际行为不完全一致。 | 在 `_handle_new` 入口先对非空 arg 做 `store_module.validate_alias` 前置校验并直接返回，再执行 `_persist()` 与 `store.new()`；或让 new() 接受已校验结果，避免无效写入与排序抖动。 | req-developer | open |  |
| F-014 | major | testability | tests/functional/test_sessions.py::test_tp019_switch_persists_current_first | 用例名为『切换前先落盘当前会话』，但只跑 `once(tmp_path, ["第一问", "/new 工作", "/exit"])` 并断言 会话1 快照含 1 轮——实际验证的是 `/new` 前落盘，没有触发 `/switch`。`/switch` 正常路径『先落盘后加载』只在 test_app_switch_blocked_when_persist_fails 的失败分支被覆盖，成功分支的落盘时序无直接断言。 | 补一条针对 /switch 的时序断言：把 store.save 包一层记录调用顺序（或让会话处于未落盘状态，例如直接改 deps.session.messages 后切走再切回），断言切换前 save 被调用且目标快照是切换后从磁盘读到的；或把现有用例改名为 test_tp019_new_persists_current_first 并另补 switch 版本。 | req-developer | open |  |
| F-015 | major | traceability | dev-report.md §5『代码指纹/文件规模』/ 材料『验证证据』 | 验收检查项要求影响面证据为 ci_codegraph_impact/ast_search 结果或回退说明，材料中两者都没有；dev-report 仅用 git diff --name-status 计数和一句『回归点』代替，无法追溯改动对 record/lockfile/退出码/脱敏等冻结契约的影响面判定过程。 | 在 dev-report 增加『影响面』小节：给出 ci_codegraph_impact/ast_search 的输出或结论，或明确写出『本环境无该工具，回退为按 AGENTS §2.2 依赖方向逐模块核对』并列出受影响的模块与冻结契约（退出码/脱敏/记录字段/输入优先级）的核对结果。 | req-developer | open |  |
