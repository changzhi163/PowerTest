"""
DC 电源 SCPI 通信抽象层
支持 4 种连接后端：
  ① SerialBackend   — RS-232 COM 口直连 (pyserial)
  ② TelnetBackend   — 串口服务器 Telnet (raw socket)
  ③ USBTMCBackend   — USB 直连 (pyvisa + pyvisa-py)
  ④ EthernetBackend — 以太网 LXI 直连 (raw socket, TCP 2101)

所有后端实现统一的 DCSourceSCPI 抽象接口，
上层调用方无需关心物理连接方式。
"""

import socket
import threading
import time
from abc import ABC, abstractmethod
from typing import Optional


# =============================================================================
# 抽象基类
# =============================================================================

class DCSourceSCPI(ABC):
    """DC 电源 SCPI 通信抽象基类"""

    def __init__(self, timeout: float = 5.0):
        self._timeout = timeout
        self._lock = threading.Lock()
        self._logger = None  # 可选日志回调

    # ---- 抽象方法（子类必须实现） ----

    @abstractmethod
    def connect(self) -> bool:
        """建立连接，成功返回 True"""
        ...

    @abstractmethod
    def disconnect(self):
        """断开连接并释放资源（幂等）"""
        ...

    @abstractmethod
    def is_connected(self) -> bool:
        """查询是否已连接"""
        ...

    @abstractmethod
    def _raw_write(self, data: bytes):
        """底层写入"""
        ...

    @abstractmethod
    def _raw_read_until(self, delimiter: bytes = b'\n') -> bytes:
        """底层读取，直到分隔符或超时"""
        ...

    # ---- 公共方法 ----

    def attach_logger(self, logger):
        """挂载日志回调: logger(cmd_send=msg, cmd_recv=msg)"""
        self._logger = logger

    def _write(self, command: str):
        """发送 SCPI 命令并自动检查错误队列"""
        with self._lock:
            self._raw_write((command + '\n').encode())
            if self._logger:
                self._logger(f"[SEND] {command}")
            self._check_error()

    def _query(self, command: str) -> str:
        """发送查询命令并返回结果"""
        with self._lock:
            self._raw_write((command + '\n').encode())
            if self._logger:
                self._logger(f"[SEND] {command}")
            result_bytes = self._raw_read_until(b'\n')
            result = result_bytes.decode().strip()
            if self._logger:
                self._logger(f"[RECV] {result}")
            self._check_error()
            return result

    def _check_error(self):
        """排空 SCPI 错误队列（循环直到 '0,' 或队列空）"""
        try:
            for _ in range(10):
                self._raw_write(b'SYSTem:ERRor?\n')
                err_bytes = self._raw_read_until(b'\n')
                err = err_bytes.decode().strip()
                if not err or err.startswith('0,') or err.startswith('+0,'):
                    break
                if self._logger:
                    self._logger(f"[ERROR] SCPI: {err}")
        except Exception:
            pass  # 部分设备可能不支持 SYST:ERR?

    # ---- 便捷 SCPI 命令方法 ----

    def get_id(self) -> str:
        """*IDN? — 获取仪器识别信息"""
        return self._query('*IDN?')

    def reset(self):
        """*RST — 复位"""
        self._write('*RST')
        time.sleep(3)

    def clear_status(self):
        """*CLS — 清除状态寄存器"""
        self._write('*CLS')

    def set_remote(self):
        """SYST:REM — 进入远程模式"""
        self._write('SYSTem:REMote')

    def set_local(self):
        """SYST:LOC — 回到本地模式"""
        self._write('SYSTem:LOCal')

    # -- 设定值 --

    def set_voltage(self, voltage: float):
        """SOUR:VOLT <v> — 设定输出电压"""
        self._write(f'SOURce:VOLTage {voltage}')

    def set_current(self, current: float):
        """SOUR:CURR <i> — 设定输出电流"""
        self._write(f'SOURce:CURRent {current}')

    def get_voltage_setting(self) -> float:
        """SOUR:VOLT? — 查询电压设定值"""
        return float(self._query('SOURce:VOLTage?'))

    def get_current_setting(self) -> float:
        """SOUR:CURR? — 查询电流设定值"""
        return float(self._query('SOURce:CURRent?'))

    # -- 输出控制 --

    def output_on(self):
        """OUTP ON — 开启输出"""
        self._write('OUTPut ON')

    def output_off(self):
        """OUTP OFF — 关闭输出"""
        self._write('OUTPut OFF')

    def get_output_state(self) -> str:
        """OUTP? — 查询输出状态"""
        resp = self._query('OUTPut?')
        return resp.strip()

    # -- 测量读取 --

    def measure_voltage(self) -> float:
        """MEAS:VOLT? — 精确测量电压（~70ms）"""
        return float(self._query('MEASure:VOLTage?'))

    def measure_current(self) -> float:
        """MEAS:CURR? — 精确测量电流（~70ms）"""
        return float(self._query('MEASure:CURRent?'))

    def measure_power(self) -> float:
        """MEAS:POW? — 精确测量功率（~70ms）"""
        return float(self._query('MEASure:POWer?'))

    def fetch_voltage(self) -> float:
        """FETC:VOLT? — 快速读取电压（~10ms）"""
        return float(self._query('FETCh:VOLTage?'))

    def fetch_current(self) -> float:
        """FETC:CURR? — 快速读取电流（~10ms）"""
        return float(self._query('FETCh:CURRent?'))

    def fetch_power(self) -> float:
        """FETC:POW? — 快速读取功率（~10ms）"""
        return float(self._query('FETCh:POWer?'))

    def fetch_status(self) -> str:
        """FETC:STAT? — 读取状态字"""
        return self._query('FETCh:STATus?')

    # -- 斜率 --

    def set_voltage_slew(self, rate: float):
        """SOUR:VOLT:SLEW <rate> — 电压变化率 (V/ms)"""
        self._write(f'SOURce:VOLTage:SLEW {rate}')

    def set_current_slew(self, rate: float):
        """SOUR:CURR:SLEW <rate> — 电流变化率 (A/ms)"""
        self._write(f'SOURce:CURRent:SLEW {rate}')

    # -- 限值与保护 --

    def set_voltage_limit_high(self, v: float):
        """SOUR:VOLT:LIMIT:HIGH — 电压上限"""
        self._write(f'SOURce:VOLTage:LIMit:HIGH {v}')

    def set_voltage_limit_low(self, v: float):
        """SOUR:VOLT:LIMIT:LOW — 电压下限"""
        self._write(f'SOURce:VOLTage:LIMit:LOW {v}')

    def set_current_limit_high(self, a: float):
        """SOUR:CURR:LIMIT:HIGH — 电流上限"""
        self._write(f'SOURce:CURRent:LIMit:HIGH {a}')

    def set_current_limit_low(self, a: float):
        """SOUR:CURR:LIMIT:LOW — 电流下限"""
        self._write(f'SOURce:CURRent:LIMit:LOW {a}')

    def set_ovp(self, v: float):
        """SOUR:VOLT:PROT:HIGH — 过压保护"""
        self._write(f'SOURce:VOLTage:PROTect:HIGH {v}')

    def set_ocp(self, a: float):
        """SOUR:CURR:PROT:HIGH — 过流保护"""
        self._write(f'SOURce:CURRent:PROTect:HIGH {a}')

    def clear_protection(self):
        """OUTP:PROT:CLE — 清除保护锁定"""
        self._write('OUTPut:PROTection:CLEar')

    # -- 配置 --

    def configure_output(self, state: str):
        """CONF:OUTP ON/OFF — 配置上电输出状态"""
        self._write(f'CONFigure:OUTPut {state}')

    def configure_remote(self, state: str):
        """CONF:REM ON/OFF — 远程控制使能"""
        self._write(f'CONFigure:REMote {state}')

    # -- 序列编程（供电曲线用） --

    def prog_mode_list(self):
        """PROG:MODE LIST — 设为列表模式"""
        self._write('PROGram:MODE LIST')

    def prog_select(self, n: int):
        """PROG:SEL <n> — 选择程序（1-10）"""
        self._write(f'PROGram:SELected {n}')

    def prog_clear(self):
        """PROG:CLEAR — 清除所有序列"""
        self._write('PROGram:CLEAR')

    def prog_seq_select(self, n: int):
        """PROG:SEQ:SEL <n> — 选择序列号"""
        self._write(f'PROGram:SEQuence:SELected {n}')

    def prog_seq_set(self, seg_type: int, voltage: float, v_slew: float,
                     current: float, i_slew: float, ttl: int, time_sec: float):
        """PROG:SEQ <type>,<V>,<Vslew>,<I>,<Islew>,<TTL>,<Time> — 单命令设序列"""
        self._write(f'PROGram:SEQuence {seg_type},{voltage},{v_slew},{current},{i_slew},{ttl},{time_sec}')

    def prog_add(self):
        """PROG:ADD — 添加序列到程序"""
        self._write('PROGram:ADD')

    def prog_set_count(self, n: int):
        """PROG:COUNT <n> — 运行次数"""
        self._write(f'PROGram:COUNT {n}')

    def prog_set_link(self, n: int):
        """PROG:LINK <n> — 链接目标程序（0=停止）"""
        self._write(f'PROGram:LINK {n}')

    def prog_run(self, on: bool = True):
        """PROG:RUN ON/OFF — 启动/停止序列"""
        self._write(f'PROGram:RUN {"ON" if on else "OFF"}')

    def abort(self):
        """ABORt — 中止并关闭输出"""
        self._write('ABORt')


