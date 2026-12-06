# TriSync 交接说明（供后续 AI / 开发者继续完成）

## 1. 项目定位

TriSync 是局域网内 Windows / Linux / macOS 对等互联调度系统，无中心服务器。当前仓库为受限容器内完成的 Python 标准库原型，用于先把发现、TLS 会话、PSK/HMAC 签名、配置开关、文件/截图/剪贴板/电源/显示器/输入指令协议和本地控制面板跑通；协议信封、端口和配置字段与生产规划保持一致，后续 Rust + Tauri 生产版可复用。

## 2. 当前版本

- 版本：`1.0.0`
- Python：3.10+，仅使用标准库；`PIL` 在本机环境存在，但后端实现不强制依赖。
- 入口：`python3 -m trisync.runtime` 或 `./run.sh`
- 本地控制面板：`http://127.0.0.1:52210`（只绑定回环地址）

### 端口规划

| 端口 | 协议 | 用途 |
|------|------|------|
| 52200 | TCP | P2P 加密会话通道 |
| 52201 | UDP | 节点广播发现 |
| 52210 | TCP | 本地控制面板 |
| 52202 | UDP（规划） | WebRTC / 媒体串流通道，原型未实现 |

## 3. 目录与文件职责

```text
trisync/
├── README.md                         # 启动、配置、自测、安全与生产差异
├── HANDOFF.md                        # 本交接文件
├── package.json                      # 项目元信息
├── run.sh                            # 本地启动脚本
├── .gitignore
├── docs/
│   ├── protocol.md                   # JSON-RPC 信封、握手、指令表、安全规则
│   └── roadmap.md                     # M1–M6 进度对照与未完成项
├── scripts/
│   ├── check-ports.sh                # 端口占用自检
│   ├── install-desktop.sh             # Linux 桌面安装：~/.local/share、~/.local/bin、桌面条目
│   └── trisync.service                # systemd user 常驻单元
├── trisync/
│   ├── __init__.py
│   ├── config.py                     # JSON 配置默认值、环境变量覆盖、0600 持久化
│   ├── protocol.py                   # 消息封装、HMAC-SHA256 签名、PSK 指纹
│   ├── discovery.py                  # UDP 宣告/监听、TTL 节点缓存、快照
│   ├── node.py                       # TLS 自签证书、握手、会话表、指令分发、开关闸门
│   ├── transfer.py                   # data/files、data/captures、data/logs 目录、safe_path、SHA-256、文件列表
│   ├── platform.py                    # 能力探测、截图、剪贴板、电源计划命令、DDC/输入占位后端
│   ├── logger.py                      # RotatingFileHandler 滚动日志
│   ├── web_app.py                     # 本地 HTTP API 与静态文件服务
│   └── runtime.py                     # 装配 discovery / node / web_app 并常驻
├── web/
│   ├── index.html                     # 本机节点、在线节点、当前会话三张卡片
│   ├── css/app.css                    # OpenAI 浅色主题；复选框开关网格布局
│   └── js/app.js                      # fetch API、节点/会话刷新、命令执行、结果剔除大段 base64
└── TriSync-M3M6界面.png               # 当前控制面板截图
```

## 4. 已实现并在双节点自测通过的能力

### M1 发现与配置

- UDP 广播发现：设备名、系统、IP、TCP 端口、能力列表、PSK 指纹。
- 本地节点列表、密钥一致性标记、手动 IP + 端口直连、JSON 配置持久化。

### M2 加密会话

- TLS TCP 自签证书；`hello` / `hello-ack` 握手。
- HMAC-SHA256 消息签名；多会话隔离；断线清理。
- 校验失败的连接直接关闭并写日志。

### M3 文件 / 状态 / 受控终端 / 电源

- `status`：主机名、系统、负载、内存、运行时长。
- `shell.exec`：受控命令执行，由 `allow_shell` 闸门控制，默认关闭。
- `file.list` / `file.push` / `file.pull`：base64 传输，文件名、大小与 SHA-256 校验；文件只能落在 `data/files`，路径越界被拦截。
- `system.power`：`lock` / `suspend` / `restart` / `shutdown`；原型只返回计划命令，不直接执行重启或关机；`allow_power` 默认关闭。

### M4 截图 / 剪贴板 / 输入协议

- `screen.capture`：捕获一帧 PNG，返回 base64、尺寸与 SHA-256。
- `clipboard.sync` / `clipboard.get`：剪贴板文本双向互通。
- `input.mouse` / `input.keyboard`：消息结构与开关已就位；原型后端返回占位结果，原生注入需平台实现。

