"""仅新fix根的有限合成子进程；不创建文件、不调用产品。"""
from __future__ import annotations
import os
from pathlib import Path
import sys
import time

def main() -> int:
    """参数：short/hold及只读释放标记路径；返回真实0；hold最多五秒，不靠kill收敛。"""
    if len(sys.argv) != 3 or sys.argv[1] not in ("short", "hold"):raise ValueError("finite synthetic args")
    os.write(1, b"synthetic-stdout-start\n");os.write(2, b"synthetic-stderr\n")
    if sys.argv[1] == "hold":
        deadline = time.monotonic() + 5.0
        while time.monotonic() < deadline:
            if Path(sys.argv[2]).exists():break
            time.sleep(0.01)
    os.write(1, b"synthetic-stdout-end\n")
    return 0

if __name__ == "__main__":raise SystemExit(main())
