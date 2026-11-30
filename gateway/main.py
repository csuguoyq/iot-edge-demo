"""FastAPI 入口：REST API + WebSocket 实时推送 + 静态 WebUI。

启动时创建 Modbus 客户端并拉起 PID 控制线程；
控制线程持续刷新 shared_state，WebSocket 只读共享状态做推送，
即使 Modbus 断连，Web 服务仍然存活（边缘网关高可用设计）。
"""
import asyncio
import logging
import os

from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from modbus_client import DeviceClient
import pid_controller
from pid_controller import shared_state, start_loop

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("gateway")

MODBUS_HOST = os.environ.get("MODBUS_HOST", "localhost")
MODBUS_PORT = int(os.environ.get("MODBUS_PORT", "502"))

app = FastAPI(title="IoT Edge Gateway Demo")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

device = DeviceClient(MODBUS_HOST, MODBUS_PORT)
control = start_loop(device)


class SetpointBody(BaseModel):
    setpoint: float


@app.get("/api/status")
def status():
    return {
        "temperature": shared_state["temperature"],
        "valve": shared_state["valve"],
        "setpoint": shared_state["setpoint"],
        "connected": shared_state["connected"],
        "last_error": shared_state["last_error"],
    }


@app.post("/api/setpoint")
def set_setpoint(body: SetpointBody):
    value = max(5.0, min(40.0, body.setpoint))  # 目标温度限幅，防止误操作
    shared_state["setpoint"] = value
    try:
        device.write_setpoint(value)  # 同步写回模拟设备保持寄存器
    except Exception as exc:
        log.warning("write setpoint to device failed: %s", exc)
    return {"ok": True, "setpoint": value}


@app.websocket("/ws")
async def ws(websocket: WebSocket):
    await websocket.accept()
    try:
        while True:
            await websocket.send_json({
                "ts": asyncio.get_event_loop().time(),
                "temperature": shared_state["temperature"],
                "valve": shared_state["valve"],
                "setpoint": shared_state["setpoint"],
            })
            await asyncio.sleep(1)
    except WebSocketDisconnect:
        log.info("websocket client disconnected")


# 托管 Vue3+Vite 构建产物（gateway/Dockerfile 多阶段构建放入 ./static）
app.mount("/", StaticFiles(directory="static", html=True), name="ui")
