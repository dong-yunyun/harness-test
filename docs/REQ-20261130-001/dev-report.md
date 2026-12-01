# 开发完成报告

> 需求：REQ-20261130-001 可对话 Harness（deepseek-flash 测试）
> 阶段：development（代码开发）｜分支 `req/REQ-20261130-001`｜base `de76cda`｜HEAD `cc8a8e2`
> 设计依据：design-p2 **v3**（哈希 `0ca2a63fe3ba`）+ design-p1 v4 + clarification v4
> 运行时：Python 3.12.10（本机）｜运行期零第三方依赖｜测试依赖 pytest 8.4.2 / pytest-cov 7.18.0

## 0. M1 残留清理（开发第一步，安全动机）

| 项 | 内容 |
|---|---|
| 动作 | 删除代码目录内早前误用控制目录产生的插件快照 `D:\codetest\chat-harness\.requirements\` 与 `D:\codetest\chat-harness\docs\` |
| 依据 | design-p2 §12.2 M1（「开发阶段第一步」）、§4.2 残留基准；动机：残留 `requirement.md` 含明文需求原文，须阻断经代码仓库扩散 |
| 删除前状态 | 二者均为 **untracked**（`git ls-files` 为 0 命中；`.requirements/` 已被 `.git/info/exclude` 排除），删除不改变任何受版本控制内容 |
| 删除后校验 | 代码目录 `**/*`（排除 `.git`）为 **0 个文件**；`git status --porcelain` 干净 |
| 防再生 | 新增 `.gitignore`，含 `.requirements/`、`docs/`（设计 §12.2 M1 明确要求），另含 `__pycache__/`、`.pytest_cache/`、`.coverage*`、`.pytest-tmp/` 等 |

## 1. 变更文件

提交链（base..HEAD，共 5 个提交，**44 个受版本控制文件**，均为新增）：

```
9ad305b feat(harness): 实现可对话 Harness（REQ-20261130-001）
adca66a test(conftest): tmp_path 改为每用例独立临时目录，适配受限执行环境
1a17ba8 test(infra): 覆盖率数据文件重定向到临时目录、禁用 pytest cacheprovider
0be4daa test(nfr): 记录文件缺失时在断言信息中带出 stdout/stderr，便于定位环境差异
cc8a8e2 test(conftest): 临时目录改用继承 DACL 的 mkdir，修复受限环境下写入被拒
```

**工程装配（6）**

- `.gitignore`（M1 要求，见 §0）
- `pyproject.toml`（零运行时依赖声明；`pythonpath=["src"]`；`addopts="-ra --strict-markers -p no:cacheprovider -p cov_bootstrap"`；coverage omit 入口文件）
- `README.md`（中文：三步上手 / 三环境变量 / 七类错误与退出码 / 记录说明）
- `harness.cmd`（`PYTHONPATH=%~dp0src` + `python -m chat_harness %*`，透传退出码）
- `AGENTS.md`（交付件，见 §1 末说明）
- `cov_bootstrap.py`（测试基础设施：`-p` 提前加载，把 `COVERAGE_FILE` 重定向到系统临时目录，见 §4-2）

**运行时源码（17 个 `.py`，与设计 §2.3 清单逐项一致）**

`src/chat_harness/`：`__init__.py`、`__main__.py`、`cli.py`(MOD-001)、`config.py`(002)、`redact.py`(003)、`errors.py`(004)、`transport.py`(005)、`stream_parser.py`(006)、`llm_client.py`(007)、`session.py`(008)、`commands.py`(009)、`input_guard.py`(010)、`record.py`(011)、`render.py`(012)、`app.py`(013)、`clock.py`(014)、`lockfile.py`(015)

**测试资产（21 个文件 = 设计 20 + 1，见 §4-1）**

- `tests/conftest.py`
- `tests/unit/`（13）：`test_config`、`test_redact`、`test_errors`、`test_transport`、`test_stream_parser`、`test_llm_client`、`test_session`、`test_commands`、`test_input_guard`、`test_record`、`test_render`、`test_lockfile`、**`test_app`（新增，§4-1）**
- `tests/functional/`（3）：`test_startup`、`test_conversation`、`test_record_and_exit`
- `tests/nfr/`（2）：`test_latency_and_cost`、`test_secret_scan`
- `tests/support/`（2）：`stub_server.py`（SSE/JSON/错误/延迟/截断/缺 usage 桩）、`drivers.py`（脚本化输入、假传输、记录解析、事件行解析）

契约实现要点（可逐条对照 design-p2）：退出码 2/3/4/5/6/8/9/10 + 7/1；**429 先于通用 4xx 兜底**；事件行固定 9 键 + 条件键 `error_category`/`error_hint`/`retries` + status 四值（error>retry>degraded>ok）；流式 SSE + 整段 JSON 降级（一次性提示）；超长输入 4000 保留原文可原样重发、上下文 32000 拒绝不截断；记录「临时文件 + `os.replace`」原子替换与 N0/N≥1 三态降级、**只写不读**；输入缓冲优先于空输入；`sk-` 脱敏（跨写块边界）；X21 `stream_options` 被 4xx 明确拒绝时去参数重发一次（不占重试额度）。

**AGENTS.md 交付**：经 `req_artifact(kind=agents-guide)` 提交（哈希 `607960aa1355`），由插件写入代码目录根，内容与本地撰写版本逐字一致（仅差插件自动追加的生成标记注释），已随首个提交入库。

## 2. 构建与单测证据

最终验证全部在需求流程内执行（`req_verify`，同一代码指纹 `46edc8ddc2`）：

| 证据ID | 命令 | 退出码 | 耗时 | 关键输出 / 日志 |
|---|---|---|---|---|
| EV-018 | `python -m compileall -q src` | 0 | 1431 ms | 无输出（语法/字节码编译通过）→ `.requirements/REQ-20261130-001/evidence/EV-018-build.log` |
| EV-019 | `python -m pytest -q tests/unit --cov=chat_harness --cov-fail-under=70` | 0 | 7195 ms | **219 passed**；`TOTAL 1424 stmts / 88 miss / 94%`；`Required test coverage of 70% reached. Total coverage: 93.82%` → `EV-019-unit.log` |
| EV-020 | `python -m pytest -q tests/functional` | 0 | 27014 ms | **48 passed**（离线本地桩） → `EV-020-functional.log` |
| EV-021 | `python -m pytest -q tests/nfr` | 0 | 6017 ms | **10 passed**（延迟/用量/费用 + 三类密钥扫描） → `EV-021-nfr.log` |

基线（`req_dev_start`，空项目，预期失败）：EV-001 build=0、EV-002 unit=1、EV-003 functional=1、EV-004 nfr=1。
过程证据（环境适配期间）：EV-005～EV-017，其中 EV-010/011/012 为受限执行环境下的失败尝试，EV-013～EV-017 为定位用逐次验证；最终以 EV-018～EV-021 为准（同一指纹、全 0）。

全量：`pytest -q` = **277 tests**（unit 219 + functional 48 + nfr 10）。

## 3. 功能自测

开发视角功能测试全部离线（本地桩 + 注入流 + 假时钟），无真实调用、无网络费用，可重复执行。按 DTC 覆盖情况：

| DTC | 承载测试 |
|---|---|
| DTC-001/002/003/004/005/006 | `functional/test_startup.py`（环境变量来源+桩收到请求、启动参数覆盖、密钥来自本地配置、缺密钥退出码 2 且无提示符、启动块四要素、非法参数含「无记录开关/`--help` 指引」） |
| DTC-007/008 | `test_conversation.py`（空输入 0 请求；4001 输入回显原文+缓冲重提再拒+短消息发送+缓冲清空+再回车空提示） |
| DTC-009 | `test_startup.py`（管道输入退出码 7、不挂起） |
| DTC-010/019 | `test_conversation.py`（`/delete`、`/usage`、`/clear`、`/model` 均「不支持的命令」、0 请求、记录未删） |
| DTC-011/012 | `test_conversation.py`（中文回复非空；事件行固定 9 键、status=ok、无 error/retries 键、目录内无日志文件） |
| DTC-013/014/015/016 | 上下文携带、`/reset` 后不携带、重启不加载记录、上下文超限拒绝且不截断 |
| DTC-017/037 | `/help` 内容与「无记录/删除命令」；`--help` 中文覆盖三参数三命令、无 ANSI 颜色码 |
| DTC-020/021/043 | 多段先后到达且桩侧时间戳不同、首段耗时可见；10 轮分位（P50≤3s/P95≤6s）；5 轮耗时中位数 ≤20s |
| DTC-022/023 | 整段 JSON 降级提示恰好一次、后续轮次不再提示、三轮均 status=degraded |
| DTC-024 | 表驱动八场景：401→3、模型 400→5、429×3→6、500×3→8、422→10、超时×3→9、连接失败→4、200 不可解析→1；每错误轮事件行含 `status=error`+`error_category`+`error_hint`，且 `error_hint` 与错误块「下一步：」同源同值；429 不落 10 |
| DTC-025 | 错误体注入 `sk-…` 输出为 `sk-****`，无完整密钥，`error_hint` 不含密钥 |
| DTC-026/027/028 | 429 后成功（retries=1、status=retry、记录仅 2 行）；始终 429→退出码 6、无记录；超时→502→成功（假时钟 sleep 序列 `[1.0, 2.0]`、retries=2、记录仅一组两行） |
| DTC-029/030 | 逐轮与累计用量、摘要累计=逐轮求和；缺用量轮显示「用量不可用（服务端未返回）」、累计不虚增、摘要标注「部分轮次用量不可用」 |
| DTC-031/032 | 记录字段齐备且 2:2、无 `.tmp` 残留、无密钥；记录目录不可写→只读降级、只提示一次、无文件、退出码 0、摘要「本次会话无记录留存」 |
| DTC-033/041/042 | 替换瞬间 BaseException 中断→目标文件保持旧完整 2 行；N≥1 失败→一次性提示含真实路径+N、旧 4 行保留、后续不写；N=0→启动期口径、无文件、无路径；正常退出后 4 行完整、重启不补写 |
| DTC-034 | 同目录预置他人锁→提示「另一个会话」不阻断；两会话各自独立文件、自建锁已释放 |
| DTC-035/036 | 三类对象密钥扫描 0 处完整密钥形态（仓库/文档/运行输出），记录字段白名单不含密钥字段 |
| DTC-040 | 4 条注入向量逐字节进入请求体（含竖线、分号、`$()`、反引号、反斜杠、盘符）；哨兵文件内容与 mtime 不变；源码无 `subprocess`/`os.system`/`os.popen`/`eval(`/`exec(` |

**开发视角单测**（WB-001～WB-059 主要承载，13 个文件 219 条）覆盖：配置四来源矩阵与非法值、脱敏幂等与跨块边界、8 条状态码判定与 429 优先级、超时三口径与连接重置、SSE 跨块重组/注释行/`[DONE]`/垃圾帧、重试决策与丢弃增量、降级一次性、X21 去参数重发、会话估算边界 32000/32001、命令精确匹配、输入判定优先级、记录三态与绝对原子性、事件行键集与 status 优先级、锁只删自建、app 主流程与 8 类致命退出码、EOF/提示处 Ctrl+C。

## 4. 已知问题与实现口径差异（**均不阻塞交付，无需缺陷单**）

> 结论：**未发现需要回改 design-p2 的实质偏差**。以下 12 项均为「细节偏差 / 人工验收项 / 测试基础设施适配」，**其中没有功能缺陷**，因此不关联 BUG 编号；不会阻塞交付，但请代码评审逐条确认是否接受该取值。

1. **测试文件 21 个（设计 §2.3 为 20）**：新增 `tests/unit/test_app.py`。原因：设计 §2.3 的 12 个 unit 文件未给 MOD-001/MOD-013 安排文件，但 WB-006/050/051/052/053 均可注入驱动做单元级验证，且 `unit` 命令带 `--cov-fail-under=70`，需要单元层覆盖 `app.py`/`cli.py` 才能稳定达标（当前 91%/84%）。语义未变，文件计数变化已在此登记。
2. **新增 `cov_bootstrap.py` + `.gitignore`**：`.gitignore` 是设计 §12.2 M1 明确要求（不在 §2.3 清单内）。`cov_bootstrap.py` 属测试基础设施：`req_verify` 在受限（只读工作目录）执行环境下运行命令时，coverage 默认把数据文件写到项目根会 `DataError: unable to open database file`；该模块以 `-p`（早于 pytest-cov 的 `tryfirst` 钩子）把 `COVERAGE_FILE` 指向系统临时目录，外部显式设置时尊重外部值。**产品运行时行为零影响**。
3. **启动块 5 行（IF-036 写「四行」）**：增加「密钥来源：<来源>」一行（只打来源标签、绝不打值），以满足 REQ-001/DTC-003「密钥来源可区分且不回显」；其余四行与设计一致。
4. **错误块格式**：按 IF-011/IF-039/WB-048 输出四行三段式（`错误类别：`/`原因：`/`下一步：`/`退出码：N`）。DTC-004 正文写作单行合写「配置错误：缺少 DEEPSEEK_API_KEY。下一步：…」，实现的语义要素逐项出现，仅排版不同。
5. **鉴权失败（401/403）原因带服务端错误摘要（≤200 字符，非全文）**：DTC-025 要求注入片段以 `sk-****` 形态可观察，需要把错误摘要带进错误块；仍不回显响应体全文、不含 Authorization、不含完整密钥。DTC-024 的「无响应体全文」断言按「不含原始 JSON 体」执行。
6. **输入缓冲优先级细化**：缓冲重提只在**空白输入（回车）**时触发（对应 ST-07「读到回车且缓冲非空」）；用户输入新的非空消息时按普通消息处理并在发送前清空缓冲（对应 DTC-008 ③「短消息发送成功、缓冲清空」）。WB-037/038 的双向互斥与优先级仍成立。
7. **记录 assistant 行字段**：`ts/session/role/content/model` + `tokens{in,out}` + `usageStatus`（design §12.1 明列 `tokens`/`usageStatus`）；user 行无 `tokens`/`usageStatus`；无任何密钥字段。
8. **收尾顺序**：ST-30 文字顺序为「summary→finalize」，实现取「先 `finalize()` 取摘要三态、再渲染 summary、最后释放锁」，否则摘要无法带出真实路径与「第 N 轮后未再记录」。三态文案与退出码不变。
9. **受限执行环境适配（测试基础设施，非产品行为）**：`req_verify` 的命令在只读工作目录 + 受限临时目录的沙箱下执行，实测两处约束并已适配：①`tempfile.mkdtemp` 在 Windows 生成「仅所有者」受保护 DACL，丢失父目录继承写权限 → 用例目录改用继承 DACL 的 `Path.mkdir()`；②coverage/`.pytest_cache` 写项目根被拒 → 覆盖率数据文件重定向 + 关闭 cacheprovider。产品路径仍写 `%USERPROFILE%\.harness\records\`，未做任何降级。
10. **人工验收项未纳入自动化**（设计 §12.5 明确属人工）：一次真实联网冒烟（DTC-038 干净环境 ≤15 分钟 / DTC-043 真实耗时 / DTC-011 回答相关性）、DTC-037 的 12 项人工清单（自动化仅覆盖「中文/参数完整/无颜色码」）、DTC-034 的真正双进程并发（以同目录预置他人锁 + 两会话独立文件验证）。
11. **强杀类用例为模拟**：DTC-033 用「替换前抛 BaseException」模拟进程被强杀（`record_turn` 只捕获 `Exception`，故 `.tmp` 可残留、目标文件保持旧完整状态），未做真实 `taskkill`。
12. **X21 仅以桩验证**：`stream_options` 被 4xx 明确拒绝的去参数重发路径由 WB-059（单测）+ 二次失败回落到正常分类（→10）覆盖，未用真实服务验证（真实服务若接受该参数则不会触发）。

## 5. 代码指纹

| 项 | 值 |
|---|---|
| 分支 | `req/REQ-20261130-001` |
| base commit | `de76cda7d454a39f63121ffde106da3975693bf6` |
| HEAD | `cc8a8e2933d9188bb780f463a98dbba6de875f3d` |
| 变更规模 | 44 个文件全部为新增（`git diff --name-only de76cda..HEAD` 计数 44）；工作区干净（`git status --porcelain` 空） |
| 验证指纹 | EV-018/019/020/021 均为 `fingerprint=46edc8ddc2`（同一代码状态，四条命令全 exit 0） |
| 交付件哈希 | clarification `15f6f7f84bb1`、feasibility `28f8f7a1c7f4`、design-p1 `fef38db3a08d`、design-p2 `0ca2a63fe3ba`、agents-guide `607960aa1355` |

## 6. 提交/版本

- 版本：`0.1.0`（`src/chat_harness/__init__.py`、`pyproject.toml`）
- 提交：`9ad305b` → `adca66a` → `1a17ba8` → `0be4daa` → `cc8a8e2`（HEAD）
- 回滚：`git revert cc8a8e2..9ad305b` 或删除新增文件即可；不影响控制目录其它工程与用户既有记录文件
- 下一步：进入 `code_review`（本报告与 EV-018～EV-021 为评审材料；`AGENTS.md` 已交付并入版本控制）
