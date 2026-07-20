---
name: dc-source-control
description: DC Source Power Supply Automated Control EXE development, debugging, and maintenance. Use when working on dc_source_gui.py, dc_source_scpi.py, dc_source_config.py, or any part of the PowerTest project.
---

# DC 电源自动化控制 — 开发 Skill

## 项目概述

Windows 单文件 EXE (PyInstaller) DC 电源自动化控制程序。
- **GUI**: tkinter，3 个标签页（自定义 Label 风格，参考 AutoTest01）
- **仪表**: Chroma 62000P 系列 DC 可编程电源
- **通信**: 4 种连接方式 (RS-232 / Telnet / USB / Ethernet)
- **控制**: SCPI 命令，实时设定及测量，供电曲线执行
- **打包**: PyInstaller --onefile --windowed，目标 <20MB

## 3 个主标签页

| Tab | 标签颜色 | 功能 |
|-----|---------|------|
| 连接配置 | 蓝色 #1565c0 | 连接方式选择、参数配置、保护设置、历史管理 |
| 实时控制 | 橙色 #e65100 | V/I 设定、输出 ON/OFF、自动监控、步进/预设/斜率 |
| 供电曲线 | 绿色 #2e7d32 | 段编辑器、模板库、Canvas 预览、执行/暂停/停止 |

## 核心架构

### 通信抽象层 (dc_source_scpi.py)

```
DCSourceSCPI (抽象基类)
├── SerialBackend      ← pyserial (COM 口)
├── TelnetBackend       ← raw socket (串口服务器)
├── USBTMCBackend       ← pyvisa + pyvisa-py (USB)
└── EthernetBackend     ← raw socket (LXI, TCP 2101)
```

### SCPI 命令层次

- **系统**: *IDN?, *RST, *CLS, SYST:REM/LOC, SYST:ERR?
- **设定**: SOUR:VOLT, SOUR:CURR, SOUR:VOLT:SLEW, SOUR:CURR:SLEW
- **输出**: OUTP ON/OFF, OUTP?, OUTP:PROT:CLE
- **测量**: FETC:VOLT?/CURR?/POW?/STAT? (快), MEAS:VOLT?/CURR?/POW? (准)
- **保护**: SOUR:VOLT:LIMIT:HIGH/LOW, SOUR:CURR:LIMIT:HIGH/LOW, SOUR:VOLT:PROT:HIGH, SOUR:CURR:PROT:HIGH
- **序列**: PROG:MODE/SEL/CLEAR/SEQ/ADD/LINK/COUNT/RUN

### GUI 架构

```
DCSourceApp
├── 顶部工具栏 (FONT_BANNER 12pt bold)
│   ├── 标题 + 版本
│   └── 连接/断开大按钮
├── 标签页按钮栏 (Frame + Label, padx=18 pady=7)
│   └── _select_main_tab() → pack/pack_forget
├── 主内容区 (COLOR_BG #e8ecf0)
│   ├── 连接配置 (pack index 0)
│   ├── 实时控制 (pack index 1)
│   └── 供电曲线 (pack index 2)
└── 状态栏 (连接状态 + 输出状态)
```

### 线程模型

```
主线程 (GUI - tkinter)
├── root.after() 定时轮询 → 测量刷新 (FETC)
│
└── 曲线执行线程 (daemon=True)
    ├── 逐段发送 SOUR:VOLT/CURR
    ├── 每 0.5s 查询 FETC:VOLT/CURR/POW
    ├── _stop_event / _pause_event 控制
    └── 通过 root.after(0, cb) 更新进度
```

## 常见 Bug 模式 (按概率排序)

### 1. ttk.Scrollbar 不支持 bg/relief
`ttk.Scrollbar` 不接受 `bg` 和 `relief` 参数。去掉即可。

### 2. tkinter 线程安全
GUI 更新包裹在 `self.root.after(0, callback)` 中。

### 3. 停止信号禁止 and 短路
`_stop_event = threading.Event()` 初始化即非 None，检查直接 `.is_set()`。

### 4. 禁止函数体内 import
函数体内的 `from X import Y` 导致 UnboundLocalError — 始终模块级导入。

### 5. SCPI 错误队列排空
每次 `_write()` 后循环 `SYST:ERR?` 直到 `"0,"` (最多10次)。

### 6. 禁止裸 except
一律用 `except Exception:`。

### 7. 新增配置字段必须 3 处同步
UI → config_models → config_manager 三环节对齐。

## 代码约定

- 字体: FONT_TITLE=16pt bold, FONT_BANNER=12pt bold, FONT_TAB=12pt bold, FONT_NORMAL=10pt
- 颜色: COLOR_BG=#e8ecf0, COLOR_WHITE=#ffffff, COLOR_RUNNING=#1565c0
- 标签页: 蓝(连接)=#1565c0, 橙(控制)=#e65100, 绿(曲线)=#2e7d32
- 日志: send=#569cd6(C), recv=#8a8a8a, error=#f44747, warn=#dcdcaa
- ON/OFF: ON=#4caf50 绿, OFF=#f44336 红
- EXE 打包: `python build_exe.py` (subprocess.run)
- 共享工具: `app_paths.is_frozen()`, `app_paths.safe_float()`

---

## 文件清单

| 文件 | 行数 | 职责 |
|------|------|------|
| `dc_source_gui.py` | ~700 | 主 GUI，3 标签页 + 线程 + 数据流 |
| `dc_source_scpi.py` | ~440 | 4 种通信后端 + 全部 SCPI 命令 |
| `dc_source_config.py` | ~220 | JSON 配置持久化 + 历史 + 预设 |
| `app_paths.py` | ~70 | 路径工具 (复用自 AutoTest01) |
| `_version.py` | ~40 | 版本号管理 |
| `build_exe.py` | ~120 | PyInstaller 打包脚本 |
| `main.py` | ~5 | 程序入口 |
