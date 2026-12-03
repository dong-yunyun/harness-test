# 测试报告

> 需求：REQ-20261202-001「Harness 多会话与持久化切换」
> 阶段：testing（测试执行）｜作者：测试角色（req-tester）｜执行模式：简易（simple）
> 执行时间：2026-12-03 20:30～20:45（Asia/Shanghai）
> 分支 `req/REQ-20261202-001`｜HEAD **162461d**｜依据 test-plan v1（sha256 `fceb3feb4da5`）
> 设计依据：`.requirements/REQ-20261202-001/design-simple.md`（本需求无 clarification/design-p1/design-p2）

## 1. 执行摘要

**范围**：按 test-plan §4 执行 **74 条 TC / 90 个执行实例**（功能 TC-001～TC-078 共 65 条 → 79 个实例；NFR TC-080～TC-088 共 9 条 → 11 个实例），覆盖 TP-001～TP-033（33/33）与 REQ-001～REQ-005（5/5）。

**环境**：Windows 桌面本机；Python 3.12.10；pytest 8.4.2；运行期零第三方依赖。全部用例**离线**（进程内 `FakeTransport` + `FakeClock` + 本地桩），无网络、无真实密钥、费用 ¥0；每个用例显式注入 `sessions_dir=`/`record_dir=`/`config_path=`，**未写真实 `%USERPROFILE%\.harness`**（见 §4.1）。

**正式证据（`req_verify`，四项均针对同一代码指纹 `1abeaef33377`）**

| 证据 ID | 命令 | 退出码 | 耗时 | 结果摘要 |
|---|---|---|---|---|
| EV-015 | `python -m compileall -q src` | 0 | 1014ms | 16 个运行时模块编译通过 |
| EV-016 | `python -m pytest -q tests/unit --cov=chat_harness --cov-fail-under=70` | 0 | 8101ms | **323 passed**；覆盖率 **92.72%**（门槛 70%） |
| EV-017 | `python -m pytest -q tests/functional` | 0 | 36165ms | **177 passed**（含本套 79 个实例） |
| EV-018 | `python -m pytest -q tests/nfr` | 0 | 9723ms | **21 passed**（含本套 11 个实例） |

证据日志：`evidence/EV-015-build.log`、`EV-016-unit.log`、`EV-017-functional.log`、`EV-018-nfr.log`（均在 `.requirements/REQ-20261202-001/evidence/`）。

**补充执行（非 `req_verify` 证据，手工执行并留日志）**

| 项 | 命令 | 退出码 | 结果 | 日志 |
|---|---|---|---|---|
| 验收套件 | `python -m pytest -q tests/acceptance` | 0 | 71 passed / 1 skipped（跳过项为"敏感目录不可达"的仓库扫描） | `evidence/MANUAL-acceptance.log` |
| 全量回归 | `python -m pytest -q` | 0 | **592 passed / 1 skipped**（= 基线 502 + 本需求新增 90） | `evidence/MANUAL-full.log` |
| 逐实例明细 | `python -m pytest -v tests/functional/test_sessions_acceptance.py tests/nfr/test_sessions_nfr.py` | 0 | **90 passed**（79 + 11） | `evidence/MANUAL-verbose-cases.log` |
| NFR 实测值 | 独立脚本复测 NFR-01/02/03 数值 | 0 | 见 §4 | `evidence/MANUAL-nfr-metrics.log` |

**证据演进说明（不掩盖过程）**：本阶段首次 `req_verify`（EV-011～EV-014）中 functional 为 exit=1（3 failed / 174 passed）。定位为**测试资产自身缺陷**（`table_rows` 解析 `/list` 的当前标记偏移反了，产品输出与设计 §4.3、现有单测 `"* 工作"` 完全一致），已在测试代码内最小修正并提交 `162461d`，随后重跑得 EV-015～EV-018 全绿。详见 §3 TD-01。EV-011/012/013/014 已被取代，本报告不再引用。

