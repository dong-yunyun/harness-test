# 测试报告

> 需求：REQ-20261130-001 可对话 Harness（deepseek-flash 测试）
> 阶段：testing（测试执行）｜作者：测试角色（req-tester）
> 执行时间：2026-12-01 02:12～02:15（Asia/Shanghai）
> 分支 `req/REQ-20261130-001`｜HEAD **a68659c**｜依据 test-plan v2（`47c97298e668`）

## 1. 执行摘要

**范围**：按 test-plan v2 执行 70 条 TC / 72 个执行项（覆盖 TP-001～TP-043 全部 43 条、REQ-001～REQ-011 全部 11 条），外加一次真实 deepseek-flash 冒烟；NFR 逐行判定见 §4。

**环境**：Windows 11 桌面版本机；Python 3.12.10；运行期零第三方依赖；自动化全程离线（本地桩 `127.0.0.1` + 进程内替身，费用 ¥0）；记录目录为每用例独立临时目录。

**正式证据（`req_verify`，全部针对同一代码指纹 `8c0e2d5626`，退出码均为 0）**

| 证据 ID | 命令 | 退出码 | 结果 |
|---|---|---|---|
| EV-022 | `python -m compileall -q src` | 0 | 17 个运行时模块编译通过 |
| EV-023 | `python -m pytest -q tests/unit --cov=chat_harness --cov-fail-under=70` | 0 | 219 项单测通过；覆盖率门槛 ≥70% 达成 |
| EV-024 | `python -m pytest -q tests/functional tests/acceptance` | 0 | **120 项通过**（functional 48 + acceptance 72；本套 72 个执行项全部在此证据内） |
| EV-025 | `python -m pytest -q tests/nfr` | 0 | 10 项 NFR 测试通过（延迟/费用 + 三类密钥扫描） |

> 旧证据 EV-018～EV-021 为测试代码提交前的指纹（46edc8ddc2），已过期，本报告不引用。

**结论**：功能用例 72/72 通过、缺陷 0、真实冒烟通过（退出码 0，费用估算 ≈¥0.0027 ≤ ¥1）；1 项人工环境演练未执行（原因见 §4.2），不构成阻塞。

### 1.1 真实冒烟（SMOKE-01，人工项）

| 项 | 值 |
|---|---|
| 命令 | `python tests/support/live_smoke.py --turns 2`（工作目录 `D:\codetest\chat-harness`） |
| 密钥来源与处置 | 从 `D:\codetest\.requirements\REQ-20261130-001\requirement.md` 读取后**仅注入子进程环境变量** `DEEPSEEK_API_KEY`，命令结束即清除；**未写入任何文件/日志/报告/提交**；命令内布尔自检 `KEY_IN_OUTPUT=False` |
| 注入点说明 | 产品要求 TTY 输入，Windows 命令行无 PTY，故使用设计已声明的 `cli.main(stdin=...)` 注入点；**网络传输、时钟、配置来源、记录落盘均为真实路径**（未注入 transport/clock/record_dir）。TTY 守卫由 TC-008（EV-024）覆盖 |
| 退出码 / 墙钟耗时 | **0** / **2.6s**（脚本内计时 2.469s） |

脱敏输出摘录：

```text
模型：deepseek-flash（来源：默认配置）
服务地址：https://api.deepseek.com/v1（来源：默认配置）
记录：默认开启（无开关；路径见退出时打印）
事件：turn=1 time=2026-11-30T18:14:32Z model=deepseek-flash base_url_source=默认配置 elapsed_ms=1047 first_delta_ms=860 tokens_in=41 tokens_out=107 status=ok
tokens: 本轮 输入 41 / 输出 107　累计 输入 41 / 输出 107
事件：turn=2 time=2026-11-30T18:14:34Z model=deepseek-flash base_url_source=默认配置 elapsed_ms=1422 first_delta_ms=1344 tokens_in=87 tokens_out=190 status=ok
tokens: 本轮 输入 87 / 输出 190　累计 输入 128 / 输出 297
会话结束：2 轮，累计 425 tokens
记录文件：C:\Users\PC\.harness\records\session-20261130-181431-a6de.jsonl
```

