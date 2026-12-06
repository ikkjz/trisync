#!/usr/bin/env bash
# Linux 桌面安装：复制源码到 ~/.local/share/trisync，生成启动器与菜单条目。
set -euo pipefail

APP_DIR="$HOME/.local/share/trisync"
BIN_DIR="$HOME/.local/bin"
DESKTOP_DIR="$HOME/.local/share/applications"
SRC_DIR="$(cd "$(dirname "$0")/.." && pwd)"

mkdir -p "$APP_DIR" "$BIN_DIR" "$DESKTOP_DIR"
cp -R "$SRC_DIR"/. "$APP_DIR"/

cat > "$BIN_DIR/trisync" <<'EOF'
#!/usr/bin/env bash
cd "$HOME/.local/share/trisync" && exec python3 -m trisync.runtime
EOF
chmod +x "$BIN_DIR/trisync"

cat > "$DESKTOP_DIR/trisync.desktop" <<EOF
[Desktop Entry]
Name=TriSync
Exec=$BIN_DIR/trisync
Type=Application
Terminal=false
Categories=Network;Utility;
EOF

echo "TriSync 已安装：$BIN_DIR/trisync"
