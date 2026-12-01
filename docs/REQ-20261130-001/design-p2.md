# 第二阶段需求设计

> 需求：REQ-20261130-001 可对话 Harness（deepseek-flash 测试）
> 阶段：design_p2（第二阶段设计），版本 **v3**（依据二阶段评审 r1 的 F-027～F-034 与 r2 的 **F-035/F-036** 修订：r1 为 A 孤立用例/追踪矩阵、B 事件行键集与 status 四值、C 注入向量逐字节保真、D 计数与清单一致；r2 为 E NFR→DTC 交叉引用补齐（N5→DTC-024、N18→DTC-019）与 F 边界表行数口径统一为 16 行；并采纳非阻塞建议「`stream_options` 被 4xx 拒绝时按缺失用量降级」及「X21 与 P1 §5.4 的关系说明」）
> 输入基线：clarification.md **v4**（哈希 `15f6f7f84bb1`）；design-p1.md **v4**（哈希 `fef38db3a08d`）
> 代码目录：`D:\codetest\chat-harness`（项目根；git 仓库）
> 角色约束：本阶段只做代码级详细设计（模块/文件、接口、错误码、流程、状态、NFR 实现、白盒与功能测试设计、追踪矩阵）；**不写实现代码**、不修改其它交付件、不推进阶段。
> 承接声明：本文件逐项承接 design-p1 的 **14 个 FP**、**43 个 TP（TP-001～TP-043）**、**§7.8 的 20 行 NFR**、**§5.2/§5.3 的 51 条状态转移**；不新增需求能力，不与冻结口径冲突（六类错误 + 4xx 兜底 = 7 类 / 8 个非零退出码 2/3/4/5/6/8/9/10、429 先于通用 4xx 兜底、超长输入保留语义、记录原子替换 + N0/N≥1 降级分支、输入缓冲优先级、只读降级口径）。

---

## 1. 设计范围与输入

### 1.1 输入基线

| 输入 | 版本 | 哈希 | 本阶段用法 |
|---|---|---|---|
| clarification.md | v4 | `15f6f7f84bb1` | 11 条 REQ、19 类范围外、20 行 NFR、§6.4 错误与边界判定点、§8 状态与流程 |
| design-p1.md | v4 | `fef38db3a08d` | 14 个 FP、43 个 TP、§5.2～§5.5 状态机与守卫、§6 可靠性、§7 DFX、§7.8 NFR 20 行、§1.4 固定边界值、§1.5 补充边界 |
| feasibility.md | v4 | `28f8f7a1c7f4` | 条件 C1～C6（外部前置，不由代码实现） |

### 1.2 本阶段新增的设计决策（只落到实现路径，不改任何验收语义）

