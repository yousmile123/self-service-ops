# 自助运维平台（Self-Service Ops Platform）

依据《自助运维平台架构规划方案 V0.1》开发的可运行实现。面向华为 VRP / 华三 Comware 网络设备的**变更与巡检操作台**——不是网管，不是 CMDB。

技术栈：**Vue3 + TypeScript + Vite + Pinia + Element Plus**（前端）/ **Python 3.11+ FastAPI + SQLAlchemy + asyncio 作业引擎 + SSE**（后端），Compass 风格 Web UI。

---

## 一、两种交付形态（都是 Web UI）

### 形态 A：Windows 一键启动（零 Docker，开箱即用）

前置：Python 3.11+（[下载](https://www.python.org/downloads/)）、Node.js 18+（仅首次需要，用于构建前端）。

```bat
:: 双击运行
start-windows.bat
```

脚本自动完成：建虚拟环境 → 装依赖 → 构建前端（若未构建）→ 启动服务 → 打开浏览器。

访问：**http://127.0.0.1:8000**　演示账号：`admin` / `Admin@123456`

> 交付时若已附带 `web/dist`，Windows 端**无需 Node.js**，只需 Python。

手动启动（等价）：

```bash
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt
python serve.py          # 读取 .env 后启动，等价于 uvicorn app.main:app
```

### 形态 B：Docker Compose 一键交付

前置：Docker + Docker Compose。

```bash
cp .env.example .env      # 按需修改密钥、驱动模式
cd deploy
docker compose up -d --build
```

访问：**http://localhost:8080**（Nginx 反代 8080→8000）。

- 单容器 `app` 内含 API + 作业引擎 + 前端静态文件；`nginx` 负责反代与 SSE 长连接。
- 数据卷挂载到宿主 `data/ logs/ snapshots/ reports/`，重启不丢。
- 可选 PostgreSQL：见 `.env.example` 与 `deploy/docker-compose.yml` 注释（需 `pip install -r requirements-pg.txt`）。

---

## 二、默认演示模式（DRIVER_MODE=mock）

默认 `DRIVER_MODE=mock`：**无需任何真实设备**即可跑通完整闭环。Mock 驱动模拟华为/华三的提示符、分页、确认提示、配置存储与回显，多台作业间配置状态保持，能看到真实 diff。

接真机：把 `.env` 改为 `DRIVER_MODE=ssh`，设备绑定凭证（用户名/密码/端口/可选特权密码）。驱动走 **asyncssh 交互式 shell**（`open_session` 无 command 即 shell，而非 exec 单命令），实现：提示符识别、登录后关闭分屏、super/enable 提权（密码只写不记日志）、[Y/N] 确认自动应答、连接/命令/全量配置三层超时、UTF-8→GBK 回退、单设备会话锁；失败原因（认证失败/超时/不可达）通过作业日志与 SSE 原样透传。

**设备纳管要求 SSH 登录信息**：新增设备时可二选一——「使用已有凭证」或「直接填写账号密码」（自动创建凭证、AES-GCM 加密入库），保存前可用「测试 SSH 连接」真实试连（不受演示模式影响）。批量导入 Excel 含「登录账号/登录密码/SSH端口/特权密码/凭证名称」列，填了即自动纳管；只有绑定有效凭证的设备才计入「已纳管」。

---

## 三、已实现功能（对照架构方案）

| 模块 | 优先级 | 状态 | 说明 |
|---|---|---|---|
| 资源管理 | P0 | ✅ 可用 | 台账 CRUD、设备内嵌 SSH 账号密码或复用凭证、三步式 Excel 批量导入、分组标签、软删除、KPI 统计 |
| 凭证管理 | P0 | ✅ 可用 | AES-GCM 加密入库、脱敏展示、明文查看二次确认+审计、按目标 IP 的 SSH 试连校验 |
| 模板与配置生成 | P0 | ✅ 可用 | 内置模板库（SNMP/SSH/配置/导入 4 类共 8 个）、Excel 模板下载/上传解析、Jinja2 + JSON Schema、变量字段可视化自定义（改名/类型/必填/默认值/枚举/正则）、从正文识别变量、版本递增、渲染预览、回滚命令 |
| 批量下发 | P0 | ✅ 可用 | 作业化四段式：预演→确认→备份→灰度执行→后校验，SSE 进度、行级日志、一键回滚 |
| 批量巡检 | P0 | ✅ 可用 | 巡检项原子化、四态判定、单会话多命令、HTML 报告、批次汇总 |
| 权限与审计 | P0 | ✅ 可用 | JWT 登录、三级角色、按分组授权基础、全动作审计流水 |
| 备份中心 | P1 | 🟡 骨架 | 快照列表/全文/双份比对、手工备份作业 |
| 合规基线 | P1 | ✅ 可用 | 内置等保/加固基线（7+3 条规则）、一次采集多规则判定、四态结果、合规得分、差异与整改建议、HTML 报告；规则可自定义增删 |
| 快速开局 | P1 | ✅ 可用 | 开局规则 CRUD、DHCP Option 66/67/43 三套服务端配置生成（ISC/Windows PS/dnsmasq）、三套设备侧引导脚本、上电回连匹配、令牌拉取渲染配置、引导记录 |
| 拓扑可视化 | P2 | 🟡 骨架 | SVG 设备拓扑、在线着色、节点跳转；LLDP 自动发现留接口 |
| 通知与报表 | P1 | 🟡 骨架 | 渠道配置、通知预览；真实 webhook 外发需配 target |

**后端架构严格遵循文档扁平化规则**：`modules/<能力>/{api,core,models}.py` 三件套，模块平级调用，能力注册表 `registry.yaml` 驱动菜单，公共层不承载业务。

---

## 四、关键流程验证（自测要点）

1. **登录**：`admin / Admin@123456`。系统默认**干净启动**（无演示设备/凭证），但**内置 8 个基础模板**（SNMP v3/v2c、SSH 华为/华三、基础配置、接口描述、ACL、导入说明）——这是平台能力库，不是演示数据，由 `SEED_TEMPLATES=true` 控制。若想连假设备一起演示，设 `SEED_DEMO=true` 后重启。
   - **模板中心**：按 4 类 Tab 浏览；「导入模板」Tab 可下载 Excel 模板（设备导入表带数据字典和下拉校验、SNMP/SSH 配置清单），上传解析后预览；点「新增模板 / 编辑」在抽屉里可视化定义变量字段——变量名、显示名、类型（文本/整数/数字/布尔）、必填、默认值、枚举选项、正则校验均可自定义，也能「从命令正文识别变量」，表格与 JSON Schema 双向同步；渲染预览自动带默认值并校验枚举/正则/范围；模板可下载为 JSON，「导出模板库」生成 Excel 归档。
   - **设备纳管与导入**：新增设备抽屉底部填 SSH 登录账号/密码（或选已有凭证），点「测试 SSH 连接」验证通过再保存；批量导入走「下载模板 → 上传解析预览 → 确认导入」三步，模板中的「登录账号/登录密码/SSH端口」会被加密入库为凭证，导入后设备自动标记为已纳管；预览表格只显示「已填写」，不展示密码明文。
2. **下发闭环**：作业中心 →「发起下发」→ 选模板 → 选设备 → 填变量 → 生成预演（看 diff 与危险命令）→ 勾选确认 → 执行 → 看设备方块矩阵与行级日志 → 一键回滚。
3. **巡检闭环**：巡检中心 →「发起巡检」→ 选模板与设备 → 提交 → 看四态汇总 →「查看 HTML 报告」。
4. **SSE 实时**：作业详情页订阅 `/api/jobs/{id}/stream`，断线按 `last_event_id` 续推。
5. **合规闭环**：合规基线 → 选「等保2.0三级」基线 + 2 台设备 → 发起比对 → 看得分/通过/不合规 → 按「整改建议」列逐条修复 → 查看 HTML 报告。演示库默认约 57 分（8 通过 / 6 不合规），便于直观看到差异。
6. **ZTP 闭环**：快速开局 →「DHCP 引导配置」选 ISC / Windows PS / dnsmasq 生成并下载 → 放到现场 DHCP 服务器 → 设备按 Option 66/67 获取引导脚本 →「模拟回连」填序列号 `210235A9` → 得到令牌与 `config_url` →「预览拉取的配置」验证渲染结果 →「引导记录」查看状态。
7. **接口文档**： http://127.0.0.1:8000/docs （FastAPI 自动生成）。
8. **一键冒烟**：`.venv/Scripts/python.exe tests/smoke_p1.py`（使用系统临时库，**不会删除 data/ops.db**；覆盖 44 项检查：全接口、合规闭环、DHCP 三格式、设备脚本、回连拉配置、P0 下发/巡检回归）。
9. **SSH 登录链路回归**：`.venv/Scripts/python.exe tests/test_ssh_refactor.py`（26 项：内联凭证加密落库、managed 自动置位、Excel 凭证列解析、批量导入凭证、试连参数透传）；`.venv/Scripts/python.exe tests/test_cli_ssh_live.py`（8 项：本地假 SSH 服务器实测交互 shell、提示符、分页关闭、确认应答、全量配置、错误密码原因）。
10. **模板变量自定义回归**：`.venv/Scripts/python.exe tests/test_template_vars.py`（14 项：自定义字段创建/持久化/改名、必填、枚举、正则、范围、布尔兼容、预览渲染）。

---

## 五、风险提示与常见坑（务必阅读）

1. **凭证加密密钥 `APP_MASTER_KEY`**：dev 用默认值无所谓；**生产必须改**，否则凭证密文可解。密钥一旦更换，历史凭证将无法解密——请妥善保管。
2. **JWT 密钥 `APP_JWT_SECRET`**：生产必须改，否则令牌可伪造。
3. **默认管理员密码**：`Admin@123456` 仅演示，生产首次登录立即修改，或启动时用 `INIT_ADMIN_PASS` 覆盖。
4. **数据库**：默认 SQLite 单机够用（500 台内）；多实例/高并发需切 PostgreSQL（见 `.env.example`）。切 PG 后注意 `DATABASE_URL` 格式与 `psycopg2-binary` 依赖。
5. **真机命令差异**：同样一句改主机名，华为/华三、不同版本行为不同。模板上线前务必先用 1 台灰度验证，不要一上来全量。
6. **危险命令**：`save/reset/reboot/undo` 默认受控；原生命令块在预演中标注"无法自动回滚"，需人工确认。
7. **并发与限流**：默认并发 5、单设备超时 30s、单条命令 10s。切勿为求快把并发调到 30 打满设备管理面。
8. **SSE 与反向代理**：Nginx 配置已关闭 `proxy_buffering`、超时 3600s。若自行部署代理，务必保留，否则进度流会被缓冲卡住。
9. **演示数据**：默认关闭（`SEED_DEMO=false`），系统只有管理员账号，不含任何演示数据。需演示时在 `.env` 设 `SEED_DEMO=true`，仅当设备表为空时写入一次。正式使用保持默认关闭即可。
10. **ZTP 引导安全**：`/api/ztp/bootstrap` 与令牌拉取配置端点为设备侧免登录设计。上线前必须叠加请求签名 + MAC/序列号白名单 + 速率限制，且 DHCP Option 43 的厂商子选项编号按设备手册核对，不要直接照搬演示值。
11. **DHCP 配置生成**：生成脚本仅做参数拼接与基础防注入，不会自动下发到 DHCP 服务器；Windows 版需管理员权限，ISC 版请先 `dhcpd -t` 语法校验。
12. **SQLite WAL 文件**：运行时 `data/ops.db` 主库很小、数据大多在 `ops.db-wal`。**复制/备份项目时请连 `ops.db-wal`、`ops.db-shm` 一起复制，或先停服务再备份**，否则只拷 `ops.db` 会丢账号和数据。

---

## 六、登录问题自助排查（Windows）

双击 `start-windows.bat` 后默认密码 `admin / Admin@123456` 登不上，按顺序自查：

1. **先跑 `diagnose.bat`** —— 一次性输出 Python/依赖版本、`.env` 配置、数据库账号状态、默认密码校验结果、8000 端口占用情况。
2. **提示"端口占用"** —— 启动脚本会区分三种情况：① 端口空闲直接启动；② 8000 上跑着**本平台**（健康检查通过）→ 提示"已在运行"并直接打开浏览器，不会重复启动也不会报错；③ 被**其他程序**占用 → 明确报错，需在任务管理器结束该程序后重试。若你之前启动过服务又双击了 bat，看到"已在运行"属正常，直接刷新页面即可。
3. **提示"默认密码校验=失败"** —— 数据库里有残留 admin 但密码不是默认值。双击 `reset-password.bat` 一键重置；或直接删除 `data/ops.db*`（含 `-wal`/`-shm`）后重启，系统会自动重建管理员账号（演示数据默认不写入）。
4. **dev 模式自动自愈** —— 正常启动时，若检测到 admin 密码与 `INIT_ADMIN_PASS` 不一致，会自动重置为默认值并打印警告。`prod` 模式不会自动改密码（避免误覆盖）。
5. **密码哈希实现** —— 直接用 `bcrypt` 原生 API（兼容 passlib 生成的 `$2b$` 旧哈希），避免 passlib 与 bcrypt 版本组合导致的静默校验失败。

> 三个自助工具：`diagnose.bat`（诊断）、`reset-password.bat`（重置密码）、`start-windows.bat`（带端口检测的启动）。三者都是薄封装，实际逻辑在 `diagnose.py` / `reset_password.py` / `port_check.py`，也可直接 `python xxx.py` 运行。
> 所有 `.bat` 均为 CRLF 换行、纯 ASCII 命令——LF 换行会导致 cmd 的多行 `if (...)` 块解析错乱，这是 Windows 批处理最常见的"双击没反应"根因。

---

## 六、目录结构（对照文档第 8 章）

```
app/
  main.py              # 应用入口：装配路由、注册能力、启动任务引擎、演示种子
  registry.yaml        # 能力注册表：菜单/路由/权限点/图标
  config.py            # 环境变量配置
  models.py            # 模型聚合（建表用）
  common/              # db/auth/crypto/errors/sse/logger/mixins（禁止承载业务）
  drivers/             # base(六方法)/cli_ssh(asyncssh)/mock
  engine/              # queue/worker/guard（幂等·熔断·锁）
  modules/             # asset/cred/template/deploy/inspect/compliance/backup/ztp/audit/notify
tests/                 # smoke_p1.py（P1+P0 回归）、test_ssh_refactor.py（凭证链路）、test_cli_ssh_live.py（交互 SSH 实测）、test_template_vars.py（变量自定义），均用临时库
web/                   # Vue3 前端（src/pages 按页面分目录）
deploy/                # Dockerfile / docker-compose.yml / nginx.conf
serve.py               # 本地启动器（读 .env）
start-windows.bat      # Windows 一键启动
requirements*.txt      # 依赖
```

---

## 七、后续扩展建议（按架构方案分期）

- **P1 补全**：webhook 真实外发签名、合规基线的等保条款映射与整改作业自动生成。
- **P2 补全**：LLDP 邻接自动发现入库、AntV G6 替换当前 SVG 拓扑、链路带宽利用率着色。
- **P3**：审批流、双人复核确认令牌、LDAP/AD 对接、多租户隔离。
- **工程化**：pytest 用例、CI 构建、生产 `.env` 密钥托管（KMS/密钥文件）。

> 本实现是"能跑、能演示、能接真机"的可落地版本。真实设备差异与现场网络条件是主要工期风险，请按灰度原则逐步上线。

---

## 八、开源协议与免责声明

本项目采用 **MIT License**，完整条款见仓库根目录 [`LICENSE`](LICENSE)。

- 软件按 **“原样（AS IS）”** 提供，不附带任何明示或默示担保，包括但不限于适销性、特定用途适用性和不侵权保证。
- 在任何情况下，作者或版权持有人均 **不对任何索赔、损害或其他责任负责**，无论其源于合同、侵权或其他方式，也无论是否与软件本身、软件使用或其他交易有关。
- 使用者应自行评估本软件在生产环境中的适用性，并按灰度原则上线；真实设备差异、网络条件、配置错误、凭证泄露等风险由使用者自行承担。
- `.env.example` 中的默认密钥与管理员密码仅供本地演示，生产部署必须替换为独立强随机值。

如需保留版权声明、修改或分发本项目，请遵守 `LICENSE` 中的许可条件。