# =============================================================================
# ① RS-232 COM 口后端（pyserial）
# =============================================================================

class SerialBackend(DCSourceSCPI):
    """COM 口直连 RS-232"""

    def __init__(self, port: str = 'COM11', baud_rate: int = 9600,
                 data_bits: int = 8, parity: str = 'None',
                 stop_bits: int = 1, timeout: float = 5.0):
        super().__init__(timeout)
        self.port = port
        self.baud_rate = baud_rate
        self.data_bits = data_bits
        self.parity = parity
        self.stop_bits = stop_bits
        self._ser = None

    def connect(self) -> bool:
        if self._ser is not None:
            return True
        try:
            import serial
        except ImportError:
            raise ImportError("请安装 pyserial: pip install pyserial")

        parity_map = {'None': serial.PARITY_NONE, 'Even': serial.PARITY_EVEN,
                      'Odd': serial.PARITY_ODD}
        try:
            self._ser = serial.Serial(
                port=self.port,
                baudrate=self.baud_rate,
                bytesize=self.data_bits,
                parity=parity_map.get(self.parity, serial.PARITY_NONE),
                stopbits=self.stop_bits,
                timeout=self._timeout,
            )
            return True
        except Exception as e:
            self._ser = None
            raise ConnectionError(f"COM 口连接失败 ({self.port}): {e}")

    def disconnect(self):
        if self._ser:
            try:
                self._ser.close()
            except Exception:
                pass
            self._ser = None

    def is_connected(self) -> bool:
        return self._ser is not None and self._ser.is_open

    def _raw_write(self, data: bytes):
        if self._ser is None:
            raise RuntimeError("COM 口未连接")
        self._ser.write(data)

    def _raw_read_until(self, delimiter: bytes = b'\n') -> bytes:
        if self._ser is None:
            raise RuntimeError("COM 口未连接")
        result = bytearray()
        deadline = time.time() + self._timeout
        while time.time() < deadline:
            ch = self._ser.read(1)
            if ch:
                result.extend(ch)
                if ch == delimiter:
                    break
        return bytes(result)


