"""
DC Source Automated Control - PyInstaller build script
"""

import os
import subprocess
import sys


APP_NAME = "DCSourceControl"
ENTRY_SCRIPT = "main.py"
ICON_FILE = None


def get_pyinstaller_args():
    args = [
        sys.executable, "-m", "PyInstaller",
        "--name", APP_NAME,
        "--onefile",
        "--windowed",
        "--noconfirm",
        "--clean",
    ]

    if ICON_FILE and os.path.exists(ICON_FILE):
        args.extend(["--icon", ICON_FILE])

    hidden_imports = [
        "serial", "serial.tools", "serial.tools.list_ports",
        "queue", "json", "threading", "socket",
    ]
    for hi in hidden_imports:
        args.extend(["--hidden-import", hi])

    py_files = [
        "dc_source_gui.py", "dc_source_scpi.py", "dc_source_config.py",
        "app_paths.py", "_version.py",
    ]
    for f in py_files:
        if os.path.exists(f):
            args.extend(["--add-data", f"{f}{os.pathsep}."])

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
    print(f"=== Building {APP_NAME} ===")
    print(f"Python: {sys.version}")

    if not os.path.exists(ENTRY_SCRIPT):
        print(f"ERROR: Cannot find {ENTRY_SCRIPT}")
        sys.exit(1)

    from datetime import datetime
    ts = datetime.now().strftime("%Y%m%d.%H%M")
    with open("_build_info.py", "w") as f:
        f.write(f'BUILD_TIMESTAMP = "{ts}"\n')
    print(f"Build timestamp: {ts}")

    deps_ok = True
    for mod in ["serial"]:
        try:
            __import__(mod)
            print(f"  [OK] {mod}")
        except ImportError:
            print(f"  [MISSING] {mod} - pip install pyserial")
            deps_ok = False

    if not deps_ok:
        print("Please install missing dependencies")
        sys.exit(1)

    old_exe = os.path.join("dist", f"{APP_NAME}.exe")
    if os.path.exists(old_exe):
        try:
            os.remove(old_exe)
            print(f"Removed old EXE: {old_exe}")
        except PermissionError:
            print("Warning: old EXE locked, trying to kill process...")
            subprocess.run(["taskkill", "/F", "/IM", f"{APP_NAME}.exe"],
                           capture_output=True)
            try:
                os.remove(old_exe)
                print("Old EXE removed after taskkill")
            except Exception:
                # taskkill 失败则重命名旧文件
                import time as _time
                ts = _time.strftime("%Y%m%d_%H%M%S")
                renamed = os.path.join("dist", f"{APP_NAME}_{ts}.exe")
                try:
                    os.rename(old_exe, renamed)
                    print(f"Old EXE renamed to: {renamed}")
                except Exception:
                    print("Warning: Could not remove or rename old EXE")

    args = get_pyinstaller_args()
    print(f"\nCommand: {' '.join(args)}")
    print("Building EXE, please wait...")

    result = subprocess.run(args)
    if result.returncode != 0:
        print("Build failed!")
        sys.exit(result.returncode)

    if os.path.exists("_build_info.py"):
        os.remove("_build_info.py")

    exe_path = os.path.join("dist", f"{APP_NAME}.exe")
    if os.path.exists(exe_path):
        size_mb = os.path.getsize(exe_path) / (1024 * 1024)
        print(f"\n[SUCCESS] Build complete: {exe_path}")
        print(f"  Size: {size_mb:.1f} MB")
    else:
        print(f"\nWarning: output not found: {exe_path}")


if __name__ == "__main__":
    build()
