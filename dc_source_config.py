"""
DC 电源配置持久化模块
- JSON 文件存储，原子写入（tmp + os.replace）
- 历史配置管理（最多 10 条）
- 电压/电流预设值管理
- AutoConfigMixin 自动序列化 dataclass
"""

import json
import os
import threading
from dataclasses import dataclass, field, fields
from typing import Any, Optional


# =============================================================================
# AutoConfigMixin — 自动序列化（复用 AutoTest01 模式）
# =============================================================================

class AutoConfigMixin:
    """基于 dataclass fields 自动生成 to_dict / from_dict"""

    def to_dict(self) -> dict:
        result = {}
        for f in fields(self):
            value = getattr(self, f.name)
            if f.type in (int, 'int', Optional[int]):
                result[f.name] = str(value) if value is not None else ''
            elif f.type in (float, 'float', Optional[float]):
                result[f.name] = str(value) if value is not None else ''
            else:
                result[f.name] = value
        return result

    @classmethod
    def from_dict(cls, d: dict) -> 'AutoConfigMixin':
        kwargs = {}
        for f in fields(cls):
            val = d.get(f.name, f.default if f.default is not field(default_factory=...).default else '')
            if f.type in (int, 'int', Optional[int]):
                kwargs[f.name] = _int_or(val, 0)
            elif f.type in (float, 'float', Optional[float]):
                kwargs[f.name] = _float_or(val, 0.0)
            else:
                kwargs[f.name] = val
        return cls(**kwargs)


def _int_or(val, default=0):
    """安全转 int"""
    if isinstance(val, int):
        return val
    if isinstance(val, str):
        val = val.strip()
        if not val:
            return default
        try:
            return int(val)
        except (ValueError, TypeError):
            return default
    return default


def _float_or(val, default=0.0):
    """安全转 float"""
    if isinstance(val, (int, float)):
        return float(val)
    if isinstance(val, str):
        val = val.strip()
        if not val:
            return default
        try:
            return float(val)
        except (ValueError, TypeError):
            return default
    return default


# =============================================================================
# 配置数据模型
# =============================================================================

@dataclass
class ConnectionConfig(AutoConfigMixin):
    """连接配置"""
    mode: str = 'serial'        # "serial" | "telnet" | "usb" | "ethernet"

    # ① COM 口
    com_port: str = 'COM11'
    baud_rate: int = 9600
    data_bits: int = 8
    parity: str = 'None'
    stop_bits: int = 1

    # ② Telnet 串口服务器
    telnet_host: str = '192.168.3.100'
    telnet_port: int = 10001

    # ③ USB
    visa_resource: str = ''  # 空则自动发现

    # ④ Ethernet / LXI
    eth_host: str = '192.168.1.100'
    eth_port: int = 2101

    # 通用
    timeout: int = 5


@dataclass
class AppConfig:
    """应用配置"""
    connection: ConnectionConfig = field(default_factory=ConnectionConfig)

    # 保护设置
    v_limit_high: float = 100.0
    v_limit_low: float = 0.0
    i_limit_high: float = 50.0
    i_limit_low: float = 0.0
    ovp_level: float = 110.0
    ocp_level: float = 52.5

    # 预设值列表 [{"name": "48V/20A", "voltage": 48.0, "current": 20.0}, ...]
    presets: list = field(default_factory=lambda: [
        {"name": "3.3V/5A", "voltage": 3.3, "current": 5.0},
        {"name": "5V/10A", "voltage": 5.0, "current": 10.0},
        {"name": "12V/10A", "voltage": 12.0, "current": 10.0},
        {"name": "24V/10A", "voltage": 24.0, "current": 10.0},
        {"name": "48V/20A", "voltage": 48.0, "current": 20.0},
    ])

    # 历史配置（最近 10 条）
    history: list = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            'connection': self.connection.to_dict(),
            'v_limit_high': self.v_limit_high,
            'v_limit_low': self.v_limit_low,
            'i_limit_high': self.i_limit_high,
            'i_limit_low': self.i_limit_low,
            'ovp_level': self.ovp_level,
            'ocp_level': self.ocp_level,
            'presets': self.presets,
            'history': self.history,
        }

    @classmethod
    def from_dict(cls, d: dict) -> 'AppConfig':
        conn = ConnectionConfig.from_dict(d.get('connection', {}))
        return cls(
            connection=conn,
            v_limit_high=d.get('v_limit_high', 100.0),
            v_limit_low=d.get('v_limit_low', 0.0),
            i_limit_high=d.get('i_limit_high', 50.0),
            i_limit_low=d.get('i_limit_low', 0.0),
            ovp_level=d.get('ovp_level', 110.0),
            ocp_level=d.get('ocp_level', 52.5),
            presets=d.get('presets', []),
            history=d.get('history', []),
        )


