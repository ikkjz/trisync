# TriSync · 三端对等互联调度系统（M1–M6 原型）

同一局域网内 Windows / Linux / macOS 对等节点直连，无中心服务器。原型已落地节点发现、TLS 会话、文件传输、状态与受控 shell、单帧截图、剪贴板互通、显示器/电源/输入协议开关，并提供本地控制面板。

## 已实现

### M1 发现与配置
- UDP 广播：设备名、系统、IP、TCP 端口、能力列表、PSK 指纹。
- 节点列表、密钥一致性标记、手动 IP 直连、JSON 本地配置。

### M2 加密会话
- TLS TCP 自签证书、`hello` 握手、HMAC-SHA256 消息签名、多会话隔离、断线清理。

### M3 终端 / 文件 / 电源
- `status` 主机状态；`shell.exec` 受控终端（默认关闭）。
- `file.push` / `file.pull` / `file.list`：base64 传输 + SHA-256 校验。
- `system.power`：锁屏、挂起、重启、关机的计划命令；默认关闭，原型不直接执行重启/关机。

### M4 截图与剪贴板
- `screen.capture`：捕获一帧 PNG 并返回 base64、大小、校验和。
- `clipboard.sync` / `clipboard.get`：剪贴板文本双向互通。
- `input.mouse` / `input.keyboard`：协议与开关就位；原生输入注入需目标平台后端。

### M5 / M6
- DDC/CI `display.list` / `display.switch` 协议就位；无 `ddcutil` 时返回 unsupported。
- 分级滚动日志、功能开关、命令异常不中断会话、Linux 桌面安装脚本与 systemd 单元。

## 快速启动

```bash
cd trisync
./run.sh
```

控制面板：`http://127.0.0.1:52210`

依赖：Python 3.10+，标准库实现，无需 `pip install`；自签证书由本机 OpenSSL 生成。

## 下载与运行（预构建，免装 Python）

到 [GitHub Releases](https://github.com/ikkjz/trisync/releases) 下载对应平台的单文件可执行：

| 平台 | 文件 |
|------|------|
| macOS Apple Silicon | `trisync-macos-arm64` |
| macOS Intel | `trisync-macos-x64` |
| Windows x64 | `trisync-windows-x64.exe` |
| Linux x64 | `trisync-linux-x64` |

macOS / Linux 下载后先赋予执行权限：`chmod +x trisync-*`，然后双击或命令行运行。首次启动需十余秒解压运行时，之后会自动打开控制面板 `http://127.0.0.1:52210`。

> - 运行时数据（配置、自签证书、日志、接收的文件）保存在用户目录 `~/.trisync`（Windows 为 `%USERPROFILE%\.trisync`），不会随程序退出丢失。
> - 互联要求所有节点的 `psk` 一致；首次运行会自动生成，可在面板「配置」中改成统一值。
> - macOS 首次运行若提示「无法打开」：右键 → 打开；截图需在「系统设置 → 隐私与安全性 → 屏幕录制」授权。
> - Windows 未签名的 exe 可能被 SmartScreen 拦截：点「更多信息 → 仍要运行」。
> - 生成自签证书需要系统有 `openssl`（macOS / Linux 自带；Windows 建议安装 Git for Windows 或 OpenSSL）。

> 每次推送到 `main` 也会在 [Actions](https://github.com/ikkjz/trisync/actions) 产出三端构建工件；推送 `v*` 标签会自动创建 Release。

## 端口规划

| 端口 | 协议 | 用途 |
|------|------|------|
| 52200 | TCP | P2P 加密会话通道 |
| 52201 | UDP | 节点广播发现 |
| 52210 | TCP | 本地控制面板（仅绑 127.0.0.1） |
| 52202 | UDP（规划） | WebRTC 串流媒体通道 |

## 配置文件

`data/config.json`：

```json
{
  "device_name": "linux-workstation",
  "psk": "预共享密钥，所有节点必须一致",
  "listen_port_tcp": 52200,
  "listen_port_udp": 52201,
  "control_http_port": 52210,
  "allow_shell": false,
  "allow_file": true,
  "allow_screen": true,
  "allow_clipboard": true,
  "allow_input": false,
  "allow_power": false,
  "allow_display": false,
  "edge_wander": true,
  "auto_display_switch": false
}
```

## 本机双节点自测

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

A 的控制面板访问 `http://127.0.0.1:52210`，手动连接 `127.0.0.1:52202`。

## Linux 桌面安装与常驻

```bash
bash scripts/install-desktop.sh
# 启动：trisync
# systemd 常驻：复制 scripts/trisync.service 到 ~/.config/systemd/user/ 后 enable
```

日志目录：`data/logs/trisync.log`（滚动保留 5 份）。

## 安全说明

- PSK 只存本机配置，节点间不传输；列表展示派生指纹。
- 每条消息携带 HMAC-SHA256 签名，校验失败直接断开。
- 控制面板不对外网/局域网监听；shell、输入注入、电源、显示器控制默认关闭。
- 文件只允许写入本机 `data/files` 目录，路径做越界校验。

## 与规划文档的差异

当前运行环境无 Rust / Tauri 构建链且无 root，原型用 Python 标准库落地协议、会话与可在本环境验证的功能。持续屏幕串流（WebRTC/MJPEG）、键鼠原生注入、DDC/CI 驱动、系统托盘、开机自启与三端安装包属于平台原生工作，需在对应的 Windows / Linux / macOS 开发机上按规划用 Rust + Tauri 完成编译打包。进度对照见 `docs/roadmap.md`。