# =============================================================================
# ②③ Socket 基类 — Telnet + Ethernet 共用
# =============================================================================

class _SocketTransport(DCSourceSCPI):
    """基于 raw socket 的传输基类（Telnet 和 Ethernet 共用）"""

    def __init__(self, host: str, port: int, timeout: float = 5.0):
        super().__init__(timeout)
        self.host = host
        self.port = port
        self._sock: Optional[socket.socket] = None
        self._recv_buffer = b''

    def connect(self) -> bool:
        if self._sock is not None:
            return True
        try:
            self._sock = socket.create_connection(
                (self.host, self.port), timeout=self._timeout
            )
            self._sock.settimeout(self._timeout)
            self._on_connected()
            return True
        except Exception as e:
            self._sock = None
            raise ConnectionError(f"Socket 连接失败 ({self.host}:{self.port}): {e}")

    def _on_connected(self):
        """连接成功后的钩子（子类可覆盖，如读取 banner）"""
        pass

    def disconnect(self):
        if self._sock:
            try:
                self._sock.close()
            except Exception:
                pass
            self._sock = None
        self._recv_buffer = b''

    def is_connected(self) -> bool:
        return self._sock is not None

    def _raw_write(self, data: bytes):
        if self._sock is None:
            raise RuntimeError("Socket 未连接")
        self._sock.sendall(data)

    def _raw_read_until(self, delimiter: bytes = b'\n') -> bytes:
        if self._sock is None:
            raise RuntimeError("Socket 未连接")
        deadline = time.time() + self._timeout
        while time.time() < deadline:
            # 先检查缓冲区
            if delimiter in self._recv_buffer:
                idx = self._recv_buffer.index(delimiter)
                line = self._recv_buffer[:idx + len(delimiter)]
                self._recv_buffer = self._recv_buffer[idx + len(delimiter):]
                return line
            # 从 socket 读取
            try:
                remain = deadline - time.time()
                if remain <= 0:
                    break
                self._sock.settimeout(max(0.1, remain))
                chunk = self._sock.recv(4096)
                if not chunk:
                    break
                self._recv_buffer += chunk
            except socket.timeout:
                continue
        # 超时返回缓冲区全部内容
        result = self._recv_buffer
        self._recv_buffer = b''
        return result


