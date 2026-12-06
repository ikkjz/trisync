"""PyInstaller 打包入口：顶层脚本，用绝对导入加载 trisync 包。

直接用 trisync/runtime.py 作为入口会因相对导入（from . import ...）
在冻结后报 "attempted relative import with no known parent package"。
开发运行仍用：python3 -m trisync.runtime
"""
from trisync.runtime import main

if __name__ == "__main__":
    main()
