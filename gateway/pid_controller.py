"""PID 闭环控制：独立后台线程，每 500ms 执行一次
读温度 → 读目标 → PID → 限幅 → 死区防抖 → 写阀门。

Web 层通过 shared_state 全局字典读取最新数据，线程间只做单写多读。
"""
import logging
import threading
import time

from simple_pid import PID

from modbus_client import DeviceClient

log = logging.getLogger("gateway.pid")

# ---- 控制参数 ----
CONTROL_PERIOD = 0.5   # 控制周期（秒）
DEADBAND = 0.2         # 死区：误差 ±0.2℃ 内不动作，防止执行器频繁微调
Kp, Ki, Kd = 12.0, 0.3, 2.0

# 线程间共享状态：单写（控制线程/接口层）多读（WebSocket）
shared_state = {
    "temperature": None,
    "valve": None,
    "setpoint": 25.0,
    "connected": False,
    "last_error": None,
}


class ControlLoop:
    def __init__(self, client: DeviceClient):
        self.client = client
        # 执行器是"开阀=降温"：温度越高于目标，PID 越应开大阀门。
        # 因此用负向输出映射：output_limits=(-100,0)，取反后恰好是 0~100 的阀门开度，
        # 这也是安全兜底——无论 PID 输出多大，开度永远落在合法区间。
        self.pid = PID(Kp, Ki, Kd, setpoint=shared_state["setpoint"], output_limits=(-100, 0))
        self._stop = threading.Event()

    def stop(self):
        self._stop.set()

    def _sync_setpoint(self):
        """接口层可能通过 POST /api/setpoint 修改了目标，同步给 PID。"""
        if abs(self.pid.setpoint - shared_state["setpoint"]) > 1e-6:
            self.pid.setpoint = shared_state["setpoint"]

    def run(self):
        log.info("control loop started (period=%.1fs, deadband=±%.1fC)", CONTROL_PERIOD, DEADBAND)
        while not self._stop.is_set():
            start = time.monotonic()
            try:
                temp = self.client.read_temperature()
                self._sync_setpoint()

                output = -self.pid(temp)  # 取反：温度越高 → 开度越大 → 降温越强
                if abs(shared_state["setpoint"] - temp) <= DEADBAND:
                    output = None  # 死区内不动作
                else:
                    self.client.write_valve(output)

                shared_state.update(
                    temperature=temp,
                    valve=output if output is not None else shared_state.get("valve"),
                    connected=True,
                    last_error=None,
                )
            except Exception as exc:
                # 采集/控制失败不终止线程：记录异常，等下个周期自动重连重试
                shared_state["connected"] = False
                shared_state["last_error"] = str(exc)
                log.warning("control tick failed: %s", exc)

            elapsed = time.monotonic() - start
            self._stop.wait(max(0.0, CONTROL_PERIOD - elapsed))


def start_loop(client: DeviceClient) -> ControlLoop:
    loop = ControlLoop(client)
    threading.Thread(target=loop.run, name="pid-control", daemon=True).start()
    return loop
