"""
DC 电源自动化控制 — 主 GUI 程序
tkinter 三标签页：连接配置 / 实时控制 / 供电曲线
参考 AutoTest01 的自定义标签按钮 + 工具栏风格
"""

import json
import os
import queue
import threading
import time
import tkinter as tk
from tkinter import ttk, messagebox, filedialog
from datetime import datetime

from app_paths import is_frozen, get_app_dir, get_data_dir, safe_float
from _version import get_version
from dc_source_config import (
    ConfigManager, config_mgr, ConnectionConfig
)
from dc_source_scpi import (
    DCSourceSCPI, create_backend
)


# =============================================================================
# UI 常量 — 参考 AutoTest01 风格
# =============================================================================

FONT_TITLE   = ("Microsoft YaHei", 16, "bold")
FONT_BANNER  = ("Microsoft YaHei", 12, "bold")
FONT_TAB     = ("Microsoft YaHei", 12, "bold")   # 标签页按钮
FONT_SECTION = ("Microsoft YaHei", 10, "bold")
FONT_NORMAL  = ("Microsoft YaHei", 10)
FONT_SMALL   = ("Microsoft YaHei", 9)
FONT_BOLD    = ("Microsoft YaHei", 10, "bold")
FONT_MONO    = ("Consolas", 9)
FONT_BIG     = ("Microsoft YaHei", 15, "bold")

COLOR_WHITE    = "#ffffff"
COLOR_BG       = "#e8ecf0"
COLOR_RUNNING  = "#1565c0"
COLOR_STOP     = "#bdbdbd"

# 标签页颜色（参考 AutoTest01 MAIN_TAB_COLORS）
TAB_COLORS = {
    "config":   "#1565c0",  # 蓝 — 连接配置
    "control":  "#e65100",  # 橙 — 实时控制
    "curve":    "#2e7d32",  # 绿 — 供电曲线
}

# 日志颜色
COLOR_SEND = "#0066cc"
COLOR_RECV = "#666666"
COLOR_ERROR = "#cc0000"
COLOR_GREEN = "#00aa00"
COLOR_RED   = "#cc0000"


# =============================================================================
# 主应用类
# =============================================================================