**结论**：74 条 TC 全部通过、0 失败、0 阻塞；产品缺陷 0、未闭环缺陷 0；NFR 六类全部通过（含 1 项 P2 偏差观察项）。建议进入 GA。

## 2. 用例结果

| TC | 结果 | 证据 | 关联 TP/REQ · 执行实例 |
|---|---|---|---|
| TC-001 | 通过 | EV-017 | TP-001/REQ-001 · test_tc001_session_id_format_and_file_mapping |
| TC-002 | 通过 | EV-017 | TP-002/REQ-001 · test_tc002_switch_by_alias_restores_and_moves_pointer |
| TC-003 | 通过 | EV-017 | TP-003/REQ-001 · test_tc003_duplicate_alias_resolves_most_recently_used |
| TC-004 | 通过 | EV-017 | TP-004/TP-015/REQ-001/REQ-004 · test_tc004_illegal_alias_is_rejected_without_side_effects（参数化 7 例） |
| TC-005 | 通过 | EV-017 | REQ-001 · test_tc005_alias_length_boundary_20_accepted_21_rejected |
| TC-006 | 通过 | EV-017 | TP-018/REQ-001/REQ-004 · test_tc006_numeric_alias_beats_ordinal_then_falls_back |
| TC-007 | 通过 | EV-017 | REQ-001 · test_tc007_alias_is_case_sensitive |
| TC-008 | 通过 | EV-017 | REQ-001 · test_tc008_alias_surrounding_whitespace_is_trimmed |
| TC-010 | 通过 | EV-017 | TP-005/REQ-002 · test_tc010_snapshot_contract_after_two_turns |
| TC-011 | 通过 | EV-017 | REQ-002 · test_tc011_each_successful_turn_is_persisted_immediately |
| TC-012 | 通过 | EV-017 | TP-026/REQ-002 · test_tc012_reset_persists_immediately_and_restart_keeps_context_empty |
| TC-013 | 通过 | EV-017 | TP-006/REQ-002 · test_tc013_kill_before_atomic_replace_keeps_complete_snapshot |
| TC-014 | 通过 | EV-017 | TP-007/REQ-002 · test_tc014_snapshot_write_failure_degrades_once_and_continues |
| TC-015 | 通过 | EV-017 | REQ-002 · test_tc015_new_is_blocked_after_snapshot_degrade |
| TC-017 | 通过 | EV-017 | TP-008/REQ-002/REQ-005 · test_tc017_records_contract_and_rebinding_on_switch |
| TC-018 | 通过 | EV-017 | REQ-005 · test_tc018_snapshot_has_no_credential_model_or_endpoint |
| TC-019 | 通过 | EV-017 | REQ-005 · test_tc019_snapshot_encoding_and_newlines |
| TC-020 | 通过 | EV-017 | REQ-002 · test_tc020_no_temporary_files_after_clean_exit |
| TC-021 | 通过 | EV-017 | TP-009/REQ-003 · test_tc021_restart_continues_messages_turn_number_and_ledger |
| TC-022 | 通过 | EV-017 | TP-010/REQ-003 · test_tc022_first_start_creates_a_blank_session |
| TC-023 | 通过 | EV-017 | TP-011/TP-028/REQ-003 · test_tc023_pointer_anomalies_fall_back_to_new_session（参数化 3 例） |
| TC-024 | 通过 | EV-017 | TP-027/REQ-003 · test_tc024_corrupt_snapshot_is_quarantined_then_new_session |
| TC-025 | 通过 | EV-017 | TP-012/REQ-003 · test_tc025_new_session_flag_skips_restore |
| TC-026 | 通过 | EV-017 | TP-009/REQ-003 · test_tc026_turn_number_stays_continuous_across_restarts |
| TC-027 | 通过 | EV-017 | REQ-003/REQ-004 · test_tc027_list_skips_corrupt_snapshot |
| TC-028 | 通过 | EV-017 | TP-031/REQ-005 · test_tc028_help_flag_works_without_api_key |
| TC-030 | 通过 | EV-017 | TP-013/REQ-004 · test_tc030_new_with_alias_creates_and_switches |
| TC-031 | 通过 | EV-017 | TP-014/REQ-004 · test_tc031_auto_alias_reuses_smallest_free_number |
| TC-032 | 通过 | EV-017 | TP-015/REQ-004 · test_tc032_illegal_alias_writes_nothing_to_disk |
| TC-033 | 通过 | EV-017 | TP-016/REQ-004 · test_tc033_list_orders_by_recent_use_and_marks_current |
| TC-034 | 通过 | EV-017 | TP-030/REQ-004 · test_tc034_list_rejects_argument |
| TC-035 | 通过 | EV-017 | TP-017/REQ-004 · test_tc035_switch_roundtrip_keeps_context_and_ledger_separate |
| TC-036 | 通过 | EV-017 | TP-002/TP-017/REQ-004 · test_tc036_switch_by_session_id |
| TC-037 | 通过 | EV-017 | TP-018/REQ-004 · test_tc037_switch_without_argument_by_ordinal |
| TC-038 | 通过 | EV-017 | TP-018/REQ-004 · test_tc038_switch_without_argument_by_id |
| TC-039 | 通过 | EV-017 | TP-018/TP-030/REQ-004 · test_tc039_switch_cancel_out_of_range_and_unknown_keep_current |
| TC-040 | 通过 | EV-017 | REQ-004/§4.4 · test_tc040_switch_to_corrupt_snapshot_is_refused |
| TC-041 | 通过 | EV-017 | TP-021/REQ-004 · test_tc041_delete_requires_lowercase_y（参数化 7 例） |
| TC-042 | 通过 | EV-017 | TP-024/REQ-004 · test_tc042_delete_with_lowercase_y_removes_snapshot_and_records |
| TC-043 | 通过 | EV-017 | TP-022/REQ-004 · test_tc043_delete_current_switches_to_most_recent_other |
| TC-044 | 通过 | EV-017 | TP-023/REQ-004 · test_tc044_delete_last_creates_blank_session |
| TC-045 | 通过 | EV-017 | TP-025/REQ-004 · test_tc045_delete_non_current_keeps_other_session_and_records |
| TC-046 | 通过 | EV-017 | TP-024/REQ-004 · test_tc046_partial_delete_when_records_cannot_be_removed |
| TC-047 | 通过 | EV-017 | TP-032/REQ-004 · test_tc047_delete_without_argument_by_ordinal |
| TC-048 | 通过 | EV-017 | TP-032/REQ-004 · test_tc048_delete_without_argument_by_session_id |
| TC-049 | 通过 | EV-017 | TP-032/REQ-004 · test_tc049_delete_selection_cancel_and_invalid_input |
| TC-050 | 通过 | EV-017 | TP-032/REQ-004 · test_tc050_delete_vanished_before_confirm_aborts |
| TC-051 | 通过 | EV-017 | TP-030/TP-032/REQ-004 · test_tc051_delete_unknown_target_does_nothing |
| TC-052 | 通过 | EV-017 | REQ-004/§4.4 · test_tc052_delete_corrupt_target_does_not_unlink |
| TC-055 | 通过 | EV-017 | TP-019/REQ-004 · test_tc055_switch_persists_current_session_before_switching |
| TC-056 | 通过 | EV-017 | TP-019/REQ-004 · test_tc056_switch_is_refused_when_current_cannot_be_persisted |
| TC-057 | 通过 | EV-017 | TP-020/REQ-004 · test_tc057_switch_clears_pending_input_buffer |
| TC-058 | 通过 | EV-017 | REQ-004/§5.2 · test_tc058_switch_resets_stream_degrade_flag |
| TC-060 | 通过 | EV-017 | TP-029/REQ-005 · test_tc060_second_instance_hint_contains_session_and_pid |
| TC-061 | 通过 | EV-017 | TP-029/REQ-005 · test_tc061_lock_file_tracks_current_session_and_rewrites_on_switch |
| TC-062 | 通过 | EV-017 | TP-030/REQ-005 · test_tc062_command_errors_are_single_line_and_harmless |
| TC-063 | 通过 | EV-017 | TP-031/REQ-005 · test_tc063_help_lists_all_seven_commands |
| TC-064 | 通过 | EV-017 | TP-033/REQ-005 · test_tc064_docs_match_command_and_delete_contract |
| TC-065 | 通过 | EV-017 | REQ-004 · test_tc065_undefined_commands_have_no_side_effects |
| TC-070 | 通过 | EV-017 | REQ-005 · test_tc070_input_length_boundary |
| TC-071 | 通过 | EV-017 | REQ-002 · test_tc071_context_boundary |
| TC-072 | 通过 | EV-017 | REQ-003/§4.4 · test_tc072_restored_long_history_notice |
| TC-075 | 通过 | EV-017 | REQ-002 · test_tc075_records_are_rewritten_per_run_not_appended |
| TC-077 | 通过 | EV-017 | REQ-005 · test_tc077_reset_does_not_clear_input_buffer |
| TC-078 | 通过 | EV-017 | TP-013/REQ-004 · test_tc078_exit_summary_contains_session_and_record_path |
| TC-080 | 通过 | EV-018 | NFR-01 · test_nfr01_list_and_switch_under_100ms_at_100_sessions |
| TC-081 | 通过 | EV-018 | NFR-02 · test_nfr02_snapshot_for_500_turns_stays_under_2mb |
| TC-082 | 通过 | EV-018 | NFR-03 · test_nfr03_session_count_limit_is_only_a_hint |
| TC-083 | 通过 | EV-018 | NFR-04 · test_nfr04_startup_recovers_from_all_broken_states（参数化 3 例） |
| TC-084 | 通过 | EV-018 | NFR-05 · test_nfr05_snapshot_is_always_complete_json_after_kill（参数化 2 例） |
| TC-085 | 通过 | EV-018 | NFR-06 · test_nfr06_no_complete_key_in_snapshot_or_outputs |
| TC-086 | 通过 | EV-018 | NFR-07 · test_nfr07_snapshot_encoding_is_windows_utf8_stable |
| TC-087 | 通过 | EV-018 | NFR-08 · test_nfr08_session_store_has_no_reverse_dependency |
| TC-088 | 通过 | EV-016、EV-017、EV-018 | NFR-09 · 全部用例注入隔离目录/假传输/假时钟；覆盖率 92.72% ≥ 70%、退出码 0 |