| 冒烟验证点 | 观察结果 | 判定 |
|---|---|---|
| 真实连通 | 2 轮均 status=ok、回复非空、退出码 0 | 通过 |
| `deepseek-flash` 被接受 | 服务端 200，无模型错误（未出现退出码 5） | 通过 |
| 流式 / 降级提示 | 事件行含非 `-` 的 `first_delta_ms`（860/1344ms），分段输出成立；降级提示 0 次（流式可用） | 通过（流式路径） |
| usage 返回 | 两轮均返回 usage；累计 128 输入 / 297 输出；摘要 425 tokens | 通过 |
| 零明文 | stdout/stderr/记录中完整密钥形态 0 处、密钥值出现 0 次；独立复扫记录文件 0 命中 | 通过 |
| 首段延迟 / 单轮耗时 | 860ms、1344ms / 1047ms、1422ms（均 ≤3s / ≤20s） | 通过 |
| 记录 | `session-20261130-181431-a6de.jsonl`：4 行 2:2、字段齐备、`usageStatus=ok`、无 `.tmp` 残留 | 通过 |
| 费用 | 128 in + 297 out，按服务方公开单价**上限**（输入 ¥2/百万、输出 ¥8/百万）估算 ≈ **¥0.0027 ≤ ¥1** | 通过 |

## 2. 用例结果

