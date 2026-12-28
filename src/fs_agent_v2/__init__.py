"""Functional Safety Agent V2 domain core."""

from pathlib import Path
import os

__version__ = "0.7.0"


def _load_dotenv() -> None:
    """加载仓库 config/.env 的 KEY=VALUE 到进程环境（不覆盖已有变量）。"""
    env_file = Path(__file__).resolve().parents[2] / "config" / ".env"
    if not env_file.is_file():
        return
    for line in env_file.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        if key:
            os.environ.setdefault(key, value.strip().strip('"').strip("'"))


_load_dotenv()