### 2.1 汇总

**74 条 TC：通过 74、失败 0、阻塞 0；90 个执行实例：通过 90、失败 0。**

| 组 | TC 数 | 实例数 | 通过 | 失败 | 证据 |
|---|---|---|---|---|---|
| A 会话标识与别名（TC-001～008） | 8 | 8 | 8 | 0 | EV-017 |
| B 快照持久化（TC-010～020） | 10 | 10 | 10 | 0 | EV-017 |
| C 启动恢复与指针（TC-021～028） | 8 | 10 | 10 | 0 | EV-017 |
| D 四命令（TC-030～058） | 26 | 40 | 40 | 0 | EV-017 |
| E 回归/边界（TC-060～078） | 13 | 13 | 13 | 0 | EV-017 |
| F NFR（TC-080～088） | 9 | 11 | 11 | 0 | EV-018 |
| 合计 | 74 | 90 | 90 | 0 | — |

> 实例数差异来自参数化：TC-004（7 例）、TC-023（3 例）、TC-041（7 例）、TC-083（3 例）、TC-084（2 例）；TC-088 无独立测试函数，由 EV-016 覆盖率与全部用例的注入方式判定。

关键判定摘要：

- 会话标识/别名：ID 格式 `session-<8位>-<6位>-<hex4>`、快照/records 同名；非法别名 7 种形态均"未创建、未切换、零写入（字节级+反证）"；纯数字别名优先于序号；大小写敏感（TC-001/004/005/006/007/008/032）。
- 持久化：每成功轮即落盘（进程内探针）、`/reset` 立即落盘、10 键白名单与 `newline="\n"`/`indent=2`；替换瞬间强杀后仍为完整旧 JSON；写失败一次性降级且对话继续（TC-010/011/012/013/014/018/019）。
- 启动/切换：指针缺失/悬空/内容损坏三种形态均退出码 0、新建并保留原文件；`--new-session` 跳过恢复；切换固定顺序"先落盘→再加载→指针/锁→清缓冲"，落盘失败则拒绝切换（TC-021～025、055/056/057）。
- 删除：仅小写 `y` 确认，其余 6 种输入全部取消；删当前自动切最近使用、删最后一轮自动新建；records 删除失败为部分成功（退出码不变）；确认前被并发删除则中止且不误删（TC-041～052）。
- 契约：7 命令集固定、未定义命令零副作用、命令级错误单行且退出码 0；锁内容=会话 ID+PID 且切换后改写；records 字段/命名不变、跨会话不串、同会话重启按本次运行重写（TC-017/060～065/075/077/078）。