| TC | 结果 | 证据 | 备注 |
|---|---|---|---|
| TC-001 | 通过 | EV-024 | TP-001/REQ-001 · A::test_tc001_env_sources_and_request_reaches_stub |
| TC-002 | 通过 | EV-024 | TP-002/REQ-001 · A::test_tc002_cli_arguments_override_env |
| TC-003 | 通过 | EV-024 | TP-003/REQ-001 · A::test_tc003_local_config_provides_key |
| TC-004 | 通过 | EV-024 | TP-004/REQ-001,REQ-006 · A::test_tc004_missing_key_fails_fast |
| TC-005 | 通过 | EV-024 | TP-005/REQ-001,REQ-009 · A::test_tc005_startup_block_contract |
| TC-006 | 通过 | EV-024 | TP-006/REQ-001,REQ-004 · A::test_tc006_invalid_arguments_rejected[3 参数化] |
| TC-007 | 通过 | EV-024 | REQ-001/NFR13 · A::test_tc007_source_priority_and_defaults |
| TC-008 | 通过 | EV-024 | TP-009/REQ-006 · A::test_tc008_non_interactive_stdin |
| TC-009 | 通过 | EV-024 | TP-037/REQ-011 · A::test_tc009_help_is_chinese_and_complete |
| TC-010 | 通过 | EV-024 | TP-039/REQ-011 · A::test_tc010_readme_and_launcher_contract |
| TC-011 | 通过 | EV-024 | REQ-006/X4 · A::test_tc011_corrupt_local_config |
| TC-012 | 通过 | EV-024 | REQ-001/X1,X2 · A::test_tc012_no_side_effects_on_config_error |
| TC-013 | 通过 | EV-024 | TP-011/REQ-002 · B::test_tc013_single_turn_roundtrip |
| TC-014 | 通过 | EV-024 | TP-012/REQ-005 · B::test_tc014_event_line_contract |
| TC-015 | 通过 | EV-024 | TP-020/REQ-005 · B::test_tc015_streaming_segments_are_progressive |
| TC-016 | 通过 | EV-024 | TP-013/REQ-003 · B::test_tc016_multi_turn_context_is_carried |
| TC-017 | 通过 | EV-024 | TP-014/REQ-003 · B::test_tc017_reset_clears_context |
| TC-018 | 通过 | EV-024 | TP-015/REQ-003,REQ-009 · B::test_tc018_restart_does_not_load_records |
| TC-019 | 通过 | EV-024 | TP-016/REQ-003 · B::test_tc019_context_limit_boundary |
| TC-020 | 通过 | EV-024 | TP-022/REQ-005 · B::test_tc020_json_mode_degrades_once |
| TC-021 | 通过 | EV-024 | TP-023/REQ-005 · B::test_tc021_degrade_notice_not_repeated |
| TC-022 | 通过 | EV-024 | TP-029/REQ-008 · B::test_tc022_usage_visible_and_summed |
| TC-023 | 通过 | EV-024 | TP-030/REQ-008 · B::test_tc023_missing_usage_degrades_to_zero |
| TC-024 | 通过 | EV-024 | REQ-005/回归 · B::test_tc024_stream_split_across_byte_boundaries |
| TC-025 | 通过 | EV-024 | TP-007/REQ-004 · C::test_tc025_empty_input_not_sent |
| TC-026 | 通过 | EV-024 | TP-008/REQ-004 · C::test_tc026_too_long_input_is_rejected_and_retained |
| TC-027 | 通过 | EV-024 | TP-010/REQ-009 · C::test_tc027_undefined_commands_keep_record |
| TC-028 | 通过 | EV-024 | TP-017/REQ-004,REQ-009 · C::test_tc028_help_lists_three_commands_only |
| TC-029 | 通过 | EV-024 | TP-018/REQ-004,REQ-009 · C::test_tc029_exit_summary_and_real_path |
| TC-030 | 通过 | EV-024 | TP-019/REQ-004 · C::test_tc030_only_three_commands_exist |
| TC-031 | 通过 | EV-024 | TP-031/REQ-009,REQ-010 · C::test_tc031_record_file_contract |
| TC-032 | 通过 | EV-024 | TP-032/REQ-009 · C::test_tc032_readonly_record_dir_degrades |
| TC-033 | 通过 | EV-024 | TP-033/REQ-009 · C::test_tc033_kill_during_atomic_replace |
| TC-034 | 通过 | EV-024 | TP-034/REQ-009 · C::test_tc034_second_instance_hint_and_isolation |
| TC-035 | 通过 | EV-024 | TP-041/REQ-009 · C::test_tc035_record_mid_failure_keeps_previous |
| TC-036 | 通过 | EV-024 | TP-041/REQ-009 · C::test_tc036_record_failure_at_zero_turns |
| TC-037 | 通过 | EV-024 | TP-042/REQ-009 · C::test_tc037_record_complete_and_not_rewritten |
| TC-038 | 通过 | EV-024 | REQ-004/边界 · C::test_tc038_eof_interrupt_and_repeated_reset |
| TC-039 | 通过 | EV-024 | REQ-004/CTX-3 · C::test_tc039_reset_does_not_clear_input_buffer |
| TC-040 | 通过 | EV-024 | TP-024/REQ-006 · D::test_tc040_missing_config |
| TC-041 | 通过 | EV-024 | TP-024/REQ-006 · D::test_tc041_auth_failure |
| TC-042 | 通过 | EV-024 | TP-024/REQ-006 · D::test_tc042_connect_failure |
| TC-043 | 通过 | EV-024 | TP-024/REQ-006 · D::test_tc043_model_rejected |
| TC-044 | 通过 | EV-024 | TP-024/REQ-006 · D::test_tc044_rate_limit_exhausted |
| TC-045 | 通过 | EV-024 | TP-024/REQ-006 · D::test_tc045_server_error_exhausted |
| TC-046 | 通过 | EV-024 | TP-024/REQ-006 · D::test_tc046_timeout_exhausted |
| TC-047 | 通过 | EV-024 | TP-024/REQ-006 · D::test_tc047_other_4xx |
| TC-048 | 通过 | EV-024 | TP-024/REQ-006 · D::test_tc048_status_priority_is_exclusive |
| TC-049 | 通过 | EV-024 | TP-025/REQ-010 · D::test_tc049_injected_secret_in_error_body_is_redacted |
| TC-050 | 通过 | EV-024 | TP-026/REQ-007 · D::test_tc050_retry_then_success_single_record |
| TC-051 | 通过 | EV-024 | TP-027/REQ-007 · D::test_tc051_rate_limit_exhaustion_has_no_partial_reply |
| TC-052 | 通过 | EV-024 | TP-028/REQ-007 · D::test_tc052_retry_with_backoff_then_success |
| TC-053 | 通过 | EV-024 | TP-028/REQ-007 · D::test_tc053_interrupt_during_retry_wait |
| TC-054 | 通过 | EV-024 | REQ-006/NFR6 · D::test_tc054_error_body_summary_only |
| TC-055 | 通过 | EV-024 | REQ-008/X21 · D::test_tc055_stream_options_rejected_degrades_to_missing_usage |
| TC-056 | 通过 | EV-024 | TP-035/REQ-010 · E::test_tc056_repository_files_have_no_complete_key |
| TC-057 | 通过 | EV-024 | TP-035/REQ-010 · E::test_tc057_deliverables_have_no_complete_key |
| TC-058 | 通过 | EV-024 | TP-035,TP-036/REQ-010 · E::test_tc058_runtime_outputs_have_no_complete_key |
| TC-059 | 通过 | EV-024 | TP-040/REQ-010 · E::test_tc059_injection_vectors_are_data_not_commands |
| TC-060 | 通过 | EV-024 | REQ-010/N7 · E::test_tc060_no_shell_or_eval_in_runtime_source |
| TC-061 | 通过 | EV-024 | REQ-001/NFR10 · E::test_tc061_layering_and_single_source_of_defaults |
| TC-062 | 通过 | EV-024 | TP-012/REQ-005 · E::test_tc062_event_status_four_values_and_priority |
| TC-063 | 通过 | EV-024 | TP-021/NFR1 · E::test_tc063_first_delta_latency_percentiles |
| TC-064 | 通过 | EV-024 | TP-043/NFR2 · E::test_tc064_turn_latency_median |
| TC-065 | 通过 | EV-024 | TP-038/NFR9 · E::test_tc065_offline_test_infrastructure_ready |
| TC-066 | 通过 | EV-024 | TP-037/REQ-011 · E::test_tc066_platform_and_readability_contract |
| TC-067 | 通过 | EV-024 | TP-019,TP-031/REQ-009 · E::test_tc067_no_switch_or_delete_entry_and_records_retained |
| TC-068 | 通过 | EV-024 | TP-029/REQ-008 · E::test_tc068_cost_control_inputs |
| TC-069 | 通过 | EV-024 | TP-001,TP-002/REQ-001 · E::test_tc069_model_switch_via_configuration |
| TC-070 | 通过 | EV-024 | REQ-001～REQ-011/综合回归 · E::test_tc070_full_session_regression |

