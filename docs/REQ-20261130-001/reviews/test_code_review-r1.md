# 测试代码评审 评审 r1

- 需求：REQ-20261130-001
- 被评审交付件：test-plan
- 交付件哈希：2860daecbf96a6f0bfd81c916cfbecbd53edd5bef4863867fc78592e473cdb39:8c597d92a06c724f007f524ba1935beb0a042f5e64169c69926f12ba06e0c8de
- 必需评审人：req-code-reviewer
- 状态：changes_requested
- 更新时间：2026-11-30T18:06:53.959Z

## 评审结论

| 评审人 | 结论 | 摘要 | 时间 |
|---|---|---|---|
| req-code-reviewer | changes_requested | 测试代码整体质量高：5 个验收文件按风险面（A 启动/B 对话/C 命令与记录/D 错误重试/E 安全 NFR）分组，函数名与块注释逐条挂 TC/TP/REQ，70 条 TC / 72 执行项与 test-plan §4.1 的 12/14+12+15+16+15 完全一致；断言以集合相等（事件行 9 键）、正则（记录文件名/ts）、计数（请求数/记录行数/文案次数）、同源同值（error_hint = 错误块「下一步」）为主，边界覆盖到位（4000/4001、32000/32001、重试 [1.0,2.0]、逐字节注入向量 + 哨兵 mtime）；本阶段 diff 仅含 tests/**，未改产品代码、未 monkeypatch 产品内部，替身只实现 post_json 与产品既有的构造注入点。 但存在 2 条必须闭环的实质意见：①tests/nfr/test_secret_scan.py::test_scan_runtime_outputs 的 `assert FAKE_KEY not in text or name == \"stdout\"` 使 stdout 分支恒真，与注释「密钥值绝不回显」和 test-plan §7.4 的零明文口径相反（major, reliability）；②test-plan §1 原则 2 声明「仅上下文长度边界用进程内替身」，而 TC-016/TC-017 实际也用 InProcessTransport，计划与实现口径需统一（major, traceability）。另有 2 条非阻塞建议供作者酌情处理、不作为阻塞项：test_tc010 的 `assert \"exit\" in launcher.lower()` 表达过弱且 README 断言绑定 `\| {code} \|` 版式；tests/support/stub_server.py::StubPlan.turn_at 的 repeat_last 两分支同值（标志位失效）。因存在未闭环 major，结论为 changes_requested。 | 2026-11-30T18:00:23.831Z |

## 评审依据（插件提供的材料摘要）

| 评审人 | 材料摘要 sha256 |
|---|---|
| req-code-reviewer | 340524e40a796d890b124c75a619ebaf38f6dbff462ed98dc0379ca840079181 |

## 检查清单证据

| 评审人 | 检查项 | 结果 | 证据 |
|---|---|---|---|
| req-code-reviewer | TR-01 测试代码可读、结构清晰、命名明确 | pass | tests/acceptance/ 5 个文件按风险面分组且模块 docstring 标注覆盖范围（如 test_acc_a_startup.py 开头「覆盖：TC-001～TC-012（TP-001～TP-006、TP-009、TP-037、TP-039；REQ-001/REQ-006/REQ-011）」）；函数名带 TC 前缀+语义（test_tc001_env_sources_and_request_reaches_stub、test_tc044_rate_limit_exhausted、test_tc059_injection_vectors_are_data_not_commands）；每例前有 `# --- TC-xxx / TP-xxx / REQ-xxx：判定要点 ---` 块注释；辅助层集中于 tests/support/acceptance.py（run_harness/events/token_lines/git_tracked_files）并有 docstring 说明职责与授权边界。 |
| req-code-reviewer | TR-02 断言明确，覆盖正常、异常、边界 | fail | 正常/异常/边界大体扎实：test_acc_b TC-014 用 9 键集合相等 `assert set(event) == {turn,time,model,base_url_source,elapsed_ms,first_delta_ms,tokens_in,tokens_out,status}`；test_acc_d 的 _assert_error_contract 统一断言退出码+三段式+无完整密钥+无半条记录+无 token 行+`event.get("error_hint") == _next_step_of(run.stderr)` 同源同值；TC-019 用 4000×3+3999+1 精确构造 32000/32001；TC-044/045/046 断言 `clock.sleep_calls == [1.0, 2.0]`；TC-059 断言 content 逐字节相等且哨兵 st_mtime_ns 不变。但 tests/nfr/test_secret_scan.py::test_scan_runtime_outputs 写 `assert FAKE_KEY not in text or name == "stdout"`，stdout 分支恒真（见 finding），该断言对其声称的安全口径不能失败。 |
| req-code-reviewer | TR-03 未修改产品代码或绕过产品逻辑 | pass | 本阶段「测试代码改动（仅测试文件）」diff 覆盖 28 个文件，全部位于 tests/**；src/chat_harness/* 只出现在「全部改动文件（仅路径）」对照清单中，未在本阶段 diff 内被修改。用例经真实 cli.main 驱动（drivers.run_cli → cli_module.main(lines, transport=, clock=, record_dir=, config_path=, replace_hook=, fault=)），注入点均为 design-p2 IF-002/IF-032 已定义的测试构造参数；验收侧未 monkeypatch 任何产品函数，InProcessTransport 只实现 post_json 契约；桩为 127.0.0.1 真实端口（stub_server.start）。 |
| req-code-reviewer | TR-04 覆盖关键 REQ/TP，且与测试计划一致 | fail | 覆盖与计数一致：A 文件 12 例（TC-006 参数化 3 → 14 执行项）、B 12、C 15、D 16、E 15，合计 70 TC/72 项，与 test-plan §4.1 表「12/14+12+15+16+15=70/72」完全吻合；TC-040～048/049/054、TC-055(X21)、TC-062～070 均在 diff 中可逐条定位；test-plan §4.2 的 TP-001～043 ↔ TC 映射与各文件 docstring 标注一致。偏离：test-plan §1 原则 2 声明「仅『上下文长度边界』用进程内替身传输」，但 test_acc_b 的 TC-016、TC-017 也使用 acc.InProcessTransport（见 finding）。 |
| req-code-reviewer | TR-05 可维护、无重复/脆弱断言/调试残留 | pass | 无调试残留（无 print/pdb/breakpoint）；tests/conftest.py 的 tmp_path 每例新建并 shutil.rmtree 清理，无跨用例共享可变状态；桩服务以 make_stub 夹具统一 close，acceptance 每例独立临时记录目录；无脆弱时间断言（延迟分位阈值 3000/6000ms、耗时中位数 20000ms 对栈内桩余量充足）。两处非阻塞建议（不计入阻塞项）：tests/acceptance/test_acc_a_startup.py::test_tc010 的 `assert "exit" in launcher.lower()` 表达过弱、README 断言绑定 `\| {code} \|` 表格版式；tests/support/stub_server.py::StubPlan.turn_at 中 repeat_last 两个分支同为 return turns[-1]，标志位失效。 |

## 评审意见

| ID | 级别 | 类别 | 位置 | 描述 | 建议 | 负责人 | 状态 | 闭环说明 |
|---|---|---|---|---|---|---|---|---|
| F-037 | major | reliability | tests/nfr/test_secret_scan.py::test_scan_runtime_outputs | 断言逻辑写反导致安全口径恒真：`for name, text in outputs.items(): assert _scan(text) == [] ...; assert FAKE_KEY not in text or name == "stdout"`。由于 `or name == "stdout"`，当 name 为 "stdout" 时整条断言恒为真，即使密钥值被回显到标准输出也不会失败；这与同处注释「密钥值绝不回显」以及 test-plan §7.4/REQ-010「stdout/stderr/记录/事件行 0 处密钥值」的判定口径相反。注意 `_scan` 用的是 `sk-[A-Za-z0-9_\-]{20,}`，短伪值 `sk-fake-key`（sk- 后仅 8 字符）不匹配，因此该句是用例中唯一针对「密钥值本身」的检查，它失效后本用例对密钥回显没有实际判定力（验收套件 TC-058 另有强断言可缓解，但不能替代本用例自身的声明）。 | 对四个输出面一律要求不出现密钥值，例如 `assert FAKE_KEY not in text, f"{name} 回显了密钥值"`（删除 `or name == "stdout"`）；若确有历史原因，则在用例 docstring 写明被豁免的字段与理由，避免留下与注释相反的可通行分支。 | req-tester | closed | 已修复于提交 bfb6b57（tests/nfr/test_secret_scan.py）：①伪密钥改为运行期拼接的 `"sk-" + "0"*32`（可被完整密钥正则命中、显然非真实密钥，且源码无字面量→三类仓库扫描仍 0 命中），注入伪密钥改为 `"sk-" + "abcdef"*4`；②`test_scan_runtime_outputs` 增加前置自检 `assert _scan(FAKE_KEY) == [FAKE_KEY]`，防"正则命中不了伪值→用例恒真"的回归；③删除 `or name == "stdout"` 短路，对 stdout/stderr/record/events 四面统一做**无条件** `FAKE_KEY not in text` 与 `_scan(text) == []`；④错误分支用例对 stdout/stderr 均无条件断言完整伪密钥不出现且呈现 `sk-****`。已本地验证：tests/nfr 10 项通过、全量 349 项通过。 |
| F-038 | major | traceability | tests/acceptance/test_acc_b_conversation.py::test_tc016_multi_turn_context_is_carried、test_tc017_reset_clears_context（对照 test-plan.md §1 原则 2） | 测试计划 §1 设计原则 2 明确写「全部用例经真实 `cli.main`（真实 HTTP 传输 + 本地桩）驱动；**仅『上下文长度边界』用进程内替身传输**（属测试替身，不绕过被测逻辑）」，但 TC-016（多轮上下文携带）与 TC-017（/reset 清空上下文）实际使用 `acc.InProcessTransport()`（`base_url="http://in-process.invalid/v1"`），并非只有上下文长度边界 TC-019 使用替身。实现本身不违反产品逻辑（替身只实现 post_json，上下文组装仍由产品完成），但与计划的自述口径不一致，使后续按计划复核「哪些用例走真实网络桩」时判断失真，也使 TR-04「与测试计划一致」无法逐条成立。 | 二选一并保持一致：①用 `make_stub` + 本地桩改写 TC-016/TC-017（回复文本可控，可保留「历史：… \| …」断言）；②修正 test-plan §1 原则 2 与 §6.4 的表述为「上下文类用例使用进程内替身传输，仅验证上下文组装不依赖网络形态」，并在 TC-016/TC-017 用例说明中标注替身用途。 | req-tester | closed | 采用方案 (b)：修正 test-plan §1 原则 2 的表述并说明理由，已重新提交 test-plan v2（哈希 47c97298e668）。新表述明确进程内替身仅用于两类"必须让回复内容随请求变化"的判定：①多轮上下文承接（TC-016/TC-017，固定剧本桩无法证明"回复随历史变化"，这是 REQ-003 验收核心）；②上下文长度边界（TC-019，精确控制回复字符数）；并声明替身仍走 cli.main 全链路、真实会话状态与记录写盘，不绕过被测逻辑。同步更新 §4 TC-016/TC-017 前置、TC-019 前置与 §6.1 网络行；未改产品代码。 |