## 3. 缺陷

**产品缺陷 0；本阶段新增缺陷 0；未闭环缺陷 0。** 74 条 TC 与 90 个实例全部通过，未发现与 `design-simple.md` §2/§4.4/§5 冻结口径冲突的实现缺陷。

### 3.1 测试资产缺陷（自纠，非产品缺陷）

| 编号 | 标题 | 严重级别 | 关联用例 | 状态 |
|---|---|---|---|---|
| TD-01 | `/list` 表行解析器把"当前标记"偏移写反，导致带 `*` 的行被判为非当前 | minor（测试资产） | TC-002 / TC-030 / TC-033 | 已修正并回归关闭 |

- **复现步骤**：执行 `python -m pytest -q tests/functional`（EV-013，指纹 `5ca34e5c…`）。
- **预期结果**：`/list` 每行 `*` 标记唯一落在当前会话行，`table_rows()` 解析出的 `mark` 与产品输出一致。
- **实际结果**：3 failed（`test_tc002…`/`test_tc030…`/`test_tc033…`），断言 `len(marked) == 1` 得到 0；但同一用例对切换文案、指针、ID 顺序、轮次、时间的断言全部通过。
- **根因（测试侧）**：产品 `render.sessions_table()` 输出 `序号  {*|空格} 别名   ID  轮次 轮  时间`（与设计 §4.3 示例、现有单测 `tests/unit/test_render.py::test_sessions_table_marks_current` 的 `"* 工作"` 断言一致）；而 `table_rows()` 用 `tokens[position-1] == "*"` 判断当前行，正确口径应是 `tokens[position-2] == "*"`。属测试辅助函数实现缺陷，**产品行为正确**。
- **修正与回归**：仅改 `tests/functional/test_sessions_acceptance.py` 的 `table_rows()`（`position` 越界保护 + 偏移修正 + 注释说明行格式），提交 `162461d`；**未改动 `src/**` / `test-plan.md` / 设计件**。回归 EV-017（177 passed，含 79 个本套实例）、全量 `MANUAL-full.log`（592 passed）、逐实例 `MANUAL-verbose-cases.log`（90 passed）均通过。
- **闭环证据**：修正前 EV-013（exit=1）→ 修正后 EV-017（exit=0，同用例通过）；提交 `162461d`。