# =============================================================================
# ② Telnet 串口服务器后端
# =============================================================================

class TelnetBackend(_SocketTransport):
    """串口服务器 Telnet 连接"""

    def __init__(self, host: str = '192.168.3.100', port: int = 10001,
                 timeout: float = 5.0):
        super().__init__(host, port, timeout)

    def _on_connected(self):
        """连接后等待串口服务器 banner（如有）"""
        try:
            # 短暂等待可能存在的 banner
            self._sock.settimeout(0.5)
            chunk = self._sock.recv(1024)
            if chunk and self._logger:
                self._logger(f"[BANNER] {chunk.decode(errors='replace').strip()}")
        except (socket.timeout, OSError):
            pass
        finally:
            if self._sock:
                self._sock.settimeout(self._timeout)


# =============================================================================
# ③ USB (USBTMC) 后端（pyvisa）
# =============================================================================

class USBTMCBackend(DCSourceSCPI):
    """USB 直连 (USBTMC/USB488)"""

    def __init__(self, resource_name: str = '', timeout: float = 5.0):
        super().__init__(timeout)
        self.resource_name = resource_name  # 空则自动发现
        self._rm = None
        self._instr = None

    def connect(self) -> bool:
        if self._instr is not None:
            return True
        try:
            import pyvisa
        except ImportError:
            raise ImportError("请安装 pyvisa + pyvisa-py: pip install pyvisa pyvisa-py")

        try:
            self._rm = pyvisa.ResourceManager('@py')
        except Exception:
            self._rm = pyvisa.ResourceManager()

        if self.resource_name:
            # 使用用户指定的资源名
            target = self.resource_name
        else:
            # 自动搜索 USB 设备
            resources = self._rm.list_resources()
            usb_resources = [r for r in resources if 'USB' in r.upper()]
            if not usb_resources:
                raise ConnectionError(
                    "未找到 USB 设备。请确认:\n"
                    "  1. USB 线已连接\n"
                    "  2. DC 电源已开机\n"
                    "  3. 已安装 pyvisa-py (pip install pyvisa-py)"
                )
            target = usb_resources[0]

        try:
            self._instr = self._rm.open_resource(target)
            self._instr.timeout = self._timeout * 1000  # pyvisa 用毫秒
            self._instr.write_termination = '\n'
            self._instr.read_termination = '\n'
            self.resource_name = target
            return True
        except Exception as e:
            self._instr = None
            if self._rm:
                try:
                    self._rm.close()
                except Exception:
                    pass
                self._rm = None
            raise ConnectionError(f"USB 连接失败: {e}")

    def disconnect(self):
        if self._instr:
            try:
                self._instr.close()
            except Exception:
                pass
            self._instr = None
        if self._rm:
            try:
                self._rm.close()
            except Exception:
                pass
            self._rm = None

    def is_connected(self) -> bool:
        return self._instr is not None

    def _raw_write(self, data: bytes):
        if self._instr is None:
            raise RuntimeError("USB 未连接")
        self._instr.write_raw(data)

    def _raw_read_until(self, delimiter: bytes = b'\n') -> bytes:
        if self._instr is None:
            raise RuntimeError("USB 未连接")
        # pyvisa 的 read_bytes 读取直到终止符
        try:
            return self._instr.read_bytes(1, break_on_termchar=True)
        except Exception:
            # 回退：逐字节读取
            result = bytearray()
            deadline = time.time() + self._timeout
            while time.time() < deadline:
                try:
                    ch = self._instr.read_bytes(1)
                    if ch:
                        result.extend(ch)
                        if ch == delimiter:
                            break
                except Exception:
                    break
            return bytes(result)


