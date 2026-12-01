# 测试代码评审 评审 r2

- 需求：REQ-20261130-001
- 被评审交付件：test-plan
- 交付件哈希：47c97298e668557a2bdeeb1667aaa0e874eb4a844bdd43f0cd3e83d748a87b37:6a5de7bd0ab2efd5cf132d548bf845c63ab78fbd1cb9a6d6df578e096df17f4c
- 必需评审人：req-code-reviewer
- 状态：approved
- 更新时间：2026-11-30T18:11:03.691Z

## 评审结论

| 评审人 | 结论 | 摘要 | 时间 |
|---|---|---|---|
| req-code-reviewer | approved | r2 复审批准。材料重新全量取用：55/55 页、全文 329750 字符、材料摘要 sha256=90a619132fb3b5f3（非 r1 的 340524e40a79），被评审件 test-plan.md sha256=47c97298e668557a（与主控通报的 47c97298e668 一致）；r1 意见已全部关闭（未决意见 0）。 F-037（major, reliability）已实质闭环——tests/nfr/test_secret_scan.py 把伪密钥改为运行期拼接的 `\"sk-\" + \"0\" * 32`（可被 `sk-[A-Za-z0-9_\\-]{20,}` 命中，仓库正文因拼接而不会被自身扫描误判），并在两面注入用例前各加前置自检 `assert _scan(FAKE_KEY) == [FAKE_KEY]` / `assert _scan(INJECTED_KEY) == [INJECTED_KEY]` 防止断言退化为恒真；四面循环内改为两条无条件断言（`_scan(text) == []` 与 `FAKE_KEY not in text`），原 `or name == \"stdout\"` 短路已删除，密钥回显在 stdout 上不再是可通行分支。 F-038（major, traceability）已实质闭环——test-plan v2 §1 原则 2 改为「进程内替身仅用于①多轮上下文承接 TC-016/TC-017、②上下文长度边界 TC-019」并给出理由，§4 对应用例的前置列标注 §1 原则 2①/②，§6.1/§6.4 同步；与代码实际用法（TC-018 走真实桩、TC-019 用替身控长）一致，TR-04 的「计划—实现」口径恢复自洽。 两条非阻塞建议也已落实：TC-010 改为按列结构解析 README「七类错误与退出码」表（恰 8 行、退出码集合 = {2,3,4,5,6,8,9,10}、场景/提示非空、补充 0/1/7）并逐行断言启动器四行，取代了原先 `assert \"exit\" in launcher.lower()` 的弱断言与表格版式绑定；StubPlan.turn_at 不再有两个同值分支，repeat_last=False 剧本用尽时抛带说明的 RuntimeError。 TR-01～TR-05 全部 pass，无待闭环意见，无新引入的脆弱断言或产品逻辑绕过。仅供作者酌情处理的非阻塞观察（不阻塞、不计入意见）：StubPlan 剧本用尽时抛出的 RuntimeError 发生在 HTTP 请求线程内，被 `_StubServer.handle_error` 静默吞掉，客户端只会表现为连接重置，诊断信息传不到 pytest 输出；建议把该消息记到 server 上的列表并在桩关闭时断言为空（或直接打印），以保留「剧本用尽」的可读提示。 | 2026-11-30T18:11:03.691Z |

## 评审依据（插件提供的材料摘要）

| 评审人 | 材料摘要 sha256 |
|---|---|
| req-code-reviewer | 90a619132fb3b5f3d10bcd93605976b23cb08c0ba1fb1223969bfabc5623654b |

## 检查清单证据