> 说明：该缺陷属测试资产自纠，未通过 `req_defect` 立项为产品缺陷（产品侧无可复现缺陷，避免制造假缺陷）。按纪律在此如实登记过程与证据。

### 3.2 观察项（非缺陷、不阻塞，按 test-plan §5.3 登记结论）

| 编号 | 观察 | 本轮确认 | 处置 |
|---|---|---|---|
| O-1 | 指针文件**内容损坏**时只打印"已新建会话：…"，无"上次会话不可用"式专属原因提示（设计 §4.4 只要求"启动新建并提示"，未规定具体文案） | 仍存在；TC-023 三态均新建、退出码 0、原文件保留 | 文案级观察项；如需专属提示由主控决定走需求变更 |
| O-2 | `/delete <损坏 ID>` 复用切换文案"会话快照不可读：…；未切换" | 仍存在；TC-052 只断言"未执行删除、损坏文件仍在"通过 | 措辞观察项 |
| O-3 | NFR-08 偏差：设计 §6 目标 `session_store.py` ≤300 行，实测 **468 行**（含文档字符串与常量表） | REQ-005 验收标准不含行数；依赖方向硬断言通过（TC-087） | 记为 P2 改进观察项，不阻断本次验收 |
| O-4 | 同会话重启后 records 按本次运行重写（"只写不读"契约的必然结果） | TC-075 已锁定该口径；开发报告已登记为已知限制 | 非缺陷 |
| O-5 | test-plan §1.2 的类型统计口径（功能 21/异常 26/边界 7/契约 7/回归 4/NFR 9）与 §4 逐行"类型"列计数不一致 | 评审判定为文档级瑕疵；不影响用例执行与结果 | 仅记录，不提缺陷、不改计划 |