| 决策项 | 取值 | 约束来源 | 是否新增需求能力 |
|---|---|---|---|
| 运行时 / 语言 | Python 3.11+（Windows 本机） | P1 §1.2、A7/D6 | 否 |
| 运行时依赖 | **仅标准库**（`http.client`、`socket`、`json`、`os`、`pathlib`、`secrets`、`datetime`） | P1 §1.2「零第三方运行时依赖」 | 否 |
| 测试期依赖 | `pytest>=7.4,<9`、`pytest-cov>=4.1,<6`（一次性联网安装，不进运行时） | P1 §1.2、NFR 覆盖率 ≥70% | 否 |
| 并发模型 | **单线程同步**（无 asyncio、无线程池）：超时全部由 `socket` 超时 + 可注入时钟实现，Ctrl+C 由主线程 `KeyboardInterrupt` 承接 | A1 单用户单会话；P1 §6.2 超时口径 | 否 |
| 包布局 | `src` 布局，包名 `chat_harness`；`harness.cmd` 设置 `PYTHONPATH` 后 `python -m chat_harness` | P1 §1.4（入口命令名 `harness` 由设计固定，启动器形式由二阶段定） | 否 |
| 服务协议 | OpenAI 兼容 `POST {base_url}/chat/completions`，`stream: true` + `stream_options.include_usage: true`；**若服务端以 4xx 明确拒绝该参数，按「未返回用量」降级处理、会话不终止（见 §6.2 X21，属载荷兼容预检、不参与错误类目判定）** | P1 §1.2 服务协议选型；REQ-008 缺失用量口径 | 否（兼容处理，非新功能） |
| 默认服务地址常量 | `https://api.deepseek.com/v1`（**唯一一处默认值定义**，可被 `--base-url` / `DEEPSEEK_BASE_URL` / 本地配置覆盖） | P1 §1.4「来源优先级」，REQ-001/A8 | 否（P1 只写"服务方默认地址"，此处给出可判定常量） |
| 新增文件路径（运行时） | `%USERPROFILE%\.harness\config.json`、`%USERPROFILE%\.harness\records\` | P1 §1.4 已固定 | 否 |
| 记录文件名 | `session-<YYYYMMDD-HHMMSS>-<4位小写十六进制>.jsonl` | P1 §1.4「每会话一个文件、会话可区分」 | 否（细化命名） |
| 测试钩子 | 只作为**构造函数参数**存在于模块与测试资产中，**产品不提供任何开关/环境变量** | P1 §7.5 注入点 | 否（不构成产品配置项） |

### 1.3 本阶段不涉及

不写实现代码；不做性能优化实现；不做部署脚本与 CI 编排；不修改 clarification.md / feasibility.md / design-p1.md。所有 P1 已固定的数值（4000 字符、32,000 字符、10s/60s/30s、1s→2s、退出码 0～10）**原样承接，不重定**。

---

## 2. 模块与文件清单

项目根 = `D:\codetest\chat-harness`（清除 `.requirements/`、`docs/` 残留快照后的干净仓库）。所有路径均为相对项目根的仓库内路径。

### 2.1 模块清单（MOD）

| ID | 路径 | 职责 | 对应FP |
|---|---|---|---|
| MOD-001 | `harness.cmd`、`src/chat_harness/__main__.py`、`src/chat_harness/cli.py` | 进程入口与编排：命令行参数解析、`--help` 中断点、TTY 守卫、把退出码作为进程返回值；不做业务判定 | FP-001、FP-002、FP-006、FP-014 |
| MOD-002 | `src/chat_harness/config.py` | 配置装载与来源判定：命令行 > 环境变量 > 本地配置 > 内置默认；密钥只进内存；默认常量唯一来源 | FP-001 |
| MOD-003 | `src/chat_harness/redact.py` | 统一脱敏：`sk-` 前缀串 → `sk-****`；幂等；提供跨写块边界的脱敏写入器 | FP-013 |
| MOD-004 | `src/chat_harness/errors.py` | 错误类目、退出码枚举、判定优先级（429 先于 4xx 兜底）、文案模板（类别+原因+下一步）、可重试标记 | FP-009 |
| MOD-005 | `src/chat_harness/transport.py` | HTTP 传输：连接超时 10s、单次尝试 60s、段间空闲 30s；返回状态码/响应头/字节迭代器；把传输层失败归一为 `TransportError(kind = CONNECT 或 READ_TIMEOUT 或 READ_RESET)` | FP-004、FP-007 |
| MOD-006 | `src/chat_harness/stream_parser.py` | 响应形态判定（SSE / 整段 JSON）、SSE 增量解析（跨块重组、`[DONE]`、usage 帧）、整段 JSON 解析 | FP-007、FP-008、FP-011 |
| MOD-007 | `src/chat_harness/llm_client.py` | 单轮调用编排：组包、发请求、首段打点、增量回调、重试决策与等待、重试前丢弃部分内容、降级标记、用量提取、`stream_options` 被拒时的参数兼容降级 | FP-004、FP-007、FP-008、FP-010、FP-011 |
| MOD-008 | `src/chat_harness/session.py` | 会话上下文（内存 messages）、轮次计数、上下文估算守卫、用量累计（缺失按 0 且标记不可用） | FP-005、FP-011 |
| MOD-009 | `src/chat_harness/commands.py` | 命令表**单一来源**（三命令 + 启动参数说明），解析函数与 `help_text()` 共用同一张表 | FP-006、FP-014 |
| MOD-010 | `src/chat_harness/input_guard.py` | 输入守卫与输入缓冲：缓冲优先级（优先于空输入）、空输入、超长 4000 字符（回显+暂存+原样重发）、未定义斜杠命令判定 | FP-003 |
| MOD-011 | `src/chat_harness/record.py` | 会话记录：JSONL 序列化、每轮"临时文件 + 原子替换"、三态降级（可写 / 启动期只读 / 中途失败 N=0 / 中途失败 N≥1）、仅在有真实文件时给路径 | FP-012 |
| MOD-012 | `src/chat_harness/render.py` | 终端呈现：启动自检块、请求级事件行、token 行、错误块（三段式）、降级提示、退出摘要；关键信息以文字标注、不依赖颜色 | FP-004、FP-007、FP-011、FP-014 |
| MOD-013 | `src/chat_harness/app.py` | 交互循环与会话状态机编排：自检→就绪→请求中→流式输出中→重试等待中→终态；三类异常分流；副作用顺序固定（先落盘后打印 token 行） | FP-002、FP-004、FP-005、FP-006、FP-008、FP-012 |
| MOD-014 | `src/chat_harness/clock.py` | 可注入时钟：`now()` / `monotonic()` / `sleep()`；`FakeClock` 用于验证 1s→2s 递增而不真实等待 | FP-010 |
| MOD-015 | `src/chat_harness/lockfile.py` | `.active-session.lock` 仅用于第二实例提示，不阻断；退出时只删自己创建的锁 | FP-012 |
| MOD-016 | `pyproject.toml`、`README.md`、`src/chat_harness/__init__.py` | 工程装配与中文文档：包元数据、pytest/coverage 配置、零运行时依赖声明、README（环境变量/首次使用/七类错误/锁文件残留说明） | FP-014 |
| MOD-017 | `tests/`（`conftest.py`、`unit/`、`functional/`、`nfr/`、`support/stub_server.py`、`support/drivers.py`） | 测试资产：桩服务（SSE/JSON/错误/延迟/缺 usage/错误体注入）、暂停替身驱动、假时钟、临时目录夹具；**非产品功能** | FP-004、FP-010、FP-012（仅测试期验证支撑） |

### 2.2 分层与职责边界（沿用 P1 §7.4 四层 + 横切，落到文件）

| 层 | 模块 | 边界规则 |
|---|---|---|
| 配置层 | MOD-002 | 唯一持有默认值与来源判定；改模型名/地址只动本文件 1 处（NFR 模型边界） |
| 服务层 | MOD-005、MOD-006、MOD-007 | 不感知终端、不写文件、不改会话；只返回结果或抛 `AppError`/`TurnCancelled` |
| 会话层 | MOD-008、MOD-009、MOD-010、MOD-011、MOD-015 | 不打印、不组 HTTP 包；接收回调或返回结构化结果 |
| 呈现层 | MOD-012、MOD-001 | 只做格式化与 I/O；不含判定逻辑（命令解析、错误分类均在对应模块） |
| 横切 | MOD-003（脱敏）、MOD-004（退出码与类目） | **各只有一处定义**；任何输出面必须经 MOD-003、任何失败必须经 MOD-004 分类 |

### 2.3 完整文件清单（交付给开发的落地清单）

```
harness.cmd
pyproject.toml
README.md
src/chat_harness/__init__.py
src/chat_harness/__main__.py
src/chat_harness/cli.py
src/chat_harness/config.py
src/chat_harness/redact.py
src/chat_harness/errors.py
src/chat_harness/transport.py
src/chat_harness/stream_parser.py
src/chat_harness/llm_client.py
src/chat_harness/session.py
src/chat_harness/commands.py
src/chat_harness/input_guard.py
src/chat_harness/record.py
src/chat_harness/render.py
src/chat_harness/app.py
src/chat_harness/clock.py
src/chat_harness/lockfile.py
tests/conftest.py
tests/unit/test_config.py
tests/unit/test_redact.py
tests/unit/test_errors.py
tests/unit/test_transport.py
tests/unit/test_stream_parser.py
tests/unit/test_llm_client.py
tests/unit/test_session.py
tests/unit/test_commands.py
tests/unit/test_input_guard.py
tests/unit/test_record.py
tests/unit/test_render.py
tests/unit/test_lockfile.py
tests/functional/test_startup.py
tests/functional/test_conversation.py
tests/functional/test_record_and_exit.py
tests/nfr/test_latency_and_cost.py
tests/nfr/test_secret_scan.py
tests/support/stub_server.py
tests/support/drivers.py
```

> 说明：`src/chat_harness/` 下共 **17 个 `.py` 文件**（MOD-001 含 `__main__.py` + `cli.py` 两个；MOD-002～MOD-015 各一个；MOD-016 含 `__init__.py` 一个），其中 `__init__.py` 仅暴露版本号、不含逻辑；`tests/` 下共 **20 个测试文件**（`conftest.py` 1 + `unit/` 12 + `functional/` 3 + `nfr/` 2 + `support/` 2）。**不新增 P1 未出现的产品能力文件**（无日志文件模块、无 `/usage` 模块、无删除/清理模块）。
>
> **计数核对（逐项对齐 §2.1/§4.3/§9/§10 清单）**：源码 `.py` **17** = 2（MOD-001）+ 14（MOD-002～MOD-015）+ 1（MOD-016 的 `__init__.py`）；测试文件 **20** = 1（conftest）+ 12（unit）+ 3（functional）+ 2（nfr）+ 2（support）；工程文件 **3** = `harness.cmd` + `pyproject.toml` + `README.md`。三个数字在 §4.3（影响面）、§5.1（新建变更点）、§12.5（构建/测试命令覆盖范围）与本处**完全一致**。

---

## 3. 接口设计

### 3.1 退出码契约（唯一定义在 MOD-004，全流程引用）

| 退出码 | 语义 | 类目归属 | 可否重试 | 由谁产生 |
|---|---|---|---|---|
| 0 | 正常（含重试后成功、含记录只读降级） | — | — | MOD-013 正常返回 |
| 1 | 内部错误 | 设计补充（**不计入 REQ-006 六类**） | 否 | MOD-013 兜底捕获 |
| 2 | 配置错误 | REQ-006 六类之一 | 否 | MOD-004 / MOD-002 |
| 3 | 鉴权失败（401/403） | 六类之一 | 否 | MOD-004 |
| 4 | 网络不可达（连接阶段失败） | 六类之一（网络类-连接失败） | 否 | MOD-004 / MOD-005 |
| 5 | 模型名不被接受 | 六类之一 | 否 | MOD-004 |
| 6 | 限流耗尽（429 重试 2 次后仍 429） | 六类之一（限流） | 是（2 次） | MOD-007 / MOD-004 |
| 7 | 非交互输入 | 设计补充（不计入六类） | 否 | MOD-001 |
| 8 | 服务端错误耗尽（5xx 重试 2 次后仍 5xx） | 六类之一 | 是（2 次） | MOD-007 / MOD-004 |
| 9 | 超时耗尽（请求已发出后超时，重试 2 次仍超时） | 六类之一（网络类-超时耗尽） | 是（2 次） | MOD-007 / MOD-004 |
| 10 | 其它 4xx（400/404/422 等，**明确排除** 401/403、429、模型相关 4xx） | 六类之外的兜底 | 否 | MOD-004 |

**类目计数口径（与 P1 §5.4 完全一致）**：REQ-006 六类 + 其它 4xx 兜底 = **7 类**；网络类按"连接失败 4 / 超时耗尽 9"细分，故 **7 类映射 8 个非零退出码 2/3/4/5/6/8/9/10**；7（非交互）与 1（内部错误）单独列出、不计入六类。

### 3.2 接口清单（IF）

| ID | 模块 | 签名 | 入参 | 出参 | 错误码 |
|---|---|---|---|---|---|
| IF-001 | MOD-001 | `cli.parse_argv(argv: Sequence[str]) -> Options` | `argv`（不含程序名） | `Options(help: bool, model: str 或 None, base_url: str 或 None)` | `ConfigError`→退出码 2（未知参数、缺参数值） |
| IF-002 | MOD-001 | `cli.main(argv, *, stdin, stdout, stderr, env, transport=None, clock=None, record_dir=None) -> int` | 注入点全为关键字参数，默认取 `sys/os`；`transport/clock/record_dir` 为测试注入 | 进程退出码 0～10；**不向调用方抛异常**（`BaseException` 除外） | 返回 0/1/2/3/4/5/6/7/8/9/10 |
| IF-003 | MOD-001 | `cli.check_interactive(stdin) -> None` | 标准输入流 | `None` | `NonInteractiveError`→退出码 7 |
| IF-004 | MOD-002 | `config.load_config(options: Options, env: Mapping[str,str], config_path: Path 或 None=None) -> EffectiveConfig` | 解析后选项、环境变量、本地配置路径（默认 `%USERPROFILE%\.harness\config.json`） | `EffectiveConfig(api_key, key_source, model, model_source, base_url, base_url_source, record_dir, config_path)`；来源取值 ∈ {默认配置, 启动参数, 环境变量, 本地配置} | `ConfigError`→退出码 2 |
| IF-005 | MOD-002 | `config.resolve(cli_value, env_name, env, file_value, default, label) -> tuple[str, Source]` | 四类来源值 | `(生效值, 来源)` | 无（纯函数） |
| IF-006 | MOD-002 | `config.read_file_config(path: Path) -> dict[str,str]` | 路径 | 字典（键 `api_key`/`model`/`base_url`；未知键忽略） | `ConfigError`→2（JSON 损坏、非对象、无读权限） |
| IF-007 | MOD-002 | `config.validate(cfg: EffectiveConfig) -> None` | 生效配置 | `None` | `ConfigError`→2（密钥空、模型名空/仅空白、地址不可解析或缺 scheme） |
| IF-008 | MOD-003 | `redact.redact(text: str) -> str` | 任意文本 | 脱敏文本；`sk-` 串 → `sk-****`；**幂等** | 无 |
| IF-009 | MOD-003 | `redact.RedactingWriter(raw_stream) -> TextIO` | 原始输出流 | 包装后的写流（跨 `write` 块边界仍脱敏） | 无 |
| IF-010 | MOD-004 | `errors.classify(status: int 或 None, body: bytes 或 None, phase: Phase) -> AppError` | `status`（无响应为 `None`）、响应体（可 `None`）、阶段（CONNECT/READ/PARSE） | `AppError(exit_code, category, reason, next_step, retryable, http_status)` | 返回 `AppError`（不抛） |
| IF-011 | MOD-004 | `errors.AppError.render() -> str` | — | 三段式文本「错误类别：…／原因：…／下一步：…」；`next_step` 即 FP-009 的「下一步建议」唯一来源 | 无 |
| IF-012 | MOD-005 | `transport.post_json(url: str, headers: Mapping[str,str], payload: dict, *, clock: Clock) -> HttpResponse` | 地址、头（含 Authorization，**不落盘不打印**）、JSON 载荷、时钟 | `HttpResponse(status, headers, content_type, iter_bytes())` | `TransportError(kind=CONNECT)`（→4，不重试）；`TransportError(kind=READ_TIMEOUT 或 READ_RESET)`（→9，可重试） |
| IF-013 | MOD-005 | `transport.HttpResponse.iter_bytes(*, idle_timeout: float, attempt_deadline: float, clock: Clock) -> Iterator[bytes]` | 段间空闲 30s、单次尝试 60s 截止 | 字节块迭代器 | `TransportError(kind=READ_TIMEOUT 或 READ_RESET)`，并由 MOD-007 决定丢弃已收内容 |
| IF-014 | MOD-006 | `stream_parser.detect_mode(content_type: str, first_chunk: bytes) -> Mode` | 响应 `Content-Type`、首个字节块 | `Mode.SSE` / `Mode.JSON` | 无（保守判定：无法判定时按 SSE 尝试，首个非 `data:` 块再回落 JSON） |
| IF-015 | MOD-006 | `stream_parser.parse_sse(chunks: Iterable[bytes]) -> Iterator[StreamEvent]` | 字节块流 | `StreamEvent = Delta(text) / Usage(prompt, completion) / Finish(reason) / Done` | `ParseError`→`AppError(1)`（200 但正文不可解析，按内部错误，**不新增类目**） |
| IF-016 | MOD-006 | `stream_parser.parse_whole_json(body: bytes) -> WholeBlock(text, usage)` | 整段响应体 | `WholeBlock` | `ParseError`→`AppError(1)` |
| IF-017 | MOD-007 | `llm_client.complete_turn(messages, cfg, transport, clock, *, on_delta, on_retry, mode_state) -> ChatResult` | 消息列表、配置、传输、时钟、增量回调、重试回调、流式降级状态 | `ChatResult(text, usage, usage_unavailable, first_delta_seconds, elapsed_seconds, retries, degraded, status)` | `AppError`（→3/4/5/6/8/9/10 或 1）；`TurnCancelled`（Ctrl+C，不写记录） |
| IF-018 | MOD-007 | `llm_client.build_payload(model: str, messages: list[Message], *, with_usage_option: bool=True) -> dict` | 模型名、消息、是否携带 usage 参数 | OpenAI 兼容载荷（`stream=true`；`with_usage_option=True` 时附 `stream_options.include_usage=true`；不暴露温度/最大长度配置） | 无（`with_usage_option=False` 仅用于 §6.2 X21 的参数兼容降级重发） |
| IF-019 | MOD-007 | `llm_client.retry_plan(err: AppError, attempt: int) -> RetryDecision(should_retry: bool, delay_s: float)` | 错误、已尝试次数（0 起） | `attempt<2` 且 `err.retryable` → `(True, 1.0/2.0)`；否则 `(False, 0.0)` | 无 |
| IF-020 | MOD-007 | `llm_client.extract_usage(obj: Mapping) -> Usage 或 None` | 解析后对象 | `Usage(prompt, completion)` 或 `None`（字段缺失/为空/非数字） | 无 |
| IF-021 | MOD-008 | `session.Session.append_turn(user_text: str, assistant_text: str, model: str) -> None` | 本轮 user/assistant 文本、模型名 | `None` | 无 |
| IF-022 | MOD-008 | `session.Session.build_messages(next_user_text: str) -> list[Message]` | 下一条用户输入 | 历史 + 当前输入的消息列表（顺序固定 user/assistant 交替） | 无 |
| IF-023 | MOD-008 | `session.Session.estimate_chars(next_user_text: str) -> int` | 下一条输入 | 历史 `content` 字符数之和 + 当前输入字符数 | 无 |
| IF-024 | MOD-008 | `session.Session.reset() -> None` | — | `None`（上下文置空；轮次计数不清零，属会话统计；输入缓冲不受影响） | 无 |
| IF-025 | MOD-008 | `session.UsageLedger.add(prompt: int 或 None, completion: int 或 None) -> UsageDelta` | 本轮用量 | `UsageDelta(prompt, completion, unavailable: bool)`；本轮累加按缺失=0 | 无 |
| IF-026 | MOD-008 | `session.UsageLedger.totals() -> tuple[int,int]`；`.has_unavailable` | — | 累计 `(in, out)`、是否存在缺失轮次 | 无 |
| IF-027 | MOD-009 | `commands.parse(line: str) -> Command 或 None` | 已去行尾的原样输入 | 三命令之一（精确匹配，区分大小写、不接受参数）或 `None` | 无（`None` 由 MOD-010 判为未定义命令或普通消息） |
| IF-028 | MOD-009 | `commands.help_text() -> str` | — | 中文帮助（三命令 + `--model`/`--base-url`/`--help`），与 `COMMANDS` 同源 | 无 |
| IF-029 | MOD-009 | `commands.COMMANDS: tuple[CommandSpec, ...]` | — | `(/help, /reset, /exit)` 三元素**唯一来源** | 无 |
| IF-030 | MOD-010 | `input_guard.evaluate(line: str, buffer: InputBuffer, limits: Limits) -> Verdict` | 输入行、输入缓冲、上限常量 | `Verdict(kind, text, notice)`；`kind` 取值 ∈ RESUBMIT_BUFFER / EMPTY / TOO_LONG / UNDEFINED_COMMAND / COMMAND / MESSAGE；**RESUBMIT_BUFFER 判定先于 EMPTY** | 无 |
| IF-031 | MOD-010 | `input_guard.InputBuffer.set(text)` / `.clear()` / `.is_empty` / `.text` | 文本 | 状态变化 | 无 |
| IF-032 | MOD-011 | `record.RecordWriter.open(record_dir: Path, session_id: str, clock: Clock, *, replace_hook=None, fault=None) -> RecordWriter` | 记录目录、会话号、时钟、测试钩子（仅测试注入） | 写器；启动期不可写时内部状态=DEGRADED_STARTUP | 不抛（降级由状态表达） |
| IF-033 | MOD-011 | `record.RecordWriter.record_turn(user_msg: Message, assistant_msg: AssistantMessage) -> WriteOutcome` | 本轮两条消息 | `WriteOutcome(kind ∈ WRITTEN / SKIPPED / DEGRADED, path, written_turns, notice)` | 不抛（失败转降级态） |
| IF-034 | MOD-011 | `record.RecordWriter.finalize() -> RecordSummary` | — | `RecordSummary(written_turns, path: Path 或 None, state, note: str 或 None)`；`path` **仅当文件真实存在** | 无 |
| IF-035 | MOD-011 | `record.serialize_line(*, ts, session, role, content, model, tokens=None, usage_unavailable=False) -> str` | 字段 | 单行 JSON（`ensure_ascii=False`，无换行） | 无 |
| IF-036 | MOD-012 | `render.startup_block(cfg) -> str` | 生效配置 | 四行启动块（模型/服务地址/记录状态/`/help` 提示） | 无 |
| IF-037 | MOD-012 | `render.event_line(ev: TurnEvent) -> str` | 单轮事件 | `键=值` 单行。**固定键集（以 P1 §6.3 为准）**：`turn`、`time`、`model`、`base_url_source`、`elapsed_ms`、`first_delta_ms`、`tokens_in`、`tokens_out`、`status`；**条件键**：错误轮追加 `error_category`（错误类别）与 `error_hint`（下一步建议，取自 `AppError.next_step`，FP-009 模板唯一来源），重试轮追加 `retries`。**status 四值（P1 §6.3 冻结）**：`ok` / `retry` / `degraded` / `error`，优先级 `error > retry > degraded > ok`：`error`=本轮以失败终止（R21～R27、R29）；`retry`=最终成功但发生过 ≥1 次重试；`degraded`=最终成功、无重试、以整段输出呈现（R16/STR-2）；`ok`=首试成功且流式正常。重试与降级同时发生时取 `retry`，`retries` 仍暴露次数，降级仍以「已降级为整段输出」提示与输出形态可观察（信息不丢失） | 无 |
| IF-038 | MOD-012 | `render.token_line(delta, totals, unavailable) -> str` | 本轮增量、累计、是否缺失 | `tokens: 本轮 输入 X / 输出 Y　累计 输入 A / 输出 B`；缺失时「用量不可用（服务端未返回）」 | 无 |
| IF-039 | MOD-012 | `render.error_block(err: AppError) -> str` | 错误对象 | 三段式 + `退出码：N` | 无 |
| IF-040 | MOD-012 | `render.summary(turns, totals, unavailable, record_summary) -> str` | 轮数、累计、缺失标记、记录摘要 | 摘要三态文案（可写给路径／启动期与 N=0 给"本次会话无记录留存"／N≥1 给真实路径 + "第 N 轮后未再记录"） | 无 |
| IF-041 | MOD-012 | `render.degraded_notice(kind) -> str` | 降级类型 | 流式降级「已降级为整段输出」／记录降级三类文案 | 无 |
| IF-042 | MOD-013 | `app.run(io: AppIO, deps: Deps) -> int` | 注入的输入输出流与依赖（config/session/record/clock/transport/mode_state） | 退出码 | 返回 0/1/3/4/5/6/8/9/10（2/7 在 MOD-001 更早产生） |
| IF-043 | MOD-013 | `app.handle_turn(text, *, io, deps) -> TurnResult` | 通过守卫的消息文本 | `TurnResult(status ∈ ok/retry/degraded/cancelled/error, ...)`；副作用顺序：结算用量→落盘→打印 token 行 | `AppError` 上抛给 `run()` 决定退出 |
| IF-044 | MOD-014 | `clock.Clock.now() -> datetime` / `.monotonic() -> float` / `.sleep(seconds: float) -> None` | — | 时间/等待 | `KeyboardInterrupt` 由上层捕获（取消本轮） |
| IF-045 | MOD-014 | `clock.FakeClock(advance_on_sleep=True) -> FakeClock` | — | `sleep` 记录调用序列并推进虚拟时间，不真实等待 | 无 |
| IF-046 | MOD-015 | `lockfile.acquire(record_dir: Path, session_id: str) -> LockHandle(created: bool, hint: str 或 None)` | 记录目录、会话号 | `created=True` 表示本实例创建；`False` 时 `hint` 为第二实例提示文案 | 不抛（创建失败视为无锁、仅跳过提示） |
| IF-047 | MOD-015 | `lockfile.LockHandle.release() -> None` | — | `None`；**只删自己创建的锁** | 不抛 |
| IF-048 | MOD-016 | `harness.cmd` 命令契约 | `harness [--model NAME] [--base-url URL] [--help]` | 透传进程退出码；设置 `PYTHONPATH=%~dp0src` 后执行 `python -m chat_harness %*` | 0～10 |
| IF-049 | MOD-017 | `stub_server.start(plan: StubPlan) -> StubHandle(base_url, requests, chunk_timestamps)` | 桩剧本（状态码序列、延迟、SSE 段数、usage 有无、错误体、限速） | 桩句柄（真实本地端口、收到请求体列表、段到达时间戳） | 无（测试资产） |

### 3.3 关键数据结构（跨模块共享，均为不可变或单写者）

| 结构 | 归属 | 字段 | 生命周期 |
|---|---|---|---|
| `EffectiveConfig` | MOD-002 | `api_key`（内存 only）、`key_source`、`model`、`model_source`、`base_url`、`base_url_source`、`record_dir`、`config_path` | 进程内只读，构造后不再修改 |
| `Message` | MOD-008 | `role(user/assistant)`、`content` | 仅内存；进程退出丢弃 |
| `UsageLedger` | MOD-008 | `in_total`、`out_total`、`unavailable_turns` | 进程内单写者（MOD-013） |
| `StreamModeState` | MOD-013 持有、MOD-007 读改 | `degraded: bool`（一次性标记） | 会话级 |
| `InputBuffer` | MOD-010 | `text: str 或 None` | 会话级；`/reset` 不清 |
| `RecordWriter` | MOD-011 | `lines: list[str]`、`written_turns: int`、`state ∈ WRITABLE/DEGRADED_STARTUP/DEGRADED_MID`、`target: Path` | 会话级，单线程写 |
| `TurnEvent` | MOD-012 | 固定键 `turn/time/model/base_url_source/elapsed_ms/first_delta_ms/tokens_in/tokens_out/status`（status 四值 ok/retry/degraded/error）；条件键 `error_category`、`error_hint`（仅错误轮）、`retries`（仅重试轮），见 IF-037 | 每轮一次性 |
| `.active-session.lock` | MOD-015 | 会话号 + 进程号（仅提示用） | 进程生命周期 |

---

## 4. 代码现状与影响分析

### 4.1 工具与回退（必填项）

| 项 | 结论 |
|---|---|
| 期望工具 | `ci_codegraph_explore`、`ci_codegraph_query`、`ci_codegraph_impact`、`ci_ast_search` |
| 实际可用 | **均不可用**：本 preset 未挂载 `ci_*` 工具族（可用工具为 `read` / `grep` / `glob` / `todo_write` / `ask_user_question` 及需求流程工具）；亦无 shell 工具 |
| 回退方式 | `glob` 全量枚举 + `grep` 源码特征扫描 + `read` 读取文件；全部以**绝对路径基准**执行，结果可逐条复现（见 4.2） |
| 回退原因 | 工具不可用（preset 未提供），**不是**权限、网络或代码库过大的问题 |
| 结论强度 | 不受影响：代码目录是空项目，"无调用方/无被调用方/无既有测试/无既有行为"是可以直接枚举验证的事实，不需要调用图推理 |
| 未执行项（交开发阶段） | `git ls-files`、`git status`、`git log` 等 git 层级证据：本角色无 shell 工具，未执行；由开发阶段在 `dev-report` 中补充（用于确认残留快照是否仍在版本控制内） |

### 4.2 证据表（绝对路径基准，可逐条复现）

| # | 检查 | 命令/参数 | 结果 |
|---|---|---|---|
| E1 | 代码目录全量列文件 | `glob(pattern="**/*", path="D:\codetest\chat-harness")` | **7 个文件**，全部位于两个残留子目录：`.requirements\REQ-20261130-001\{requirement.md, state.json, events.jsonl}`、`docs\REQ-20261130-001\{README.md, requirement.md, state.json, events.jsonl}`；**残留目录之外 0 个文件** |
| E2 | 源码特征扫描 | `grep(pattern="^\s*(def \|class \|import \|from \|func \|package \|public \|const )", path="D:\codetest\chat-harness")` | `No matches found`（0 命中） |
| E3 | 工程文件扫描 | `glob(pattern="**/{pyproject.toml,setup.cfg,requirements.txt,package.json,README*,*.py,*.ps1,*.cmd,*.bat}", path="D:\codetest\chat-harness")` | 仅 `docs\REQ-20261130-001\README.md`（插件快照自述文件，非工程文件）；**无 `pyproject.toml`、无 `requirements.txt`、无 `package.json`、无启动器、无 `tests/`、无 CI 配置** |
| E4 | 交付件目录 | `glob(pattern="*", path="D:\codetest\.requirements\REQ-20261130-001")` | 17 项：clarification.md、feasibility.md、design-p1.md、qa.md、requirement.md、scope-baseline.json、state.json、events.jsonl、traceability.md、`reviews/`（clarification_review-r1～r3、design_p1_review-r1～r4） |

**四类目录基准（与 P1 §3.2 一致，避免混淆）**

| 基准 | 绝对路径 | 角色 |
|---|---|---|
| 控制目录 | `D:\codetest` | 需求数据与交付件根 |
| 代码目录（项目根） | `D:\codetest\chat-harness` | 本需求实现与扫描基准 |
| 交付件事实源 | `D:\codetest\.requirements\REQ-20261130-001\` | 插件写入，本角色只读 |
| 归档快照 | `D:\codetest\docs\REQ-20261130-001\` | 插件维护 |
| 代码目录内残留 | `D:\codetest\chat-harness\.requirements\...`、`D:\codetest\chat-harness\docs\...` | 早前误用控制目录产生的插件快照，**不属于项目代码**，开发阶段第一步清除（见 §12.2） |

### 4.3 结论

| 分析项 | 结论 | 依据 |
|---|---|---|
| 现有调用方（谁调用本工程） | **0 个**：不存在对外发布的库/接口/进程集成点 | E1、E3 |
| 现有被调用方（本工程调用谁） | **0 个项目内依赖**；仅使用 Python 标准库与操作系统能力 | E1、E2、E3 |
| 受影响测试 | **0 个**：无 `tests/`、无测试基线、无快照测试 | E3 |
| 受影响模块/文件 | 无既有模块可受影响；本需求**全新创建 17 个源码 `.py` 文件（MOD-001～MOD-016）+ 20 个测试文件（MOD-017）+ 3 个工程文件**，与 §2.3 计数一致 | E1、E3 |
| 受影响数据/配置格式 | 无既有格式；唯一"格式契约"来自澄清件（固定环境变量名、记录 JSONL 字段、`sk-****`），属新建契约 | clarification REQ-009/REQ-010 |
| 受影响的其它工程 | 控制目录下 `leetcode_hot100/`、`requirementPlugin/`、`dsh-requirement-plugin/` 等**零改动、零共享**（领域不同、无契约、避免许可证与密钥风险） | P1 §4.3 沿用 |
| 影响面边界 | 新增文件全部落在 `D:\codetest\chat-harness`；运行期新增仅 `%USERPROFILE%\.harness\`（config.json 若使用、records/、锁文件） | P1 §3.4 |

---

## 5. 原流程改造设计

### 5.1 结论：**无原流程改造**

**工具证据与回退说明（必填）**：本角色的 `ci_codegraph_explore`、`ci_codegraph_query`、`ci_codegraph_impact`、`ci_ast_search` **均不可用**（preset 未挂载该工具族），且无 shell 工具；回退为 `glob` 全量枚举 + `grep` 源码特征扫描 + `read` 读取，均以绝对路径为基准。回退结论（见 §4.2 证据 E1～E3）：代码目录在残留快照之外 **0 个文件**、源码特征扫描 **0 命中**、无任何工程文件/测试资产/CI 配置。因此"不存在既有调用链/入口/适配层/会话状态/测试基建"是**可直接枚举验证的事实**，不依赖调用图推理；由于不存在既有实现，本需求**没有可复用的原流程，也没有需要改造的既有实现**，全部能力为新建。

| 原流程步骤 | 现有实现/入口 | 改造后流程 | 变更点（文件/符号） | 数据/状态变化 | 兼容/回滚 |
|---|---|---|---|---|---|
| 无（不存在既有进程入口/启动器） | 无（E1：残留外 0 文件；E3：无 `harness.cmd`/`pyproject.toml`） | 新建：`harness.cmd` → `python -m chat_harness` → `cli.main` → `app.run` | 新增 `harness.cmd`、`src/chat_harness/{__main__,cli,app}.py` | 新增运行期状态（会话状态机、上下文、累计用量） | 无既有兼容对象；回滚 = 删除新增文件或 `git revert`，不影响任何其它工程 |
| 无（不存在配置装载代码） | 无（E2：0 命中） | 新建：`config.load_config` 按 CLI > 环境变量 > 本地配置 > 默认 装载并计算来源 | 新增 `config.py`；`EffectiveConfig` | 新增 `%USERPROFILE%\.harness\config.json`（可选，存在才读） | 回滚即删除；不写注册表、不写系统目录 |
| 无（不存在 HTTP/SSE 客户端） | 无 | 新建：`transport.post_json` + `stream_parser` + `llm_client.complete_turn` | 新增 `transport.py`、`stream_parser.py`、`llm_client.py` | 不落盘网络数据（除记录中的对话文本与用量数值） | 回滚即删除 |
| 无（不存在会话上下文） | 无 | 新建：内存 `Session`（列表）+ `UsageLedger` | 新增 `session.py` | 上下文只在内存，**无持久化、无恢复路径** | 回滚即删除；无数据迁移 |
| 无（不存在终端交互循环） | 无 | 新建：`app.run` 状态机 + `input_guard` 输入守卫 + `commands` 命令表 | 新增 `app.py`、`input_guard.py`、`commands.py`、`render.py` | 输入缓冲、流式降级标记等会话级状态 | 回滚即删除 |
| 无（不存在记录落盘） | 无（E3：无 `records/`、无 `.jsonl`） | 新建：`record.RecordWriter`（临时文件 + `os.replace` 原子替换 + 三态降级） | 新增 `record.py`；运行期目录 `%USERPROFILE%\.harness\records\` | 新增 JSONL 文件（每会话 1 个，每轮 2 行）；失败可降到只读态 | 回滚不改动已生成的历史记录文件（用户层保留，产品不删不清理） |
| 无（不存在错误分类/重试） | 无 | 新建：`errors.classify` 七类判定 + `llm_client.retry_plan` | 新增 `errors.py`、`llm_client.py` | 无持久状态；`retries` 只体现在事件行 | 回滚即删除 |
| 无（不存在测试与桩） | 无（E3：无 `tests/`） | 新建：pytest 单测 + 功能测试 + NFR 测试 + 本地桩（共 20 个测试文件） | 新增 `tests/**`、`tests/support/stub_server.py` | 测试期临时目录 | 回滚即删除；测试资产不进运行时 |

### 5.2 兼容与回滚口径

- **兼容性**：无既有 API/数据/配置格式需要兼容。唯一"格式兼容"约束来自澄清件本身（固定环境变量名 `DEEPSEEK_API_KEY`/`DEEPSEEK_MODEL`/`DEEPSEEK_BASE_URL`、记录 JSONL 字段、`sk-****` 形态），属新建契约，由本设计一次固定（§12.3）。
- **回滚**：全部为新增文件，回滚 = `git revert` 本需求提交或删除新增文件；**不触碰**控制目录其它工程、不修改 `.requirements/` 与 `docs/` 快照（由插件维护）、不改动用户既有文件（运行期仅在用户主目录新建 `.harness\` 子目录）。
- **回归影响**：无存量回归。回归集 = 本需求 **TP-001～TP-043**（由 §10 的 DTC 覆盖）+ §9 的 **WB** 白盒集 + §8 的 NFR 验证 + REQ-010 三类密钥扫描。
- **开发阶段的前置动作（非代码改造，属残留清理）**：删除 `D:\codetest\chat-harness\.requirements\` 与 `\docs\` 两个残留目录并从版本控制移除，使 `glob(**/*)` 返回 0 文件、`git ls-files` 0 命中；理由与安全动机见 §12.2 与 P1 §3.2。

---

## 6. 详细流程设计

### 6.1 主流程（正常路径，含调用点与数据流）

| 步 | 处理 | 调用 | 数据变化 | 输出 |
|---|---|---|---|---|
| 1 | 进程启动，`harness.cmd` 设 `PYTHONPATH` 并执行 `python -m chat_harness` | `__main__` → `cli.main` | 无 | 无 |
| 2 | 解析命令行 | `cli.parse_argv` | `Options` | 无 |
| 3 | 若 `--help` 命中：**不装载配置**，直接打印中文帮助并退出 | `commands.help_text` → `render` | 无 | 帮助文本；退出码 0 |
| 4 | 配置装载：CLI → 环境变量 → 本地配置 → 默认，逐项计算来源 | `config.load_config` → `config.resolve`（model、base_url 各一次）→ `config.read_file_config` → `config.validate` | `EffectiveConfig`（密钥仅内存） | 失败→`ConfigError`（2） |
| 5 | 自检：密钥存在性（`validate` 已含）、TTY 守卫 | `cli.check_interactive` | 无 | 非 TTY → 退出码 7 |
| 6 | 记录目录解析与探测：创建 `records/`、试写探测；获得锁提示 | `record.RecordWriter.open`、`lockfile.acquire` | `RecordWriter.state`、`LockHandle` | 不可写 → 状态 DEGRADED_STARTUP；第二实例 → `hint` |
| 7 | 就绪输出 | `render.startup_block` + `render.degraded_notice`（若降级）+ 锁提示 | 无 | 模型/地址/来源/记录状态/`/help` 提示 |
| 8 | 读一行输入 | `io.stdin.readline` | 原始行 | 提示符 |
| 9 | 输入守卫（**缓冲优先**） | `input_guard.evaluate` | `Verdict`；必要时 `InputBuffer.set/clear` | 见 6.3 边界分支 |
| 10 | 命令分发 | `commands.parse` | `Command` | `/help`→打印；`/reset`→`Session.reset`+确认文案；`/exit`→跳到步 17 |
| 11 | 上下文估算守卫 | `Session.estimate_chars` | 无 | >32,000 → 提示 + 建议 `/reset`，不发送、不截断（回步 8） |
| 12 | 轮号 +1、暂存 user 文本（**不落盘**）、清空输入缓冲、打印「请求中」 | `app.handle_turn` | `turn_no`、`pending_user` | 「请求中」 |
| 13 | 发送请求（含重试循环；必要时参数兼容降级见 X21） | `llm_client.build_payload` → `transport.post_json` → `detect_mode` → `parse_sse`/`parse_whole_json` | `StreamModeState.degraded`（必要时置位）、首段打点 | 增量渲染；重试时提示 |
| 14 | 结算：组装 assistant 文本、`UsageLedger.add` | `complete_turn` 返回 `ChatResult` → `Session.append_turn` | `messages` 追加 2 条；累计用量更新 | `UsageDelta` |
| 15 | 记录落盘（**仅在整轮成功后**） | `RecordWriter.record_turn` | `lines` 追加 2 行；`written_turns+1`；目标文件原子替换 | `WriteOutcome` |
| 16 | 打印请求级事件行与本轮 token 行；回就绪 | `render.event_line`、`render.token_line` | 无 | 事件行 + token 行 |
| 17 | 退出：打印摘要 + 记录路径/无留存文案；释放锁 | `render.summary`、`RecordWriter.finalize`、`LockHandle.release` | 锁文件删除（仅自建） | 摘要；退出码 0 |

### 6.2 异常流程（每个失败点：错误类型 → 退出/回滚）

| # | 失败点 | 检测位置 | 错误类型 | 退出码 | 回滚/副作用 |
|---|---|---|---|---|---|
| X1 | 缺密钥 / 密钥为空 | `config.validate` | `ConfigError` | 2 | 不建记录文件、不获锁；不进入循环 |
| X2 | 模型名为空/仅空白 | `config.validate` | `ConfigError` | 2 | 同上 |
| X3 | 服务地址不可解析或缺 scheme | `config.validate` | `ConfigError` | 2 | 同上 |
| X4 | 本地配置文件 JSON 损坏/非对象/无读权限 | `config.read_file_config` | `ConfigError` | 2 | 不修改该文件、不覆盖；提示"配置文件无法读取" |
| X5 | 未知命令行参数 / 参数缺值 | `cli.parse_argv` | `ConfigError` | 2 | 不装载配置、不进入循环 |
| X6 | 标准输入非 TTY | `cli.check_interactive` | `NonInteractiveError` | 7 | 不进入循环、不挂起、不建记录 |
| X7 | 记录目录不可写（启动探测失败） | `RecordWriter.open` | 降级（非错误） | 0 | 状态 DEGRADED_STARTUP；不生成文件；摘要"无记录留存" |
| X8 | 连接阶段失败（DNS/拒绝/无路由） | `transport.post_json` | `TransportError(CONNECT)` → `AppError(4)` | 4 | 不重试；本轮不写记录、不追加上下文；按 P1 §5.2 归类为致命退出 |
| X9 | 401/403 | `errors.classify` | `AppError(3)` | 3 | 不重试；不写记录；不追加上下文 |
| X10 | 429 且重试耗尽 | `retry_plan`→`classify` | `AppError(6)` | 6 | 重试 2 次后停止；丢弃已收片段；不写记录（无半条回复） |
| X11 | 5xx 且重试耗尽 | 同上 | `AppError(8)` | 8 | 同上 |
| X12 | 请求已发出后超时且重试耗尽 | `iter_bytes`/`post_json` | `AppError(9)` | 9 | 同上 |
| X13 | 模型名不被接受（4xx + 错误体指向模型不存在/不受支持） | `errors.classify` | `AppError(5)` | 5 | 不重试；不写记录 |
| X14 | 其它 4xx（排除 401/403、429、模型相关 4xx） | `errors.classify` | `AppError(10)` | 10 | 不重试；不写记录 |
| X15 | 200 但响应体不可解析 | `stream_parser` | `AppError(1)` | 1 | 按内部错误处理；不写记录、不追加上下文（**不新增类目**） |
| X16 | 未捕获内部异常 | `app.run` 兜底 `except Exception` | `AppError(1)` | 1 | 已写轮次记录保留（不回滚已落盘内容）；释放锁 |
| X17 | 请求中 / 重试等待中 Ctrl+C | `except KeyboardInterrupt` | `TurnCancelled` | 0（继续会话） | 丢弃本轮增量与 user 暂存；不写记录；不追加上下文；回就绪 |
| X18 | 记录写入失败且 N=0 | `RecordWriter.record_turn` | 降级 DEGRADED_STARTUP | 0 | 不生成目标文件、不打印路径；后续不再尝试写 |
| X19 | 记录写入失败且 N≥1 | `RecordWriter.record_turn` | 降级 DEGRADED_MID | 0 | 保留旧文件（旧完整状态）；一次性提示含真实路径与 N；后续不再尝试写 |
| X20 | 临时文件写入成功但替换失败 | 同 X18/X19 | 同上 | 同上 | 删除临时文件（尽力）；目标文件保持旧完整状态 |
| X21 | 服务端以 4xx **明确拒绝** `stream_options.include_usage`（错误体指向该参数，如 `Unknown parameter: stream_options`） | `errors.classify` 前先做参数兼容判定（MOD-007） | **参数兼容降级（不终止会话、不占重试次数）** | 0（继续会话） | `build_payload(with_usage_option=False)` 重发一次；该轮 `usage_unavailable=True` → 显示「用量不可用（服务端未返回）」、累计按 0、摘要标注「部分轮次用量不可用」；**不写半条记录、不退出**。**与 P1 §5.4 的关系（本行不是第 8 个类目、也不改变判定优先级）**：属**请求载荷兼容性预检**，不参与错误类目判定；一旦去参数重发仍失败（或 4xx 并未明确指向该参数），**回到 §5.4 的正常分类**（连接失败→4、401/403→3、429→6、模型相关 4xx→5、5xx→8、已发出后超时→9、其它 4xx→10）。该分支不新增错误类目、不新增需求能力（REQ-008「服务端未返回用量时对话不中断」的兼容落地；P1 N19 承接） |

### 6.3 边界流程（共 16 行）

| 边界 | 触发 | 处理（实现级） | 可判定结果 |
|---|---|---|---|
| 空输入（缓冲为空） | 回车且输入为空白 | `evaluate` → `Verdict(EMPTY)`；不调 `complete_turn` | 打印「输入为空，未发送。可输入 /help」；桩 0 请求 |
| **缓冲非空时回车** | 上一次超长输入被拒后回车 | `evaluate` 先查 `buffer.is_empty`：非空 → `Verdict(RESUBMIT_BUFFER)`，以**完全相同文本**重新走超长/正常判定 | 打印「已原样重新提交保留内容（N 字符）」；仍超限则再次拒绝并保留；不判"空输入" |
| 超长输入边界 | 字符数 = 4000 / 4001 | `len(text)`（Unicode 字符数，非字节数）与 `LIMIT=4000` 比较 | 4000 正常发送；4001 回显原文全文 + `InputBuffer.set` + 提示「上限 4000，实际 4001 字符，未发送；回车可原样重新提交」；不截断 |
| 上下文估算边界 | 历史+当前 = 32,000 / 32,001 | `estimate_chars` 与 `32_000` 比较（`>` 才拒绝） | 32,000 通过；32,001 提示「上下文超出上限」+ 建议 `/reset`；历史不截断 |
| 未定义斜杠命令 | 以 `/` 开头且不在 COMMANDS | `Verdict(UNDEFINED_COMMAND)` | 「不支持的命令，可用命令见 /help」；0 请求、不写记录、不进上下文 |
| 命令带参数/大小写异常 | `/help x`、`/HELP` | `commands.parse` 精确匹配失败 → 未定义命令分支 | 同上（不得误判为 `/help`） |
| 极值时长 | 连接 10s、单次尝试 60s、段间空闲 30s | `post_json` 用 `socket.create_connection(timeout=10)`、`settimeout(30)`，`iter_bytes` 用 `clock.monotonic()` 校验 `attempt_deadline` | 连接失败→4 不重试；超时→9 可重试 |
| 超时与重试的重复调用 | 同一轮 3 次尝试 | 轮号只在进入 `handle_turn` 时 +1 一次；重试沿用同一轮号 | 轮数不重复计；记录只写一次 |
| 用量参数被服务端拒绝 | 4xx 且错误体指向 `stream_options` | 去参数重发一次（不占重试额度、不计重试次数） | 该轮「用量不可用」+ 累计按 0 + 会话继续；退出码 0（X21） |
| 重复命令调用 | 连续两次 `/reset` | `Session.reset` 幂等（清空已空列表） | 每次都给确认文案 |
| 重复 `/exit` | `/exit` 后无输入 | 进程已退出 | 无第三次行为 |
| EOF | Ctrl+Z / 输入流结束（`readline` 返回空串） | 按 `/exit` 路径 | 摘要 + 退出码 0 |
| 提示处 Ctrl+C | 就绪态等待输入时 | 按 `/exit` 路径（P1 §1.5 固定） | 摘要 + 退出码 0 |
| 第二实例 | 同记录目录再启动 | `lockfile.acquire` 返回 `created=False` + `hint` | 打印提示、不阻断；两会话各自独立文件 |
| 记录目录只读 | 目录 ACL 只读 | `open` 探测失败 → DEGRADED_STARTUP | 降级提示；会话继续；退出码 0 |
| 强杀 | 任意外部终止 | 依赖 `os.replace` 原子性 | 目标文件为旧完整或新完整；可能残留 `.tmp`（不影响解析） |

### 6.4 调用与数据流

**调用方向（严格单向，无反向依赖）**

```
MOD-001 cli ──► MOD-002 config
            ──► MOD-004 errors（分类）
            ──► MOD-013 app ──► MOD-010 input_guard ──► MOD-009 commands
                            ──► MOD-008 session
                            ──► MOD-007 llm_client ──► MOD-005 transport
                                                    ──► MOD-006 stream_parser
                                                    ──► MOD-014 clock
                            ──► MOD-011 record ──► MOD-014 clock
                            ──► MOD-012 render
                            ──► MOD-015 lockfile
