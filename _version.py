"""
版本号管理 — DC 电源自动化控制
格式: X.Y.devYYYYMMDD.HHMM (开发) / X.Y (正式发布)
"""

__version__ = "1.0"

import datetime
import os
import sys


def get_version(is_release: bool = False) -> str:
    """获取完整版本号字符串"""
    if is_release:
        return __version__

    # 尝试读取构建时冻结的时间戳
    frozen_ts = _get_frozen_timestamp()
    if frozen_ts:
        return f"{__version__}.dev{frozen_ts}"

    # 实时生成（开发模式）
    now = datetime.datetime.now()
    ts = now.strftime("%Y%m%d.%H%M")
    return f"{__version__}.dev{ts}"


def _get_frozen_timestamp() -> str:
    """读取 EXE 打包时冻结的构建时间戳"""
    try:
        from _build_info import BUILD_TIMESTAMP
        return BUILD_TIMESTAMP
    except ImportError:
        return ""


def _get_runtime_version() -> str:
    """运行时获取版本号（EXE 读冻结快照，源码模式实时生成）"""
    if getattr(sys, 'frozen', False):
        # PyInstaller 打包模式：读取 _build_info 快照
        frozen = _get_frozen_timestamp()
        if frozen:
            return f"{__version__}.dev{frozen}"
        return __version__
    # 开发模式：实时生成
    return get_version(is_release=False)