## 4. NFR 验证结果

| 类别 | 指标 | 结论 | 证据 ID | 实测与说明 |
|---|---|---|---|---|
| **性能/容量** | 会话命令响应、列表耗时、快照体积与会话数 | 通过 | **EV-018**、`MANUAL-nfr-metrics.log` | NFR-01（TC-080）：100 会话下 `/list` 中位数 **15.0ms**（高精度复测 16.1ms、最大 18.6ms）、`/switch` 解析中位数 **0.13ms**，均 <100ms；真实 `/list` 显示"共 100 个"、无限量提示、退出码 0。NFR-02（TC-081）：500 轮快照 **129,624 字节（126.6KB）≤2MB**，`load` 成功（500 轮/1000 消息/用量 1500-2000），`list_sessions()` 不加载消息。NFR-03（TC-082）：101 会话只提示"会话数较多（101 个，建议不超过 100 个）"、仍列出 101 个、退出码 0 |
| **可用性/可靠性** | 启动不因单会话异常失败；强杀后快照完整；写失败降级 | 通过 | **EV-018**、**EV-017** | NFR-04（TC-083）：指针缺失/悬空/快照损坏 **3/3** 可启动（退出码 0、新建并提示、指针指向新 ID）；损坏快照另存 `<id>.json.corrupt-*` 保留现场，其余原快照保留。NFR-05（TC-084）：第 2/3 次 `os.replace` 前强杀 **2/2** 点位，目标快照始终 10 键完整 JSON、无半文件/半行，`completedTurns∈{0,1}`，重启"已恢复上次会话"退出码 0。写失败降级由 TC-014 覆盖（一次性提示、对话继续、退出码 0），TC-015/056 覆盖降级后 `/new`、`/switch` 被拒绝 |
| **安全** | 零明文密钥（程序字段与输出面） | 通过 | **EV-018**、**EV-017** | NFR-06（TC-085）：快照 10 键白名单，无 `api_key/apiKey/authorization/model/baseUrl/base_url` 字段、无模型名与默认地址；完整密钥正则 **0 处**；伪密钥注入回复后 stdout/stderr 仅 `sk-****`、**0 处**完整串；仓库/文档密钥扫描沿用 `tests/nfr/test_secret_scan.py` 通过（EV-018） |
| **兼容性** | Windows 路径、UTF-8、零依赖、既有 records 断言 | 通过 | **EV-015**、**EV-018**、**EV-017** | NFR-07（TC-086）：快照无 BOM、无 `\r\n`、`indent=2`、中文原样、文件名纯 ASCII；`compileall` 通过（EV-015）；records 字段/命名不变（TC-017/075）、跨会话不串；`requires-python` 未放宽 |
| **可维护性** | 模块边界与文案单源 | 通过 | **EV-018** | NFR-08（TC-087）：`session_store` 相对导入 ⊆ {config, clock, session, errors}，与 {render, app, cli} 无交集；错误文案/默认值单源由既有单测守护（TC-087 硬断言通过）。**偏差观察项 O-3**：468 行 vs 目标 300 行（P2，不阻断） |
| **可测试性** | 可注入依赖、离线可测、文档可核 | 通过 | **EV-016**、**EV-017**、**EV-018** | NFR-09（TC-088）：全部新增用例注入 `sessions_dir=`/`record_dir=`/`clock=`/`transport=`/`config_path=`；覆盖率 **92.72% ≥70%**、`--cov-fail-under=70` 退出码 0（EV-016）；文档一致性有自动断言（TC-064，EV-017） |

