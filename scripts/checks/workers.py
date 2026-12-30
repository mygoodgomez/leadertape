"""Keep xdist within this process's CPU allowance, including in a container."""

import os
from pathlib import Path


def workers(cgroup: Path, available: int) -> int:
    limit = cgroup / "cpu.max"
    if limit.is_file():
        quota, period = limit.read_text().split()
        if quota != "max":
            available = min(available, int(quota) // int(period))
    else:
        quota_file = cgroup / "cpu/cpu.cfs_quota_us"
        if quota_file.is_file() and (quota := int(quota_file.read_text())) > 0:
            available = min(available, quota // int((quota_file.parent / "cpu.cfs_period_us").read_text()))
    return max(1, available)


if __name__ == "__main__":
    print(workers(Path("/sys/fs/cgroup"), os.process_cpu_count() or 1))