| 评审人 | 检查项 | 结果 | 证据 |
|---|---|---|---|
| req-code-reviewer | TR-01 测试代码可读、结构清晰、命名明确 | pass | tests/acceptance/test_acc_a_startup.py 模块 docstring 标注「覆盖：TC-001～TC-012（TP-001～TP-006、TP-009、TP-037、TP-039；REQ-001/REQ-006/REQ-011）」；函数名带 TC 前缀+语义（test_tc001_env_sources_and_request_reaches_stub、test_tc044_rate_limit_exhausted、test_tc059_injection_vectors_are_data_not_commands）；每例前有 `# --- TC-xxx / TP-xxx / REQ-xxx：判定要点 ---` 块注释；新增的 README 表解析与启动器逐行判定均写成带注释的小段（TC-010 内 `# 解析 README「七类错误与退出码」表：按列结构判定`），可读性未因修复而下降。 |
| req-code-reviewer | TR-02 断言明确，覆盖正常、异常、边界 | pass | F-037 已实质修复：tests/nfr/test_secret_scan.py 现为 `FAKE_KEY = "sk-" + "0" * 32`（运行期拼接、可被 `sk-[A-Za-z0-9_\-]{20,}` 命中）与 `INJECTED_KEY = "sk-" + "abcdef" * 4`，两个用例开头都有前置自检 `assert _scan(FAKE_KEY) == [FAKE_KEY]` / `assert _scan(INJECTED_KEY) == [INJECTED_KEY]`；四面循环内改为两条无条件断言 `assert _scan(text) == []` 与 `assert FAKE_KEY not in text, f"{name} 回显了密钥值（口径为零明文）"`，原来的 `or name == "stdout"` 短路已删除。其余强度维持：TC-014 9 键集合相等、_assert_error_contract 统一三段式+error_hint 同源同值、TC-019 32000/32001 精确构造、TC-044/045/046 断言 `sleep_calls == [1.0, 2.0]`、TC-059 逐字节注入+哨兵 st_mtime_ns、TC-065 行差异边界均有覆盖。 |
| req-code-reviewer | TR-03 未修改产品代码或绕过产品逻辑 | pass | 本轮「测试代码改动（仅测试文件）」diff 仍为 28 个文件且全部位于 tests/**；src/chat_harness/* 只出现在「全部改动文件（仅路径）」对照清单，diff 内无产品代码行变动（页面 18 起至末页均为 tests/ 下文件）。用例仍经真实 cli.main + 真本地桩（127.0.0.1）驱动，注入点为 IF-002/IF-032 既有构造参数；验收侧无 monkeypatch 产品内部，InProcessTransport 只实现 post_json。 |
| req-code-reviewer | TR-04 覆盖关键 REQ/TP，且与测试计划一致 | pass | F-038 已实质修复：test-plan v2 §1 原则 2 改为「进程内替身仅用于两类必须让回复内容随请求变化的判定：①多轮上下文承接（TC-016/TC-017）、②上下文长度边界（TC-019）」，并说明替身不绕过被测逻辑；§4 TC-016/TC-017/TC-019 的前置列同步标注「§1 原则 2① / ②」；§6.1/§6.4 也改为准确表述。代码侧实际用法与之一致（TC-016/TC-017/TC-019 用 acc.InProcessTransport，TC-018 用 ok_stub 真实桩）；TC-010 的计划预期也同步改为「错误表恰 8 行、退出码集合 {2,3,4,5,6,8,9,10} + 启动器四行」，与实现逐字对得上；70 TC/72 执行项与 §4.1（12/14+12+15+16+15）仍完全一致。 |
| req-code-reviewer | TR-05 可维护、无重复/脆弱断言/调试残留 | pass | 无调试残留（无 print/pdb/breakpoint）；tmp_path 逐例新建并 rmtree；make_stub 统一 close。两条非阻塞建议也已落实：test_tc010 改为按列解析 README 表（section split + 三列/数字列过滤 + 恰 8 行 + 退出码集合）与启动器逐行断言（`@echo off`、`set "pythonpath=%~dp0src"`、`python -m chat_harness %*`、`exit /b %errorlevel%`），不再靠弱化子串；StubPlan.turn_at 改为 repeat_last=False 时抛带说明的 RuntimeError，两个分支语义不同（见 summary 中预留的诊断性建议）；辅助函数 _percentile 在 acceptance 与 nfr 各一份，职责独立、无隐式共享状态。 |

## 评审意见

无。
