# TriSync 通信协议（v1.0 原型）

## 1. 传输

- 发现通道：UDP，默认端口 `52201`，广播地址 `255.255.255.255`，同时回环 `127.0.0.1` 便于本机测试。
- 会话通道：TLS 1.2/1.3 TCP，默认端口 `52200`；自签证书，首次连接展示证书指纹供人工核对（后续版本接入）。
- 消息编码：UTF-8 JSON，单行 `\n` 分隔。

## 2. 消息信封

```json
{
  "id": "uuid-v4",
  "type": "hello | hello-ack | command | command-result | heartbeat | heartbeat-ack | frame",
  "payload": { },
  "timestamp": 1733400000000,
  "signature": "hmac-sha256-hex"
}
```

签名基数：`id`、`type`、`payload`、`timestamp` 按字典序紧凑序列化后，使用 PSK 做 HMAC-SHA256。

## 3. 握手

1. 主控向受控 TCP 直连，发送 `hello`，载荷包含 `peer_id`、`device_name`、`os`、`tcp_port`、`capabilities`。
2. 受控校验 HMAC 签名与 PSK 指纹，回复 `hello-ack`，载荷包含本机信息、能力列表与初始状态。
3. 校验失败的连接直接关闭并写入本地日志。

## 4. 指令集（当前原型）

| 指令 | 开关 | 载荷 | 说明 |
|------|------|------|------|
| `status` | 无 | 无 | 主机名、系统、负载、内存、运行时长 |
| `capabilities` | 无 | 无 | 返回截图、剪贴板、输入、显示器能力探测结果 |
| `shell.exec` | `allow_shell` | `{ "command": "..." }` | 受控命令执行；默认关闭 |
| `file.list` | `allow_file` | 无 | 列出本机接收目录文件、大小、时间 |
| `file.push` | `allow_file` | `{ name, size, sha256, content(base64) }` | 写入接收目录并校验 SHA-256 |
| `file.pull` | `allow_file` | `{ name }` | 读取文件，返回 `content(base64)` 与校验和 |
| `file.stat` | `allow_file` | `{ name }` | 查询文件是否存在、当前大小与整体 SHA-256，用于断点续传 |
| `file.chunk` | `allow_file` | `{ name, total_size, offset, content(base64), total_sha256? }` | 写入一个分块；`offset` 不得超过当前大小（禁止空洞）；`offset+len>=total_size` 时校验整体并完成 |
| `file.pull_chunk` | `allow_file` | `{ name, offset, limit }` | 读取指定偏移/长度的分块，返回 `content`、`total_size`、`total_sha256` |
| `system.power` | `allow_power` | `{ action }` | `lock` / `suspend` / `restart` / `shutdown`；原型只返回计划命令，不直接执行 |
| `screen.capture` | `allow_screen` | 无 | 捕获一帧 PNG，返回 base64、大小、校验和 |
| `screen.start` / `screen.stop` | `allow_screen` | 无 | 会话串流状态标记；持续帧通道由原生客户端实现 |
| `clipboard.sync` | `allow_clipboard` | `{ text }` | 写入本机剪贴板 |
| `clipboard.get` | `allow_clipboard` | 无 | 读取本机剪贴板文本 |
| `input.mouse` | `allow_input` | `{ x, y, button, ... }` | 鼠标事件；原型保留协议，原生注入在目标平台实现 |
| `input.keyboard` | `allow_input` | `{ key, modifiers }` | 键盘事件；原型保留协议 |
| `display.list` | `allow_display` | 无 | 显示器列表；Linux 走 `ddcutil`，macOS 走 `system_profiler`（只读，结果缓存 60s；切换信号源仍需 `ddcutil`/第三方工具） |
| `display.switch` | `allow_display` | `{ source }` | 切换信号源；原型保留协议 |

小文件可继续用 `file.push` / `file.pull` 单帧传输；大文件使用 `file.stat` + `file.chunk` 分块推送（支持断点续传）与 `file.pull_chunk` 分块拉取，完成后校验整体 SHA-256。`file.chunk` 的 `offset` 不得超过接收端当前文件大小（禁止留空洞），`offset=0` 会截断重传。

## 5. 安全规则

- PSK 仅保存在本机 `data/config.json`，文件权限 `0600`。
- 节点列表只展示 PSK 派生指纹，不传输 PSK 本体。
- 未通过 HMAC 校验的消息不进入指令分发。
- 原型控制面板只绑定 `127.0.0.1`，不对局域网暴露。

## 6. 心跳与会话保活

- 连接建立后，双方维护线程每 `heartbeat_interval_s`（默认 5s）向对端发送 `heartbeat`，对端立即回 `heartbeat-ack`。
- 任何收到的消息（含 `heartbeat-ack`）都会刷新本端 `last_seen`；若 `last_seen` 超过 `heartbeat_timeout_s`（默认 15s）且无在途命令，维护线程关闭并清理该会话。
- 有在途命令（等待 `command-result`）的会话本轮跳过清理，避免慢原生命令误杀会话。
- 指令分发在独立 worker 线程执行（每会话串行保序），reader 线程始终可读心跳，慢命令不会阻塞保活。
- 读取层使用 `select` + 原始 `recv` 按行读取，刻意不使用 `makefile` + `settimeout`（该组合在超时后再次读取会抛 `OSError("cannot read from timed out object")`，曾导致慢命令期间会话被误断）。

## 7. 错误码

指令失败时结果统一携带 `code`，便于对端与面板稳定判断：

| 错误码 | 含义 |
|--------|------|
| `UNKNOWN_COMMAND` | 未知指令 |
| `GATE_CLOSED` | 指令在本机配置开关中关闭 |
| `BAD_REQUEST` | 载荷缺字段、类型非法或偏移越界 |
| `ILLEGAL_PATH` | 路径越出允许目录 |
| `NOT_FOUND` | 文件/资源不存在 |
| `CHECKSUM_MISMATCH` | SHA-256 校验不一致 |
| `UNSUPPORTED` | 当前平台无原生后端 |
| `TIMEOUT` | 命令响应超时 |
| `INTERNAL` | 未捕获异常 |
