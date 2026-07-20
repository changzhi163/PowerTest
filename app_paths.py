"""
应用路径工具 — 兼容开发模式与 PyInstaller 打包模式
提供跨模块共享的通用工具函数
"""

import os
import sys


def is_frozen() -> bool:
    """是否为 PyInstaller 打包后的 EXE 运行模式"""
    return getattr(sys, 'frozen', False)


def safe_float(value, default=0.0):
    """安全转换为 float，无效输入返回默认值"""
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        value = value.strip()
        if not value:
            return default
        try:
            return float(value)
        except (ValueError, TypeError):
            return default
    return default


def get_app_dir() -> str:
    """获取应用根目录 (exe所在目录 或 源码目录)"""
    if getattr(sys, 'frozen', False):
        # PyInstaller 打包模式: exe 所在目录
        return os.path.dirname(sys.executable)
    else:
        # 开发模式: 源码目录
        return os.path.dirname(os.path.abspath(__file__))


def get_data_dir() -> str:
    """获取数据文件目录 (配置文件/日志存储位置)

    优先使用 exe 同级目录，若不可写则回退到用户目录。
    """
    app_dir = get_app_dir()
    if os.access(app_dir, os.W_OK):
        return app_dir
    # 回退: 用户 AppData 目录
    user_dir = os.path.join(os.path.expanduser("~"), "ChromaTestData")
    os.makedirs(user_dir, exist_ok=True)
    return user_dir


# 共享 UI 常量 (避免在各 UI 模块中重复定义)
FONT_NORMAL = ("Microsoft YaHei", 10)
FONT_SMALL = ("Microsoft YaHei", 9)
FONT_BOLD = ("Microsoft YaHei", 10, "bold")
COLOR_BG = "#e8ecf0"
COLOR_WHITE = "#ffffff"


def get_resource_path(relative_path: str) -> str:
    """获取打包资源文件的运行时路径

    PyInstaller 将 --add-data 文件解压到 sys._MEIPASS
    """
    if getattr(sys, 'frozen', False):
        base = sys._MEIPASS
    else:
        base = os.path.dirname(os.path.abspath(__file__))
    return os.path.join(base, relative_path)
