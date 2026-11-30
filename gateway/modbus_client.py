"""pymodbus 客户端封装：采集（读温度/目标）与控制（写阀门/目标）。

统一 0 偏移寻址，寄存器映射与 simulator/server.py 一致：
  - Input Register 0   (FC04): 当前温度 ×10
  - Holding Register 0 (FC03/06): 目标温度 ×10
  - Holding Register 1 (FC03/06): 水阀开度 0~100
"""
import logging
import threading

from pymodbus.client import ModbusTcpClient

log = logging.getLogger("gateway.modbus")

IR_TEMP = 0
HR_SETPOINT = 0
HR_VALVE = 1
SLAVE_ID = 1


class DeviceClient:
    """线程安全的 Modbus 客户端，连接断开时自动重连。"""

    def __init__(self, host: str, port: int = 502):
        self._lock = threading.Lock()
        self._client = ModbusTcpClient(host, port=port)
        self._connect()

    def _connect(self) -> bool:
        ok = self._client.connect()
        if ok:
            log.info("Modbus connected")
        else:
            log.warning("Modbus connect failed, will retry on next call")
        return ok

    def _ensure_connected(self):
        if not self._client.connected and not self._connect():
            raise ConnectionError("Modbus server unreachable")

    def _call(self, fn, *args, **kwargs):
        """带重连的同步调用，所有公开方法都经过这里串行化。"""
        with self._lock:
            self._ensure_connected()
            rr = fn(*args, **kwargs)
            if rr is None or rr.isError():
                raise IOError(f"Modbus call failed: {rr}")
            return rr

    def read_temperature(self) -> float:
        """读输入寄存器（功能码0x04），寄存器值放大10倍存储。"""
        rr = self._call(self._client.read_input_registers, IR_TEMP, count=1, slave=SLAVE_ID)
        return rr.registers[0] / 10.0

    def read_setpoint(self) -> float:
        rr = self._call(self._client.read_holding_registers, HR_SETPOINT, count=1, slave=SLAVE_ID)
        return rr.registers[0] / 10.0

    def read_valve(self) -> int:
        rr = self._call(self._client.read_holding_registers, HR_VALVE, count=1, slave=SLAVE_ID)
        return rr.registers[0]

    def write_valve(self, opening: int):
        """写保持寄存器（功能码0x06），限幅 0~100 作为安全兜底。"""
        opening = max(0, min(100, int(opening)))
        self._call(self._client.write_register, HR_VALVE, opening, slave=SLAVE_ID)

    def write_setpoint(self, value: float):
        self._call(self._client.write_register, HR_SETPOINT, int(round(value * 10)), slave=SLAVE_ID)