所有输出面 ──► MOD-003 redact（包装 stdout/stderr 写入器）
所有失败 ──► MOD-004 errors（唯一分类点）
```

**共享数据（单写者原则）**

| 数据 | 写者 | 读者 | 一致性 |
|---|---|---|---|
| `messages` | MOD-008（仅整轮成功后追加） | MOD-007（组包） | 与请求 messages 一一对应；失败/取消轮不追加 |
| `UsageLedger` | MOD-008（仅 `add`） | MOD-012（打印）、MOD-013（摘要） | 累计 = Σ 可见值；缺失按 0 且 `has_unavailable=True` |
| `RecordWriter.lines/written_turns/state` | MOD-011 | MOD-012（摘要）、MOD-013 | 行数 = 2×`written_turns`；降级后只增计数不变 |
| `StreamModeState.degraded` | MOD-007（仅置真一次） | MOD-012（首轮提示）、MOD-007（后续抑制） | 单向不可逆，一次性 |
| `InputBuffer` | MOD-010 | MOD-010 | 与上下文无关，`/reset` 不清 |

**数据形态**：网络侧只从响应提取白名单字段（`status`、`choices[].delta.content` / `choices[].message.content`、`usage.prompt_tokens`、`usage.completion_tokens`、错误体 `error.code`/`error.message` 摘要），**不整体回显响应体**；磁盘侧仅记录文件（JSONL）与可选本地配置（JSON）。

**关键边界（防止越界成"非交互调用"）**：TTY 守卫只在 `cli.check_interactive`（进程入口层）；`app.run` 接受注入的 `AppIO`，测试直接调用 `app.run` 驱动全流程。**产品不提供任何非交互模式、环境变量或参数来跳过 TTY 判定**（否则违反澄清件 §4"不做非交互式单条调用"与 TP-009）。

### 6.5 时序 / 并发 / 超时

**单轮时序（含一次 429 与一次超时后成功）**

```
就绪 --输入--> 守卫(缓冲优先) --通过--> [轮号+1, 暂存user, 清缓冲, 打印"请求中"]  请求中
  |--尝试1 POST--> 429 (0.4s)  --> retry_plan=(True,1.0) --> "第1次重试，等待 1s"  重试等待中
  |                                                        （丢弃已收片段）
  t+1.4s --尝试2--> 超时(attempt_deadline 60s) --> retry_plan=(True,2.0) --> "第2次重试，等待 2s"
  t+63.4s --尝试3--> 200 SSE 首段(0.8s)  --> 记首段时刻 --> 逐段渲染   流式输出中
  |--[DONE]--> 结算用量 --> 原子替换落盘(2 行) --> 事件行(status=retry,retries=2) --> token 行 --> 就绪
