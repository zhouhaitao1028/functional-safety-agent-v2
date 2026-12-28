"""Pytest 共享配置：收口 src 路径注入，测试文件无需再手写 sys.path hack。"""

from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
src = str(ROOT / "src")
if src not in sys.path:
    sys.path.insert(0, src)