### M5 显示器调度

- `display.list` / `display.switch`：DDC/CI 协议与开关就位；当前容器无 `ddcutil`，返回 `unsupported`。

### M6 日志 / 设置项 / 打包辅助

- 分级滚动日志：`data/logs/trisync.log`，保留 5 份轮转。
- 功能开关：shell、文件、屏幕、剪贴板、输入、电源、显示器。
- 指令异常被捕获为结果错误，不中断会话。
- Linux 桌面安装脚本与 systemd user 单元已提供；尚未在真实桌面环境验证托盘、开机自启和安装包。

## 5. HTTP API

### GET

- `/api/health`：健康检查。
- `/api/config`：当前配置与本机信息。
- `/api/peers`：本机信息与发现到的节点快照。
- `/api/sessions`：当前会话列表。
- `/api/capabilities`：本机原生能力探测结果。

### POST

- `/api/config`：白名单字段写回配置。可编辑字段见 `web_app.py` 的 `EDITABLE_KEYS`。
- `/api/connect`：`{ "host": "127.0.0.1", "port": 52202 }`，返回 `session_id`。
- `/api/command`：`{ "session_id": "...", "command": "status", "args": { } }`。
- `/api/disconnect`：`{ "session_id": "..." }`。

## 6. 双节点本机自测

```bash
# 节点 A
TRISYNC_DATA_DIR=/tmp/ts-a TRISYNC_PSK=demo-psk \
TRISYNC_TCP_PORT=52200 TRISYNC_UDP_PORT=52201 TRISYNC_HTTP_PORT=52210 \
python3 -m trisync.runtime &

# 节点 B
TRISYNC_DATA_DIR=/tmp/ts-b TRISYNC_PSK=demo-psk \
TRISYNC_TCP_PORT=52202 TRISYNC_UDP_PORT=52203 TRISYNC_HTTP_PORT=52211 \
python3 -m trisync.runtime &
```

在 A 的面板 `http://127.0.0.1:52210` 手动连接 `127.0.0.1:52202`。

已验证：连接握手成功；能力探测返回；小文件推送/列表/拉取哈希一致；单帧截图成功；剪贴板写入后读回一致；电源 lock 返回计划命令；DDC 与输入返回 unsupported；断开后两侧会话清理为 0。

## 7. 明确未完成的生产工作

这些部分在当前容器无法编译或验证，不要误认为原型后端已经具备真实桌面控制能力：

1. **持续屏幕串流**：当前只有单帧 `screen.capture`；`screen.start` / `screen.stop` 只是会话状态标记。需要 WebRTC、MJPEG 或其他低延迟帧通道。
2. **键鼠原生注入**：Linux `uinput` / `/dev/input`、macOS 辅助功能 API、Windows SendInput / Raw Input 均未实现。
3. **DDC/CI 真实切换**：当前只保留 `display.list` / `display.switch` 消息；需要接入 `ddcutil`、macOS DisplayServices 或 Windows DDC/CI API。
4. **系统托盘、开机自启原生集成、三端安装包**：`install-desktop.sh` 和 `trisync.service` 仅覆盖 Linux 原型辅助；生产版需 Rust + Tauri 或对应平台原生外壳。
5. ~~**大文件传输**：单帧 base64~~ → 已落地：`file.stat` / `file.chunk` / `file.pull_chunk` 分块、偏移、断点续传与整体 SHA-256 校验（见 `docs/protocol.md` §4）；进度/重传可由调用方基于这些原语实现。
6. ~~**心跳超时**~~ → 已落地：维护线程周期发 `heartbeat` 并回 `heartbeat-ack`，超时且无在途命令时关闭清理；慢命令不阻塞保活（见 `docs/protocol.md` §6）。
7. **证书信任流程**：当前为自签证书；后续应处理指纹核对、证书锚定或首次配对确认。

## 8. 后续建议优先顺序

1. 协议层缺口（心跳超时、错误码、大文件分块与断点续传）已落地；后续可补会话状态机与前端进度/重传。
2. 再选一个平台落地原生后端：建议 Linux 桌面先做截图持续帧、剪贴板、`uinput` 键鼠与 DDC/CI。
3. 平台能力探测结果与 `capabilities` 指令保持一致；关闭的能力必须继续走 `COMMAND_GATE` 拒绝。
4. 最后做 Tauri / 原生外壳：托盘、自启、安装包、权限引导与跨平台设置页。