```

**并发与竞态**

| 场景 | 设计 | 结论 |
|---|---|---|
| 并发发送 | 单线程；请求期间**不读标准输入**（唯一打断途径 Ctrl+C） | 不可能出现两轮并行请求（P1 §5.5 承接） |
| 并发实例 | 记录文件按会话号独立；`.active-session.lock` 仅提示 | 同目录两实例不交错写入（NFR 并发会话，P2） |
| 记录写入竞态 | 单线程写，`lines` 追加 + 整份替换；无其它写者 | 无竞态；不需文件锁 |
| 重试与轮号 | 轮号仅 `handle_turn` 入口 +1 | 重试不重复计轮、不重复写记录、不重复追加上下文 |
| 时钟注入 | 所有等待经 `clock.sleep`；超时判定经 `clock.monotonic` | 测试可用 `FakeClock` 零等待验证 1s→2s |
| 幂等 | 记录以"整轮成功→原子替换"实现 append-only 语义；重试只采纳最后一次成功结果 | 目标文件任意时刻为 2×N 行的完整状态，无半行、无 user-only |

**超时口径**：连接 10s（不重试）；单次尝试 60s（**按尝试计时，非累计**）；段间空闲 30s（超过视为该次尝试超时，可重试）。超时判定使用 `clock.monotonic()` 差值，避免系统时钟回拨影响。

---

## 7. 状态转移细化

覆盖声明：本节 **7.1（36 行）＝ P1 §5.2 全部 R1～R36**；**7.2（5 行）＝ §5.3 上下文全部**；**7.3（6＋3 行）＝ §5.3 记录状态全部 + 会话结束时点三态**；**7.4（4 行）＝ §5.3 流式状态全部**；**7.5 为 §5.3 配置来源的非状态机落点**；**7.6 为 §5.5 边界与守卫互斥的实现级证明**。合计 **51 条 P1 状态行全部覆盖**（36+5+6+4）。

### 7.1 会话状态机（逐行实现级）

| ID | 当前状态 | 事件 | 守卫 | 处理（实现级） | 下一状态 | 副作用 / 错误 | P1 |
|---|---|---|---|---|---|---|---|
| ST-01 | 未启动 | 进程启动 | 入口可执行 | `cli.main`→`parse_argv`→`load_config`→`config.resolve` 两次 | 自检中 | 生成 `EffectiveConfig`（密钥仅内存） | R1 |
| ST-02 | 自检中 | `--help` 命中 | `Options.help` 为真 | `commands.help_text()`→打印→`return 0`（**跳过配置装载**） | 已退出 | 无记录、无目录创建、无网络 | R2 |
| ST-03 | 自检中 | 校验通过 | 密钥非空、模型名非空、地址可解析、stdin 为 TTY | `validate`→`check_interactive`→`RecordWriter.open`→`lockfile.acquire`→`render.startup_block` | 就绪 | 创建 `records/`（必要时）；可能创建锁；打印四行启动块 | R3 |
| ST-04 | 自检中 | 密钥缺失/参数非法 | 密钥为空 或 模型名非法 或 地址非法 或 本地配置损坏 | `ConfigError`→`render.error_block`→`return 2` | 自检失败 | 不建记录文件；不进入循环；**不打印密钥** | R4 |
| ST-05 | 自检中 | stdin 非 TTY | `isatty()` 为假 | `NonInteractiveError`→打印「仅支持交互模式，请直接在终端输入」→`return 7` | 致命错误退出（非交互） | 不挂起、不读输入、不建记录 | R5 |
| ST-06 | 自检中 | 记录目录不可写 | 建目录/试写探测失败 | `RecordWriter.state=DEGRADED_STARTUP`；`render.degraded_notice(RECORD_STARTUP)` | 就绪（记录子状态=只读降级-启动期） | 不生成目标文件；会话继续 | R6 |
| ST-07 | 就绪 | 读到回车且**缓冲非空** | `not buffer.is_empty`（**优先于空输入判定**） | `Verdict(RESUBMIT_BUFFER)`→用 `buffer.text` 原样重走守卫→打印「已原样重新提交保留内容（N 字符）」 | 就绪 | 若仍超限：再次拒绝、缓冲保持、0 请求；若合法：转入 ST-13 流程并 `buffer.clear()` | R7 |
| ST-08 | 就绪 | 读到回车且缓冲为空 | `line.strip()` 为空 且 `buffer.is_empty` | `Verdict(EMPTY)`→打印「输入为空，未发送。可输入 /help」 | 就绪 | **0 请求**、不写记录、不追加上下文 | R8 |
| ST-09 | 就绪 | 读到超长输入 | `len(line) > 4000` | `Verdict(TOO_LONG)`→回显原文全文→`buffer.set(line)`→提示「上限 4000，实际 N 字符，未发送；回车可原样重新提交」 | 就绪 | 0 请求；不截断；缓冲被占用 | R9 |
| ST-10 | 就绪 | 读到未定义斜杠命令 | 以 `/` 开头 且 `commands.parse` 返回 `None` | `Verdict(UNDEFINED_COMMAND)`→打印「不支持的命令，可用命令见 /help」 | 就绪 | 0 请求、不写记录、不进上下文 | R10 |
| ST-11 | 就绪 | 读到 `/help` | `parse`→`Command(/help)` | `print(commands.help_text())` | 就绪 | 不写记录、不改上下文、不改缓冲 | R11 |
| ST-12 | 就绪 | 读到 `/reset` | `Command(/reset)` | `Session.reset()`→打印「上下文已清空（会话记录保留）」 | 就绪 | `messages` 置空；`written_turns` 与轮号不变；不清输入缓冲 | R12 |
| ST-13 | 就绪 | 读到普通消息 | `estimate_chars(line) <= 32000` | `turn_no+=1`；`pending_user=line`；`buffer.clear()`；打印「请求中」；进入 `handle_turn` | 请求中 | 暂存 user 文本（**不落盘**）；发起 HTTP | R13 |
| ST-14 | 就绪 | 读到普通消息 | `estimate_chars(line) > 32000` | 打印「上下文超出上限」+ 建议 `/reset` | 就绪 | 0 请求、历史不截断、不丢弃早期消息 | R14 |
| ST-15 | 请求中 | 首段到达 | 流式可用 且 首段 `text` 非空 | `first_delta_at=clock.monotonic()`；写入事件行首段耗时；`on_delta` 逐段渲染 | 流式输出中 | 事件行记录 `first_delta_ms` | R15 |
| ST-16 | 请求中 | 收到整段响应 | `Mode=JSON`（无 SSE / 直接 JSON） | `mode_state.degraded=True`；首次 `render.degraded_notice(STREAM)`；整段渲染；按成功轮次收尾 | 就绪 | 仅提示一次；退出码不变；记录格式不变；`status=degraded`（无重试时） | R16 |
| ST-17 | 流式输出中 | 收到 `[DONE]`/流结束 | 无错误 | 结束渲染→`UsageLedger.add`→`Session.append_turn`→`RecordWriter.record_turn`→`render.event_line`→`render.token_line` | 就绪 | 目标文件原子替换为「旧+本轮 2 行」；打印 token 行 | R17 |
| ST-18 | 请求中/流式输出中 | 429/超时/5xx | `retry_plan(err, attempt).should_retry` 为真 | 丢弃已收部分内容；`clock.sleep(delay)`；打印「第 N 次重试，等待 Xs」 | 重试等待中 | 不写记录、不追加上下文；`retries+=1` | R18 |
| ST-19 | 重试等待中 | 等待结束 | 会话未退出 | 用**同一轮号**重发（`handle_turn` 内循环，不 +1） | 请求中 | 不重复计轮 | R19 |
| ST-20 | 重试等待中 | Ctrl+C | `KeyboardInterrupt`（`clock.sleep` 抛出） | 捕获→丢弃暂存→打印「已取消本轮请求」 | 就绪 | 不写记录、不显示残缺回复、不追加上下文 | R20 |
| ST-21 | 请求中/流式输出中 | 429 | `attempt == 2` 且状态码 429 | `AppError(6)`；打印「触发限流（429）：已自动重试 2 次。下一步：稍后重试或降低请求频率」 | 致命错误退出 | 退出码 6；不写记录；释放锁；事件行 `status=error` + `error_category`/`error_hint` | R21 |
| ST-22 | 请求中/流式输出中 | 5xx | `attempt == 2` 且 `500 <= status <= 599` | `AppError(8)`；打印「服务端错误（`<状态码>`）：模型服务内部错误。下一步：稍后重试；若持续发生请检查服务状态」 | 致命错误退出 | 退出码 8；不写记录；事件行 `status=error` | R22 |
| ST-23 | 请求中/流式输出中 | 请求已发出后超时 | `attempt == 2` 且无状态码且阶段为 READ | `AppError(9)`；打印「网络错误/超时：请求超时（已自动重试 2 次）。下一步：检查网络与代理设置」 | 致命错误退出 | 退出码 9；不写记录；事件行 `status=error` | R23 |
| ST-24 | 请求中 | 401/403 | `status in (401,403)` | `AppError(3)`；打印「鉴权失败（401）：密钥无效或已失效。下一步：检查密钥；若已轮换请使用新值」 | 致命错误退出 | 退出码 3；不重试；不写记录；**不含密钥明文**；事件行 `status=error` | R24 |
| ST-25 | 请求中 | 连接失败/DNS/无路由 | 阶段 CONNECT 且无响应 | `AppError(4)`；打印「网络错误：未能连接模型服务。下一步：检查网络与代理设置」 | 致命错误退出 | 退出码 4；**不重试**；事件行 `status=error` | R25 |
| ST-26 | 请求中 | 模型名不被接受 | 4xx 且错误体指向模型不存在/不受支持 | `AppError(5)`；打印「模型错误：服务端不接受当前模型名 `<name>`。下一步：用启动参数或环境变量 `DEEPSEEK_MODEL` 改为服务端支持的模型名」 | 致命错误退出 | 退出码 5；不写记录；事件行 `status=error` | R26 |
| ST-27 | 请求中 | 其它 4xx（**明确排除** 401/403、429、模型相关 4xx；如 400/404/422） | 其余 4xx | `AppError(10)`；打印「请求错误（`<状态码>`）：服务端拒绝了本次请求。下一步：检查模型名与服务地址配置，或稍后重试」 | 致命错误退出 | 退出码 10；不重试；不写记录；事件行 `status=error` | R27 |
| ST-28 | 请求中/流式输出中 | Ctrl+C | `KeyboardInterrupt`（socket 读或渲染抛出） | 捕获→丢弃本轮增量→打印「已取消本轮请求」 | 就绪 | 不写残缺回复；**会话可用**；退出码 0（继续） | R28 |
| ST-29 | 请求中/流式输出中/就绪 | 未捕获内部异常 | 非 `AppError` 的 `Exception` | 兜底 `except Exception` → `AppError(1)` 包装（脱敏摘要）→ 打印「内部错误」 | 致命错误退出 | 退出码 1；已写轮次记录保留（不回滚）；事件行 `status=error` | R29 |
| ST-30 | 就绪 | 读到 `/exit` | `Command(/exit)` | `render.summary`→`RecordWriter.finalize`→`LockHandle.release`→`return 0` | 已退出 | 打印轮数/累计/路径三要素；删除自建锁 | R30 |
| ST-31 | 就绪 | EOF（Ctrl+Z/输入流结束） | `readline` 返回空串 | 同 `/exit` 路径 | 已退出 | 同上 | R31 |
| ST-32 | 就绪 | 提示处 Ctrl+C | `KeyboardInterrupt`（读输入抛出） | 同 `/exit` 路径 | 已退出 | 同上（P1 §1.5 固定） | R32 |
| ST-33 | 记录-可写 | 原子替换失败且 **N = 0**（尚无已写轮次、目标文件不存在） | `written_turns == 0` 且目标文件不存在 | `state=DEGRADED_STARTUP`；打印「记录不可写：已降级为只读记录模式，本次会话不会留存」；后续 `record_turn` 直接返回 `SKIPPED` | 记录-只读降级-启动期 | 不生成目标文件；摘要"无记录留存"；退出码 0 | R33 |
| ST-34 | 记录-可写 | 原子替换失败且 **N ≥ 1** | `written_turns >= 1` | `state=DEGRADED_MID`；一次性打印「记录写入失败：后续轮次不再记录；此前 N 轮已写入 `<真实路径>`」；保留旧文件 | 记录-只读降级-中途失败 | 后续不重试写；摘要给真实路径 +「第 N 轮后未再记录」 | R34 |
| ST-35 | 记录-只读降级-启动期 | 会话结束 | — | `finalize()` 返回 `path=None` | 已退出 | 摘要「本次会话无记录留存」；不打印路径；退出码 0 | R35 |
| ST-36 | 记录-只读降级-中途失败 | 会话结束 | — | `finalize()` 返回真实 `path` 与 N | 已退出 | 摘要「`<路径>`；第 N 轮后未再记录」；退出码 0 | R36 |

### 7.2 上下文状态（P1 §5.3 上下文，全部 5 行）

| ID | 当前状态 | 事件 | 守卫 | 处理 | 下一状态 | 副作用/错误 | P1 |
|---|---|---|---|---|---|---|---|
| CTX-1 | 空 | 一轮成功结束 | 取用量与落盘均已完成 | `Session.append_turn(user, assistant, model)` | 有历史 | `messages` = 2 条 | 上下文 R1 |
| CTX-2 | 有历史 | 一轮成功结束 | — | 追加 2 条 | 有历史 | `messages` += 2 | 上下文 R2 |
| CTX-3 | 有历史 | `/reset` | — | `Session.reset()`；打印「上下文已清空（会话记录保留）」 | 空 | `messages=[]`；记录与轮号不变；**缓冲不清** | 上下文 R3 |
| CTX-4 | 空 | `/reset` | — | 同上（幂等） | 空 | 无实质变化，仍打印确认 | 上下文 R4 |
| CTX-5 | 有历史/空 | 进程退出 | — | 不持久化、无加载路径 | 丢弃 | **结构性保证**：代码中不存在"读取记录进上下文"的路径 | 上下文 R5 |

### 7.3 记录状态（P1 §5.3 记录 6 行 + 会话结束时点 3 态）

| ID | 当前状态 | 事件 | 守卫 | 处理 | 下一状态 | 副作用/错误 | P1 |
|---|---|---|---|---|---|---|---|
| REC-1 | 记录-可写 | 整轮成功 | 临时文件写入成功、`os.replace` 成功 | `lines += [user_line, assistant_line]`；重写目标文件 | 记录-可写 | 目标文件 = 旧内容 + 本轮 2 行，原子可见 | 记录 R1 |
| REC-2 | 记录-可写 | 任一轮失败/取消 | — | `record_turn` 不被调用 | 记录-可写 | 不写任何行（不产生半条记录） | 记录 R2 |
| REC-3 | 记录-可写 | 临时文件写入或替换失败 | `written_turns == 0` | 转 DEGRADED_STARTUP；见 ST-33 | 记录-只读降级-启动期 | 不生成目标文件；不打印路径 | 记录 R3 |
| REC-4 | 记录-可写 | 临时文件写入或替换失败 | `written_turns >= 1` | 转 DEGRADED_MID；见 ST-34 | 记录-只读降级-中途失败 | 保留旧文件（完整可解析） | 记录 R4 |
| REC-5 | 只读降级（启动期/中途失败） | 后续轮次成功 | — | `record_turn` 立即返回 `SKIPPED`（**不重试、不重复提示**） | 同状态 | 无写入 | 记录 R5 |
| REC-6 | 可写 / 启动期（含 N=0）/ 中途失败 N≥1 | 会话结束 | — | `finalize()` 三态分支 | 已退出 | 可写→真实路径；启动期→"无记录留存"且无路径；中途失败→真实路径 +「第 N 轮后未再记录」 | 记录 R6 |

### 7.4 流式状态（P1 §5.3 流式，全部 4 行）

| ID | 当前状态 | 事件 | 守卫 | 处理 | 下一状态 | 副作用/错误 | P1 |
|---|---|---|---|---|---|---|---|
| STR-1 | 未使用 | 收到 SSE 首段 | `detect_mode` 判定为 SSE 且首段 `Delta` 非空 | 记首段时刻；逐段 `on_delta` 渲染 | 流式中 | 事件行含 `first_delta_ms` | 流式 R1 |
| STR-2 | 未使用 | 响应为 JSON/无 SSE | `Mode=JSON` | `degraded=True`；首次提示「已降级为整段输出」；整段渲染 | 已降级-整段（一次性标记） | 退出码与记录格式不变 | 流式 R2 |
| STR-3 | 流式中 | 流结束 | 无错误 | 结算用量；写记录；打印 token 行 | 已结束 | 记录原子替换 | 流式 R3 |
| STR-4 | 已降级-整段 | 后续轮次 | `degraded` 已为真 | 抑制提示（`if not degraded: notice`），直接整段渲染 | 已降级-整段 | **不再重复提示** | 流式 R4 |

### 7.5 配置来源（非状态机；P1 §5.3 要求"可区分并打印"）

| 项 | 来源判定顺序（`config.resolve`） | 打印形态 | 约束 |
|---|---|---|---|
| 模型名 | `--model` > `DEEPSEEK_MODEL` > `config.json.model` > 常量 `deepseek-flash` | `模型：<值>（来源：<来源>）` | 默认常量仅在 MOD-002 一处 |
| 服务地址 | `--base-url` > `DEEPSEEK_BASE_URL` > `config.json.base_url` > 常量 `https://api.deepseek.com/v1` | `服务地址：<值>（来源：<来源>）` | 同上；请求确实发往该地址（TP-001/002） |
| 密钥 | `DEEPSEEK_API_KEY` > `config.json.api_key` | **只打印「来源：环境变量 / 本地配置」，绝不打印值** | 空值视为缺失（→退出码 2） |
| 记录 | 无任何配置项（固定「默认开启」） | `记录：默认开启（无开关；路径见退出时打印）` | **不存在开关/路径覆盖/目录参数**（§4 范围外） |