### 2.1 汇总与关键判定

**70 条 TC / 72 个执行项：通过 72、失败 0、未执行 0**（TC-006 参数化 3 例全部通过）。文件前缀：A/B/C/D/E = `tests/acceptance/test_acc_{a,b,c,d,e}_*.py`。

| 组 | TC 数 | 执行项 | 通过 | 失败 |
|---|---|---|---|---|
| A 启动与配置 | 12 | 14 | 14 | 0 |
| B 对话与上下文 | 12 | 12 | 12 | 0 |
| C 命令与记录 | 15 | 15 | 15 | 0 |
| D 错误与重试 | 16 | 16 | 16 | 0 |
| E 安全与 NFR | 15 | 15 | 15 | 0 |
| 合计 | 70 | 72 | 72 | 0 |

关键判定摘要：

- 退出码契约 2/3/4/5/6/8/9/10 两两不同；429 命中限流（6）且不落「请求错误（10）」兜底；7 与 1 未混入六类统计（TC-040～048）。
- 重试上限 2 次、等待序列 `[1.0, 2.0]`；成功轮仅 1 组两行记录，失败轮无半条记录、无 token 行；重试等待中 Ctrl+C 取消本轮且会话继续（TC-050～053）。
- 记录原子性：替换瞬间强杀后仍为旧完整状态；N≥1 与 N=0 降级文案与路径规则分别成立；重启不补写（TC-033/035/036/037）。
- 三类密钥扫描各 0 处完整密钥；错误体注入完整密钥形态后呈现 `sk-****`（TC-049/056/057/058 + EV-025）。
- 4 条注入向量在请求体 `content` 逐字节一致；哨兵文件内容与 mtime 不变；源码无 shell/eval 调用点（TC-059/060）。
- 输入边界 4000 通过 / 4001 拒绝并保留、缓冲跨越 `/reset` 仍有效；上下文 32,000 通过 / 32,001 拒绝且不截断（TC-019/026/039）。
- 事件行 9 键集合相等、status 四值且 error>retry>degraded>ok、错误轮 `error_hint` 与错误块「下一步」同源同值（TC-014/040～048/062，真实冒烟事件行同口径）。

## 3. 缺陷

**无（本阶段新增 0 个缺陷，需求内未闭环缺陷 0）。** 自动化与真实冒烟均未发现与冻结口径冲突的实现缺陷。

