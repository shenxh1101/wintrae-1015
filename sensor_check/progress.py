"""任务进度显示模块."""
from typing import Optional, Iterator, Any
from contextlib import contextmanager
import sys
import time

try:
    from tqdm import tqdm
    TQDM_AVAILABLE = True
except ImportError:
    TQDM_AVAILABLE = False


class ProgressBar:
    """统一的进度条封装."""

    def __init__(self, total: int, desc: str = "处理中", unit: str = "文件",
                 disable: bool = False, quiet: bool = False):
        self.total = max(total, 1)
        self.desc = desc
        self.unit = unit
        self.current = 0
        self.disable = disable or quiet
        self.start_time = time.time()
        self._bar = None

        if TQDM_AVAILABLE and not self.disable:
            self._bar = tqdm(
                total=self.total,
                desc=desc,
                unit=unit,
                ncols=80,
                bar_format='{l_bar}{bar:30}| {n_fmt}/{total_fmt} [{elapsed}<{remaining}]'
            )
        elif not self.disable:
            self._print_progress()

    def update(self, n: int = 1, info: str = ""):
        """更新进度."""
        self.current = min(self.current + n, self.total)
        if self._bar is not None:
            self._bar.update(n)
            if info:
                self._bar.set_postfix_str(info[:50])
        elif not self.disable:
            self._print_progress(info)

    def set_description(self, desc: str):
        """更新描述."""
        if self._bar is not None:
            self._bar.set_description(desc)
        self.desc = desc

    def close(self):
        """关闭进度条."""
        if self._bar is not None:
            self._bar.close()
        elif not self.disable:
            elapsed = time.time() - self.start_time
            sys.stdout.write(f"\r{self.desc}: 完成 {self.current}/{self.total} ({elapsed:.1f}秒)\n")
            sys.stdout.flush()

    def _print_progress(self, info: str = ""):
        """简单进度条显示."""
        pct = self.current / self.total * 100
        bar_len = 30
        filled = int(bar_len * self.current / self.total)
        bar = '█' * filled + '░' * (bar_len - filled)
        msg = f"\r{self.desc}: |{bar}| {self.current}/{self.total} ({pct:.1f}%)"
        if info:
            msg += f" - {info[:40]}"
        sys.stdout.write(msg)
        sys.stdout.flush()

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()


@contextmanager
def task_progress(total: int, desc: str = "处理中", unit: str = "文件",
                  quiet: bool = False):
    """上下文管理器形式的进度条."""
    pb = ProgressBar(total, desc, unit, quiet=quiet)
    try:
        yield pb
    finally:
        pb.close()


class TaskLogger:
    """任务日志记录器."""

    QUIET = 0
    NORMAL = 1
    VERBOSE = 2

    def __init__(self, verbosity: int = 1):
        self.verbosity = verbosity
        self.logs: list = []

    def info(self, msg: str):
        """普通信息."""
        if self.verbosity >= self.NORMAL:
            print(f"[INFO] {msg}")
        self.logs.append(('INFO', msg))

    def warning(self, msg: str):
        """警告信息."""
        if self.verbosity >= self.NORMAL:
            print(f"[WARN] {msg}")
        self.logs.append(('WARN', msg))

    def error(self, msg: str):
        """错误信息."""
        if self.verbosity >= self.QUIET:
            print(f"[ERROR] {msg}")
        self.logs.append(('ERROR', msg))

    def debug(self, msg: str):
        """调试信息."""
        if self.verbosity >= self.VERBOSE:
            print(f"[DEBUG] {msg}")
        self.logs.append(('DEBUG', msg))

    def success(self, msg: str):
        """成功信息."""
        if self.verbosity >= self.NORMAL:
            print(f"[OK] {msg}")
        self.logs.append(('OK', msg))