# =============================================================================
# ④ 以太网 LXI 后端（raw socket）
# =============================================================================

class EthernetBackend(_SocketTransport):
    """以太网 LXI 直连（TCP 端口 2101）"""

    def __init__(self, host: str = '192.168.1.100', port: int = 2101,
                 timeout: float = 5.0):
        super().__init__(host, port, timeout)

    def _on_connected(self):
        """LXI 连接不需要处理 banner"""
        pass


# =============================================================================
# 工厂函数
# =============================================================================

def create_backend(mode: str, **kwargs) -> DCSourceSCPI:
    """根据模式创建对应的通信后端

    Args:
        mode: "serial" | "telnet" | "usb" | "ethernet"
        **kwargs: 各模式特定参数

    Returns:
        DCSourceSCPI 子类实例
    """
    mode = mode.lower()
    timeout = kwargs.get('timeout', 5.0)

    if mode == 'serial':
        return SerialBackend(
            port=kwargs.get('com_port', 'COM11'),
            baud_rate=kwargs.get('baud_rate', 9600),
            data_bits=kwargs.get('data_bits', 8),
            parity=kwargs.get('parity', 'None'),
            stop_bits=kwargs.get('stop_bits', 1),
            timeout=timeout,
        )
    elif mode == 'telnet':
        return TelnetBackend(
            host=kwargs.get('telnet_host', '192.168.3.100'),
            port=kwargs.get('telnet_port', 10001),
            timeout=timeout,
        )
    elif mode == 'usb':
        return USBTMCBackend(
            resource_name=kwargs.get('visa_resource', ''),
            timeout=timeout,
        )
    elif mode == 'ethernet':
        return EthernetBackend(
            host=kwargs.get('eth_host', '192.168.1.100'),
            port=kwargs.get('eth_port', 2101),
            timeout=timeout,
        )
    else:
        raise ValueError(f"不支持的连接模式: {mode}，可选: serial/telnet/usb/ethernet")