设计基线观察项（非缺陷、不阻塞，记录在案）：

| 编号 | 观察 | 本轮确认结果 | 处置 |
|---|---|---|---|
| O-1 | 启动块实际 5 行（比 design-p2 IF-036「四行」多一行「密钥来源：…」，仅来源标签、不含值） | 仍存在；不影响 REQ-001/REQ-011 验收（需求要求模型/地址/来源/记录状态/`/help`） | 记录在案；若需严格对齐 IF-036 由主控决定走变更 |
| O-2 | X21 去参重发后若服务端仍返回 usage，实现会「显示用量不可用」但累计按真实值计入（design 写「累计按 0」） | 真实冒烟未触发 X21（服务端接受 `stream_options`）；主流分支（去参后无 usage）由 TC-055 判定通过 | 组合未构造；如需严格对齐属设计口径澄清/变更，不私改代码 |

## 4. NFR 验证结果

| 指标 | 结果 | 证据 | 备注 |
|---|---|---|---|
| 流式首字延迟 | 通过 | EV-024、EV-025 | TC-063 自动 10 组 P50/P95 达标；SMOKE-01 真实样本 860ms/1344ms（§1.1） |
| 单轮完整回复耗时 | 通过 | EV-024 | TC-064 五组中位数达标；SMOKE-01 真实 1047ms/1422ms；载荷无生成参数 |
| 并发会话 | 通过 | EV-024 | TC-034：第二实例提示 1 次不阻断、两文件独立、他人锁保留 |
| 崩溃不损坏记录 | 通过 | EV-024 | TC-033/035/036/037：替换瞬间强杀保持旧完整、N=0/N≥1 三态、重启不补写 |
| 可重试错误恢复 | 通过 | EV-024 | TC-044/045/046/050/051/052/053：`[1.0,2.0]`、失败不留半条、等待中取消可用 |
| 密钥来源与零明文 | 通过 | EV-024、EV-025 | TC-049/056/057/058 三类扫描 0 处完整密钥；SMOKE-01 真实输出/记录零泄漏 |
| 输入不被当作指令 | 通过 | EV-024 | TC-059/060：4 向量逐字节、哨兵无副作用、源码无 shell/eval |
| 请求级事件字段 | 通过 | EV-024 | TC-014/040～048/062：9 键、条件键、status 四值与优先级、同源同值；SMOKE-01 真实事件行同口径 |
| 桩可注入、离线可验证 | 通过 | EV-022、EV-023、EV-024、EV-025 | 全程离线 ¥0；EV-023 达到 `--cov-fail-under=70` 门槛；TC-065 核对基建就绪 |
| 模块边界 | 通过 | EV-024 | TC-061：下层不导入 render/app/cli；默认值仅 `config.py`；另由 design_p2_review / code_review 背书 |
| 运行环境 | 通过 | EV-024 | TC-066/010 静态契约；SMOKE-01 在 Windows 本机真实运行退出码 0、无需管理员 |
| 中文帮助与错误可读 | 通过 | EV-024 | TC-009/066/040～047；12 项人工清单逐项映射见 §4.1 |
| 模型名与服务地址可配置 | 通过 | EV-024 | TC-001/002/007/069：四来源标注正确、请求侧可观察 |
| 本地留存边界 | 通过 | EV-024 | TC-005/018/031/067：无开关/删除入口、记录无密钥、不加载历史；SMOKE-01 真实记录路径可读 |
| 干净环境可运行 | 未执行（人工） | EV-024 | 自动代理 TC-065/066 通过；干净用户环境演练未执行，原因见 §4.2 |
| 文案语言 | 通过 | EV-024 | TC-009/066：全中文、无 i18n 与语言切换入口 |
| 保留与清理 | 通过 | EV-024 | TC-030/031/067：两次会话两文件保留、无自动清理、无 `.tmp` |
| 单次验收周期费用 | 通过 | EV-024 | TC-022/064/068 用量可见且求和一致；SMOKE-01 128/297 tokens，按单价上限估算 ≈¥0.0027 ≤ ¥1 |
| 受监管数据处理 | 不适用 | EV-025 | 澄清件 §7 / design-p1 §7.8 判定不适用；EV-025 全量回归通过，无相关风险 |
| 常驻服务与监控 | 不适用 | EV-025 | 无常驻服务/告警，无需专项验证 |