class DCSourceApp:
    """DC 电源控制主程序"""

    TITLE = "DC 电源自动化控制"

    def __init__(self):
        self.root = tk.Tk()
        self.root.title(f"{self.TITLE} v{get_version()}")
        self.root.geometry("980x720")
        self.root.minsize(860, 640)
        self.root.configure(bg=COLOR_BG)

        # 通信对象
        self._scpi: DCSourceSCPI = None
        self._connected = False

        # 监控状态
        self._monitoring = False
        self._monitor_interval_ms = 1000
        self._monitor_job_id = None

        # 曲线执行
        self._curve_executing = False
        self._curve_thread = None
        self._curve_stop_event = None
        self._curve_pause_event = None

        # 日志队列（线程安全）
        self._log_queue = queue.Queue()

        # 构建 UI
        self._build_ui()

        # 加载上次配置
        self._load_config_to_ui()

        # 定时处理日志队列
        self._process_log_queue()

        # 窗口关闭处理
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)

    # =========================================================================
    # UI 构建 — 参考 AutoTest01 风格
    # =========================================================================

    def _build_ui(self):
        """构建全部界面"""

        # ---- 顶部工具栏 ----
        toolbar = tk.Frame(self.root, bg=COLOR_WHITE, height=54,
                          highlightbackground="#ddd", highlightthickness=1)
        toolbar.pack(fill=tk.X, side=tk.TOP)
        toolbar.pack_propagate(False)

        tk.Label(toolbar, text=self.TITLE, font=FONT_TITLE,
                bg=COLOR_WHITE, fg="#222").pack(side=tk.LEFT, padx=16, pady=10)

        # 全部停止 / 全部执行按钮（连接用）
        self._tool_stop_btn = tk.Button(toolbar, text="■  断开", font=FONT_BANNER,
                                        bg=COLOR_STOP, fg="#fff", relief=tk.FLAT,
                                        padx=16, pady=4, cursor="hand2",
                                        command=self._on_disconnect)
        self._tool_stop_btn.pack(side=tk.RIGHT, padx=(4, 16), pady=8)

        self._tool_conn_btn = tk.Button(toolbar, text="▶  连接", font=FONT_BANNER,
                                        bg=COLOR_RUNNING, fg="#fff", relief=tk.FLAT,
                                        padx=16, pady=4, cursor="hand2",
                                        command=self._on_connect)
        self._tool_conn_btn.pack(side=tk.RIGHT, padx=4, pady=8)

        # ---- 主按钮栏（自定义 Label 标签页） ----
        main_bar = tk.Frame(self.root, bg=COLOR_WHITE,
                           highlightbackground="#ddd", highlightthickness=1)
        main_bar.pack(fill=tk.X, padx=4, pady=(4, 0))
        self._tab_btns = {}

        for key, label in [("config", "连接配置"), ("control", "实时控制"),
                            ("curve", "供电曲线")]:
            bf = tk.Frame(main_bar, bg="#d0d0d0", padx=1, pady=1)
            bf.pack(side=tk.LEFT, padx=1)
            lbl = tk.Label(bf, text=f"  {label}  ", font=FONT_TAB,
                          padx=18, pady=7, bg="#e8e8e8", fg="#555",
                          cursor="hand2", relief=tk.FLAT)
            lbl.pack()
            lbl.bind("<Button-1>", lambda e, k=key: self._select_main_tab(k))
            bf._label = lbl
            self._tab_btns[key] = bf

        # ---- 主内容区 ----
        self._main_content = tk.Frame(self.root, bg=COLOR_BG)
        self._main_content.pack(fill=tk.BOTH, expand=True, padx=4, pady=(0, 4))

        # 构建三个标签页内容
        self._build_connection_tab()
        self._build_control_tab()
        self._build_curve_tab()

        # ---- 状态栏 ----
        status_bar = tk.Frame(self.root, bg=COLOR_WHITE, height=28,
                             highlightbackground="#ddd", highlightthickness=1)
        status_bar.pack(fill=tk.X, side=tk.BOTTOM)
        status_bar.pack_propagate(False)

        self._status_var = tk.StringVar(value="未连接")
        self._status_output_var = tk.StringVar(value="输出: --")
        tk.Label(status_bar, textvariable=self._status_var,
                font=FONT_SMALL, bg=COLOR_WHITE, fg="#888").pack(side=tk.LEFT, padx=12)
        tk.Label(status_bar, textvariable=self._status_output_var,
                font=FONT_SMALL, bg=COLOR_WHITE, fg="#888").pack(side=tk.RIGHT, padx=12)

        # 默认选中第一个标签页
        self._select_main_tab("config")

    def _select_main_tab(self, key: str):
        """切换主内容页（参考 AutoTest01 _select_main_tab）"""
        target = {"config": 0, "control": 1, "curve": 2}.get(key)
        if target is None:
            return
        for i, child in enumerate(self._main_content.winfo_children()):
            if i == target:
                child.pack(fill=tk.BOTH, expand=True)
            else:
                child.pack_forget()

        # 按钮高亮
        color = TAB_COLORS.get(key, "#1565c0")
        for k, bf in self._tab_btns.items():
            lbl = bf._label
            if k == key:
                bf.config(bg=color)
                lbl.config(bg=color, fg="#fff")
            else:
                bf.config(bg="#d0d0d0")
                lbl.config(bg="#e8e8e8", fg="#555")

    # =========================================================================
    # 标签页 1：连接配置
    # =========================================================================

    def _build_connection_tab(self):
        tab = tk.Frame(self._main_content, bg=COLOR_BG)

        # --- 连接方式选择 ---
        conn_frame = tk.LabelFrame(tab, text=" 连接方式 ", font=FONT_SECTION,
                                  bg=COLOR_WHITE, fg="#333", padx=10, pady=8)
        conn_frame.pack(fill=tk.X, padx=6, pady=(6, 3))

        self._conn_mode_var = tk.StringVar(value="serial")

        modes = [
            ("① COM 端口 (RS-232 直连)", "serial"),
            ("② Telnet 串口服务器", "telnet"),
            ("③ USB (USBTMC)", "usb"),
            ("④ 以太网 LXI 直连", "ethernet"),
        ]
        row = 0
        for text, mode in modes:
            ttk.Radiobutton(conn_frame, text=text, variable=self._conn_mode_var,
                            value=mode, command=self._on_mode_changed).grid(
                row=row, column=0, sticky=tk.W, pady=2)
            row += 1

        # --- COM 口参数 ---
        self._serial_frame = tk.Frame(conn_frame, bg=COLOR_WHITE)
        self._serial_frame.grid(row=0, column=1, rowspan=4, padx=(30, 0), sticky=tk.NW)

        ttk.Label(self._serial_frame, text="串口号:").grid(row=0, column=0, sticky=tk.W, pady=2)
        self._com_port_var = tk.StringVar(value="COM11")
        ttk.Entry(self._serial_frame, textvariable=self._com_port_var,
                  width=10).grid(row=0, column=1, padx=5)

        ttk.Label(self._serial_frame, text="波特率:").grid(row=1, column=0, sticky=tk.W, pady=2)
        self._baud_var = tk.StringVar(value="9600")
        ttk.Combobox(self._serial_frame, textvariable=self._baud_var,
                     values=["9600", "19200", "38400", "57600", "115200"],
                     width=8, state="readonly").grid(row=1, column=1, padx=5)

        # --- Telnet 参数 ---
        self._telnet_frame = tk.Frame(conn_frame, bg=COLOR_WHITE)
        self._telnet_frame.grid(row=1, column=1, rowspan=4, padx=(30, 0), sticky=tk.NW)

        ttk.Label(self._telnet_frame, text="IP 地址:").grid(row=0, column=0, sticky=tk.W, pady=2)
        self._telnet_host_var = tk.StringVar(value="192.168.3.100")
        ttk.Entry(self._telnet_frame, textvariable=self._telnet_host_var,
                  width=16).grid(row=0, column=1, padx=5)

        ttk.Label(self._telnet_frame, text="端口号:").grid(row=1, column=0, sticky=tk.W, pady=2)
        self._telnet_port_var = tk.StringVar(value="10001")
        ttk.Entry(self._telnet_frame, textvariable=self._telnet_port_var,
                  width=8).grid(row=1, column=1, padx=5)

        # --- USB 参数 ---
        self._usb_frame = tk.Frame(conn_frame, bg=COLOR_WHITE)
        self._usb_frame.grid(row=2, column=1, rowspan=4, padx=(30, 0), sticky=tk.NW)

        ttk.Label(self._usb_frame, text="VISA 资源: (留空自动搜索)").grid(
            row=0, column=0, sticky=tk.W, pady=2)
        self._visa_var = tk.StringVar(value="")
        ttk.Entry(self._usb_frame, textvariable=self._visa_var,
                  width=30).grid(row=1, column=0, sticky=tk.W)

        # --- Ethernet 参数 ---
        self._eth_frame = tk.Frame(conn_frame, bg=COLOR_WHITE)
        self._eth_frame.grid(row=3, column=1, rowspan=4, padx=(30, 0), sticky=tk.NW)

        ttk.Label(self._eth_frame, text="IP 地址:").grid(row=0, column=0, sticky=tk.W, pady=2)
        self._eth_host_var = tk.StringVar(value="192.168.1.100")
        ttk.Entry(self._eth_frame, textvariable=self._eth_host_var,
                  width=16).grid(row=0, column=1, padx=5)

        ttk.Label(self._eth_frame, text="端口号:").grid(row=1, column=0, sticky=tk.W, pady=2)
        self._eth_port_var = tk.StringVar(value="2101")
        ttk.Entry(self._eth_frame, textvariable=self._eth_port_var,
                  width=8).grid(row=1, column=1, padx=5)

        # 初始显示对应参数面板
        self._on_mode_changed()

        # --- 保护设置 ---
        prot_frame = tk.LabelFrame(tab, text=" 保护设置 ", font=FONT_SECTION,
                                  bg=COLOR_WHITE, fg="#333", padx=10, pady=8)
        prot_frame.pack(fill=tk.X, padx=6, pady=3)

        row = 0
        for col, (label1, var_name, unit) in enumerate([
            ("电压上限", "v_high", "V"), ("电压下限", "v_low", "V"),
            ("电流上限", "i_high", "A"), ("电流下限", "i_low", "A"),
        ]):
            r, c = col % 2, (col // 2) * 3
            ttk.Label(prot_frame, text=f"{label1} ({unit}):").grid(
                row=r, column=c, sticky=tk.W, padx=(10 if c > 0 else 0, 0))
            entry = ttk.Entry(prot_frame, width=8)
            entry.grid(row=r, column=c + 1, padx=5, pady=2)
            setattr(self, f"_{var_name}_entry", entry)
        self._v_high_entry.insert(0, "100")
        self._v_low_entry.insert(0, "0")
        self._i_high_entry.insert(0, "50")
        self._i_low_entry.insert(0, "0")

        r = 2
        ttk.Label(prot_frame, text="OVP 过压 (V):").grid(row=r, column=0, sticky=tk.W)
        self._ovp_entry = ttk.Entry(prot_frame, width=8)
        self._ovp_entry.grid(row=r, column=1, padx=5, pady=2)
        self._ovp_entry.insert(0, "110")

        ttk.Label(prot_frame, text="OCP 过流 (A):").grid(row=r, column=3, sticky=tk.W, padx=(10,0))
        self._ocp_entry = ttk.Entry(prot_frame, width=8)
        self._ocp_entry.grid(row=r, column=4, padx=5, pady=2)
        self._ocp_entry.insert(0, "52.5")

        # --- 保存/加载 ---
        action_frame = tk.Frame(tab, bg=COLOR_BG)
        action_frame.pack(fill=tk.X, padx=6, pady=(3, 0))

        ttk.Button(action_frame, text="保存配置",
                   command=self._on_save_config).pack(side=tk.LEFT, padx=(0, 8))
        ttk.Button(action_frame, text="保存到历史",
                   command=self._on_save_history).pack(side=tk.LEFT, padx=(0, 8))

        ttk.Label(action_frame, text="加载历史:").pack(side=tk.LEFT, padx=(16, 4))
        self._history_var = tk.StringVar()
        self._history_cb = ttk.Combobox(action_frame, textvariable=self._history_var,
                                        state="readonly", width=28)
        self._history_cb.pack(side=tk.LEFT, padx=4)
        self._history_cb.bind("<<ComboboxSelected>>", self._on_load_history)
        self._refresh_history_list()

    def _on_mode_changed(self):
        mode = self._conn_mode_var.get()
        for frame in [self._serial_frame, self._telnet_frame,
                       self._usb_frame, self._eth_frame]:
            frame.grid_remove()
        if mode == "serial":
            self._serial_frame.grid()
        elif mode == "telnet":
            self._telnet_frame.grid()
        elif mode == "usb":
            self._usb_frame.grid()
        elif mode == "ethernet":
            self._eth_frame.grid()

    # =========================================================================
    # 标签页 2：实时控制
    # =========================================================================

    def _build_control_tab(self):
        tab = tk.Frame(self._main_content, bg=COLOR_BG)

        # 上部：设定值 + 测量值 并排
        top_row = tk.Frame(tab, bg=COLOR_BG)
        top_row.pack(fill=tk.X, padx=6, pady=(6, 3))

        # --- 设定值 ---
        set_frame = tk.LabelFrame(top_row, text=" 设定值 ", font=FONT_SECTION,
                                 bg=COLOR_WHITE, fg="#333", padx=12, pady=10)
        set_frame.pack(side=tk.LEFT, fill=tk.Y, padx=(0, 6))

        ttk.Label(set_frame, text="设定电压 (V):", font=FONT_NORMAL).grid(
            row=0, column=0, sticky=tk.W, pady=2)
        self._set_v_var = tk.StringVar(value="48.0")
        ttk.Entry(set_frame, textvariable=self._set_v_var, width=10,
                  font=FONT_NORMAL).grid(row=0, column=1, padx=8, pady=2)

        ttk.Label(set_frame, text="设定电流 (A):", font=FONT_NORMAL).grid(
            row=1, column=0, sticky=tk.W, pady=2)
        self._set_i_var = tk.StringVar(value="20.0")
        ttk.Entry(set_frame, textvariable=self._set_i_var, width=10,
                  font=FONT_NORMAL).grid(row=1, column=1, padx=8, pady=2)

        ttk.Button(set_frame, text="应用设定", command=self._on_set_vi).grid(
            row=2, column=0, columnspan=2, pady=(8, 0))

        # 输出按钮
        out_inner = tk.Frame(set_frame, bg=COLOR_WHITE)
        out_inner.grid(row=3, column=0, columnspan=2, pady=(10, 0))

        self._on_btn = tk.Button(out_inner, text="ON", font=FONT_BIG,
                                fg="white", bg="#4caf50", width=5, height=1,
                                relief=tk.FLAT, cursor="hand2",
                                command=self._on_output_on)
        self._on_btn.pack(side=tk.LEFT, padx=(0, 10))

        self._off_btn = tk.Button(out_inner, text="OFF", font=FONT_BIG,
                                 fg="white", bg="#f44336", width=5, height=1,
                                 relief=tk.FLAT, cursor="hand2",
                                 command=self._on_output_off)
        self._off_btn.pack(side=tk.LEFT)

        self._output_state_var = tk.StringVar(value="输出: --")
        ttk.Label(set_frame, textvariable=self._output_state_var,
                  font=FONT_BOLD).grid(row=4, column=0, columnspan=2, pady=(8, 0))

        # --- 测量值 ---
        meas_frame = tk.LabelFrame(top_row, text=" 测量值 ", font=FONT_SECTION,
                                  bg=COLOR_WHITE, fg="#333", padx=12, pady=10)
        meas_frame.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)

        items = [
            ("输出电压:", "meas_v", "-- V"),
            ("输出电流:", "meas_i", "-- A"),
            ("输出功率:", "meas_p", "-- W"),
            ("工作状态:", "meas_mode", "--"),
            ("保护状态:", "meas_prot", "--"),
        ]
        for row, (label, attr, default) in enumerate(items):
            ttk.Label(meas_frame, text=label, font=FONT_NORMAL).grid(
                row=row, column=0, sticky=tk.W, pady=1)
            var = tk.StringVar(value=default)
            fg = COLOR_RUNNING if attr in ("meas_v", "meas_i", "meas_p") else "#333"
            ttk.Label(meas_frame, textvariable=var, font=FONT_BOLD,
                      foreground=fg).grid(row=row, column=1, padx=(12, 40), sticky=tk.W, pady=1)
            setattr(self, f"_{attr}_var", var)

        # 刷新控制
        refresh_row = tk.Frame(meas_frame, bg=COLOR_WHITE)
        refresh_row.grid(row=len(items), column=0, columnspan=2, pady=(10, 0), sticky=tk.W)

        ttk.Button(refresh_row, text="手动刷新",
                   command=self._on_manual_refresh).pack(side=tk.LEFT, padx=(0, 8))
        self._auto_refresh_var = tk.BooleanVar(value=True)
        ttk.Checkbutton(refresh_row, text="自动刷新", variable=self._auto_refresh_var,
                        command=self._on_auto_refresh_toggle).pack(side=tk.LEFT, padx=(0, 8))
        ttk.Label(refresh_row, text="间隔:").pack(side=tk.LEFT)
        self._refresh_interval_var = tk.StringVar(value="1")
        cb = ttk.Combobox(refresh_row, textvariable=self._refresh_interval_var,
                          values=["0.5", "1", "2", "5"], width=4, state="readonly")
        cb.pack(side=tk.LEFT, padx=4)
        cb.bind("<<ComboboxSelected>>", self._on_interval_changed)
        ttk.Label(refresh_row, text="秒").pack(side=tk.LEFT)

        # --- 快速操作 ---
        quick_frame = tk.LabelFrame(tab, text=" 快速操作 ", font=FONT_SECTION,
                                   bg=COLOR_WHITE, fg="#333", padx=10, pady=8)
        quick_frame.pack(fill=tk.X, padx=6, pady=3)

        tk.Label(quick_frame, text="电压步进:", font=FONT_NORMAL, bg=COLOR_WHITE).grid(
            row=0, column=0, sticky=tk.W, pady=2)
        for i, (label, delta) in enumerate([("+1V", 1), ("+5V", 5), ("-1V", -1), ("-5V", -5)]):
            ttk.Button(quick_frame, text=label, width=5,
                       command=lambda d=delta: self._on_step_v(d)).grid(
                row=0, column=1 + i, padx=3)

        tk.Label(quick_frame, text="预设:", font=FONT_NORMAL, bg=COLOR_WHITE).grid(
            row=1, column=0, sticky=tk.W, pady=(6, 2))
        self._preset_frame = tk.Frame(quick_frame, bg=COLOR_WHITE)
        self._preset_frame.grid(row=1, column=1, columnspan=5, sticky=tk.W, pady=(6, 2))
        self._refresh_preset_buttons()

        # 斜率
        slew_row = tk.Frame(quick_frame, bg=COLOR_WHITE)
        slew_row.grid(row=2, column=0, columnspan=6, sticky=tk.W, pady=(6, 0))

        tk.Label(slew_row, text="斜率:", font=FONT_NORMAL, bg=COLOR_WHITE).pack(side=tk.LEFT)
        tk.Label(slew_row, text="电压(V/ms):", font=FONT_SMALL, bg=COLOR_WHITE).pack(
            side=tk.LEFT, padx=(12, 2))
        self._slew_v_var = tk.StringVar(value="1.0")
        ttk.Entry(slew_row, textvariable=self._slew_v_var, width=7).pack(side=tk.LEFT, padx=2)
        tk.Label(slew_row, text="电流(A/ms):", font=FONT_SMALL, bg=COLOR_WHITE).pack(
            side=tk.LEFT, padx=(12, 2))
        self._slew_i_var = tk.StringVar(value="0.1")
        ttk.Entry(slew_row, textvariable=self._slew_i_var, width=7).pack(side=tk.LEFT, padx=2)
        ttk.Button(slew_row, text="应用斜率", command=self._on_apply_slew).pack(
            side=tk.LEFT, padx=(12, 0))

        # --- 通信日志 ---
        log_frame = tk.LabelFrame(tab, text=" 通信日志 ", font=FONT_SECTION,
                                 bg=COLOR_WHITE, fg="#333", padx=6, pady=6)
        log_frame.pack(fill=tk.BOTH, expand=True, padx=6, pady=(3, 6))

        log_container = tk.Frame(log_frame, bg="#1e1e1e")
        log_container.pack(fill=tk.BOTH, expand=True)

        self._log_text = tk.Text(log_container, font=FONT_MONO, wrap=tk.WORD,
                                  bg="#1e1e1e", fg="#d4d4d4",
                                  relief=tk.FLAT, borderwidth=0)
        self._log_text.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)

        log_scroll = ttk.Scrollbar(log_container, command=self._log_text.yview)
        log_scroll.pack(side=tk.RIGHT, fill=tk.Y)
        self._log_text.config(yscrollcommand=log_scroll.set)

        self._log_text.tag_config("send", foreground="#569cd6")
        self._log_text.tag_config("recv", foreground="#8a8a8a")
        self._log_text.tag_config("error", foreground="#f44747")
        self._log_text.tag_config("info", foreground="#4ec9b0")
        self._log_text.tag_config("warn", foreground="#dcdcaa")

    # =========================================================================
    # 标签页 3：供电曲线
    # =========================================================================

    def _build_curve_tab(self):
        tab = tk.Frame(self._main_content, bg=COLOR_BG)

        # 上部：曲线编辑 + 预览 并排
        top_pw = tk.PanedWindow(tab, orient=tk.HORIZONTAL, sashwidth=5,
                                bg="#bbb", sashrelief=tk.RAISED)
        top_pw.pack(fill=tk.BOTH, expand=True, padx=6, pady=(6, 3))

        # --- 曲线编辑（左面板） ---
        edit_outer = tk.Frame(top_pw, bg=COLOR_BG)
        top_pw.add(edit_outer, minsize=340, width=380)

        edit_frame = tk.LabelFrame(edit_outer, text=" 曲线编辑 ", font=FONT_SECTION,
                                   bg=COLOR_WHITE, fg="#333", padx=10, pady=8)
        edit_frame.pack(fill=tk.BOTH, expand=True)

        # 名称 + 模板
        top_row = tk.Frame(edit_frame, bg=COLOR_WHITE)
        top_row.pack(fill=tk.X)
        tk.Label(top_row, text="名称:", font=FONT_NORMAL, bg=COLOR_WHITE).pack(side=tk.LEFT)
        self._curve_name_var = tk.StringVar(value="新曲线")
        ttk.Entry(top_row, textvariable=self._curve_name_var, width=16).pack(
            side=tk.LEFT, padx=6)

        tk.Label(top_row, text="模板:", font=FONT_NORMAL, bg=COLOR_WHITE).pack(
            side=tk.LEFT, padx=(16, 0))
        self._curve_tpl_var = tk.StringVar(value="无")
        tpl_cb = ttk.Combobox(top_row, textvariable=self._curve_tpl_var,
                              values=["无", "启动曲线", "电压步进", "电压循环",
                                       "电流限制测试", "脉冲测试"],
                              state="readonly", width=14)
        tpl_cb.pack(side=tk.LEFT, padx=6)
        tpl_cb.bind("<<ComboboxSelected>>", self._on_template_select)

        # 段列表
        tree_container = tk.Frame(edit_frame, bg=COLOR_WHITE)
        tree_container.pack(fill=tk.BOTH, expand=True, pady=(8, 0))

        columns = ("#", "类型", "电压(V)", "电流(A)", "时间(s)")
        self._seg_tree = ttk.Treeview(tree_container, columns=columns,
                                       show="headings", height=6)
        for col in columns:
            self._seg_tree.heading(col, text=col)
            self._seg_tree.column(col, width=58, anchor=tk.CENTER)
        self._seg_tree.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)

        tree_scroll = ttk.Scrollbar(tree_container, command=self._seg_tree.yview)
        tree_scroll.pack(side=tk.RIGHT, fill=tk.Y)
        self._seg_tree.config(yscrollcommand=tree_scroll.set)

        # 段操作 + 循环
        btn_loop = tk.Frame(edit_frame, bg=COLOR_WHITE)
        btn_loop.pack(fill=tk.X, pady=(6, 0))

        ttk.Button(btn_loop, text="+ 添加",
                   command=self._on_add_segment).pack(side=tk.LEFT, padx=(0, 4))
        ttk.Button(btn_loop, text="删除",
                   command=self._on_delete_segment).pack(side=tk.LEFT, padx=(0, 4))
        ttk.Button(btn_loop, text="▲", width=3,
                   command=self._on_move_up).pack(side=tk.LEFT, padx=(0, 4))
        ttk.Button(btn_loop, text="▼", width=3,
                   command=self._on_move_down).pack(side=tk.LEFT, padx=(0, 4))

        tk.Label(btn_loop, text="循环:", font=FONT_NORMAL, bg=COLOR_WHITE).pack(
            side=tk.LEFT, padx=(16, 2))
        self._loop_var = tk.StringVar(value="1")
        ttk.Entry(btn_loop, textvariable=self._loop_var, width=5).pack(side=tk.LEFT, padx=2)
        tk.Label(btn_loop, text="次", font=FONT_SMALL, bg=COLOR_WHITE).pack(side=tk.LEFT)

        # 曲线保存/加载
        file_row = tk.Frame(edit_frame, bg=COLOR_WHITE)
        file_row.pack(fill=tk.X, pady=(6, 0))
        ttk.Button(file_row, text="保存曲线",
                   command=self._on_save_curve).pack(side=tk.LEFT, padx=(0, 6))
        ttk.Button(file_row, text="加载曲线",
                   command=self._on_load_curve).pack(side=tk.LEFT)

        # --- 曲线预览（右面板） ---
        preview_outer = tk.Frame(top_pw, bg=COLOR_BG)
        top_pw.add(preview_outer, minsize=300, width=500)

        preview_frame = tk.LabelFrame(preview_outer, text=" 曲线预览 ", font=FONT_SECTION,
                                      bg=COLOR_WHITE, fg="#333", padx=8, pady=8)
        preview_frame.pack(fill=tk.BOTH, expand=True)

        self._curve_canvas = tk.Canvas(preview_frame, bg="#fafafa",
                                        highlightthickness=0)
        self._curve_canvas.pack(fill=tk.BOTH, expand=True)

        legend = tk.Frame(preview_frame, bg=COLOR_WHITE)
        legend.pack(fill=tk.X, pady=(6, 0))
        tk.Label(legend, text="━━ 电压(V)", fg="#2196f3",
                font=FONT_SMALL, bg=COLOR_WHITE).pack(side=tk.LEFT, padx=10)
        tk.Label(legend, text="--- 电流(A)", fg="#ff9800",
                font=FONT_SMALL, bg=COLOR_WHITE).pack(side=tk.LEFT, padx=10)

        # --- 执行控制 ---
        exec_frame = tk.LabelFrame(tab, text=" 执行控制 ", font=FONT_SECTION,
                                   bg=COLOR_WHITE, fg="#333", padx=10, pady=8)
        exec_frame.pack(fill=tk.X, padx=6, pady=3)

        self._curve_status_var = tk.StringVar(value="● 已就绪")
        tk.Label(exec_frame, textvariable=self._curve_status_var, font=FONT_BOLD,
                bg=COLOR_WHITE, fg="#333").pack(side=tk.LEFT, padx=(0, 16))

        self._run_btn = tk.Button(exec_frame, text="▶  执行", font=FONT_BANNER,
                                  bg="#4caf50", fg="#fff", relief=tk.FLAT,
                                  padx=16, pady=4, cursor="hand2",
                                  command=self._on_run_curve)
        self._run_btn.pack(side=tk.LEFT, padx=(0, 6))

        self._pause_btn = tk.Button(exec_frame, text="⏸  暂停", font=FONT_BANNER,
                                     bg="#ff9800", fg="#fff", relief=tk.FLAT,
                                     padx=16, pady=4, cursor="hand2",
                                     command=self._on_pause_curve,
                                     state=tk.DISABLED)
        self._pause_btn.pack(side=tk.LEFT, padx=(0, 6))

        self._stop_btn = tk.Button(exec_frame, text="■  停止", font=FONT_BANNER,
                                    bg="#f44336", fg="#fff", relief=tk.FLAT,
                                    padx=16, pady=4, cursor="hand2",
                                    command=self._on_stop_curve,
                                    state=tk.DISABLED)
        self._stop_btn.pack(side=tk.LEFT)

        self._curve_progress = ttk.Progressbar(exec_frame, length=200, mode="determinate")
        self._curve_progress.pack(side=tk.LEFT, padx=(20, 8))

        self._progress_var = tk.StringVar(value="0%")
        tk.Label(exec_frame, textvariable=self._progress_var, font=FONT_SMALL,
                bg=COLOR_WHITE).pack(side=tk.LEFT)

        # --- 执行日志 ---
        exec_log_frame = tk.LabelFrame(tab, text=" 执行日志 ", font=FONT_SECTION,
                                       bg=COLOR_WHITE, fg="#333", padx=6, pady=6)
        exec_log_frame.pack(fill=tk.BOTH, expand=True, padx=6, pady=(3, 6))

        log_container2 = tk.Frame(exec_log_frame, bg="#1e1e1e")
        log_container2.pack(fill=tk.BOTH, expand=True)

        self._exec_log = tk.Text(log_container2, font=FONT_MONO, wrap=tk.WORD,
                                  bg="#1e1e1e", fg="#d4d4d4",
                                  relief=tk.FLAT, borderwidth=0)
        self._exec_log.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        self._exec_log.tag_config("info", foreground="#4ec9b0")
        self._exec_log.tag_config("warn", foreground="#dcdcaa")
        self._exec_log.tag_config("error", foreground="#f44747")

        exec_scroll2 = ttk.Scrollbar(log_container2, command=self._exec_log.yview)
        exec_scroll2.pack(side=tk.RIGHT, fill=tk.Y)
        self._exec_log.config(yscrollcommand=exec_scroll2.set)

    # =========================================================================
    # 连接操作
    # =========================================================================

    def _get_connection_kwargs(self) -> tuple:
        mode = self._conn_mode_var.get()
        kwargs = {'timeout': 5}
        if mode == 'serial':
            kwargs['com_port'] = self._com_port_var.get()
            kwargs['baud_rate'] = int(self._baud_var.get())
        elif mode == 'telnet':
            kwargs['telnet_host'] = self._telnet_host_var.get()
            kwargs['telnet_port'] = int(self._telnet_port_var.get())
        elif mode == 'usb':
            kwargs['visa_resource'] = self._visa_var.get()
        elif mode == 'ethernet':
            kwargs['eth_host'] = self._eth_host_var.get()
            kwargs['eth_port'] = int(self._eth_port_var.get())
        return mode, kwargs

    def _on_connect(self):
        if self._connected:
            return
        mode, kwargs = self._get_connection_kwargs()
        try:
            self._log("正在连接...", "info")
            self._scpi = create_backend(mode, **kwargs)
            self._scpi.attach_logger(self._scpi_log_handler)
            self._scpi.connect()
            self._connected = True

            try:
                id_str = self._scpi.get_id()
                self._log(f"仪器: {id_str}", "info")
            except Exception:
                pass

            self._tool_conn_btn.config(state=tk.DISABLED, bg=COLOR_STOP)
            self._tool_stop_btn.config(bg=COLOR_RED)
            self._update_status_bar()
            self._start_monitoring()

        except Exception as e:
            self._log(f"连接失败: {e}", "error")
            messagebox.showerror("连接失败", str(e))

    def _on_disconnect(self):
        self._stop_monitoring()
        if self._scpi:
            try:
                self._scpi.disconnect()
            except Exception:
                pass
            self._scpi = None
        self._connected = False
        self._tool_conn_btn.config(state=tk.NORMAL, bg=COLOR_RUNNING)
        self._tool_stop_btn.config(bg=COLOR_STOP)
        self._update_status_bar()
        self._log("已断开连接", "info")

    # =========================================================================
    # 配置操作
    # =========================================================================

    def _get_entry_val(self, entry, default=""):
        try:
            return entry.get()
        except Exception:
            return default

    def _on_save_config(self):
        try:
            conn = self._get_connection_config_from_ui()
            config_mgr.save_connection_config(conn)
            config_mgr.save_protection(
                v_limit_high=float(self._v_high_entry.get()),
                v_limit_low=float(self._v_low_entry.get()),
                i_limit_high=float(self._i_high_entry.get()),
                i_limit_low=float(self._i_low_entry.get()),
                ovp_level=float(self._ovp_entry.get()),
                ocp_level=float(self._ocp_entry.get()),
            )
            self._log("配置已保存", "info")
        except Exception as e:
            messagebox.showerror("保存失败", str(e))

    def _on_save_history(self):
        self._on_save_config()
        config_mgr.add_history()
        self._refresh_history_list()
        self._log("已保存到历史", "info")

    def _on_load_history(self, event=None):
        idx = self._history_cb.current()
        if idx >= 0:
            config_mgr.load_history(idx)
            self._load_config_to_ui()
            self._log(f"已加载历史配置 #{idx + 1}", "info")

    def _refresh_history_list(self):
        history = config_mgr.get_history()
        self._history_cb['values'] = [
            f"#{i + 1} — {h.get('name', '')}" for i, h in enumerate(history)
        ]
        self._history_var.set("")

    def _get_connection_config_from_ui(self) -> ConnectionConfig:
        return ConnectionConfig(
            mode=self._conn_mode_var.get(),
            com_port=self._com_port_var.get(),
            baud_rate=int(self._baud_var.get()),
            telnet_host=self._telnet_host_var.get(),
            telnet_port=int(self._telnet_port_var.get()),
            visa_resource=self._visa_var.get(),
            eth_host=self._eth_host_var.get(),
            eth_port=int(self._eth_port_var.get()),
        )

    def _load_config_to_ui(self):
        conn = config_mgr.get_connection_config()
        self._conn_mode_var.set(conn.mode)
        self._com_port_var.set(conn.com_port)
        self._baud_var.set(str(conn.baud_rate))
        self._telnet_host_var.set(conn.telnet_host)
        self._telnet_port_var.set(str(conn.telnet_port))
        self._visa_var.set(conn.visa_resource)
        self._eth_host_var.set(conn.eth_host)
        self._eth_port_var.set(str(conn.eth_port))

        prot = config_mgr.get_protection()
        self._v_high_entry.delete(0, tk.END); self._v_high_entry.insert(0, str(prot['v_limit_high']))
        self._v_low_entry.delete(0, tk.END); self._v_low_entry.insert(0, str(prot['v_limit_low']))
        self._i_high_entry.delete(0, tk.END); self._i_high_entry.insert(0, str(prot['i_limit_high']))
        self._i_low_entry.delete(0, tk.END); self._i_low_entry.insert(0, str(prot['i_limit_low']))
        self._ovp_entry.delete(0, tk.END); self._ovp_entry.insert(0, str(prot['ovp_level']))
        self._ocp_entry.delete(0, tk.END); self._ocp_entry.insert(0, str(prot['ocp_level']))

        self._on_mode_changed()
        self._refresh_preset_buttons()

    # =========================================================================
    # 实时控制操作
    # =========================================================================

    def _on_set_vi(self):
        if not self._connected:
            messagebox.showwarning("未连接", "请先连接 DC 电源")
            return
        try:
            v = float(self._set_v_var.get())
            i = float(self._set_i_var.get())
            self._scpi.set_voltage(v)
            self._scpi.set_current(i)
            self._log(f"设定: V={v}V, I={i}A", "info")
        except ValueError:
            messagebox.showerror("输入错误", "电压/电流必须为数值")
        except Exception as e:
            self._log(f"设定失败: {e}", "error")

    def _on_output_on(self):
        if not self._connected:
            messagebox.showwarning("未连接", "请先连接 DC 电源")
            return
        try:
            self._scpi.output_on()
            self._update_output_state()
            self._log("输出: ON", "info")
        except Exception as e:
            self._log(f"开启输出失败: {e}", "error")

    def _on_output_off(self):
        if not self._connected:
            return
        try:
            self._scpi.output_off()
            self._update_output_state()
            self._log("输出: OFF", "info")
        except Exception as e:
            self._log(f"关闭输出失败: {e}", "error")

    def _on_step_v(self, delta: float):
        if not self._connected:
            return
        try:
            cur = float(self._set_v_var.get())
            new_v = max(0, cur + delta)
            self._set_v_var.set(f"{new_v:.1f}")
            self._on_set_vi()
        except Exception as e:
            self._log(f"步进失败: {e}", "error")

    def _on_apply_slew(self):
        if not self._connected:
            return
        try:
            v_slew = float(self._slew_v_var.get())
            i_slew = float(self._slew_i_var.get())
            self._scpi.set_voltage_slew(v_slew)
            self._scpi.set_current_slew(i_slew)
            self._log(f"斜率: V={v_slew}V/ms, I={i_slew}A/ms", "info")
        except Exception as e:
            self._log(f"设置斜率失败: {e}", "error")

    def _refresh_preset_buttons(self):
        """刷新预设按钮"""
        for w in self._preset_frame.winfo_children():
            w.destroy()
        presets = config_mgr.get_presets()
        for i, p in enumerate(presets[:6]):
            btn = tk.Button(self._preset_frame, text=p["name"], font=FONT_NORMAL,
                           bg="#e3f2fd", fg=COLOR_RUNNING, relief=tk.FLAT,
                           padx=10, pady=2, cursor="hand2",
                           command=lambda idx=i: self._on_preset(idx))
            btn.pack(side=tk.LEFT, padx=1)

    def _on_preset(self, index: int):
        presets = config_mgr.get_presets()
        if 0 <= index < len(presets):
            p = presets[index]
            self._set_v_var.set(str(p['voltage']))
            self._set_i_var.set(str(p['current']))
            self._on_set_vi()

    # =========================================================================
    # 监控
    # =========================================================================

    def _start_monitoring(self):
        if self._auto_refresh_var.get():
            self._monitoring = True
            self._schedule_monitor()

    def _stop_monitoring(self):
        self._monitoring = False
        if self._monitor_job_id:
            self.root.after_cancel(self._monitor_job_id)
            self._monitor_job_id = None

    def _schedule_monitor(self):
        if not self._monitoring:
            return
        self._do_monitor_refresh()
        self._monitor_job_id = self.root.after(self._monitor_interval_ms,
                                                self._schedule_monitor)

    def _do_monitor_refresh(self):
        if not self._connected:
            return
        try:
            self._meas_v_var.set(f"{self._scpi.fetch_voltage():.3f} V")
            self._meas_i_var.set(f"{self._scpi.fetch_current():.3f} A")
            self._meas_p_var.set(f"{self._scpi.fetch_power():.1f} W")

            try:
                status_str = self._scpi.fetch_status()
                parts = status_str.split(',')
                if len(parts) >= 3:
                    prot_bits = int(parts[0].strip())
                    output_state = parts[1].strip()
                    mode_str = parts[2].strip()

                    self._output_state_var.set(
                        f"输出: {'ON' if output_state == '1' else 'OFF'}")
                    mode_map = {'CV': 'CV (恒压)', 'CC': 'CC (恒流)', 'CP': 'CP (恒功率)'}
                    self._meas_mode_var.set(mode_map.get(mode_str, mode_str))

                    if prot_bits == 0:
                        self._meas_prot_var.set("无异常")
                    else:
                        faults = []
                        names = ["OVP", "OCP", "OPP", "RI", "OTP", "FAN", "SENSE",
                                 "SERIES", "BUS_OVP", "AC_FAULT", "FOLD_CV", "FOLD_CC"]
                        for bit_idx, name in enumerate(names):
                            if prot_bits & (1 << bit_idx):
                                faults.append(name)
                        self._meas_prot_var.set(f"⚠ {' '.join(faults)}")

                    self._update_status_bar()
            except Exception:
                pass
        except Exception:
            self._meas_v_var.set("-- V")
            self._meas_i_var.set("-- A")
            self._meas_p_var.set("-- W")

    def _on_manual_refresh(self):
        self._do_monitor_refresh()

    def _on_auto_refresh_toggle(self):
        if self._auto_refresh_var.get():
            self._start_monitoring()
        else:
            self._stop_monitoring()

    def _on_interval_changed(self, event=None):
        try:
            self._monitor_interval_ms = int(float(self._refresh_interval_var.get()) * 1000)
        except ValueError:
            self._monitor_interval_ms = 1000

    def _update_output_state(self):
        if not self._connected:
            return
        try:
            state = self._scpi.get_output_state()
            self._output_state_var.set(f"输出: {'ON' if state in ('1', 'ON') else 'OFF'}")
            self._update_status_bar()
        except Exception:
            pass

    def _update_status_bar(self):
        if self._connected:
            mode = self._conn_mode_var.get()
            mode_names = {'serial': 'COM口', 'telnet': 'Telnet', 'usb': 'USB', 'ethernet': 'LXI'}
            name = mode_names.get(mode, mode)
            self._status_var.set(f"● 已连接 ({name})")
        else:
            self._status_var.set("● 未连接")

        if self._connected and self._scpi:
            try:
                state = self._scpi.get_output_state()
                self._status_output_var.set(
                    f"输出: {'ON' if state in ('1', 'ON') else 'OFF'}")
            except Exception:
                self._status_output_var.set("输出: --")
        else:
            self._status_output_var.set("输出: --")

    # =========================================================================
    # 曲线操作
    # =========================================================================

    def _get_curve_segments(self) -> list:
        segments = []
        for item in self._seg_tree.get_children():
            vals = self._seg_tree.item(item, "values")
            if vals and len(vals) >= 5:
                segments.append({
                    "type": vals[1],
                    "voltage": float(vals[2]),
                    "current": float(vals[3]),
                    "duration": float(vals[4]),
                })
        return segments

    def _on_add_segment(self):
        dialog = tk.Toplevel(self.root)
        dialog.title("添加曲线段")
        dialog.geometry("280x210")
        dialog.transient(self.root)
        dialog.grab_set()
        dialog.configure(bg=COLOR_WHITE)

        frame = tk.Frame(dialog, bg=COLOR_WHITE, padx=15, pady=15)
        frame.pack(fill=tk.BOTH, expand=True)

        rows = [
            ("类型:", "combo", "soak", ["soak", "ramp"]),
            ("电压 (V):", "entry", "48.0", None),
            ("电流 (A):", "entry", "20.0", None),
            ("时间 (s):", "entry", "5.0", None),
        ]
        widgets = {}
        for i, (label, wtype, default, values) in enumerate(rows):
            tk.Label(frame, text=label, font=FONT_NORMAL, bg=COLOR_WHITE).grid(
                row=i, column=0, sticky=tk.W, pady=4)
            if wtype == "combo":
                var = tk.StringVar(value=default)
                cb = ttk.Combobox(frame, textvariable=var, values=values,
                                  state="readonly", width=10)
                cb.grid(row=i, column=1, padx=8)
                widgets[label] = var
            else:
                var = tk.StringVar(value=default)
                ttk.Entry(frame, textvariable=var, width=10).grid(row=i, column=1, padx=8)
                widgets[label] = var

        def do_add():
            try:
                seg_type = widgets["类型:"].get()
                seg_type_label = "恒值" if seg_type == "soak" else "斜坡"
                v = float(widgets["电压 (V):"].get())
                a = float(widgets["电流 (A):"].get())
                t = float(widgets["时间 (s):"].get())
                idx = len(self._seg_tree.get_children()) + 1
                self._seg_tree.insert("", tk.END, values=(idx, seg_type_label, v, a, t))
                self._redraw_curve_preview()
                dialog.destroy()
            except ValueError:
                messagebox.showerror("输入错误", "请输入有效数值", parent=dialog)

        ttk.Button(frame, text="确定", command=do_add).grid(
            row=4, column=0, columnspan=2, pady=(15, 0))

    def _on_delete_segment(self):
        sel = self._seg_tree.selection()
        if sel:
            self._seg_tree.delete(sel[0])
            self._renumber_segments()
            self._redraw_curve_preview()

    def _on_move_up(self):
        sel = self._seg_tree.selection()
        if sel:
            idx = self._seg_tree.index(sel[0])
            if idx > 0:
                self._seg_tree.move(sel[0], "", idx - 1)
                self._renumber_segments()
                self._redraw_curve_preview()

    def _on_move_down(self):
        sel = self._seg_tree.selection()
        if sel:
            idx = self._seg_tree.index(sel[0])
            if idx < len(self._seg_tree.get_children()) - 1:
                self._seg_tree.move(sel[0], "", idx + 1)
                self._renumber_segments()
                self._redraw_curve_preview()

    def _renumber_segments(self):
        for i, item in enumerate(self._seg_tree.get_children()):
            vals = list(self._seg_tree.item(item, "values"))
            vals[0] = i + 1
            self._seg_tree.item(item, values=vals)

    def _on_template_select(self, event=None):
        tpl_name = self._curve_tpl_var.get()
        if tpl_name == "无":
            return
        for item in self._seg_tree.get_children():
            self._seg_tree.delete(item)

        templates = {
            "启动曲线": [("斜坡", 0.0, 5.0, 1.0), ("恒值", 48.0, 20.0, 60.0)],
            "电压步进": [("恒值", 12.0, 10.0, 10.0), ("恒值", 24.0, 10.0, 10.0),
                       ("恒值", 36.0, 10.0, 10.0), ("恒值", 48.0, 10.0, 10.0)],
            "电压循环": [("恒值", 48.0, 20.0, 30.0), ("斜坡", 24.0, 20.0, 5.0),
                       ("恒值", 24.0, 20.0, 30.0), ("斜坡", 48.0, 20.0, 5.0)],
            "电流限制测试": [("恒值", 48.0, 5.0, 30.0), ("恒值", 48.0, 10.0, 30.0),
                          ("恒值", 48.0, 20.0, 30.0)],
            "脉冲测试": [("恒值", 48.0, 20.0, 1.0), ("恒值", 0.0, 20.0, 1.0),
                       ("恒值", 48.0, 20.0, 1.0), ("恒值", 0.0, 20.0, 1.0)],
        }
        for i, (stype, v, a, t) in enumerate(templates.get(tpl_name, [])):
            self._seg_tree.insert("", tk.END, values=(i + 1, stype, v, a, t))
        self._redraw_curve_preview()

    def _on_save_curve(self):
        segs = self._get_curve_segments()
        if not segs:
            messagebox.showwarning("无数据", "请先添加曲线段")
            return

        curve_data = {
            "name": self._curve_name_var.get(),
            "loop_count": int(self._loop_var.get() or 1),
            "segments": segs,
        }
        curves_dir = os.path.join(get_data_dir(), "curves")
        os.makedirs(curves_dir, exist_ok=True)
        fname = self._curve_name_var.get().replace("/", "_").replace("\\", "_")
        filepath = os.path.join(curves_dir, f"{fname}.json")

        try:
            with open(filepath, 'w', encoding='utf-8') as f:
                json.dump(curve_data, f, ensure_ascii=False, indent=2)
            self._log(f"曲线已保存: {filepath}", "info")
            self._exec_log_insert(f"曲线已保存: {filepath}", "info")
        except Exception as e:
            messagebox.showerror("保存失败", str(e))

    def _on_load_curve(self):
        curves_dir = os.path.join(get_data_dir(), "curves")
        filepath = filedialog.askopenfilename(
            title="加载曲线", initialdir=curves_dir,
            filetypes=[("JSON 文件", "*.json"), ("所有文件", "*.*")]
        )
        if not filepath:
            return
        try:
            with open(filepath, 'r', encoding='utf-8') as f:
                data = json.load(f)
        except Exception as e:
            messagebox.showerror("加载失败", str(e))
            return

        self._curve_name_var.set(data.get("name", "未命名"))
        self._loop_var.set(str(data.get("loop_count", 1)))
        for item in self._seg_tree.get_children():
            self._seg_tree.delete(item)
        for i, seg in enumerate(data.get("segments", [])):
            self._seg_tree.insert("", tk.END,
                                  values=(i + 1, seg.get("type", "恒值"),
                                          seg.get("voltage", 0), seg.get("current", 0),
                                          seg.get("duration", 0)))
        self._redraw_curve_preview()
        self._log(f"已加载曲线: {filepath}", "info")

    def _redraw_curve_preview(self):
        canvas = self._curve_canvas
        canvas.delete("all")

        segs = self._get_curve_segments()
        if not segs:
            canvas.create_text(200, 120, text="请添加曲线段", fill="#aaa", font=FONT_NORMAL)
            return

        w = canvas.winfo_width() or 500
        h = canvas.winfo_height() or 240
        margin_l, margin_r, margin_t, margin_b = 50, 30, 20, 30
        pw, ph = w - margin_l - margin_r, h - margin_t - margin_b

        total_time = sum(s['duration'] for s in segs)
        if total_time <= 0:
            return

        all_v = [s['voltage'] for s in segs]
        all_i = [s['current'] for s in segs]
        v_min, v_max = min(all_v), max(all_v)
        i_min, i_max = min(all_i), max(all_i)
        v_range = max(v_max - v_min, 1)
        i_range = max(i_max - i_min, 1)

        def to_x(t):
            return margin_l + (t / total_time) * pw

        def to_y(val, vmin, vrng):
            return margin_t + ph - ((val - vmin) / vrng) * ph

        # 网格线
        for i in range(5):
            y = margin_t + (ph / 4) * i
            canvas.create_line(margin_l, y, margin_l + pw, y, fill="#eee", dash=(2, 4))

        # 电压曲线（蓝实线）
        points_v = []
        accum_t = 0
        for s in segs:
            x = to_x(accum_t)
            y = to_y(s['voltage'], v_min, v_range)
            points_v.extend([x, y])
            accum_t += s['duration']
            x = to_x(accum_t)
            y = to_y(s['voltage'], v_min, v_range)
            points_v.extend([x, y])
        if len(points_v) >= 4:
            canvas.create_line(*points_v, fill="#2196f3", width=2.5)

        # 电流曲线（橙虚线）
        points_i = []
        accum_t = 0
        for s in segs:
            x = to_x(accum_t)
            y = to_y(s['current'], i_min, i_range)
            points_i.extend([x, y])
            accum_t += s['duration']
            x = to_x(accum_t)
            y = to_y(s['current'], i_min, i_range)
            points_i.extend([x, y])
        if len(points_i) >= 4:
            canvas.create_line(*points_i, fill="#ff9800", width=2, dash=(6, 3))

        # 段号圆点
        accum_t = 0
        for i, s in enumerate(segs):
            x = to_x(accum_t + s['duration'] / 2)
            canvas.create_oval(x - 11, margin_t + 3, x + 11, margin_t + 25,
                               fill="#4caf50", outline="")
            canvas.create_text(x, margin_t + 14, text=str(i + 1),
                               fill="white", font=("", 9, "bold"))
            accum_t += s['duration']

    # =========================================================================
    # 曲线执行
    # =========================================================================

    def _on_run_curve(self):
        if not self._connected:
            messagebox.showwarning("未连接", "请先连接 DC 电源")
            return
        segs = self._get_curve_segments()
        if not segs:
            messagebox.showwarning("无数据", "请先添加曲线段")
            return

        loop = int(self._loop_var.get() or 1)
        self._curve_executing = True
        self._curve_stop_event = threading.Event()
        self._curve_pause_event = threading.Event()
        self._curve_pause_event.set()

        self._run_btn.config(state=tk.DISABLED)
        self._pause_btn.config(state=tk.NORMAL, text="⏸  暂停")
        self._stop_btn.config(state=tk.NORMAL)
        self._curve_status_var.set("● 执行中")
        self._curve_progress['value'] = 0
        self._progress_var.set("0%")

        self._curve_thread = threading.Thread(
            target=self._curve_execute_thread,
            args=(segs, loop), daemon=True
        )
        self._curve_thread.start()

    def _on_pause_curve(self):
        if self._curve_pause_event.is_set():
            self._curve_pause_event.clear()
            self._pause_btn.config(text="▶  继续")
            self._curve_status_var.set("⏸ 已暂停")
            self._exec_log_insert("执行已暂停", "warn")
        else:
            self._curve_pause_event.set()
            self._pause_btn.config(text="⏸  暂停")
            self._curve_status_var.set("● 执行中")
            self._exec_log_insert("执行已恢复", "info")

    def _on_stop_curve(self):
        if self._curve_stop_event:
            self._curve_stop_event.set()
        if self._curve_pause_event:
            self._curve_pause_event.set()
        self._exec_log_insert("用户停止", "warn")

    def _curve_execute_thread(self, segs: list, loop_count: int):
        total_segs = sum(s['duration'] for s in segs) * loop_count
        elapsed = 0

        try:
            for loop_i in range(loop_count):
                if self._curve_stop_event.is_set():
                    break
                self._exec_log_insert(f"--- 第 {loop_i + 1}/{loop_count} 轮 ---", "info")
                for seg_idx, seg in enumerate(segs):
                    if self._curve_stop_event.is_set():
                        break
                    self._curve_pause_event.wait()

                    v = seg['voltage']
                    i = seg['current']
                    dur = seg['duration']
                    stype = seg.get('type', '恒值')

                    self._exec_log_insert(
                        f"段 {seg_idx + 1}: {stype} V={v}V I={i}A T={dur}s", "info"
                    )
                    self._scpi.set_voltage(v)
                    self._scpi.set_current(i)
                    self._scpi.output_on()

                    start_t = time.time()
                    while time.time() - start_t < dur:
                        if self._curve_stop_event.is_set():
                            break
                        if not self._curve_pause_event.is_set():
                            start_t = time.time()
                            time.sleep(0.1)
                            continue

                        try:
                            mv = self._scpi.fetch_voltage()
                            mi = self._scpi.fetch_current()
                            mp = self._scpi.fetch_power()
                            self._exec_log_insert(
                                f"  V={mv:.3f} I={mi:.3f} P={mp:.1f}", "info"
                            )
                        except Exception:
                            pass
                        time.sleep(0.5)

                    elapsed += dur
                    progress = min(1.0, elapsed / max(total_segs, 1))
                    self._update_curve_progress(progress)

            if not self._curve_stop_event.is_set():
                self._exec_log_insert("曲线执行完成", "info")
                self.root.after(0, lambda: self._curve_status_var.set("● 已完成"))
                try:
                    self._scpi.output_off()
                except Exception:
                    pass
            else:
                self._exec_log_insert("曲线执行已停止", "warn")
                try:
                    self._scpi.output_off()
                except Exception:
                    pass

        except Exception as e:
            self._exec_log_insert(f"执行异常: {e}", "error")
            try:
                self._scpi.output_off()
            except Exception:
                pass
        finally:
            self._curve_executing = False
            self.root.after(0, self._on_curve_done)

    def _on_curve_done(self):
        self._run_btn.config(state=tk.NORMAL)
        self._pause_btn.config(state=tk.DISABLED, text="⏸  暂停")
        self._stop_btn.config(state=tk.DISABLED)

    def _update_curve_progress(self, progress: float):
        def _update():
            self._curve_progress['value'] = progress * 100
            self._progress_var.set(f"{int(progress * 100)}%")
        self.root.after(0, _update)

    def _exec_log_insert(self, msg: str, tag: str = "info"):
        ts = datetime.now().strftime("%H:%M:%S")
        self._log_queue.put(("exec", f"[{ts}] {msg}\n", tag))

    # =========================================================================
    # 日志
    # =========================================================================

    def _scpi_log_handler(self, msg: str):
        ts = datetime.now().strftime("%H:%M:%S")
        if msg.startswith("[SEND]"):
            self._log_queue.put(("comm", f"[{ts} {msg}\n", "send"))
        elif msg.startswith("[RECV]"):
            self._log_queue.put(("comm", f"[{ts} {msg}\n", "recv"))
        elif msg.startswith("[ERROR]"):
            self._log_queue.put(("comm", f"[{ts} {msg}\n", "error"))
        else:
            self._log_queue.put(("comm", f"[{ts} {msg}\n", "info"))

    def _log(self, msg: str, tag: str = "info"):
        ts = datetime.now().strftime("%H:%M:%S")
        self._log_queue.put(("comm", f"[{ts}] {msg}\n", tag))

    def _process_log_queue(self):
        try:
            while True:
                source, text, tag = self._log_queue.get_nowait()
                if source == "comm":
                    self._log_text.insert(tk.END, text, tag)
                    self._log_text.see(tk.END)
                elif source == "exec":
                    self._exec_log.insert(tk.END, text, tag)
                    self._exec_log.see(tk.END)
        except queue.Empty:
            pass
        finally:
            self.root.after(100, self._process_log_queue)

    # =========================================================================
    # 窗口管理
    # =========================================================================

    def _on_close(self):
        self._stop_monitoring()
        if self._curve_executing:
            self._on_stop_curve()
            time.sleep(0.5)
        if self._scpi:
            try:
                self._scpi.output_off()
            except Exception:
                pass
            try:
                self._scpi.disconnect()
            except Exception:
                pass
        self.root.destroy()

    def run(self):
        self.root.mainloop()


def main():
    app = DCSourceApp()
    app.run()


if __name__ == '__main__':
    main()