# =============================================================================
# 配置管理器（单例）
# =============================================================================

class ConfigManager:
    """DC 电源配置管理器"""

    def __init__(self, filepath: str = None):
        if filepath is None:
            filepath = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                    'dc_source_config.json')
        self._filepath = filepath
        self._lock = threading.RLock()
        self.config = AppConfig()
        self._load()

    # ---- 持久化 ----

    def _load(self):
        """从 JSON 文件加载配置"""
        with self._lock:
            if not os.path.exists(self._filepath):
                return
            try:
                with open(self._filepath, 'r', encoding='utf-8') as f:
                    data = json.load(f)
                self.config = AppConfig.from_dict(data)
            except Exception:
                # JSON 损坏时保留默认配置
                pass

    def save(self):
        """保存配置（原子写入）"""
        with self._lock:
            data = self.config.to_dict()
            tmp_path = self._filepath + '.tmp'
            try:
                with open(tmp_path, 'w', encoding='utf-8') as f:
                    json.dump(data, f, ensure_ascii=False, indent=2)
                os.replace(tmp_path, self._filepath)
            except Exception as e:
                raise IOError(f"保存配置失败: {e}")

    # ---- 连接配置 ----

    def get_connection_config(self) -> ConnectionConfig:
        return self.config.connection

    def save_connection_config(self, conn: ConnectionConfig):
        self.config.connection = conn
        self.save()

    # ---- 保护设置 ----

    def get_protection(self) -> dict:
        c = self.config
        return {
            'v_limit_high': c.v_limit_high,
            'v_limit_low': c.v_limit_low,
            'i_limit_high': c.i_limit_high,
            'i_limit_low': c.i_limit_low,
            'ovp_level': c.ovp_level,
            'ocp_level': c.ocp_level,
        }

    def save_protection(self, **kwargs):
        for key, val in kwargs.items():
            if hasattr(self.config, key):
                setattr(self.config, key, val)
        self.save()

    # ---- 预设值 ----

    def get_presets(self) -> list:
        return self.config.presets

    def add_preset(self, name: str, voltage: float, current: float):
        self.config.presets.append({
            "name": name, "voltage": voltage, "current": current
        })
        self.save()

    def remove_preset(self, index: int):
        if 0 <= index < len(self.config.presets):
            self.config.presets.pop(index)
            self.save()

    # ---- 历史配置 ----

    def add_history(self, name: str = ''):
        """将当前配置保存到历史记录"""
        with self._lock:
            item = {
                'name': name or f"配置_{len(self.config.history) + 1}",
                'connection': self.config.connection.to_dict(),
                'protection': {
                    'v_limit_high': self.config.v_limit_high,
                    'v_limit_low': self.config.v_limit_low,
                    'i_limit_high': self.config.i_limit_high,
                    'i_limit_low': self.config.i_limit_low,
                    'ovp_level': self.config.ovp_level,
                    'ocp_level': self.config.ocp_level,
                },
            }
            self.config.history.insert(0, item)
            # 最多保留 10 条
            if len(self.config.history) > 10:
                self.config.history = self.config.history[:10]
            self.save()

    def load_history(self, index: int):
        """从历史记录加载配置"""
        if 0 <= index < len(self.config.history):
            item = self.config.history[index]
            self.config.connection = ConnectionConfig.from_dict(item['connection'])
            prot = item.get('protection', {})
            for key, val in prot.items():
                if hasattr(self.config, key):
                    setattr(self.config, key, val)
            self.save()

    def get_history(self) -> list:
        return self.config.history

    def delete_history(self, index: int):
        if 0 <= index < len(self.config.history):
            self.config.history.pop(index)
            self.save()


# 全局单例
config_mgr = ConfigManager()