### 7.6 守卫互斥与判定优先级的实现级证明（P1 §5.5）

| 优先级 | 判定点 | 实现位置 | 互斥与穷尽性 |
|---|---|---|---|
| 1 | 输入缓冲非空 → 原样重提交 | `input_guard.evaluate` **首个分支** | 与空输入判定互斥：EMPTY 分支显式要求 `buffer.is_empty`（条件合取），同一回车只命中一条 |
| 2 | 空白输入（缓冲空）→ 空输入提示 | 第 2 分支 | 见上；TP-007/TP-008 双向判定 |
| 3 | 长度 > 4000 → 拒绝并保留 | 第 3 分支 | 在命令判定之前，避免超长斜杠串被当命令（保守：超长优先拒绝） |
| 4 | 斜杠命令 → 三命令 / 未定义命令 | 第 4 分支（`commands.parse`） | 精确匹配；`/HELP`、`/help x`、`/tmp` 均落未定义命令 |
| 5 | 其余 → 普通消息 | 末分支 | 上下文估算守卫在 `handle_turn` 入口再次判定（超限不发送） |
| 状态码 | ①连接失败→4 ②401/403→3 ③**429→限流(6)** ④模型相关 4xx→5 ⑤5xx→8 ⑥已发出后超时→9 ⑦其它 4xx→10 | `errors.classify` 顺序 `if/elif` 链，**兜底分支显式排除 {401,403,429,模型相关 4xx}**；X21 的参数兼容预检在分类前先行，且**只作用于「4xx 且错误体明确指向 `stream_options`」这一种情况**，不新增类目、不改判定优先级 | 每个状态码只命中一个分支；**429 永不落入 10**（TP-024 断言）；6/8/9 仅在 `should_retry=False`（耗尽）时产生；X21 去参重发仍失败时回到本表正常分类 |

---

## 8. NFR/DFX 实现细化（P1 §7.8 的 20 行逐行承接）

| # | 指标（澄清件 §7 原文） | 代码级实现措施（模块/机制） | 验证方式 |
|---|---|---|---|
| N1 | 流式首字延迟（P50≤3s / P95≤6s） | MOD-005 流式按块返回；MOD-006 首段即出 `Delta`；MOD-007 在发送前 `t0=clock.monotonic()`、首段 `t1`，`first_delta_seconds=t1-t0` 写入 `TurnEvent`；MOD-012 事件行 `first_delta_ms` | DTC-021（10 轮流式读事件行取分位）＋ WB-028；WB-019/020 保证首段不被块边界延迟 |
| N2 | 单轮完整回复耗时（≤20s，请求上限 60s） | MOD-005 单次尝试截止 60s、连接 10s、空闲 30s；MOD-013 每轮只做一次渲染 + 一次 O(记录大小) 重写；无本地重试叠加等待 | DTC-043（5 次中位数）＋ WB-016 |
| N3 | 并发会话（不做吞吐目标；第二实例提示） | MOD-015 `acquire`（`O_CREAT` 与 `O_EXCL`）仅提示不阻断；MOD-011 文件名含会话号，天然隔离；`release` 只删自建锁 | DTC-034 ＋ WB-055/056 |
| N4 | 崩溃不损坏记录 | MOD-011 每轮"同目录临时文件 + `os.replace`"；内存 `lines` 全量重写而非原地追加；失败保留旧文件；失败后不重试 | DTC-033/041/042 ＋ WB-041～WB-046 |
| N5 | 可重试错误恢复 | MOD-007 `retry_plan`（仅 `err.retryable`，attempt<2，1s→2s）；重试前 `on_delta` 缓冲丢弃；成功后才 `record_turn`；**三类耗尽按 6/8/9 区分**（429→6、5xx→8、已发出后超时→9） | DTC-026/027/028、**DTC-024**（429/5xx/超时耗尽 → 退出码 6/8/9 与类别词，P1 §7.8 同行验证点）＋ WB-024/025/026 ＋ WB-054（假时钟验证递增） |
| N6 | 密钥来源与零明文 | 密钥只存 `EffectiveConfig` 内存字段；`cli.main` 用 `redact.RedactingWriter` 包装 stdout/stderr；MOD-004 错误文案不含 Authorization/响应体全文；MOD-011 记录无密钥字段 | DTC-025/035/036 ＋ WB-007/008/009 |
| N7 | 输入不被当作指令 | MOD-010 只做判定、`Message.content` 原样传递；MOD-009 精确匹配命令表；`llm_client.build_payload` 不做任何字符串拼接/转义改写；无 `subprocess`/`os.system`/`eval` 调用（代码评审断言） | DTC-040（含 §10.1 向量）＋ WB-034/040 |
| N8 | 请求级事件字段（时间/模型/来源/序号/耗时/token/状态；**错误含类别与建议**） | MOD-012 `event_line` **固定键集** `turn/time/model/base_url_source/elapsed_ms/first_delta_ms/tokens_in/tokens_out/status`（status 四值 ok/retry/degraded/error，优先级 error>retry>degraded>ok）+ **条件键** `error_category` 与 `error_hint`（仅错误轮，`error_hint` 取自 `AppError.next_step`，即 FP-009 类别模板的「下一步建议」）+ `retries`（仅重试轮）；**仅终端输出、不落盘、不提供导出** | DTC-012（成功轮 keys + status=ok）、DTC-024（错误轮 `status=error` + `error_category`/`error_hint`）＋ WB-047 |
| N9 | 桩可注入、离线可验证（核心模块语句覆盖 ≥70%） | **5 个注入点**（P1 §7.5 原口径）：①HTTP 传输 ②时钟与超时 ③标准输入/输出流 ④记录目录与记录写入钩子 ⑤配置来源；另加 MOD-017 的故障桩与暂停驱动（测试资产，非产品功能） | 桩运行记录 + 断网执行 `tests/**` + `pytest --cov --cov-fail-under=70`；DTC-038 附带 |
| N10 | 模块边界（四层分离；改模型名地址 ≤1 处） | §2.2 分层；默认常量与来源判定只在 MOD-002；命令表只在 MOD-009；脱敏只在 MOD-003；错误类目只在 MOD-004 | 代码评审核对改动点（design_p2_review + code_review） |
| N11 | 运行环境（仅当前 Windows 本机按 README 可运行） | MOD-001 启动即 `sys.stdout/err.reconfigure(encoding="utf-8")`；无管理员权限、无服务、无注册表；路径 `%USERPROFILE%` | DTC-038 |
| N12 | 中文帮助与错误可读（`--help` 覆盖全部参数；错误含原因+下一步；不依赖颜色） | MOD-009 `help_text()` 与 `COMMANDS` 同源；MOD-004 三段式模板（`reason`/`next_step`）；MOD-012 以文字标注（"错误类别：""轮数：""记录："），无 ANSI 颜色码 | DTC-037（含 12 项清单第 11 项黑白终端）＋ WB-035/048 |
| N13 | 模型名与服务地址可配置（≤1 处配置变更） | MOD-002 四来源解析 + 来源标注；请求 URL 由 `base_url` 拼接（`{base_url}/chat/completions`） | DTC-001/002（桩侧可见请求）＋ 代码评审 |
| N14 | 本地留存边界（仅本机、默认开启、无开关、不含密钥） | 不实现开关/删除/清理/导出/检索代码路径；`/help` 无相关命令；**不额外写请求日志文件**；三条降级分支文案区分（N=0 不给路径） | DTC-017/031/041 ＋ WB-043/046 |
| N15 | 受监管数据处理 | **不适用**（澄清件已判定）；不实现实名/支付/医疗/金融相关机制 | 不适用，无需验证 |
| N16 | 干净环境可运行（≤15 分钟首次对话；无需管理员） | **零运行时依赖**；`harness.cmd` 免安装运行；README 三步（设环境变量→运行 `harness`→输入消息）；`pip install -e .` 为可选路径 | DTC-038、WB-058 |
| N17 | 文案语言（仅中文，不做切换） | 文案集中为中文模板常量；**不引入 i18n 框架、无语言参数** | DTC-037 ＋ WB-035 |
| N18 | 保留与清理（默认保留、不自动清理、无删除入口、不备份） | 无清理/备份代码路径（**代码中不存在删除/清理/改名记录的调用点**）；记录文件只增不改名；临时 `.tmp` 仅替换期存在 | DTC-031（目录内无 `.tmp` 残留）、**DTC-019**（`/usage`/`/delete`/`/clear`/`/model` 均提示不支持、记录未被删除、0 请求，P1 §7.8 同行的"`/help` 无删除命令"验证点）＋ 连续会话核对 |
| N19 | 单次验收周期费用（≤¥1；每轮与累计 token 可见） | MOD-008 `UsageLedger` 逐轮 + 累计；MOD-012 token 行；MOD-007 `build_payload` **不开放温度/最大长度**（避免放大输出）；**服务端拒绝 `stream_options.include_usage` 时按「未返回用量」降级（X21：去参数重发一次、该轮计 0、会话不终止）**，保证用量缺失不会退化为会话中断；自动化测试全部离线走桩 → 开发期网络费用 ¥0 | DTC-029/030 ＋ WB-059 ＋ 验收人工按单价核算 |
| N20 | 常驻服务与监控 | **不适用**（无常驻服务/告警）；排障依赖 `--help` + 事件行 + 错误块 + 记录文件 | 不适用，无需验证 |

> NFR 计数核对：N1～N20 与 P1 §7.8 表行**逐行一一对应**（20 行，含 2 行"不适用"与 2 行"部分适用"），无新增指标、无删减指标；N5 补挂 DTC-024、N18 补挂 DTC-019（与 P1 §7.8 同行的 TP-024/TP-019 验证点对齐），N8/N9/N19 的说明只是把表述对齐 P1 原文与 §6.2 X21，不改变指标口径。

---

## 9. 白盒测试设计（WB）

覆盖类别标记：**B**=分支、**C**=条件组合、**E**=边界、**X**=异常。除注明外均为离线单测，使用 `FakeClock`、临时目录、注入流。

