"""
DC 电源自动化控制 — PyInstaller 打包脚本
参考 AutoTest01 build_exe.py 模式
"""

import os
import subprocess
import sys


APP_NAME = "DCSourceControl"
ENTRY_SCRIPT = "main.py"
ICON_FILE = None  # 可后续添加 .ico 图标


def get_pyinstaller_args():
    """构建 PyInstaller 命令行参数"""
    args = [
        sys.executable, "-m", "PyInstaller",
        "--name", APP_NAME,
        "--onefile",
        "--windowed",  # 无控制台窗口
        "--noconfirm",
        "--clean",
    ]

    # 可执行图标
    if ICON_FILE and os.path.exists(ICON_FILE):
        args.extend(["--icon", ICON_FILE])

    # 隐藏导入
    hidden_imports = [
        "serial", "serial.tools", "serial.tools.list_ports",
        "queue", "json", "threading", "socket",
    ]
    for hi in hidden_imports:
        args.extend(["--hidden-import", hi])

    # 数据文件 — 所有 .py 模块
    py_files = [
        "dc_source_gui.py", "dc_source_scpi.py", "dc_source_config.py",
        "app_paths.py", "_version.py",
    ]
    for f in py_files:
        if os.path.exists(f):
            args.extend(["--add-data", f"{f}{os.pathsep}."])

    # 排除不必要的大型模块
    exclude_modules = [
        "numpy", "matplotlib", "PIL", "cv2",
        "selenium", "paramiko", "docx",
        "pandas", "scipy", "notebook",
    ]
    for mod in exclude_modules:
        args.extend(["--exclude-module", mod])

    args.append(ENTRY_SCRIPT)
    return args


def build():
    """执行打包"""
    print(f"=== 构建 {APP_NAME} ===")
    print(f"Python: {sys.version}")

    # 检查主脚本
    if not os.path.exists(ENTRY_SCRIPT):
        print(f"错误: 找不到入口脚本 {ENTRY_SCRIPT}")
        sys.exit(1)

    # 生成构建时间戳
    from datetime import datetime
    ts = datetime.now().strftime("%Y%m%d.%H%M")
    with open("_build_info.py", "w") as f:
        f.write(f'BUILD_TIMESTAMP = "{ts}"\n')
    print(f"构建时间戳: {ts}")

    # 检查依赖
    deps_ok = True
    for mod in ["serial"]:
        try:
            __import__(mod)
            print(f"  ✓ {mod}")
        except ImportError:
            print(f"  ✗ {mod} — 请安装: pip install pyserial")
            deps_ok = False

    if not deps_ok:
        print("请安装缺失的依赖后重试")
        sys.exit(1)

    # 清理旧构建
    old_exe = os.path.join("dist", f"{APP_NAME}.exe")
    if os.path.exists(old_exe):
        try:
            os.remove(old_exe)
            print(f"已删除旧 EXE: {old_exe}")
        except PermissionError:
            print("警告: 旧 EXE 被占用，尝试终止进程...")
            subprocess.run(["taskkill", "/F", "/IM", f"{APP_NAME}.exe"],
                           capture_output=True)
            try:
                os.remove(old_exe)
            except Exception:
                pass

    # 执行 PyInstaller
    args = get_pyinstaller_args()
    print(f"\n命令: {' '.join(args)}")
    print("正在打包...")

    result = subprocess.run(args)
    if result.returncode != 0:
        print("打包失败!")
        sys.exit(result.returncode)

    # 清理 _build_info.py
    if os.path.exists("_build_info.py"):
        os.remove("_build_info.py")

    # 检查输出
    exe_path = os.path.join("dist", f"{APP_NAME}.exe")
    if os.path.exists(exe_path):
        size_mb = os.path.getsize(exe_path) / (1024 * 1024)
        print(f"\n✓ 打包成功: {exe_path}")
        print(f"  文件大小: {size_mb:.1f} MB")
    else:
        print(f"\n警告: 未找到输出文件 {exe_path}")


if __name__ == "__main__":
    build()