## 9. 已知环境与实现坑

- 当前沙箱为非 root 用户，无 sudo、无 Docker、无 Rust/Cargo、无 Tauri/WebKitGTK 开发头文件；不要在沙箱内尝试编译桌面安装包。
- Linux `xclip` 剪贴板读取必须用 `Popen`，不要在等待剪贴板进程退出时阻塞；否则容易触发 5 秒指令超时挂死。
- 杀运行进程时按 `comm == python3` 过滤；不要用宽泛 `pkill -f 'python3 -m trisync.runtime'`，包装该命令的 Bash 进程也可能被误杀并收到 SIGTERM。
- `data/config.json`、证书、私钥、接收文件、截图和日志属于运行时产物；打包源码时应排除 `data/`、`__pycache__`、`*.pyc`。
- PSK 只用于当次连接与本机配置，不进入源码、截图、README 或对外交接包；面板只显示派生指纹。
- macOS `screen.capture` 调用 `screencapture`，需在「系统设置 → 隐私与安全性 → 屏幕录制」授予运行该进程的终端权限；无权限时返回 `INTERNAL` 错误，但不崩溃会话。
- 读取层不要使用 `socket.makefile()` + `sock.settimeout()` 组合：某次读超时后下一次 `readline()` 会抛 `OSError("cannot read from timed out object")`，导致慢命令期间会话被误断。统一用 `select` + 原始 `recv` 按行读取。

## 10. 打包源码前检查

```bash
cd trisync
find . -name '__pycache__' -type d -prune -exec rm -rf {} +
python3 -m py_compile trisync/*.py
node --check web/js/app.js
find . -name '__pycache__' -type d -prune -exec rm -rf {} +
```

打包时排除：`data/` 运行时目录、`__pycache__`、`*.pyc`、旧版本截图。

## 11. 增量更新（v1.0.1）

本轮在原 v1.0.0 源码上补齐了协议层缺口并修复了 macOS 平台后端，范围经确认**不**包含持续串流、证书信任、键鼠注入、DDC 切换、托盘/自启/安装包。

**代码改动**
- `trisync/config.py`：新增 `heartbeat_interval_s`（默认 5s）、`heartbeat_timeout_s`（默认 15s）、`command_timeout_s`（默认 15s），可通过环境变量 `TRISYNC_HEARTBEAT_INTERVAL` / `TRISYNC_HEARTBEAT_TIMEOUT` 覆盖，并在面板可编辑。
- `trisync/protocol.py`：新增 `ErrorCode` 与 `error_result()`，统一返回错误码。
- `trisync/transfer.py`：新增 `sha256_file`（流式）、`read_chunk` / `write_chunk` / `file_size` 工具。
- `trisync/platform.py`：macOS 截图走 `screencapture`；`capabilities` 正确探测屏幕与显示器；`display_list` 走 `system_profiler -json SPDisplaysDataType`（解析 `spdisplays_ndrvs`）并带 60s 缓存；无 `ddcutil` 时 `supported: True, switchable: False`。
- `trisync/node.py`：reader 线程用 `select` + 原始 `recv` 按行读取（修复 makefile+settimeout 误断）；指令分发移到 `ThreadPoolExecutor`，慢命令不阻塞心跳；维护线程周期发心跳并按超时清理失联会话（有在途命令的会话本轮跳过）；新增 `file.stat` / `file.chunk`（断点续传、禁空洞、末尾校验整体）/ `file.pull_chunk`；`system_status` 在 macOS 用 `sysctl`/`vm_stat` 取内存与运行时长；`send_command` 改为事件驱动，超时返回 `TIMEOUT` 而非抛异常。
- `trisync/web_app.py`：`EDITABLE_KEYS` 暴露三个新配置项。

**文档**：`docs/protocol.md`（§4 分块指令、§6 心跳、§7 错误码）、`docs/roadmap.md`（M2/M3/M4/M5 进度）、`HANDOFF.md`（本记录）已同步。

**验证**：双节点自测 18/19 通过（心跳保活、失联清理、分块推送+断点续传+整体校验、分块拉取、空洞拒绝、错误码、macOS 内存/uptime/显示器列表）；唯一未过的 `screen.capture` 是当前沙箱未授予「屏幕录制」权限的环境限制，代码路径正确并优雅降级，授予权限后即可生效。