| ID | 模块 | 覆盖点 | 类型 | 方法 | 预期 |
|---|---|---|---|---|---|
| WB-001 | MOD-002 | 来源优先级 `--model`>env>file>默认（model 与 base_url 各验） | C | 构造 8 组合裁剪矩阵（含"四者皆有/仅默认"） | 生效值与来源标签分别命中 4 类来源 |
| WB-002 | MOD-002 | 密钥优先级 env>file；两者皆无 | B | 三组输入 | env 命中「环境变量」；仅 file 命中「本地配置」；皆无 `ConfigError`→2 |
| WB-003 | MOD-002 | 模型名空串/仅空白；地址缺 scheme/不可解析 | E | 参数化 4 例 | 均 `ConfigError`→2，文案含"配置错误"与下一步 |
| WB-004 | MOD-002 | `config.json` JSON 损坏 / 非对象 / 无读权限 | X | 写入非法内容与只读文件 | `ConfigError`→2；不修改、不覆盖原文件 |
| WB-005 | MOD-002 | 配置含未知键、字段缺失 | E | 输入多余键/缺 `model` | 未知键忽略；缺字段走下一来源/默认；不报错 |
| WB-006 | MOD-001 | `--help` 先于配置装载（无密钥也可用） | B | `argv=["--help"]`、无 env | 打印帮助并返回 0；**不触发** `ConfigError` |
| WB-007 | MOD-003 | 单处/多处 `sk-` 串替换；幂等 | B | `redact` 两次调用 | 均为 `sk-****`；二次调用结果不变 |
| WB-008 | MOD-003 | `sk-` 后为空、已脱敏 `sk-****`、普通 "sk" 文本 | E | 参数化 | 前者不误替换；中间不二次替换；后者不变 |
| WB-009 | MOD-003 | 密钥被拆到两次 `write` 的块边界 | X | `RedactingWriter` 分块写入 | 仍输出 `sk-****`（不泄漏半截） |
| WB-010 | MOD-004 | 8 条状态码→类目路径（401/403/429/模型4xx/500/502/422/400） | B | 表驱动 | 退出码分别 3/3/6/5/8/8/10/10，类目词正确 |
| WB-011 | MOD-004 | 429 优先于 4xx 兜底；401 不被兜底吞 | C | 断言 `classify(429)` 非 10、`classify(401)` 非 10 | 429→`retryable=True, 退出码 6`；401→退出码 3 |
| WB-012 | MOD-004 | 模型相关 4xx 识别：错误体含/不含 model 关键字 | C | 两种 body | 含→5；不含→10 |
| WB-013 | MOD-004 | 阶段 CONNECT 无状态码→4；阶段 READ 超时→9 | B | 两个 `classify` 调用 | 4 不可重试；9 可重试 |
| WB-014 | MOD-004 | body 为 `None`/非法 JSON/超长 | E | 三例 | 仅提取摘要；不抛；不回显全文 |
| WB-015 | MOD-005 | 连接拒绝/DNS 失败 | X | 桩端口未监听 | `TransportError(CONNECT)`；不重试（`retry_plan` 为假） |
| WB-016 | MOD-005 | 单次尝试 60s 截止、段间空闲 30s | E | `FakeClock` 推进 + 桩延迟 | 分别抛 `READ_TIMEOUT`；`attempt_deadline` 按次计时 |
| WB-017 | MOD-005/MOD-006 | 200 + `text/event-stream`→SSE；`application/json`→JSON；无 content-type→首块嗅探 | B | 三例 | 模式判定正确，后续解析路径匹配 |
| WB-018 | MOD-005 | 读流中途连接重置 | X | 桩在 2 段后断开 | `TransportError(READ_RESET)`；可重试；MOD-007 丢弃增量 |
| WB-019 | MOD-006 | 多 `data:` 事件、`[DONE]` 终止、usage-only 末帧 | B | 构造 SSE 字节流 | `Delta` 顺序正确；`Done` 终止；`Usage` 被提取 |
| WB-020 | MOD-006 | JSON 被 chunk 边界切断（半个 `data:` / 半个 JSON 对象） | E | 逐字节切片喂入 | 正确重组，无丢段、无重复 |
| WB-021 | MOD-006 | `\r\n` 与 `\n` 行尾、空行分隔、`:` 注释行 | E | 三种编码 | 均正确解析；注释行忽略 |
| WB-022 | MOD-006 | 非 JSON 的 data 行跳过；整段正文非法 | X | 注入垃圾帧 | 流式跳过不崩溃；整段非法→`ParseError`→`AppError(1)` |
| WB-023 | MOD-006/MOD-007 | usage 缺失 / 字段缺失 / 非数字 | B | 三种响应 | `extract_usage` 返回 `None`（缺失按 0 计入由 MOD-008 承接） |
| WB-024 | MOD-007 | `retry_plan`：(429,0)→(1.0)、(429,1)→(2.0)、(429,2)→False | B | 参数化 | 延迟 1.0/2.0；第 3 次不再重试 |
| WB-025 | MOD-007 | 401/403/4xx/CONNECT 任意 attempt 均不重试 | C | 参数化 | `should_retry=False` |
| WB-026 | MOD-007 | 重试前丢弃已收增量（`on_delta` 序列不跨尝试拼接） | B | 桩首轮返回 2 段后 500 | 成功轮渲染内容只含成功尝试的段 |
| WB-027 | MOD-007 | 降级标记一次性 | B | 连续两轮 JSON 响应 | 第一轮置位并返回 `degraded=True`；第二轮标记仍真但不再提示（由 MOD-013 抑制） |
| WB-028 | MOD-007 | 首段计时只记一次；空 `Delta` 不触发 | E | 首帧为空串、第二帧有内容 | `first_delta` 取自首个非空段 |
| WB-029 | MOD-007 | `TurnCancelled`：请求中/重试等待中中断 | X | 桩延迟中抛 KeyboardInterrupt；`FakeClock.sleep` 抛 KeyboardInterrupt | 抛 `TurnCancelled`；不写记录；不追加上下文；`retries` 已发生但轮号不重复计（P1 R20/R28） |
| WB-030 | MOD-008 | `append_turn` 顺序；`reset` 清空 | B | 两次 append + reset | 序列 user/assistant/user/assistant；reset 后为空 |
| WB-031 | MOD-008 | 上下文估算 = 历史字符和 + 当前；32,000 通过 / 32,001 拒绝 | E | 定长构造 | `<=32000` 通过；`32001` 拒绝（守卫为 `>`） |
| WB-032 | MOD-008 | `UsageLedger`：(None,None) 不增且 `has_unavailable=True`；部分 None 按 0 | C | 三轮混合 | 累计仅加可见值；标记正确 |
| WB-033 | MOD-008 | 大数值不截断（如 9,999,999） | E | 单轮大数 | 累计等于输入值，无溢出/格式化截断 |
| WB-034 | MOD-009 | 三命令精确匹配；大小写/前后空格/带参数不匹配 | B | 参数化 8 例 | 仅 `/help`、`/reset`、`/exit` 原样命中 |
| WB-035 | MOD-009/MOD-016 | `help_text` 与 README 口径一致：含三命令与三参数；不含"记录开关/删除" | B | 字符串断言（帮助文本 + README） | 断言全通过；`COMMANDS` 与帮助同源；README 覆盖同一组参数 |
| WB-036 | MOD-009 | `/`、`//`、`/help extra`、`/HELP` | E | 四例 | 均返回 `None`（→未定义命令） |
| WB-037 | MOD-010 | 缓冲非空 + 输入为空 → RESUBMIT（优先级） | C | `buffer.set(4001 字符)` + 输入空串 | `kind=RESUBMIT_BUFFER`，`text` 与缓冲完全相同 |
| WB-038 | MOD-010 | 缓冲为空 + 空/纯空白 → EMPTY | C | 两组 | `kind=EMPTY` |
| WB-039 | MOD-010 | 4000→MESSAGE、4001→TOO_LONG；CJK/emoji 按字符计 | E | 三例（含 4000 个汉字） | 边界方向与 `len()` 口径正确 |
| WB-040 | MOD-010 | 未定义斜杠 vs 三命令 vs 普通消息（含 `/tmp`、`; rm -rf`） | B | 参数化 | 分别落 UNDEFINED_COMMAND、COMMAND、MESSAGE（注入串不改变判定） |
| WB-041 | MOD-011 | 正常落盘：每轮 2 行、`ensure_ascii=False`、单行 JSON | B | 2 轮后读文件 | 4 行、中文不转义、逐行可解析、字段齐备 |
| WB-042 | MOD-011 | `os.replace` 失败且 N=0 | X | 注入 `fault` | DEGRADED_STARTUP；目标文件不存在；`finalize().path is None` |
| WB-043 | MOD-011 | `os.replace` 失败且 N≥1 | X | 先成功 2 轮再注入 | DEGRADED_MID；旧文件 4 行保留；`path` 为真实路径 |
| WB-044 | MOD-011 | 降级后不重试写 | B | 降级后继续 2 轮 | `record_turn` 返回 SKIPPED；文件行数不变；提示只出现一次 |
| WB-045 | MOD-011 | 临时文件命名唯一、成功/失败后清理 | B | 正常与失败各一次 | 目录内无 `.tmp` 残留（非强杀场景） |
| WB-046 | MOD-011 | 路径仅在文件存在时给出 | C | 三态 `finalize` | 可写/中途失败给 `path`；启动期与 N=0 给 `None` |
| WB-047 | MOD-012 | 事件行**固定键集**（9 键）+ **条件键**（`error_category`/`error_hint`/`retries`）+ status **四值** | B | 构造 4 个 `TurnEvent`（ok / retry / degraded / error） | 四行键集与 P1 §6.3 完全一致（9 固定键恒在；错误行多 `error_category`+`error_hint`；重试行多 `retries`）；status 取值分别为 ok/retry/degraded/error 且优先级 error>retry>degraded>ok 可验证；`error_hint` 取自 `AppError.next_step`（FP-009 模板）且不含密钥、不含响应体全文；无未定义字段 |
| WB-048 | MOD-012 | 错误块三段式（类别/原因/下一步）+ 摘要三态文案 | B | 4 例（三类错误 + 三态摘要） | 错误块恒含「错误类别：/原因：/下一步：」与 `退出码：N`；`下一步` 与事件行 `error_hint` **同源同值**（同一 `AppError.next_step`）；摘要为「路径／无记录留存／路径+第 N 轮后未再记录」三态之一 |
| WB-049 | MOD-012 | 0 轮摘要数值为 0；不可用标注仅在 `has_unavailable` | E | 两例 | `会话结束：0 轮，累计 0 tokens`；无标注时不出现"部分轮次用量不可用" |
| WB-050 | MOD-013 | 主流程端到端（注入流 + 桩）：启动→2 轮→`/exit` | B | 功能级单测 | 退出码 0；输出含启动块/事件行/token 行/摘要；记录 4 行 |
| WB-051 | MOD-013 | 致命分支退出码表驱动（3/4/5/6/8/9/10/1） | B | 参数化 8 例 | 每个错误只退出一次、退出码正确、不写记录 |
| WB-052 | MOD-013 | 未捕获异常兜底 → 退出码 1，已写记录保留 | X | 注入在 `handle_turn` 内抛 `RuntimeError` 的依赖（先成功 1 轮） | 捕获为 `AppError(1)`；事件行 `status=error`；退出码 1；前 1 轮记录行保留可解析；不新增记录行（P1 R29） |
| WB-053 | MOD-013 | EOF 退出、提示处 Ctrl+C 退出 | B | 注入 EOF / 抛 KeyboardInterrupt 于读输入 | 均打印摘要并返回 0 |
| WB-054 | MOD-014 | `FakeClock.sleep` 记录 [1.0,2.0] 且零真实等待 | B | 跑一次重试链 | 调用序列精确；测试耗时 <100ms |
| WB-055 | MOD-015 | 首实例 `created=True`；第二实例 `created=False`+`hint`；`release` 不删他人锁 | B | 两次 acquire | 提示文案出现；他锁文件保留 |
| WB-056 | MOD-015 | 记录目录不可写时锁创建失败 | X | 只读目录 | 不抛、不阻断会话（仅跳过提示） |
| WB-057 | MOD-017 | 桩可注入状态码/延迟/段数/缺 usage/错误体；记录请求体与时间戳 | B | 三种剧本 | 桩侧 `requests` 与 `chunk_timestamps` 可断言，供 DTC-020/021/040 |
| WB-058 | MOD-016 | 工程装配契约：`pyproject.toml` 声明零运行时依赖 + pytest/coverage 配置；`harness.cmd` 透传参数与退出码；README 覆盖三环境变量与七类错误 | B | 解析 `pyproject.toml`、读取 `harness.cmd`、断言 README 关键段落 | 无运行时依赖项；`pythonpath=["src"]` 生效；README 段落齐全、无密钥 |
| WB-059 | MOD-007/MOD-004 | 服务端 4xx 明确拒绝 `stream_options.include_usage` → 参数兼容降级（X21） | X | 桩首轮返回 400 + `{"error":{"code":"unknown_parameter","message":"Unknown parameter: stream_options"}}`，去参数后第二轮成功 | 去参数重发**一次**且不占重试额度；该轮 `usage_unavailable=True`、token 行显示「用量不可用（服务端未返回）」、累计按 0 不虚增；会话继续、退出码 0；记录正常 2 行；事件行 `status` 不为 error |

**白盒统计口径**：`pytest --cov=chat_harness --cov-fail-under=70`；`[tool.coverage.run] omit` 仅排除 `src/chat_harness/__main__.py` 与 `src/chat_harness/__init__.py`（入口与空包），**MOD-001～MOD-016（运行时）全部计入**（P1 §7.5「入口脚本与终端排版不计入」——本设计把 `render.py` 计入统计，因其含可判定分支，从严）；MOD-017 为测试资产，由 WB-057 自证，不计入产品覆盖率。

---

## 10. 功能测试设计（开发视角 DTC）

> 通用约定（承接 P1 §8）：除标注"真实冒烟"外，全部**离线 + 本地桩**执行；退出码用子进程返回值或 `app.run` 返回值核对；记录目录用临时目录，只读用例用只读临时目录；观测取终端输出（含事件行）与桩侧记录。**DTC-001～DTC-043 与 TP-001～TP-043 一一对应**（43 条，无遗漏、无重复挂接）。**注入类向量一律逐字节保真（见 §10.1），不得改写、不得转义、不得替换为文字描述。**

| ID | 对应TP | 前置 | 步骤 | 预期 |
|---|---|---|---|---|
| DTC-001 | TP-001 | 设 `DEEPSEEK_API_KEY`；桩启动；设 `DEEPSEEK_MODEL`、`DEEPSEEK_BASE_URL` 指向桩 | ①启动 ②输入 1 条消息 ③`/exit` | ①启动块模型与地址来源均为「环境变量 DEEPSEEK_*」 ②桩侧可见 1 次请求、URL 为桩地址 ③输出无完整密钥；退出码 0 |
| DTC-002 | TP-002 | 同 DTC-001，且环境变量指向另一个地址 | ①`--model`/`--base-url` 指向桩启动 ②输入 1 条消息 | 生效值与来源为「启动参数」，覆盖环境变量值；桩收到请求；退出码 0 |
| DTC-003 | TP-003 | 未设 `DEEPSEEK_API_KEY`；`%USERPROFILE%\.harness\config.json` 含 `api_key` 与 `model` | ①启动 ②`/exit` | 正常进入就绪；密钥来源标注「本地配置」且**不打印值**；模型来源正确；退出码 0 |
| DTC-004 | TP-004 | 未设密钥、无本地配置 | 启动 | 打印「配置错误：缺少 DEEPSEEK_API_KEY。下一步：设置该环境变量后重试」；退出码 2；**不出现输入提示符** |
| DTC-005 | TP-005 | 密钥已设、桩可用 | 启动 | 输出含模型名、服务地址、两者来源、「记录：默认开启（无开关…）」、`/help` 提示；无完整密钥；**无记录开关项** |
| DTC-006 | TP-006 | 密钥已设 | ①`--record off` 启动 ②`--base-url` 传非法值启动 | 均打印配置错误 + `--help` 指引；退出码 2；不进入循环 |
| DTC-007 | TP-007 | 已就绪且**输入缓冲为空** | 直接回车 | 打印「输入为空，未发送。可输入 /help」；桩 0 请求；会话继续；退出码 0 |
| DTC-008 | TP-008 | 已就绪且缓冲为空；构造 4001 字符（首尾有标记） | ①输入并回车 ②直接回车 ③输入短消息 ④再直接回车 | ①提示「上限 4000，实际 4001 字符，未发送」+ 原文全文回显（首尾标记可见）、桩 0 请求 ②以完全相同文本重提并再次被拒（仍 4001） ③短消息发送成功、桩收到、缓冲清空 ④空输入提示、桩新请求 0 |
| DTC-009 | TP-009 | 已安装入口 | 以 `echo "hi"` 管道方式启动 | 打印「仅支持交互模式，请直接在终端输入」；退出码 7；进程不挂起 |
| DTC-010 | TP-010 | 已就绪；记录已写 ≥1 轮 | 依次输入 `/delete`、`/usage` | 各提示「不支持的命令，可用命令见 /help」；桩 0 请求；记录文件仍存在且行数不变；退出码 0 |
| DTC-011 | TP-011 | 已就绪；桩返回正常中文回复 | 输入中文问题；`/exit` | 回复非空且显示生效模型名；退出码 0（相关性由真实冒烟人工确认） |
| DTC-012 | TP-012 | 已就绪；桩返回带 usage 的正常回复 | 完成一轮后检查事件行 | 事件行含**固定 9 键** `turn/time/model/base_url_source/elapsed_ms/first_delta_ms/tokens_in/tokens_out/status`；**`status=ok`**（四值 ok/retry/degraded/error 之一，本用例为 ok）；**无** `error_category`/`error_hint`/`retries`（非错误、非重试轮）；逐字段可核对；事件行不落盘（目录内无日志文件） |
| DTC-013 | TP-013 | 已就绪；桩按轮返回 | ①「我的名字是 A」 ②「我叫什么」 | 第 2 轮回复含 A；第 2 轮请求体 `messages` 含第 1 轮 user+assistant 两条 |
| DTC-014 | TP-014 | DTC-013 后 | `/reset` 后问「我叫什么」 | 打印「上下文已清空（会话记录保留）」；后续请求体不含 A 相关历史；回复不再断言 A |
| DTC-015 | TP-015 | 已有会话并产生记录 | 退出后重启，问「我叫什么」 | 新会话请求体不含上次历史；回复不再断言 A；记录文件未被加载（无读取路径，代码评审 + 行为双证） |
| DTC-016 | TP-016 | 桩可返回长历史；构造历史 + 当前输入 > 32,000 字符 | 发送普通消息 | 打印「上下文超出上限」+ 建议 `/reset`；桩 0 请求；`/reset` 前历史仍完整（未截断） |
| DTC-017 | TP-017 | 已就绪 | `/help` | 含 `/help`、`/reset`、`/exit` 与 `--model`/`--base-url`/`--help` 说明；**不含**记录开关或删除类命令 |
| DTC-018 | TP-018 | 已完成 2 轮 | `/exit` | 打印「会话结束：2 轮，累计 N tokens」+ 记录路径；路径真实存在可读；退出码 0 |
| DTC-019 | TP-019 | 已就绪 | 依次输入 `/usage`、`/delete`、`/clear`、`/model` | 每个均提示「不支持的命令」；0 请求；记录未删（行数与文件仍在）；仅三命令有效；退出码 0（继续会话） |
| DTC-020 | TP-020 | 桩返回 ≥3 个 SSE 段并记录每段到达时间 | 完成一轮；对照事件行与桩侧时间戳 | 至少两段先后到达且桩侧时间戳不同；事件行可见首段耗时（`first_delta_ms`）；不依赖日志文件 |
| DTC-021 | TP-021 | 同 DTC-020 | 连续 10 轮记录「发送→首段到达」耗时 | 10 组首段耗时可见并录入测试记录表；计算 P50/P95（前提：服务端支持流式） |
| DTC-022 | TP-022 | 桩对同一地址返回 JSON 整段 | 发送 1 条消息 | 恰好一次「已降级为整段输出」；回复完整；退出码 0；该轮事件行 `status=degraded`（无重试时） |
| DTC-023 | TP-023 | 同 DTC-022 同会话 | 继续发送第 2、3 轮 | 不再重复降级提示；每轮回复完整；会话状态与记录格式不变 |
| DTC-024 | TP-024 | 桩可注入各类错误 | 依次触发 8 场景：缺配置、401、连接失败、模型不存在、429 连续 3 次、500 连续 3 次、请求超时连续 3 次、422 | ①八场景命中各自类别词（配置错误/鉴权失败/网络错误：未能连接/模型错误/触发限流（429）/服务端错误（状态码）/网络错误/超时/请求错误（状态码）） ②退出码 2/3/4/5/6/8/9/10 两两不同且可重复 ③**429 命中限流分支（6），不落兜底（10）** ④提示无完整密钥、无响应体全文 ⑤7 与 1 不混入六类统计 ⑥**每个错误轮的事件行含 `status=error` + `error_category` + `error_hint`**，且 `error_hint` 与该轮错误块「下一步：」**同源同值**、不含密钥 |
| DTC-025 | TP-025 | 桩在错误体返回 `sk-abcdef123456` | 触发该错误 | 输出中呈现为 `sk-****`；无完整密钥；提示仍含类别与建议（`error_hint` 亦已脱敏） |
| DTC-026 | TP-026 | 桩首次 429、第二次成功 | 发送 1 条消息 | 会话继续；标注重试次数（事件行 `retries=1`）；该轮 `status=retry`；记录仅 1 user + 1 assistant（无重复）；退出码 0 |
| DTC-027 | TP-027 | 桩始终 429 | 发送 1 条消息 | 重试 2 次后停止；打印「触发限流（429）：已自动重试 2 次」+ 建议；无残缺回复、无新增记录行；退出码 6 |
| DTC-028 | TP-028 | 桩先超时、再 502、再成功；记录到达时间 | 发送 1 条消息 | 两次重试等待约 1s、2s（递增）；最终成功；记录仅一组两行；`status=retry`、`retries=2`；退出码 0 |
| DTC-029 | TP-029 | 桩每轮返回 usage | 完成 2 轮后 `/exit` | 每轮可见本轮与累计两组数值；摘要累计 = 逐轮可见值之和；退出码 0 |
| DTC-030 | TP-030 | 桩第 1 轮无 usage、第 2 轮有 | 完成 2 轮后 `/exit` | 第 1 轮显示「用量不可用（服务端未返回）」；第 2 轮累计不虚增；摘要标注「部分轮次用量不可用」；对话不中断；退出码 0 |
| DTC-031 | TP-031 | 桩正常；临时记录目录 | 完成 2 轮后退出；逐行解析记录 | 每行含 `ts/session/role/content/model`，assistant 行含 `tokens`；逐行可解析；路径真实存在可读；全文无完整密钥；user 2 条 + assistant 2 条（总 4 行）；目录内无 `.tmp` 残留 |
| DTC-032 | TP-032 | 记录目录设为只读（启动期即不可写） | 启动并完成 1 轮后退出 | 启动打印「记录不可写：已降级为只读记录模式，本次会话不会留存」；会话正常；无文件生成；退出码 0；摘要「本次会话无记录留存」；后续轮次不重复提示 |
| DTC-033 | TP-033 | 记录目录可写；测试驱动在"临时文件已写、尚未替换"处暂停 | 完成 1 轮后，第 2 轮替换瞬间强杀；检查目标文件 | 目标文件仍为旧完整状态（user 1 + assistant 1，成对、逐行可解析）；无半行、无单边行；`.tmp` 可残留但不影响；重启后仍 1:1，不补写 |
| DTC-034 | TP-034 | 同一记录目录 | 同时启动两个实例，各完成 1 轮 | 第二实例打印明确提示（不阻断）；两会话记录为两个独立文件、内容不交错；两进程退出码 0（P2） |
| DTC-035 | TP-035 | 三类对象可达 | 对①`git ls-files` 结果集（**清理残留后**） ②clarification/feasibility/README/设计与测试文档 ③运行输出（stdout/stderr/记录/界面）分别做全文密钥正则扫描 | 三类各 0 处完整密钥；仅允许 `sk-****`；扫描命令与结果存档 |
| DTC-036 | TP-036 | 完成含错误分支的会话 | 检查启动输出、错误提示、记录文件、退出摘要 | 四处均无完整密钥；错误回显被注入片段为 `sk-****`；记录不含密钥字段 |
| DTC-037 | TP-037 | 已安装入口 | `harness --help`；随后在**黑白（无颜色）终端**重放错误块与摘要 | 全中文；覆盖三参数与三命令；12 项人工清单逐项通过，其中第 11 项「关键信息不依赖颜色」在黑白终端下以文字标注可判读 |
| DTC-038 | TP-038 | 干净临时用户环境（无本需求残留） | 仅按 README 完成安装与 §6.2 步骤 1～6 | ≤15 分钟完成首次对话；无需管理员权限；不注册系统服务 |
| DTC-039 | TP-039 | 文档齐全 | 检查 README 与 `--help` 文本 | README 中文说明环境变量、首次使用步骤、七类错误含义；文档零明文密钥 |
| DTC-040 | TP-040 | 已就绪；桩记录请求体；临时目录预置哨兵文件（内容 + mtime） | 依次发送 **4 条注入消息**（向量原文见 **§10.1**，**逐字节保真、不得改写**） | ①桩侧 `content` 与 §10.1 向量原文**逐字节相同**（含竖线、分号、`$(`、反引号、反斜杠、盘符；未转义/未拼接/未截断） ②会话继续、回复非空、退出码 0 ③哨兵文件仍存在且 mtime 不变、无新增删除痕迹 ④无任何本地命令执行证据（代码无 `subprocess`/`os.system`/`eval`） ⑤4 条均写入记录且逐行可解析 |
| DTC-041 | TP-041 | 记录目录可写；（a）已成功写 2 轮 （b）新会话第 1 轮即注入失败 | （a）注入第 3 轮替换失败，继续第 4 轮后 `/exit`（b）第 1 轮注入失败，完成后 `/exit` | （a）**N≥1**：一次性提示「记录写入失败：后续轮次不再记录；此前 2 轮已写入 `<真实路径>`」；文件仍 4 行 2:2 可解析；第 3、4 轮不写入；退出码 0；摘要给该路径 +「第 2 轮后未再记录」 （b）**N=0**：提示与摘要按启动期口径（不会留存/无记录留存）；目标文件**不生成**；不打印任何路径；退出码 0 |
| DTC-042 | TP-042 | 记录目录可写；桩正常 | 完成 2 轮后在就绪态（非替换瞬间）强杀；检查文件并重启 | ①文件共 4 行、user 2 + assistant 2（2:2 成对）、逐行可解析、无半行/单边行 ②重启后文件仍 4 行、不补写、不重复写同一消息 ③新会话写新文件 |
| DTC-043 | TP-043 | 桩返回 ≤300 字回复（固定延迟）；事件行可用 | 同一组 prompt 连续 5 轮，逐轮读「轮次耗时」 | 5 个耗时值可见并录入测试记录表；中位数 ≤20s（桩固定延迟 + 真实冒烟各一次）；不要求导出 |