### 4.1 12 项人工检查清单（TP-037 / 中文帮助与错误可读）逐项映射

| # | 检查项 | 判定依据 | 结果 |
|---|---|---|---|
| 1 | `--help` 全中文、覆盖三参数 | TC-009（EV-024） | 通过 |
| 2 | `--help` 覆盖三命令 | TC-009（EV-024） | 通过 |
| 3 | 缺密钥含类别+原因+下一步 | TC-004（EV-024） | 通过 |
| 4 | 401 含「检查密钥 / 若已轮换用新值」 | TC-041（EV-024） | 通过 |
| 5 | 限流含「触发限流（429）」与重试次数 | TC-044/TC-051（EV-024） | 通过 |
| 6 | 网络/超时含「检查网络与代理设置」 | TC-042/TC-046（EV-024） | 通过 |
| 7 | 模型错误含改 `DEEPSEEK_MODEL` 指引 | TC-043（EV-024） | 通过 |
| 8 | 5xx 含「稍后重试 / 检查服务状态」 | TC-045（EV-024） | 通过 |
| 9 | 启动输出与摘要写明记录状态与路径 | TC-005/TC-029（EV-024）+ SMOKE-01 | 通过 |
| 10 | `/reset` 文案「上下文已清空（会话记录保留）」 | TC-017/TC-038（EV-024） | 通过 |
| 11 | 关键信息不依赖颜色 | TC-058/TC-066 断言输出零 ANSI（EV-024）+ SMOKE-01 纯文字输出 | 通过（见下注） |
| 12 | 记录路径可复制、内容逐行可读 | TC-031（EV-024）+ SMOKE-01 真实路径 4 行可解析 | 通过 |

> 第 11 项说明：未额外在真实黑白终端下重放（终端配色无法脚本切换）；因全部输出面零 ANSI 转义、关键信息均为文字标注（「错误类别：」「会话结束：」「记录：」），去除颜色后等价可判读，自动断言强于目视。

### 4.2 未执行项与原因（不伪造证据）

| 项（计划来源） | 状态 | 原因 | 替代证据 |
|---|---|---|---|
| 干净环境 ≤15 分钟首次对话演练（NFR「干净环境可运行」/ TP-038） | 未执行（人工） | 需新建独立 Windows 用户配置文件，本机不具备且超出本轮范围 | EV-024 的 TC-065/066 自动代理通过；EV-023 覆盖率门槛通过 |
| N1/N2 真实网络样本 10/5 轮 | 部分（2 组） | 按主控本轮「建议 2 轮」并控制费用 | N1 分位由 TC-063（10 组）、N2 中位数由 TC-064（5 组）判定，EV-024 |
| 真实网络复现 7 类错误 / 流式降级 | 未执行（不必要） | 错误与降级分支由离线桩逐类构造判定；真实服务不可控复现 | EV-024（TC-020/021/040～048） |

## 5. 最终结论

**PASS（通过）**

- 70 条 TC / 72 个执行项全部通过；NFR 18 个适用指标全部有结论与证据 ID，2 个不适用指标按澄清件判定；1 项人工环境演练未执行且已说明原因（不阻塞验收）。
- 真实 deepseek-flash 冒烟通过：退出码 0、模型名被接受、流式输出、usage 返回、零明文、首段延迟 860/1344ms、单轮耗时 1047/1422ms、费用估算 ≈¥0.0027 ≤ ¥1。
- 缺陷 0（无新增、无未闭环）；设计基线观察项 O-1/O-2 已记录，不作为缺陷。

## 6. 代码指纹

- **最终代码指纹：`8c0e2d5626`**（HEAD `a68659c`，分支 `req/REQ-20261130-001`，工作区干净）。
- 该指纹对应的最后一次成功功能测试证据：**EV-024**（`python -m pytest -q tests/functional tests/acceptance`，exit 0，120 项通过）；同一指纹下的构建/单测/NFR 证据为 **EV-022 / EV-023 / EV-025**（均 exit 0）。
- 旧证据 EV-018～EV-021（指纹 `46edc8ddc2`）已被上述新证据取代。