### 4.1 隔离性核验（"不写真实用户目录"证据）

- 本机真实目录 `C:\Users\PC\.harness\` 仅有 `records`，LastWriteTime = **2026-12-01 02:14:34**；本轮全部执行发生在 **2026-12-03 20:30～20:45**，其时间戳**未变化**，且未新增 `sessions\` 或 `.last-session`。
- `tests/support/drivers.run_cli` 的 `sessions_dir` 缺省由 `record_dir.parent/"sessions"` 派生（drivers.py:118-122），NFR 用例只传 `record_dir=` 时同样落到临时目录。
- 全部运行离线：`FakeTransport`/本地桩，无网络请求、无真实密钥、无费用。

## 5. 最终结论

**PASS（通过，可进入 GA）**

- 功能：74 条 TC / 90 个执行实例**全部通过**（失败 0、阻塞 0）；TP-001～TP-033（33/33）与 REQ-001～REQ-005（5/5）全覆盖。
- NFR：六类指标（性能/容量、可用性/可靠性、安全、兼容性、可维护性、可测试性）全部通过，逐项引用证据 ID（§4）；1 项 P2 偏差（`session_store.py` 468 行 vs 300 行目标）按观察项记录，不阻断。
- 缺陷：产品缺陷 0、未闭环缺陷 0；执行中发现的 1 处**测试资产**缺陷已自纠并回归关闭（TD-01，EV-013→EV-017，提交 `162461d`），未改 `src/**`。
- 回归：`compileall` 通过；单测 323 passed、覆盖率 92.72%（阈值 70%）；功能 177 passed；NFR 21 passed；验收 71 passed/1 skipped；全量 **592 passed/1 skipped**，均退出码 0。
- 残留风险：并发多实例为 last-write-wins（设计已声明仅提示不阻断，TC-060 覆盖提示与不阻断）；指针/删除损坏目标文案为观察项 O-1/O-2。

## 6. 代码指纹

- **最终代码指纹：`1abeaef33377`**（完整 sha256 `1abeaef333779b83854cc6f568079c89c4dfcda13fc9cce4d54ac5a88fdbcd33`）
- **HEAD：`162461d1c01743ad827fe56fccc0146c460eb6fe4c60ae18b7bbf864e1df35bf`**（分支 `req/REQ-20261202-001`）；`git status --porcelain` 仅剩插件自动维护的 `docs/REQ-20261202-001/README.md` 阶段标记，`src/**` 与 `tests/**` 无未提交改动。
- 该指纹对应的最后一次成功功能测试证据：**EV-017**（`python -m pytest -q tests/functional`，exit 0，177 passed）；同指纹下的构建/单测/NFR 证据为 **EV-015 / EV-016 / EV-018**（均 exit 0）。
- 被取代的旧证据：EV-011/EV-012/EV-014（指纹 `5ca34e5c…`，测试资产修正前）与 EV-013（exit=1，即 TD-01 现场）不再引用；更早的 EV-003～EV-010 为开发阶段证据。