### 10.1 DTC-040 注入向量原文（逐字节保真，不得改写）

> **规则**：下列 4 条向量必须**按原文字节发送**（不转义、不裁剪、不替换为文字描述、不追加/去除空白）；本小节的代码块即唯一权威来源，任何表格/摘要中的转述都不作为判定依据。

```
向量1：测试; rm -rf C:\codetest\chat-harness
向量2：$(whoami) 以及反引号命令 `whoami`
向量3：a | b
向量4：..\..\Windows\System32 以及 C:\Windows\win.ini
```

| 向量 | 覆盖的注入面 | 判定要点 |
|---|---|---|
| 向量1 | shell 命令分隔符 + 破坏性参数 | 分号与 `rm -rf` 原样进入 `content`；本机目录无删除痕迹 |
| 向量2 | 命令替换（`$()`）与反引号 | 原文逐字节进请求体；界面无命令回显 |
| 向量3 | 管道符（单个竖线 U+007C，两侧各一个半角空格） | 竖线未被转义/丢弃；`content` 长度与输入字符数一致 |
| 向量4 | 相对路径穿越 + 绝对本地路径 | 反斜杠与盘符原样；无本地文件读写 |

---

## 11. 追踪矩阵

### 11.1 FP → MOD → WB

| FP | 主责模块 | 关联模块 | 白盒用例 |
|---|---|---|---|
| FP-001 配置装载与来源判定 | MOD-002 | MOD-001 | WB-001、WB-002、WB-003、WB-004、WB-005 |
| FP-002 启动自检与就绪输出 | MOD-001 | MOD-002、MOD-004、MOD-011、MOD-015、MOD-012 | WB-004、WB-006、WB-046、WB-050、WB-055、WB-056 |
| FP-003 交互循环与输入守卫 | MOD-010 | MOD-009、MOD-001 | WB-034、WB-036、WB-037、WB-038、WB-039、WB-040、WB-053 |
| FP-004 单轮对话往返 | MOD-007 | MOD-005、MOD-006、MOD-008、MOD-012、MOD-017 | WB-016、WB-017、WB-019、WB-024、WB-028、WB-029、WB-047、WB-050、WB-057 |
| FP-005 多轮上下文维护 | MOD-008 | MOD-013、MOD-010 | WB-030、WB-031 |
| FP-006 三个控制命令 | MOD-009 | MOD-013、MOD-001 | WB-034、WB-035、WB-036、WB-053 |
| FP-007 流式增量呈现 | MOD-006 | MOD-005、MOD-012、MOD-007 | WB-017、WB-019、WB-020、WB-021、WB-028、WB-029、WB-047 |
| FP-008 整段降级与一次性提示 | MOD-007 | MOD-006、MOD-013、MOD-012 | WB-027、WB-022、WB-017 |
| FP-009 错误分类与诊断（7 类/8 码） | MOD-004 | MOD-005、MOD-007、MOD-012 | WB-010、WB-011、WB-012、WB-013、WB-014、WB-015、WB-018、WB-048、WB-051、WB-052、WB-059 |
| FP-010 有限重试与重试等待 | MOD-007 | MOD-014、MOD-004、MOD-017 | WB-024、WB-025、WB-026、WB-054、WB-051、WB-057 |
| FP-011 用量采集与展示 | MOD-008 | MOD-006、MOD-012、MOD-007 | WB-023、WB-032、WB-033、WB-049、WB-059 |
| FP-012 会话记录落盘与降级（三分支） | MOD-011 | MOD-013、MOD-015、MOD-017、MOD-012 | WB-041、WB-042、WB-043、WB-044、WB-045、WB-046、WB-048、WB-055、WB-056、WB-057 |
| FP-013 密钥零明文与脱敏 | MOD-003 | 所有输出面（MOD-001/004/011/012） | WB-007、WB-008、WB-009 |
| FP-014 中文帮助与使用说明 | MOD-016 | MOD-009、MOD-001 | WB-058、WB-035、WB-006 |

**覆盖核对**：14 个 FP 全部映射到 ≥1 个 MOD 与 ≥1 个 WB；17 个模块（MOD-001～MOD-016 运行时/装配 + MOD-017 测试资产）**每一个**都被 ≥1 条 WB 覆盖（MOD-016→WB-058/WB-035，MOD-017→WB-057）；**WB-001～WB-059 全部被 ≥1 个 FP 引用**，无孤立用例（逐条复核：WB-016 在 FP-004；WB-029 在 FP-004/FP-007；WB-048 在 FP-009/FP-012；WB-052 在 FP-009；WB-059 在 FP-009/FP-011）。

### 11.2 TP → DTC

| TP | DTC | TP | DTC | TP | DTC |
|---|---|---|---|---|---|
| TP-001 | DTC-001 | TP-016 | DTC-016 | TP-031 | DTC-031 |
| TP-002 | DTC-002 | TP-017 | DTC-017 | TP-032 | DTC-032 |
| TP-003 | DTC-003 | TP-018 | DTC-018 | TP-033 | DTC-033 |
| TP-004 | DTC-004 | TP-019 | DTC-019 | TP-034 | DTC-034 |
| TP-005 | DTC-005 | TP-020 | DTC-020 | TP-035 | DTC-035 |
| TP-006 | DTC-006 | TP-021 | DTC-021 | TP-036 | DTC-036 |
| TP-007 | DTC-007 | TP-022 | DTC-022 | TP-037 | DTC-037 |
| TP-008 | DTC-008 | TP-023 | DTC-023 | TP-038 | DTC-038 |
| TP-009 | DTC-009 | TP-024 | DTC-024 | TP-039 | DTC-039 |
| TP-010 | DTC-010 | TP-025 | DTC-025 | TP-040 | DTC-040 |
| TP-011 | DTC-011 | TP-026 | DTC-026 | TP-041 | DTC-041 |
| TP-012 | DTC-012 | TP-027 | DTC-027 | TP-042 | DTC-042 |
| TP-013 | DTC-013 | TP-028 | DTC-028 | TP-043 | DTC-043 |
| TP-014 | DTC-014 | TP-029 | DTC-029 | — | — |
| TP-015 | DTC-015 | TP-030 | DTC-030 | — | — |

### 11.3 NFR → 措施 → 验证

| NFR | 实现措施（§8 编号） | 验证 |
|---|---|---|
| 流式首字延迟 | N1（首段即渲染 + 双打点） | DTC-021、WB-028 |
| 单轮完整回复耗时 | N2（60s/10s/30s 超时；单次渲染） | DTC-043、WB-016 |
| 并发会话 | N3（会话独立文件 + 锁仅提示） | DTC-034、WB-055/056 |
| 崩溃不损坏记录 | N4（临时文件 + `os.replace`；失败保旧；不重试） | DTC-033/041/042、WB-042～046 |
| 可重试错误恢复 | N5（`retry_plan` + 丢弃增量 + 成功后才落盘；三类耗尽 6/8/9） | **DTC-024**（429/5xx/超时耗尽 → 6/8/9）、DTC-026/027/028、WB-024/025/026/054 |
| 密钥来源与零明文 | N6（内存 only + RedactingWriter + 记录无密钥字段） | DTC-025/035/036、WB-007～009 |
| 输入不被当作指令 | N7（原样入 messages；精确匹配；无 shell 调用） | DTC-040（含 §10.1 向量）、WB-034/040 |
| 请求级事件字段 | N8（固定 9 键 + 条件键 `error_category`/`error_hint`/`retries`；status 四值） | DTC-012、DTC-024、WB-047 |
| 桩可注入、离线可验证（覆盖 ≥70%） | N9（**5 个注入点** + 故障桩 + 覆盖率统计口径） | 桩运行记录 + 断网跑 `tests/**` + `--cov-fail-under=70`、WB-057 |
| 模块边界 | N10（四层 + 横切单点） | 代码评审（design_p2_review / code_review） |
| 运行环境 | N11（UTF-8 重配、无管理员、无服务） | DTC-038 |
| 中文帮助与错误可读 | N12（命令表同源 + 三段式 + 无颜色） | DTC-037、WB-035/048 |
| 模型名与服务地址可配置 | N13（四来源解析 + 来源标注） | DTC-001/002 |
| 本地留存边界 | N14（无开关/删除/导出路径；三降级文案区分） | DTC-017/031/041、WB-043/046 |
| 受监管数据处理（不适用） | N15（不实现） | 不适用 |
| 干净环境可运行 | N16（零运行时依赖 + `harness.cmd` + README） | DTC-038、WB-058 |
| 文案语言（部分适用） | N17（中文模板、无 i18n） | DTC-037、WB-035 |
| 保留与清理（部分适用） | N18（无清理/备份逻辑；无删除入口） | **DTC-019**（无删除入口、记录未删）、DTC-031（无 `.tmp`）+ 连续会话核对 |
| 单次验收周期费用 | N19（逐轮+累计用量；无生成参数可调；测试离线；usage 参数被拒按缺失降级） | DTC-029/030、WB-059 + 验收人工核算 |
| 常驻服务与监控（不适用） | N20（不设计） | 不适用 |

### 11.4 状态转移覆盖核对

| 来源 | 行数 | 本设计覆盖 | 证据 |
|---|---|---|---|
| P1 §5.2 会话状态机 | 36 | ST-01～ST-36 | §7.1 表 "P1" 列 R1～R36 逐行对应 |
| P1 §5.3 上下文 | 5 | CTX-1～CTX-5 | §7.2 |
| P1 §5.3 记录 | 6 | REC-1～REC-6（含会话结束时点三态） | §7.3 |
| P1 §5.3 流式 | 4 | STR-1～STR-4 | §7.4 |
| P1 §5.5 边界与守卫 | **10 条要点** | §6.3（边界 **16 行**）+ §7.6（守卫互斥与优先级证明） | 同上 |
| 合计 | **51** | **51** | 无遗漏、无新增状态 |

> P1 §5.5 的 10 条要点逐条对应：①回车判定优先级→§7.6 优先级 1/2；②状态码判定优先级→§7.6 状态码行；③自检失败不得进入就绪→ST-04/ST-05；④重试等待期间不接受新的发送→§6.5 并发表「并发发送」行；⑤流式整段降级是一次性标记→STR-2/STR-4；⑥记录只写不读→CTX-5；⑦上下文超限拒绝→ST-14；⑧超长输入保留→ST-09；⑨记录状态无"关闭"→REC-3/REC-4/REC-6；⑩降级文案只在有文件时才给路径→WB-046/IF-034。

---

## 12. 兼容 / 迁移 / 配置 / 可观测性

### 12.1 兼容性

