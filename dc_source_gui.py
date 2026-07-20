"""
DC 电源自动化控制 — 主 GUI 程序
tkinter 三标签页：连接配置 / 实时控制 / 供电曲线
"""

import json
import os
import queue
import threading
import time
import tkinter as tk
from tkinter import ttk, messagebox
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
# UI 常量
# =============================================================================

FONT_NORMAL = ("Microsoft YaHei", 10)
FONT_SMALL = ("Microsoft YaHei", 9)
FONT_BOLD = ("Microsoft YaHei", 10, "bold")
FONT_MONO = ("Consolas", 9)
FONT_TITLE = ("Microsoft YaHei", 16, "bold")
FONT_BIG = ("Microsoft YaHei", 14, "bold")

COLOR_BG = "#f0f0f0"
COLOR_SEND = "#0066cc"
COLOR_RECV = "#666666"
COLOR_ERROR = "#cc0000"
COLOR_GREEN = "#00aa00"
COLOR_RED = "#cc0000"
COLOR_ON = "#00cc00"
COLOR_OFF = "#cc0000"


# =============================================================================
# 主应用类
# =============================================================================

class DCSourceApp:
    """DC 电源控制主程序"""

    def __init__(self):
        self.root = tk.Tk()
        self.root.title(f"DC 电源自动化控制 v{get_version()}")
        self.root.geometry("960x700")
        self.root.minsize(800, 600)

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
    # UI 构建
    # =========================================================================

    def _build_ui(self):
        """构建完整 UI"""
        # 标题栏
        title_frame = ttk.Frame(self.root)
        title_frame.pack(fill=tk.X, padx=10, pady=(10, 0))
        ttk.Label(title_frame, text="DC 电源自动化控制",
                  font=FONT_TITLE).pack(side=tk.LEFT)
        ttk.Label(title_frame, text=f"v{get_version()}",
                  font=FONT_SMALL, foreground="#888").pack(side=tk.LEFT, padx=(8, 0))

        # 标签页
        self._notebook = ttk.Notebook(self.root)
        self._notebook.pack(fill=tk.BOTH, expand=True, padx=10, pady=10)

        self._tab_connection = ttk.Frame(self._notebook)
        self._tab_control = ttk.Frame(self._notebook)
        self._tab_curve = ttk.Frame(self._notebook)

        self._notebook.add(self._tab_connection, text="连接配置")
        self._notebook.add(self._tab_control, text="实时控制")
        self._notebook.add(self._tab_curve, text="供电曲线")

        # 构建各标签页
        self._build_connection_tab()
        self._build_control_tab()
        self._build_curve_tab()

        # 状态栏
        status_frame = ttk.Frame(self.root)
        status_frame.pack(fill=tk.X, padx=10, pady=(0, 5))
        self._status_var = tk.StringVar(value="未连接")
        self._status_output_var = tk.StringVar(value="输出: --")
        ttk.Label(status_frame, textvariable=self._status_var,
                  font=FONT_SMALL).pack(side=tk.LEFT)
        ttk.Label(status_frame, textvariable=self._status_output_var,
                  font=FONT_SMALL).pack(side=tk.RIGHT)

    # =========================================================================
    # Tab 1: 连接配置
    # =========================================================================

    def _build_connection_tab(self):
        tab = self._tab_connection

        # --- 连接方式选择 ---
        conn_frame = ttk.LabelFrame(tab, text="连接方式", padding=10)
        conn_frame.pack(fill=tk.X, padx=10, pady=(10, 5))

        self._conn_mode_var = tk.StringVar(value="serial")

        modes = [
            ("① COM 端口 (RS-232)", "serial"),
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
        self._serial_frame = ttk.Frame(conn_frame)
        self._serial_frame.grid(row=0, column=1, rowspan=4, padx=(30, 0), sticky=tk.N)

        ttk.Label(self._serial_frame, text="串口号:").grid(row=0, column=0, sticky=tk.W)
        self._com_port_var = tk.StringVar(value="COM11")
        ttk.Entry(self._serial_frame, textvariable=self._com_port_var,
                  width=12).grid(row=0, column=1, padx=5)

        ttk.Label(self._serial_frame, text="波特率:").grid(row=1, column=0, sticky=tk.W)
        self._baud_var = tk.StringVar(value="9600")
        baud_cb = ttk.Combobox(self._serial_frame, textvariable=self._baud_var,
                               values=["9600", "19200", "38400", "57600", "115200"],
                               width=10, state="readonly")
        baud_cb.grid(row=1, column=1, padx=5)

        # --- Telnet 参数 ---
        self._telnet_frame = ttk.Frame(conn_frame)
        self._telnet_frame.grid(row=1, column=1, rowspan=4, padx=(30, 0), sticky=tk.N)

        ttk.Label(self._telnet_frame, text="IP 地址:").grid(row=0, column=0, sticky=tk.W)
        self._telnet_host_var = tk.StringVar(value="192.168.3.100")
        ttk.Entry(self._telnet_frame, textvariable=self._telnet_host_var,
                  width=16).grid(row=0, column=1, padx=5)

        ttk.Label(self._telnet_frame, text="端口号:").grid(row=1, column=0, sticky=tk.W)
        self._telnet_port_var = tk.StringVar(value="10001")
        ttk.Entry(self._telnet_frame, textvariable=self._telnet_port_var,
                  width=8).grid(row=1, column=1, padx=5)

        # --- USB 参数 ---
        self._usb_frame = ttk.Frame(conn_frame)
        self._usb_frame.grid(row=2, column=1, rowspan=4, padx=(30, 0), sticky=tk.N)

        ttk.Label(self._usb_frame, text="VISA 资源: (留空则自动搜索)").grid(
            row=0, column=0, sticky=tk.W)
        self._visa_var = tk.StringVar(value="")
        ttk.Entry(self._usb_frame, textvariable=self._visa_var,
                  width=30).grid(row=1, column=0, sticky=tk.W)

        # --- Ethernet 参数 ---
        self._eth_frame = ttk.Frame(conn_frame)
        self._eth_frame.grid(row=3, column=1, rowspan=4, padx=(30, 0), sticky=tk.N)

        ttk.Label(self._eth_frame, text="IP 地址:").grid(row=0, column=0, sticky=tk.W)
        self._eth_host_var = tk.StringVar(value="192.168.1.100")
        ttk.Entry(self._eth_frame, textvariable=self._eth_host_var,
                  width=16).grid(row=0, column=1, padx=5)

        ttk.Label(self._eth_frame, text="端口号:").grid(row=1, column=0, sticky=tk.W)
        self._eth_port_var = tk.StringVar(value="2101")
        ttk.Entry(self._eth_frame, textvariable=self._eth_port_var,
                  width=8).grid(row=1, column=1, padx=5)

        # --- 连接按钮 ---
        btn_frame = ttk.Frame(conn_frame)
        btn_frame.grid(row=4, column=0, columnspan=2, pady=(10, 0))

        self._connect_btn = ttk.Button(btn_frame, text="连接", command=self._on_connect)
        self._connect_btn.pack(side=tk.LEFT, padx=(0, 10))

        self._disconnect_btn = ttk.Button(btn_frame, text="断开", command=self._on_disconnect)
        self._disconnect_btn.pack(side=tk.LEFT)

        self._conn_status_var = tk.StringVar(value="● 未连接")
        status_lbl = ttk.Label(btn_frame, textvariable=self._conn_status_var,
                               font=FONT_BOLD, foreground="#888")
        status_lbl.pack(side=tk.LEFT, padx=(15, 0))

        # 初始显示对应参数面板
        self._on_mode_changed()

        # --- 保护设置 ---
        prot_frame = ttk.LabelFrame(tab, text="保护设置", padding=10)
        prot_frame.pack(fill=tk.X, padx=10, pady=5)

        row = 0
        ttk.Label(prot_frame, text="电压上限 (V):").grid(row=row, column=0, sticky=tk.W)
        self._v_high_var = tk.StringVar(value="100")
        ttk.Entry(prot_frame, textvariable=self._v_high_var, width=10).grid(
            row=row, column=1, padx=5)

        ttk.Label(prot_frame, text="电压下限 (V):").grid(row=row, column=2, sticky=tk.W, padx=(20,0))
        self._v_low_var = tk.StringVar(value="0")
        ttk.Entry(prot_frame, textvariable=self._v_low_var, width=10).grid(
            row=row, column=3, padx=5)

        row = 1
        ttk.Label(prot_frame, text="电流上限 (A):").grid(row=row, column=0, sticky=tk.W)
        self._i_high_var = tk.StringVar(value="50")
        ttk.Entry(prot_frame, textvariable=self._i_high_var, width=10).grid(
            row=row, column=1, padx=5)

        ttk.Label(prot_frame, text="电流下限 (A):").grid(row=row, column=2, sticky=tk.W, padx=(20,0))
        self._i_low_var = tk.StringVar(value="0")
        ttk.Entry(prot_frame, textvariable=self._i_low_var, width=10).grid(
            row=row, column=3, padx=5)

        row = 2
        ttk.Label(prot_frame, text="OVP 过压 (V):").grid(row=row, column=0, sticky=tk.W)
        self._ovp_var = tk.StringVar(value="110")
        ttk.Entry(prot_frame, textvariable=self._ovp_var, width=10).grid(
            row=row, column=1, padx=5)

        ttk.Label(prot_frame, text="OCP 过流 (A):").grid(row=row, column=2, sticky=tk.W, padx=(20,0))
        self._ocp_var = tk.StringVar(value="52.5")
        ttk.Entry(prot_frame, textvariable=self._ocp_var, width=10).grid(
            row=row, column=3, padx=5)

        # --- 保存/加载按钮 ---
        action_frame = ttk.Frame(tab)
        action_frame.pack(fill=tk.X, padx=10, pady=5)

        ttk.Button(action_frame, text="保存配置",
                   command=self._on_save_config).pack(side=tk.LEFT, padx=(0, 10))
        ttk.Button(action_frame, text="保存到历史",
                   command=self._on_save_history).pack(side=tk.LEFT, padx=(0, 10))

        # 历史加载下拉
        ttk.Label(action_frame, text="加载历史:").pack(side=tk.LEFT, padx=(20, 5))
        self._history_var = tk.StringVar(value="")
        self._history_cb = ttk.Combobox(action_frame, textvariable=self._history_var,
                                        state="readonly", width=30)
        self._history_cb.pack(side=tk.LEFT, padx=5)
        self._history_cb.bind("<<ComboboxSelected>>", self._on_load_history)
        self._refresh_history_list()

    def _on_mode_changed(self):
        """连接模式切换时显示对应参数面板"""
        mode = self._conn_mode_var.get()
        # 隐藏所有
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
    # Tab 2: 实时控制
    # =========================================================================

    def _build_control_tab(self):
        tab = self._tab_control

        # 上部：设定值 + 测量值 并排
        top_frame = ttk.Frame(tab)
        top_frame.pack(fill=tk.X, padx=10, pady=(10, 5))

        # --- 设定值 ---
        set_frame = ttk.LabelFrame(top_frame, text="设定值", padding=10)
        set_frame.pack(side=tk.LEFT, fill=tk.Y, padx=(0, 10))

        ttk.Label(set_frame, text="设定电压 (V):").grid(row=0, column=0, sticky=tk.W)
        self._set_v_var = tk.StringVar(value="48.0")
        ttk.Entry(set_frame, textvariable=self._set_v_var, width=10).grid(
            row=0, column=1, padx=5, pady=2)

        ttk.Label(set_frame, text="设定电流 (A):").grid(row=1, column=0, sticky=tk.W)
        self._set_i_var = tk.StringVar(value="20.0")
        ttk.Entry(set_frame, textvariable=self._set_i_var, width=10).grid(
            row=1, column=1, padx=5, pady=2)

        ttk.Button(set_frame, text="应用设定",
                   command=self._on_set_vi).grid(row=2, column=0, columnspan=2, pady=(5, 0))

        # 输出控制按钮
        out_frame = ttk.Frame(set_frame)
        out_frame.grid(row=3, column=0, columnspan=2, pady=(10, 0))

        self._on_btn = tk.Button(out_frame, text="● ON", font=FONT_BIG,
                                  fg="white", bg=COLOR_GREEN, width=8, height=1,
                                  command=self._on_output_on)
        self._on_btn.pack(side=tk.LEFT, padx=(0, 10))

        self._off_btn = tk.Button(out_frame, text="● OFF", font=FONT_BIG,
                                   fg="white", bg=COLOR_RED, width=8, height=1,
                                   command=self._on_output_off)
        self._off_btn.pack(side=tk.LEFT)

        self._output_state_var = tk.StringVar(value="输出: --")
        ttk.Label(set_frame, textvariable=self._output_state_var,
                  font=FONT_BOLD).grid(row=4, column=0, columnspan=2, pady=(5, 0))

        # --- 测量值 ---
        meas_frame = ttk.LabelFrame(top_frame, text="测量值", padding=10)
        meas_frame.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)

        row = 0
        ttk.Label(meas_frame, text="输出电压:", font=FONT_NORMAL).grid(
            row=row, column=0, sticky=tk.W)
        self._meas_v_var = tk.StringVar(value="-- V")
        ttk.Label(meas_frame, textvariable=self._meas_v_var,
                  font=FONT_BOLD, foreground=COLOR_SEND).grid(
            row=row, column=1, padx=(10, 30), sticky=tk.W)
        row += 1
        ttk.Label(meas_frame, text="输出电流:", font=FONT_NORMAL).grid(
            row=row, column=0, sticky=tk.W)
        self._meas_i_var = tk.StringVar(value="-- A")
        ttk.Label(meas_frame, textvariable=self._meas_i_var,
                  font=FONT_BOLD, foreground=COLOR_SEND).grid(
            row=row, column=1, padx=(10, 30), sticky=tk.W)
        row += 1
        ttk.Label(meas_frame, text="输出功率:", font=FONT_NORMAL).grid(
            row=row, column=0, sticky=tk.W)
        self._meas_p_var = tk.StringVar(value="-- W")
        ttk.Label(meas_frame, textvariable=self._meas_p_var,
                  font=FONT_BOLD, foreground=COLOR_SEND).grid(
            row=row, column=1, padx=(10, 30), sticky=tk.W)
        row += 1
        ttk.Label(meas_frame, text="工作状态:", font=FONT_NORMAL).grid(
            row=row, column=0, sticky=tk.W)
        self._meas_mode_var = tk.StringVar(value="--")
        ttk.Label(meas_frame, textvariable=self._meas_mode_var,
                  font=FONT_BOLD).grid(row=row, column=1, padx=(10, 30), sticky=tk.W)
        row += 1
        ttk.Label(meas_frame, text="保护状态:", font=FONT_NORMAL).grid(
            row=row, column=0, sticky=tk.W)
        self._meas_prot_var = tk.StringVar(value="--")
        ttk.Label(meas_frame, textvariable=self._meas_prot_var,
                  font=FONT_BOLD).grid(row=row, column=1, padx=(10, 30), sticky=tk.W)

        # 刷新控制
        refresh_frame = ttk.Frame(meas_frame)
        refresh_frame.grid(row=row + 1, column=0, columnspan=2, pady=(10, 0), sticky=tk.W)
        ttk.Button(refresh_frame, text="手动刷新",
                   command=self._on_manual_refresh).pack(side=tk.LEFT, padx=(0, 10))
        self._auto_refresh_var = tk.BooleanVar(value=True)
        ttk.Checkbutton(refresh_frame, text="自动刷新",
                        variable=self._auto_refresh_var,
                        command=self._on_auto_refresh_toggle).pack(side=tk.LEFT, padx=(0, 10))
        ttk.Label(refresh_frame, text="间隔:").pack(side=tk.LEFT)
        self._refresh_interval_var = tk.StringVar(value="1")
        interval_cb = ttk.Combobox(refresh_frame, textvariable=self._refresh_interval_var,
                                   values=["0.5", "1", "2", "5"], width=4, state="readonly")
        interval_cb.pack(side=tk.LEFT, padx=5)
        interval_cb.bind("<<ComboboxSelected>>", self._on_interval_changed)
        ttk.Label(refresh_frame, text="秒").pack(side=tk.LEFT)

        # --- 快速操作 ---
        quick_frame = ttk.LabelFrame(tab, text="快速操作", padding=10)
        quick_frame.pack(fill=tk.X, padx=10, pady=5)

        ttk.Label(quick_frame, text="电压步进:").grid(row=0, column=0, sticky=tk.W)
        for i, (label, delta) in enumerate([("+1V", 1), ("+5V", 5), ("-1V", -1), ("-5V", -5)]):
            ttk.Button(quick_frame, text=label, width=5,
                       command=lambda d=delta: self._on_step_v(d)).grid(
                row=0, column=1 + i, padx=3)

        ttk.Label(quick_frame, text="预设:").grid(row=1, column=0, sticky=tk.W, pady=(5, 0))
        self._preset_buttons = []
        presets = config_mgr.get_presets()
        for i, p in enumerate(presets[:5]):
            btn = ttk.Button(quick_frame, text=p["name"], width=10,
                             command=lambda idx=i: self._on_preset(idx))
            btn.grid(row=1, column=1 + i, padx=3, pady=(5, 0))
            self._preset_buttons.append(btn)

        ttk.Label(quick_frame, text="斜 率:").grid(row=2, column=0, sticky=tk.W, pady=(5, 0))
        ttk.Label(quick_frame, text="电压(V/ms):").grid(row=2, column=1, sticky=tk.W, pady=(5, 0))
        self._slew_v_var = tk.StringVar(value="1.0")
        ttk.Entry(quick_frame, textvariable=self._slew_v_var, width=8).grid(
            row=2, column=2, pady=(5, 0))
        ttk.Label(quick_frame, text="电流(A/ms):").grid(row=2, column=3, sticky=tk.W, pady=(5, 0))
        self._slew_i_var = tk.StringVar(value="0.1")
        ttk.Entry(quick_frame, textvariable=self._slew_i_var, width=8).grid(
            row=2, column=4, pady=(5, 0))
        ttk.Button(quick_frame, text="应用斜率",
                   command=self._on_apply_slew).grid(row=2, column=5, padx=10, pady=(5, 0))

        # --- 通信日志 ---
        log_frame = ttk.LabelFrame(tab, text="通信日志", padding=5)
        log_frame.pack(fill=tk.BOTH, expand=True, padx=10, pady=5)

        self._log_text = tk.Text(log_frame, font=FONT_MONO, wrap=tk.WORD,
                                  bg="#1e1e1e", fg="#d4d4d4", height=10)
        self._log_text.pack(fill=tk.BOTH, expand=True)

        # 日志颜色标签
        self._log_text.tag_config("send", foreground="#569cd6")   # 蓝色
        self._log_text.tag_config("recv", foreground="#8a8a8a")   # 灰色
        self._log_text.tag_config("error", foreground="#f44747")   # 红色
        self._log_text.tag_config("info", foreground="#4ec9b0")    # 绿色
        self._log_text.tag_config("warn", foreground="#dcdcaa")    # 黄色

        scrollbar = ttk.Scrollbar(log_frame, command=self._log_text.yview)
        scrollbar.pack(side=tk.RIGHT, fill=tk.Y)
        self._log_text.config(yscrollcommand=scrollbar.set)

    # =========================================================================
    # Tab 3: 供电曲线
    # =========================================================================

    def _build_curve_tab(self):
        tab = self._tab_curve

        # 上部：曲线编辑 + 预览 并排
        top_frame = ttk.Frame(tab)
        top_frame.pack(fill=tk.BOTH, expand=True, padx=10, pady=(10, 5))

        # --- 曲线编辑 ---
        edit_frame = ttk.LabelFrame(top_frame, text="曲线编辑", padding=10)
        edit_frame.pack(side=tk.LEFT, fill=tk.Y, padx=(0, 10))

        # 曲线名称
        name_row = ttk.Frame(edit_frame)
        name_row.pack(fill=tk.X, pady=(0, 5))
        ttk.Label(name_row, text="名称:").pack(side=tk.LEFT)
        self._curve_name_var = tk.StringVar(value="新曲线")
        ttk.Entry(name_row, textvariable=self._curve_name_var, width=20).pack(
            side=tk.LEFT, padx=5)

        # 模板选择
        tpl_row = ttk.Frame(edit_frame)
        tpl_row.pack(fill=tk.X, pady=(0, 5))
        ttk.Label(tpl_row, text="模板:").pack(side=tk.LEFT)
        self._curve_tpl_var = tk.StringVar(value="无")
        tpl_cb = ttk.Combobox(tpl_row, textvariable=self._curve_tpl_var,
                              values=["无", "启动曲线", "电压步进", "电压循环",
                                       "电流限制测试", "脉冲测试"],
                              state="readonly", width=18)
        tpl_cb.pack(side=tk.LEFT, padx=5)
        tpl_cb.bind("<<ComboboxSelected>>", self._on_template_select)

        # 段列表 (Treeview)
        tree_frame = ttk.Frame(edit_frame)
        tree_frame.pack(fill=tk.BOTH, expand=True)

        columns = ("#", "类型", "电压(V)", "电流(A)", "时间(s)")
        self._seg_tree = ttk.Treeview(tree_frame, columns=columns,
                                       show="headings", height=8)
        for col in columns:
            self._seg_tree.heading(col, text=col)
            self._seg_tree.column(col, width=65, anchor=tk.CENTER)
        self._seg_tree.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)

        seg_scroll = ttk.Scrollbar(tree_frame, command=self._seg_tree.yview)
        seg_scroll.pack(side=tk.RIGHT, fill=tk.Y)
        self._seg_tree.config(yscrollcommand=seg_scroll.set)

        # 段操作按钮
        seg_btn_frame = ttk.Frame(edit_frame)
        seg_btn_frame.pack(fill=tk.X, pady=(5, 0))

        ttk.Button(seg_btn_frame, text="+ 添加段",
                   command=self._on_add_segment).pack(side=tk.LEFT, padx=(0, 5))
        ttk.Button(seg_btn_frame, text="删除段",
                   command=self._on_delete_segment).pack(side=tk.LEFT, padx=(0, 5))
        ttk.Button(seg_btn_frame, text="▲ 上移",
                   command=self._on_move_up).pack(side=tk.LEFT, padx=(0, 5))
        ttk.Button(seg_btn_frame, text="▼ 下移",
                   command=self._on_move_down).pack(side=tk.LEFT, padx=(0, 5))

        # 循环设置
        loop_frame = ttk.Frame(edit_frame)
        loop_frame.pack(fill=tk.X, pady=(5, 0))
        ttk.Label(loop_frame, text="循环次数:").pack(side=tk.LEFT)
        self._loop_var = tk.StringVar(value="1")
        ttk.Entry(loop_frame, textvariable=self._loop_var, width=6).pack(
            side=tk.LEFT, padx=5)

        # 曲线操作按钮
        curve_btn_frame = ttk.Frame(edit_frame)
        curve_btn_frame.pack(fill=tk.X, pady=(10, 0))
        ttk.Button(curve_btn_frame, text="保存曲线",
                   command=self._on_save_curve).pack(side=tk.LEFT, padx=(0, 5))
        ttk.Button(curve_btn_frame, text="加载曲线",
                   command=self._on_load_curve).pack(side=tk.LEFT)

        # --- 曲线预览 ---
        preview_frame = ttk.LabelFrame(top_frame, text="曲线预览", padding=10)
        preview_frame.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)

        self._curve_canvas = tk.Canvas(preview_frame, bg="white",
                                        height=250, highlightthickness=0)
        self._curve_canvas.pack(fill=tk.BOTH, expand=True)

        # 图例
        legend_frame = ttk.Frame(preview_frame)
        legend_frame.pack(fill=tk.X, pady=(5, 0))
        tk.Label(legend_frame, text="━━ 电压(V)", fg="#2196f3",
                 font=FONT_SMALL).pack(side=tk.LEFT, padx=10)
        tk.Label(legend_frame, text="--- 电流(A)", fg="#ff9800",
                 font=FONT_SMALL).pack(side=tk.LEFT, padx=10)

        # --- 执行控制 ---
        exec_frame = ttk.LabelFrame(tab, text="执行控制", padding=10)
        exec_frame.pack(fill=tk.X, padx=10, pady=5)

        self._curve_status_var = tk.StringVar(value="● 已就绪")
        ttk.Label(exec_frame, textvariable=self._curve_status_var,
                  font=FONT_BOLD).pack(side=tk.LEFT, padx=(0, 20))

        self._run_btn = ttk.Button(exec_frame, text="▶ 执行", width=10,
                                    command=self._on_run_curve)
        self._run_btn.pack(side=tk.LEFT, padx=(0, 5))

        self._pause_btn = ttk.Button(exec_frame, text="⏸ 暂停", width=10,
                                      command=self._on_pause_curve, state=tk.DISABLED)
        self._pause_btn.pack(side=tk.LEFT, padx=(0, 5))

        self._stop_btn = ttk.Button(exec_frame, text="■ 停止", width=10,
                                     command=self._on_stop_curve, state=tk.DISABLED)
        self._stop_btn.pack(side=tk.LEFT)

        self._curve_progress = ttk.Progressbar(exec_frame, length=200, mode="determinate")
        self._curve_progress.pack(side=tk.LEFT, padx=(20, 10))

        self._progress_var = tk.StringVar(value="0%")
        ttk.Label(exec_frame, textvariable=self._progress_var,
                  font=FONT_SMALL).pack(side=tk.LEFT)

        # --- 执行日志 ---
        exec_log_frame = ttk.LabelFrame(tab, text="执行日志", padding=5)
        exec_log_frame.pack(fill=tk.BOTH, expand=True, padx=10, pady=5)

        self._exec_log = tk.Text(exec_log_frame, font=FONT_MONO, wrap=tk.WORD,
                                  bg="#1e1e1e", fg="#d4d4d4", height=8)
        self._exec_log.pack(fill=tk.BOTH, expand=True)
        self._exec_log.tag_config("info", foreground="#4ec9b0")
        self._exec_log.tag_config("warn", foreground="#dcdcaa")
        self._exec_log.tag_config("error", foreground="#f44747")

        exec_scroll = ttk.Scrollbar(exec_log_frame, command=self._exec_log.yview)
        exec_scroll.pack(side=tk.RIGHT, fill=tk.Y)
        self._exec_log.config(yscrollcommand=exec_scroll.set)

    # =========================================================================
    # 连接操作
    # =========================================================================

    def _get_connection_kwargs(self) -> tuple:
        """从 UI 收集连接参数"""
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
        """连接按钮"""
        if self._connected:
            return
        mode, kwargs = self._get_connection_kwargs()
        try:
            self._log("正在连接...", "info")
            self._scpi = create_backend(mode, **kwargs)
            self._scpi.attach_logger(self._scpi_log_handler)
            self._scpi.connect()
            self._connected = True

            # 连接后识别仪器
            try:
                id_str = self._scpi.get_id()
                self._log(f"仪器: {id_str}", "info")
                self._conn_status_var.set(f"● 已连接 — {id_str[:50]}")
            except Exception:
                self._conn_status_var.set(f"● 已连接 ({mode})")

            self._connect_btn.config(state=tk.DISABLED)
            self._update_status_bar()
            self._start_monitoring()

        except Exception as e:
            self._log(f"连接失败: {e}", "error")
            messagebox.showerror("连接失败", str(e))

    def _on_disconnect(self):
        """断开按钮"""
        self._stop_monitoring()
        if self._scpi:
            try:
                self._scpi.disconnect()
            except Exception:
                pass
            self._scpi = None
        self._connected = False
        self._conn_status_var.set("● 未连接")
        self._connect_btn.config(state=tk.NORMAL)
        self._update_status_bar()
        self._log("已断开连接", "info")

    # =========================================================================
    # 配置操作
    # =========================================================================

    def _on_save_config(self):
        """保存当前配置"""
        try:
            conn = self._get_connection_config_from_ui()
            config_mgr.save_connection_config(conn)
            config_mgr.save_protection(
                v_limit_high=float(self._v_high_var.get()),
                v_limit_low=float(self._v_low_var.get()),
                i_limit_high=float(self._i_high_var.get()),
                i_limit_low=float(self._i_low_var.get()),
                ovp_level=float(self._ovp_var.get()),
                ocp_level=float(self._ocp_var.get()),
            )
            self._log("配置已保存", "info")
        except Exception as e:
            messagebox.showerror("保存失败", str(e))

    def _on_save_history(self):
        """保存到历史"""
        self._on_save_config()
        config_mgr.add_history()
        self._refresh_history_list()
        self._log("已保存到历史", "info")

    def _on_load_history(self, event=None):
        """从历史加载"""
        idx = self._history_cb.current()
        if idx >= 0:
            config_mgr.load_history(idx)
            self._load_config_to_ui()
            self._log(f"已加载历史配置 #{idx + 1}", "info")

    def _refresh_history_list(self):
        """刷新历史下拉列表"""
        history = config_mgr.get_history()
        self._history_cb['values'] = [
            f"#{i + 1} — {h.get('name', '')}" for i, h in enumerate(history)
        ]
        self._history_var.set("")

    def _get_connection_config_from_ui(self) -> ConnectionConfig:
        """从 UI 收集连接配置"""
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
        """将配置加载到 UI"""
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
        self._v_high_var.set(str(prot['v_limit_high']))
        self._v_low_var.set(str(prot['v_limit_low']))
        self._i_high_var.set(str(prot['i_limit_high']))
        self._i_low_var.set(str(prot['i_limit_low']))
        self._ovp_var.set(str(prot['ovp_level']))
        self._ocp_var.set(str(prot['ocp_level']))

        self._on_mode_changed()

    # =========================================================================
    # 实时控制操作
    # =========================================================================

    def _on_set_vi(self):
        """应用电压/电流设定"""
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
        """开启输出"""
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
        """关闭输出"""
        if not self._connected:
            return
        try:
            self._scpi.output_off()
            self._update_output_state()
            self._log("输出: OFF", "info")
        except Exception as e:
            self._log(f"关闭输出失败: {e}", "error")

    def _on_step_v(self, delta: float):
        """电压步进"""
        if not self._connected:
            return
        try:
            cur = float(self._set_v_var.get())
            new_v = max(0, cur + delta)
            self._set_v_var.set(f"{new_v:.1f}")
            self._on_set_vi()
        except Exception as e:
            self._log(f"步进失败: {e}", "error")

    def _on_preset(self, index: int):
        """加载预设值"""
        presets = config_mgr.get_presets()
        if 0 <= index < len(presets):
            p = presets[index]
            self._set_v_var.set(str(p['voltage']))
            self._set_i_var.set(str(p['current']))
            self._on_set_vi()

    def _on_apply_slew(self):
        """应用斜率设置"""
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

    # =========================================================================
    # 监控
    # =========================================================================

    def _start_monitoring(self):
        """开始自动刷新"""
        if self._auto_refresh_var.get():
            self._monitoring = True
            self._schedule_monitor()

    def _stop_monitoring(self):
        """停止自动刷新"""
        self._monitoring = False
        if self._monitor_job_id:
            self.root.after_cancel(self._monitor_job_id)
            self._monitor_job_id = None

    def _schedule_monitor(self):
        """调度下一次刷新"""
        if not self._monitoring:
            return
        self._do_monitor_refresh()
        self._monitor_job_id = self.root.after(self._monitor_interval_ms,
                                                self._schedule_monitor)

    def _do_monitor_refresh(self):
        """执行一次测量刷新"""
        if not self._connected:
            return
        try:
            v = self._scpi.fetch_voltage()
            i = self._scpi.fetch_current()
            p = self._scpi.fetch_power()
            self._meas_v_var.set(f"{v:.3f} V")
            self._meas_i_var.set(f"{i:.3f} A")
            self._meas_p_var.set(f"{p:.1f} W")

            # 状态
            try:
                status_str = self._scpi.fetch_status()
                parts = status_str.split(',')
                if len(parts) >= 3:
                    prot_bits = int(parts[0].strip())
                    output_state = parts[1].strip()
                    mode = parts[2].strip()

                    self._output_state_var.set(f"输出: {'ON' if output_state == '1' else 'OFF'}")
                    mode_map = {'CV': 'CV (恒压)', 'CC': 'CC (恒流)', 'CP': 'CP (恒功率)'}
                    self._meas_mode_var.set(mode_map.get(mode, mode))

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

        except Exception as e:
            self._meas_v_var.set("-- V")
            self._meas_i_var.set("-- A")
            self._meas_p_var.set("-- W")

    def _on_manual_refresh(self):
        """手动刷新"""
        self._do_monitor_refresh()

    def _on_auto_refresh_toggle(self):
        """自动刷新开关"""
        if self._auto_refresh_var.get():
            self._start_monitoring()
        else:
            self._stop_monitoring()

    def _on_interval_changed(self, event=None):
        """刷新间隔变更"""
        try:
            self._monitor_interval_ms = int(float(self._refresh_interval_var.get()) * 1000)
        except ValueError:
            self._monitor_interval_ms = 1000

    def _update_output_state(self):
        """更新输出状态显示"""
        if not self._connected:
            return
        try:
            state = self._scpi.get_output_state()
            self._output_state_var.set(f"输出: {'ON' if state in ('1', 'ON') else 'OFF'}")
            self._update_status_bar()
        except Exception:
            pass

    def _update_status_bar(self):
        """更新状态栏"""
        if self._connected and self._scpi:
            mode = self._conn_mode_var.get()
            mode_names = {'serial': 'COM口', 'telnet': 'Telnet', 'usb': 'USB', 'ethernet': 'LXI'}
            name = mode_names.get(mode, mode)
            self._status_var.set(f"已连接 | {name}")
        else:
            self._status_var.set("未连接")

        try:
            state = self._scpi.get_output_state()
            self._status_output_var.set(f"输出: {'ON' if state in ('1', 'ON') else 'OFF'}")
        except Exception:
            self._status_output_var.set("输出: --")

    # =========================================================================
    # 曲线操作
    # =========================================================================

    def _get_curve_segments(self) -> list:
        """从 Treeview 读取当前曲线段"""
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
        """添加曲线段"""
        dialog = tk.Toplevel(self.root)
        dialog.title("添加曲线段")
        dialog.geometry("300x220")
        dialog.transient(self.root)
        dialog.grab_set()

        frame = ttk.Frame(dialog, padding=15)
        frame.pack(fill=tk.BOTH, expand=True)

        ttk.Label(frame, text="类型:").grid(row=0, column=0, sticky=tk.W)
        type_var = tk.StringVar(value="soak")
        ttk.Combobox(frame, textvariable=type_var, values=["soak", "ramp"],
                     state="readonly", width=10).grid(row=0, column=1, padx=5, pady=3)

        ttk.Label(frame, text="电压 (V):").grid(row=1, column=0, sticky=tk.W)
        v_var = tk.StringVar(value="48.0")
        ttk.Entry(frame, textvariable=v_var, width=12).grid(row=1, column=1, padx=5, pady=3)

        ttk.Label(frame, text="电流 (A):").grid(row=2, column=0, sticky=tk.W)
        i_var = tk.StringVar(value="20.0")
        ttk.Entry(frame, textvariable=i_var, width=12).grid(row=2, column=1, padx=5, pady=3)

        ttk.Label(frame, text="时间 (s):").grid(row=3, column=0, sticky=tk.W)
        t_var = tk.StringVar(value="5.0")
        ttk.Entry(frame, textvariable=t_var, width=12).grid(row=3, column=1, padx=5, pady=3)

        def do_add():
            try:
                seg_type = type_var.get()
                v = float(v_var.get())
                i = float(i_var.get())
                t = float(t_var.get())
                idx = len(self._seg_tree.get_children()) + 1
                type_label = "恒值" if seg_type == "soak" else "斜坡"
                self._seg_tree.insert("", tk.END, values=(idx, type_label, v, i, t))
                self._redraw_curve_preview()
                dialog.destroy()
            except ValueError:
                messagebox.showerror("输入错误", "请输入有效数值")

        ttk.Button(frame, text="确定", command=do_add).grid(
            row=4, column=0, columnspan=2, pady=(15, 0))

    def _on_delete_segment(self):
        """删除选中段"""
        sel = self._seg_tree.selection()
        if sel:
            self._seg_tree.delete(sel[0])
            self._renumber_segments()
            self._redraw_curve_preview()

    def _on_move_up(self):
        """上移选中段"""
        sel = self._seg_tree.selection()
        if sel:
            idx = self._seg_tree.index(sel[0])
            if idx > 0:
                self._seg_tree.move(sel[0], "", idx - 1)
                self._renumber_segments()
                self._redraw_curve_preview()

    def _on_move_down(self):
        """下移选中段"""
        sel = self._seg_tree.selection()
        if sel:
            idx = self._seg_tree.index(sel[0])
            if idx < len(self._seg_tree.get_children()) - 1:
                self._seg_tree.move(sel[0], "", idx + 1)
                self._renumber_segments()
                self._redraw_curve_preview()

    def _renumber_segments(self):
        """重新编号"""
        for i, item in enumerate(self._seg_tree.get_children()):
            vals = list(self._seg_tree.item(item, "values"))
            vals[0] = i + 1
            self._seg_tree.item(item, values=vals)

    def _on_template_select(self, event=None):
        """模板选择"""
        tpl_name = self._curve_tpl_var.get()
        if tpl_name == "无":
            return

        # 清空现有段
        for item in self._seg_tree.get_children():
            self._seg_tree.delete(item)

        # 内置模板
        templates = {
            "启动曲线": [
                ("斜坡", 0.0, 5.0, 1.0),
                ("恒值", 48.0, 20.0, 60.0),
            ],
            "电压步进": [
                ("恒值", 12.0, 10.0, 10.0),
                ("恒值", 24.0, 10.0, 10.0),
                ("恒值", 36.0, 10.0, 10.0),
                ("恒值", 48.0, 10.0, 10.0),
            ],
            "电压循环": [
                ("恒值", 48.0, 20.0, 30.0),
                ("斜坡", 24.0, 20.0, 5.0),
                ("恒值", 24.0, 20.0, 30.0),
                ("斜坡", 48.0, 20.0, 5.0),
            ],
            "电流限制测试": [
                ("恒值", 48.0, 5.0, 30.0),
                ("恒值", 48.0, 10.0, 30.0),
                ("恒值", 48.0, 20.0, 30.0),
            ],
            "脉冲测试": [
                ("恒值", 48.0, 20.0, 1.0),
                ("恒值", 0.0, 20.0, 1.0),
                ("恒值", 48.0, 20.0, 1.0),
                ("恒值", 0.0, 20.0, 1.0),
            ],
        }

        segs = templates.get(tpl_name, [])
        for i, (stype, v, a, t) in enumerate(segs):
            self._seg_tree.insert("", tk.END, values=(i + 1, stype, v, a, t))

        self._redraw_curve_preview()

    def _on_save_curve(self):
        """保存曲线到文件"""
        segs = self._get_curve_segments()
        if not segs:
            messagebox.showwarning("无数据", "请先添加曲线段")
            return

        curve_data = {
            "name": self._curve_name_var.get(),
            "loop_count": int(self._loop_var.get() or 1),
            "segments": segs,
        }

        data_dir = get_data_dir()
        curves_dir = os.path.join(data_dir, "curves")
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
        """加载曲线文件"""
        data_dir = get_data_dir()
        curves_dir = os.path.join(data_dir, "curves")

        from tkinter import filedialog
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

        # 加载到 UI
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
        """重绘曲线预览"""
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

        # 计算时间范围
        total_time = sum(s['duration'] for s in segs)
        if total_time <= 0:
            return

        # 计算电压/电流范围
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

        # 画坐标轴
        canvas.create_line(margin_l, margin_t + ph, margin_l + pw, margin_t + ph,
                           fill="#ccc")  # X 轴
        canvas.create_line(margin_l, margin_t, margin_l, margin_t + ph,
                           fill="#ccc")  # Y 轴

        # 画电压曲线（蓝色实线）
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
            canvas.create_line(*points_v, fill="#2196f3", width=2, smooth=False)

        # 画电流曲线（橙色虚线）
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

        # 画段号标记
        accum_t = 0
        for i, s in enumerate(segs):
            x = to_x(accum_t + s['duration'] / 2)
            canvas.create_oval(x - 10, margin_t + 5, x + 10, margin_t + 25,
                               fill="#4caf50", outline="")
            canvas.create_text(x, margin_t + 15, text=str(i + 1),
                               fill="white", font=("", 8, "bold"))
            accum_t += s['duration']

    # =========================================================================
    # 曲线执行
    # =========================================================================

    def _on_run_curve(self):
        """执行曲线"""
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
        self._curve_pause_event.set()  # 初始不暂停

        self._run_btn.config(state=tk.DISABLED)
        self._pause_btn.config(state=tk.NORMAL)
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
        """暂停/恢复"""
        if self._curve_pause_event.is_set():
            self._curve_pause_event.clear()
            self._pause_btn.config(text="▶ 继续")
            self._curve_status_var.set("⏸ 已暂停")
            self._exec_log_insert("执行已暂停", "warn")
        else:
            self._curve_pause_event.set()
            self._pause_btn.config(text="⏸ 暂停")
            self._curve_status_var.set("● 执行中")
            self._exec_log_insert("执行已恢复", "info")

    def _on_stop_curve(self):
        """停止曲线"""
        if self._curve_stop_event:
            self._curve_stop_event.set()
        if self._curve_pause_event:
            self._curve_pause_event.set()  # 解除暂停以便退出
        self._exec_log_insert("用户停止", "warn")

    def _curve_execute_thread(self, segs: list, loop_count: int):
        """曲线执行线程（后台）"""
        total_segs = len(segs) * loop_count
        completed = 0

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

                    # 设定 V/I
                    self._scpi.set_voltage(v)
                    self._scpi.set_current(i)
                    self._scpi.output_on()

                    # 分段等待（safe_sleep 模式）
                    start_t = time.time()
                    while time.time() - start_t < dur:
                        if self._curve_stop_event.is_set():
                            break
                        if not self._curve_pause_event.is_set():
                            start_t = time.time()  # 暂停期间重置计时
                            time.sleep(0.1)
                            continue

                        # 读取测量值
                        try:
                            meas_v = self._scpi.fetch_voltage()
                            meas_i = self._scpi.fetch_current()
                            meas_p = self._scpi.fetch_power()
                            self._exec_log_insert(
                                f"  V={meas_v:.3f} I={meas_i:.3f} P={meas_p:.1f}", "info"
                            )
                        except Exception:
                            pass

                        time.sleep(0.5)
                        completed += 1

                    completed += (dur - (time.time() - start_t)) / dur * 1  # 修正
                    progress = min(1.0, completed / max(total_segs * 1, 1))
                    self._update_curve_progress(progress)

            # 完成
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
        """曲线执行完成（主线程回调）"""
        self._run_btn.config(state=tk.NORMAL)
        self._pause_btn.config(state=tk.DISABLED, text="⏸ 暂停")
        self._stop_btn.config(state=tk.DISABLED)

    def _update_curve_progress(self, progress: float):
        """更新进度（线程安全）"""
        def _update():
            self._curve_progress['value'] = progress * 100
            self._progress_var.set(f"{int(progress * 100)}%")
        self.root.after(0, _update)

    def _exec_log_insert(self, msg: str, tag: str = "info"):
        """执行日志插入"""
        ts = datetime.now().strftime("%H:%M:%S")
        self._log_queue.put(("exec", f"[{ts}] {msg}\n", tag))

    # =========================================================================
    # 日志
    # =========================================================================

    def _scpi_log_handler(self, msg: str):
        """SCPI 通信日志回调（来自通信线程）"""
        ts = datetime.now().strftime("%H:%M:%S")
        if msg.startswith("[SEND]"):
            self._log_queue.put(("comm", f"[{ts} {msg}\n", "send"))
        elif msg.startswith("[RECV]"):
            self._log_queue.put(("comm", f"[{ts} {msg}\n", "recv"))
        elif msg.startswith("[ERROR]"):
            self._log_queue.put(("comm", f"[{ts} {msg}\n", "error"))
        elif msg.startswith("[BANNER]"):
            self._log_queue.put(("comm", f"[{ts} {msg}\n", "info"))

    def _log(self, msg: str, tag: str = "info"):
        """主线程日志"""
        ts = datetime.now().strftime("%H:%M:%S")
        self._log_queue.put(("comm", f"[{ts}] {msg}\n", tag))

    def _process_log_queue(self):
        """定时处理日志队列"""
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
        """窗口关闭"""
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
        """启动主循环"""
        self.root.mainloop()


# =============================================================================
# 入口
# =============================================================================

def main():
    app = DCSourceApp()
    app.run()


if __name__ == '__main__':
    main()
