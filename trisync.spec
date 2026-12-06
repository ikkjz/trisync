# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller 打包配置：生成单文件可执行（Windows .exe / macOS / Linux）。

用法：
    pip install pyinstaller
    pyinstaller trisync.spec --noconfirm
产物在 dist/trisync（Windows 为 dist/trisync.exe）。
运行时数据（配置/证书/日志/接收文件）落到 ~/.trisync（见 trisync/config.py）。
"""
from PyInstaller.utils.hooks import collect_submodules

block_cipher = None

a = Analysis(
    ["main.py"],
    pathex=[],
    binaries=[],
    # 把前端静态资源 web/ 打进 bundle 根目录（web_app.WEB_DIR = BASE_DIR/web）
    datas=[("web", "web")],
    hiddenimports=collect_submodules("trisync"),
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
)

pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.zipfiles,
    a.datas,
    [],
    name="trisync",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,  # 关闭 UPX：避免 Windows Defender 误报与跨平台 upx 缺失
    upx_exclude=[],
    runtime_tmpdir=None,
    console=True,
    disable_windowed_traceback=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)