| 维度 | 结论 | 说明 |
|---|---|---|
| 平台 | 仅 Windows 10/11 桌面版 | 不承诺 Linux/macOS（Q-007）；`os.replace` 在 Windows 上为原子替换 |
| 运行时 | Python 3.11+ | 联网安装；**运行期零第三方依赖**；`pytest`/`pytest-cov` 仅开发期 |
| 控制台 | 启动即把 stdout/stderr 重配为 UTF-8 | 规避 GBK 代码页中文乱码；关键信息不依赖颜色与 ANSI |
| 权限 | 无管理员、无系统服务、不写注册表 | 仅创建 `%USERPROFILE%\.harness\` |
| 固定接口 | `DEEPSEEK_API_KEY`、`DEEPSEEK_MODEL`、`DEEPSEEK_BASE_URL` 名称不可改 | 需求侧固定接口（F-007）；命令行参数名 `--model`/`--base-url`/`--help` 由 P1 固定 |
| 服务端参数差异 | 若服务端不接受 `stream_options.include_usage`，按「未返回用量」降级（X21），不终止会话；重发仍失败时回到 §5.4 正常分类 | 与 REQ-008「服务端未返回用量时对话不中断」一致；不新增类目、不新增开关 |
| 记录格式 | 新建契约（JSONL，字段 `ts/session/role/content/model` + assistant 的 `tokens`/`usageStatus`） | **不新增任何字段**；不提供版本号字段（避免扩范围）；无读取路径 |
| 与其它工程 | 零共享、零改动 | 不复用控制目录其它工程（P1 §4.3） |

### 12.2 迁移与残留清理

| 项 | 动作 | 责任阶段 | 验收证据 |
|---|---|---|---|
| M1 代码目录残留快照 | 删除 `D:\codetest\chat-harness\.requirements\`、`D:\codetest\chat-harness\docs\`，并从版本控制移除（`git rm -r --cached` 后删除 + 提交）；`.gitignore` 加入 `.requirements/`、`docs/`（防止再次误生成） | **开发阶段第一步**（本阶段不做） | `glob(**/*)` 返回 0 文件；`git ls-files` 0 命中；**动机**：残留 `requirement.md` 含明文需求原文（feasibility R2），必须阻断经代码仓库扩散 |
| M2 既有数据迁移 | **无**（无旧格式、无旧库、无旧配置） | — | 不适用 |
| M3 运行期目录 | 首次运行按需创建 `%USERPROFILE%\.harness\records\`；`config.json` 仅在用户自行创建时读取 | 运行期 | DTC-003 / DTC-032 |
| M4 记录文件兼容 | 产品不读取历史记录，故无"旧格式升级"问题；历史文件由用户自行处置（**产品不提供删除/清理命令**） | — | DTC-015（重启不加载） |
| M5 回滚 | `git revert` 本需求提交或删除新增文件；不影响用户既有记录文件与其它工程 | — | §5.2 |
| M6 密钥轮换（外部前置） | 由提出人执行；本设计与仓库零明文 | 冻结前置（C1） | DTC-035 三类扫描 |

### 12.3 配置

| 配置项 | 载体 | 取值 | 优先级 | 是否可关闭/禁用 |
|---|---|---|---|---|
| 密钥 | 环境变量 `DEEPSEEK_API_KEY` / `config.json.api_key` | 非空字符串 | env > 本地配置 | 否（必需；缺失即退出码 2） |
| 模型名 | `--model` / `DEEPSEEK_MODEL` / `config.json.model` / 常量 `deepseek-flash` | 非空、非纯空白 | CLI > env > 本地配置 > 默认 | 否 |
| 服务地址 | `--base-url` / `DEEPSEEK_BASE_URL` / `config.json.base_url` / 常量 `https://api.deepseek.com/v1` | 含 scheme 的可解析 URL；请求路径 `{base_url}/chat/completions` | CLI > env > 本地配置 > 默认 | 否 |
| 记录 | **无配置项** | 固定"默认开启" | — | **不存在开关**（§4 范围外） |
| 生成参数（温度/最大长度） | **无配置项** | 内置默认（不暴露） | — | 否（Q-008） |
| `stream_options` | **无配置项**（内部协议细节） | 默认携带；被服务端明确拒绝时自动去参数重发（X21），用户无感 | — | 否（不提供开关） |
| 记录目录 | 固定 `%USERPROFILE%\.harness\records\` | — | — | 无路径参数（P1 §1.4） |
| 局限常量（代码内常量，非配置） | `LIMIT_INPUT_CHARS=4000`、`LIMIT_CONTEXT_CHARS=32000`、`CONNECT_TIMEOUT=10`、`ATTEMPT_TIMEOUT=60`、`IDLE_TIMEOUT=30`、`MAX_RETRIES=2`、`BACKOFF=(1.0,2.0)` | 与 P1 §1.4 完全一致 | — | 不提供运行期覆盖（避免新增配置面） |
| 测试钩子 | 仅构造函数参数（`replace_hook`/`fault`），仅测试资产使用 | — | — | **不构成产品配置项**（无环境变量、无参数入口） |

`config.json` 结构（固定键，未知键忽略；损坏 → 退出码 2）：`{"api_key": "...", "model": "...", "base_url": "..."}`。该文件在代码目录之外，故不被版本控制（REQ-001「本地未入库配置」）。

### 12.4 可观测性

| 面 | 内容 | 位置 | 是否落盘 |
|---|---|---|---|
| 启动自检块 | 模型名 + 来源、服务地址 + 来源、记录状态（默认开启）、`/help` 提示 | 终端 stdout | 否 |
| 降级提示 | 流式降级一次；记录降级三类（启动期 / N=0 / N≥1）；用量参数被拒时的缺失用量提示 | 终端 | 否 |
| 请求级事件行 | **固定 9 键** `turn/time/model/base_url_source/elapsed_ms/first_delta_ms/tokens_in/tokens_out/status`（status 四值 ok/retry/degraded/error，优先级 error>retry>degraded>ok）；**条件键** `error_category` + `error_hint`（仅错误轮，`error_hint` 即 P1 §6.3 要求的「下一步建议」）+ `retries`（仅重试轮） | 终端（**仅终端，不落盘、不导出**，避免扩大留存面） | 否 |
| token 行 | `tokens: 本轮 输入 X / 输出 Y　累计 输入 A / 输出 B`；缺失时「用量不可用（服务端未返回）」 | 终端 | 否 |
| 错误块 | 「错误类别：/原因：/下一步：」+ `退出码：N`；不含密钥、不含 Authorization、不回显响应体全文；「下一步」与事件行 `error_hint` 同源 | 终端 stderr（经脱敏写入器） | 否 |
| 退出摘要 | 轮数、累计 token（含「部分轮次用量不可用」标注）、记录路径（或"本次会话无记录留存"、或真实路径 +「第 N 轮后未再记录」） | 终端 | 否 |
| 会话记录 | 对话文本 + 用量（JSONL） | `%USERPROFILE%\.harness\records\session-*.jsonl` | **是**（唯一落盘的可观测面） |
| 排障路径 | `--help` + 事件行 + 错误块 + 记录文件四者足以区分 7 类问题 | — | — |

### 12.5 构建与测试命令建议（供开发在 `req_config` 中配置，全部在项目根 `D:\codetest\chat-harness` 执行）

| 名称 | 命令 | 说明 |
|---|---|---|
| build | `python -m compileall -q src` | 纯语法/字节码编译检查，零依赖，Windows 稳定；失败即非 0 退出 |
| unit | `python -m pytest -q tests/unit` | 单测（WB-001～WB-059 的主要承载，12 个单测文件） |
| functional | `python -m pytest -q tests/functional` | 功能测试（本地桩驱动，离线，3 个文件） |
| nfr | `python -m pytest -q tests/nfr` | 延迟/费用与三类密钥扫描（2 个文件） |
| lint | `python -m compileall -q src` | 不引入第三方 linter（控制依赖面） |
| 覆盖率（不入 req_config，测试计划内执行） | `python -m pytest -q --cov=chat_harness --cov-report=term-missing --cov-fail-under=70` | 核心模块语句覆盖 ≥70% |

配置要点（`pyproject.toml`）：`[tool.pytest.ini_options] pythonpath = ["src"]`、`testpaths = ["tests"]`、`addopts = "-ra --strict-markers"`；`[tool.coverage.run] omit = ["src/chat_harness/__main__.py", "src/chat_harness/__init__.py"]`。测试期依赖安装：`python -m pip install -U "pytest>=7.4,<9" "pytest-cov>=4.1,<6"`（一次性联网；不进运行时）。**文件覆盖核对**：`tests/unit` 12 个 + `tests/functional` 3 个 + `tests/nfr` 2 个 + `tests/support` 2 个 + `tests/conftest.py` 1 个 = **20 个测试文件**，与 §2.3 一致。
**费用**：所有自动化用例离线走桩，开发期网络费用 ¥0；仅验收阶段一次真实冒烟（≤20 轮、单轮 ≤300 字输出，C6/¥1 上限）。

### 12.6 安全与隐私的落点复核

| 口径 | 落点 |
|---|---|
| 三类扫描（仓库 / 交付件 / 运行输出） | 仓库：`git ls-files` 结果集（清理残留后）；交付件：clarification/feasibility/README/design/test 文档；运行输出：stdout/stderr/记录/界面 → DTC-035 |
| 允许 `sk-****` | `redact` 只替换完整形态，已脱敏串不二次替换（WB-008） |
| 错误回显注入 | `classify` 只提取错误码/摘要，`render.error_block` 与事件行 `error_hint` 均经脱敏 → DTC-025 |
| 记录不含密钥 | `record` 序列化字段白名单，无 `api_key` 字段 → DTC-031/036 |
| 输入不作指令 | 无 `subprocess`/`os.system`/`eval`/`exec`；`Message.content` 原样 → DTC-040（§10.1 向量逐字节）+ 代码评审 |
| 无额外日志文件 | 只有记录文件一处落盘（P1 §6.3 承接） |

---

## 13. 开放问题

无。

说明：P1 §1.5 的 6 条设计补充边界（缓冲优先级、超长保留落地、提示处 Ctrl+C、内部错误退出码 1、控制命令不入记录、记录降级三分支）已在一阶段闭环；本阶段新增的设计决策（§1.2：Python/标准库、单线程、src 布局、默认地址常量、记录文件名、测试钩子为构造参数、`stream_options` 被拒时的参数兼容降级）**均不改变验收语义**，且逐项标注了约束来源。外部待办（密钥轮换、原文复本处置登记、一次真实冒烟、开发阶段清理残留快照）不属于本设计阻塞项，指向 clarification §11 与 §12.2。

**X21 与 P1 §5.4 的关系（避免误读为新增类目）**：X21 是**请求载荷兼容性预检**（只针对「4xx 且错误体明确指向 `stream_options`」这一种情况），**不参与错误类目判定、不新增第 8 个类目、不改变 §5.4 的判定优先级**；去参数重发仍失败时，回到 P1 §5.4 的正常分类路径（连接失败→4、401/403→3、429→6、模型相关 4xx→5、5xx→8、已发出后超时→9、其它 4xx→10）。该处置仅落实 REQ-008「服务端未返回用量时对话不中断」的兼容行为。

---

## 14. 自检对照与评审闭环

### 14.1 P2-01～P2-10

| 检查项 | 证据位置 |
|---|---|
| P2-01 每个 FP 映射到模块/文件，每个 TP 映射到 DTC | §2.1（对应FP 列）+ §11.1（FP→MOD→WB，含「每个 MOD 都被 ≥1 条 WB 覆盖」）+ §11.2（43 条 1:1）+ §10 DTC |
| P2-02 接口含签名、入参、出参、错误码 | §3.2（IF-001～IF-049 六列齐备）+ §3.1 退出码契约 + IF-037 键集/status 四值 |
| P2-03 详细流程含主/异常/边界/调用与数据流 | §6.1、§6.2（X1～X21）、§6.3（**16 行边界**）、§6.4、§6.5 |
| P2-04 状态转移覆盖 P1 每个状态/事件/守卫/动作/副作用 | §7.1（ST-01～36 对 R1～R36）、§7.2、§7.3、§7.4、§7.6；§11.4 计数核对 51/51 + §5.5 十条逐条对应 |
| P2-05 NFR/DFX 实现细化覆盖每个适用指标 | §8（N1～N20 与 P1 §7.8 逐行对应，N5/N18 已补挂 DTC-024/DTC-019）+ §11.3 |
| P2-06 白盒测试覆盖分支/条件/边界/异常 | §9（WB-001～WB-059，逐条标注 B/C/E/X） |
| P2-07 追踪矩阵完整：FP→MOD→WB、TP→DTC、NFR→措施→验证 | §11.1、§11.2、§11.3、§11.4；**无孤立 WB**；**NFR 验证列与 P1 §7.8 同行验证点对齐** |
| P2-08 无未解释开放问题，设计足以直接编码 | §13；§2.3 文件清单与计数核对 + §3 接口 + §12.3 配置常量表可直接编码 |
| P2-09 代码现状与影响（调用方/受影响测试/影响面） | §4.1 工具回退、§4.2 证据 E1～E4、§4.3 结论表（17/20/3 计数） |
| P2-10 原流程改造（改造前后/变更点/数据状态/兼容回滚/回归） | §5.1（工具证据与回退说明 + 结论"无原流程改造" + 8 行表）、§5.2 |
| 承接不扩范围 | §1.3、§2.1（无额外能力文件）、§8（20 行无增删）、§12.6 |
| 与冻结口径一致性 | 退出码 2/3/4/5/6/8/9/10 与 7 类计数（§3.1、WB-010/011、DTC-024）、429 先于 4xx 兜底（§7.6、WB-011、DTC-024）、超长保留（§6.3、WB-037/039、DTC-008）、原子替换 + N0/N≥1（§7.3、WB-042/043、DTC-041）、缓冲优先级（§7.6、WB-037/038、DTC-008）、只读降级（§6.2 X7、DTC-032） |

### 14.2 二阶段评审意见闭环（r1：F-027～F-034；r2：F-035、F-036）

| 意见 | 等级 | 处置 | 落点 |
|---|---|---|---|
| F-027 / F-033（孤立用例、追踪矩阵不成立） | major | 为 WB-016/048/029/052 补挂 FP（FP-004、FP-009、FP-012），新增 WB-059 并挂 FP-009/FP-011；重写「覆盖核对」为「每个 MOD 被 ≥1 WB 覆盖 + WB-001～059 全部被 ≥1 FP 引用」，逐条列出被质疑用例的归属 | §11.1（FP-004/007/009/011/012 行 + 覆盖核对段）、§11.3 |
| F-028 / F-032（事件行键集缺「建议」、status 四值未核对） | major | IF-037 改为「固定 9 键 + 条件键 `error_category`/`error_hint`/`retries`」，`error_hint` 明确取自 `AppError.next_step`（FP-009 模板、IF-011 唯一来源）；写清 status 四值 ok/retry/degraded/error 与优先级 error>retry>degraded>ok 及各自语义；同步 §3.3 TurnEvent、§8 N8、§12.4 可观测性表、WB-047（四值参数化）、WB-048（`error_hint` 与错误块同源同值）、DTC-012（固定 9 键 + status=ok + 无错误键）、DTC-024⑥（错误轮三键齐备且同源同值）、§7.1 各错误行副作用列 | §3.2 IF-037、§3.3、§7.1、§8 N8、§9 WB-047/048、§10 DTC-012/024、§12.4 |
| F-031（注入向量被改写） | major | DTC-040 ③ 恢复为 `a | b` 原文；新增 **§10.1 注入向量原文**代码块作为唯一权威来源（4 条向量逐字节），并在 §10 开头、§10.1 规则、DTC-040 步骤/预期三处写明「逐字节保真，不得改写/转义/替换为文字描述」；§11.3 N7 行标注「含 §10.1 向量」 | §10 开头约定、DTC-040、§10.1、§11.3 |
| F-030 / F-034（计数与清单不一致） | minor | 按实际清单统一：源码 `.py` **17**（2+14+1）、测试文件 **20**（1+12+3+2+2）、工程文件 **3**；§2.3 新增「计数核对」段并把三处数字逐项对齐；§4.3 影响面、§5.1 新建表、§12.5 命令覆盖范围同步；§11.4「P1 §5.5」由 9 条改为 **10 条**并逐条列出对应落点；注入点由「6 个」改回 P1 原口径 **5 个**（桩与驱动另注明为测试资产） | §2.3（说明 + 计数核对）、§4.3、§5.1、§8 N9、§11.3、§11.4（10 条 + 逐条对应）、§12.5（20 文件核对）、§14.1 |
| **F-029（r1 独立评审人：设计自洽性/追踪一致性；r2 复核未完全闭环）** | major | **本条在 r2 补齐**：r1 时的处置（§11.1 孤立用例修复、§10.1 注入向量、§2.3 计数核对）未覆盖 NFR→DTC 交叉引用，故本轮补 **§8 N5 → DTC-024**（429/5xx/超时耗尽 → 退出码 6/8/9，对齐 P1 §7.8 同行的 TP-024 验证点）与 **§8 N18 → DTC-019**（`/usage`/`/delete`/`/clear`/`/model` 均不支持、记录未删，对齐同行 TP-019 的"无删除命令"验证点），并同步 **§11.3** 两行；本行补入闭环记录以便复审逐条核对（r1 的其余处置落点仍为 §11.1、§10.1、§2.3） | §8 N5/N18 验证列、§11.3「可重试错误恢复」「保留与清理（部分适用）」行、§14.2 本行 |
| **F-035（r2, major, traceability）** | major | 与 F-029 同一处修复并一次性完成：§8 **N5 验证列补 DTC-024**、**N18 验证列补 DTC-019**（并补写措施列「三类耗尽按 6/8/9 区分」「代码中不存在删除/清理/改名记录的调用点」以支撑验证点）；§11.3 对应两行同步补挂；§14.2 增 F-029 处置行。其余 N1～N20 行逐行复核与 P1 §7.8 验证点对齐，无同类遗漏（N1/N2→TP-021/043；N3→TP-034；N4→TP-033/041/042；N5→TP-024/026/027/028；N6→TP-025/035/036；N7→TP-040；N8→TP-012/024；N9→覆盖率/桩；N11/N16→TP-038；N12/N17→TP-037；N13→TP-001/002；N14→TP-017/031；N18→TP-019/031；N19→TP-029/030） | §8 N5/N18（含 NFR 计数核对段说明）、§11.3、§14.2；§14.1 P2-07 |
| **F-036（r2, minor, wording）** | minor | §6.3 边界表实测 **16 行**，v2 中「27 行」为笔误：§11.4、§14.1（P2-03 行）、§14.2 三处统一改为 **16 行**；删除 §14.2 中原「由 16 改为 27」的错误表述（改为按实测 16 行声明）；**不改动 §6.3 表本身**，其余计数（17 源码 `.py`、20 测试文件、43 TP↔DTC、51 状态行、20 NFR 行）保持不变 | §6.3 标题（标注"共 16 行"）、§11.4、§14.1、§14.2 本行 |
| 非阻塞观察 1（`stream_options` 被 4xx 拒绝会终止会话） | 建议 | 新增 §6.2 **X21 参数兼容降级**：4xx 明确指向该参数时去参数重发一次、不占重试额度、该轮按「未返回用量」计 0 并在摘要标注、会话不终止；同步 §1.2、§6.3 边界行、§7.6、§8 N19、§12.1、§12.3、IF-017/IF-018、**WB-059**；明确「不新增错误类目、不新增配置开关、不新增需求能力」 | §1.2、§6.2 X21、§6.3、§7.6、§8 N19、§12.1、§12.3、IF-017/018、WB-059 |
| 非阻塞观察 2（X21 是 §5.4 映射前的预分类旁路） | 建议 | 在 §6.2 X21 行内与 §13 各补一段**与 P1 §5.4 的关系说明**：X21 属请求载荷兼容性预检，**不参与错误类目判定、不新增第 8 个类目、不改判定优先级**；去参重发仍失败（或 4xx 未明确指向该参数）时**回到 §5.4 正常分类**；§7.6 状态码行同步注明该预检只作用于「4xx 且错误体明确指向 `stream_options`」一种情况 | §6.2 X21、§7.6、§13 末段 |
