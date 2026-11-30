"""模拟液冷机柜温度传感器/水阀的 Modbus TCP Server。

寄存器映射（统一 0 偏移寻址，即 pymodbus 默认 offset=False 模式）：
  - Input Register 0    (FC04, 只读): 当前温度 ×10 存储（如 253 => 25.3℃）
  - Holding Register 0  (FC03/06/16): 目标温度 ×10（默认 250 => 25.0℃）
  - Holding Register 1  (FC03/06/16): 水阀开度 0~100（默认 0）

物理模拟：后台线程每 1s 根据阀门开度让温度向不同方向漂移，
开度越大越接近冷源温度(10℃)，开度越小越接近热负荷温度(45℃)，
并用一阶惯性平滑，模拟真实物理系统的滞后。
"""
import logging
import threading
import time

from pymodbus.datastore import (
    ModbusSlaveContext,
    ModbusServerContext,
    ModbusSequentialDataBlock,
)
from pymodbus.server import StartTcpServer

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("simulator")

# ---- 寄存器地址（0 偏移） ----
IR_TEMP = 0          # Input Register 0: 当前温度×10
HR_SETPOINT = 0      # Holding Register 0: 目标温度×10
HR_VALVE = 1         # Holding Register 1: 阀门开度 0~100
SLAVE_ID = 1         # 从站地址

# ---- 物理参数 ----
T_COLD = 10.0        # 冷源温度（阀门全开时趋向）
T_HOT = 45.0         # 热负荷温度（阀门全闭时趋向）
AMBIENT_START = 25.0 # 初始温度
TICK = 1.0           # 物理模拟步长（秒）
INERTIA = 0.05       # 一阶惯性系数，越大温度变化越快


def physics_loop(context: ModbusServerContext):
    device = context[SLAVE_ID]
    temp = AMBIENT_START
    while True:
        try:
            valve = device.getValues(3, HR_VALVE, count=1)[0]  # 3=holding registers
            valve = max(0, min(100, valve)) / 100.0
            target = valve * T_COLD + (1.0 - valve) * T_HOT
            temp += (target - temp) * INERTIA
            device.setValues(4, IR_TEMP, [int(round(temp * 10))])  # 4=input registers
            log.info("temp=%.1fC valve=%.0f%% (target_env=%.1fC)", temp, valve * 100, target)
        except Exception:
            log.exception("physics tick failed")
        time.sleep(TICK)


def run():
    block = ModbusSequentialDataBlock(0, [0] * 100)
    device = ModbusSlaveContext(
        di=ModbusSequentialDataBlock(0, [0] * 100),
        co=ModbusSequentialDataBlock(0, [0] * 100),
        hr=block,
        ir=block,
    )
    device.setValues(4, IR_TEMP, [int(AMBIENT_START * 10)])
    device.setValues(3, HR_SETPOINT, [int(AMBIENT_START * 10)])
    device.setValues(3, HR_VALVE, [0])

    context = ModbusServerContext(slaves={1: device}, single=False)

    threading.Thread(target=physics_loop, args=(context,), daemon=True).start()

    log.info("Modbus TCP simulator listening on 0.0.0.0:502")
    StartTcpServer(context=context, address=("0.0.0.0", 502))


if __name__ == "__main__":
    run()
