# IoT 边缘网关 Demo 实现计划

> 目标岗位核心技术点：Python / FastAPI / Linux / Docker / Modbus / PID / WebSocket / Vue3 + ECharts / WebUI
>
> **状态：已全部实现并验证通过**（实际实现与计划的差异见文末"实现记录"）。

这份JD的核心是"打通链路"，所以Demo设计的目标不是做得多复杂，而是用一个**最小闭环**覆盖JD的所有核心技术点，并且在**没有真实硬件**的情况下能跑起来。

- 场景：液冷机柜温度控制（无硬件，用代码模拟）
- 预计工期：3~5 天，分 5 个阶段
- 最终效果：`docker-compose up --build` 一键启动，浏览器看到实时温度曲线并下发目标温度

---

## 一、Demo 场景设定：液冷机柜温度控制

没有硬件？我们用代码模拟。

| 层 | 实现 | 说明 |
|---|---|---|
| 模拟硬件（南向） | Modbus TCP Server | 模拟寄存器：Input Register 0 = 当前温度（浮点，模拟从 25℃ 慢慢变化）；Holding Register 0 = 目标温度（可修改，默认 25℃）；Holding Register 1 = 水阀开度（0–100，模拟控制水阀） |
| 边缘网关（主控） | Python Modbus Client | 读取温度 → 跑 PID 算法 → 算出阀门开度 → 写回模拟设备 |
| Web 服务 | FastAPI + WebSocket | 把实时温度、阀门开度推给前端 |
| WebUI | Vue3 + Vite + ECharts | 实时曲线展示，可调目标温度（多阶段构建，FastAPI 托管产物，无 CDN 依赖） |
| 部署 | Docker Compose | 模拟设备和网关拆成两个容器 |

---

## 二、目录结构设计

```text
iot-edge-demo/
├── docker-compose.yml
├── requirements.txt
├── frontend/                 # Vue3 + Vite + ECharts 前端
│   ├── package.json
│   ├── vite.config.js        # dev 模式代理 /api、/ws 到网关 8000
│   ├── index.html
│   └── src/
│       ├── main.js
│       └── App.vue           # 实时曲线 + 数据卡片 + 下发 + 全屏(Kiosk) + 断线重连
├── gateway/                  # 边缘网关主程序
│   ├── Dockerfile            # 多阶段：node 构建前端 → python 运行时
│   ├── main.py               # FastAPI入口、WebSocket、静态托管
│   ├── modbus_client.py      # pymodbus封装（采集与控制、断线重连）
│   └── pid_controller.py     # PID逻辑与后台控制循环
└── simulator/                # 模拟硬件设备
    ├── Dockerfile
    └── server.py             # pymodbus 模拟Server + 物理惯性模拟线程
```

---

## 三、分阶段实现计划

### 阶段一：打通 Modbus 通信（约 0.5 天）

**目标**：用 pymodbus 跑通模拟从站和主站的数据读写，理解寄存器地址与功能码。

**关键任务**：

1. 编写 `simulator/server.py`，用 `pymodbus.server.StartTcpServer` 启动一个 TCP Server：
   - 维护一个后台线程，每隔 1 秒根据当前阀门开度微调温度（开度大 → 温度降，开度小 → 温度升），模拟真实的物理惯性；
   - 使用 `ModbusSequentialDataBlock` 初始化寄存器；
   - 注意：pymodbus 默认按 1 偏移或 0 偏移寻址，Demo 建议统一用 `address=0` 测试，并在代码注释中写明。
2. 编写 `gateway/modbus_client.py`，封装读写函数：

```python
from pymodbus.client import ModbusTcpClient

class DeviceClient:
    def __init__(self, host, port=502):
        self.client = ModbusTcpClient(host, port=port)
        self.client.connect()

    def read_temperature(self) -> float:
        # 读输入寄存器（功能码0x04）
        rr = self.client.read_input_registers(0, count=1, slave=1)
        return rr.registers[0] / 10.0  # 假设寄存器值放大10倍存储

    def write_valve(self, opening: int):
        # 写保持寄存器（功能码0x06）
        self.client.write_register(1, opening, slave=1)
```

**验收标准**：开两个终端，一个跑 server，一个跑 client 脚本，终端能打印出读取的温度，且手动写入阀门开度后，server 端的温度模拟逻辑能发生变化。

---

### 阶段二：实现本地 PID 闭环控制（约 1 天）

**目标**：在网关中加入 simple-pid，让系统自动调节阀门去逼近目标温度。

**关键任务**：

1. 安装 `simple-pid`，在 `pid_controller.py` 中实现一个独立的后台线程（不要阻塞 FastAPI 的主事件循环）。
2. 控制循环逻辑（每 500ms 一次）：
   读温度 → 读目标值 → 喂给 PID → 得到输出 → 限幅（0~100） → 写阀门寄存器。
3. 关键细节：
   - 设置 `pid.output_limits = (0, 100)`（JD 中提到的安全兜底）；
   - 加入简单的死区/防抖：比如温度误差在 ±0.2℃ 内不动作，防止阀门频繁微调；
   - 使用全局字典或队列（`queue.Queue`）存储最新的 温度/阀门/目标，供 Web 层读取。

**验收标准**：把模拟设备的初始温度设在 30℃，目标设在 25℃，启动网关后，阀门开度会自动调整，温度曲线逐渐向 25℃ 收敛。

---

### 阶段三：FastAPI 接口与 WebSocket 推送（约 1 天）

**目标**：把后台控制线程的数据暴露出去，并提供实时推送。

**关键任务**：

1. `main.py` 中启动 FastAPI，并在 startup 事件中启动 PID 后台线程。
2. REST API：
   - `GET /api/status`：返回当前温度、阀门、目标；
   - `POST /api/setpoint`：修改目标温度（接收 JSON `{"setpoint": 24.0}`，写入 Modbus 保持寄存器）。
3. WebSocket：
   - 路径 `/ws`；
   - 使用 asyncio 每隔 1 秒从全局状态中读取最新数据，`await websocket.send_json(data)` 推给前端；
   - 注意：处理 WebSocket 断开异常，避免线程崩溃。
4. CORS 设置：如果前端分开部署，需要加 `CORSMiddleware`。

**验收标准**：用 Postman 或 `curl` 调 API 能返回 JSON；用 `wscat -c ws://localhost:8000/ws` 能持续收到数据流。

---

### 阶段四：Web UI（Vue3 + Vite + ECharts）与 Kiosk 适配（约 0.5~1 天）

**目标**：做一个能展示曲线、能下发指令的页面，满足 JD 中的 WebSCADA/WebUI 联调要求。

**关键任务**：

1. `frontend/` 下搭 Vue3 + Vite 工程，`src/App.vue`（组合式 API）中建立 WebSocket 连接，2s 断线自动重连。
2. 用 ECharts 绘制实时曲线：当前温度、阀门开度（双 Y 轴：温度左轴 0-50，阀门右轴 0-100，step 阶梯线），目标温度用虚线表示。
3. 数据卡片（温度/目标/开度）+ 输入框和"下发"按钮，点击后调用 `POST /api/setpoint`。
4. `vite.config.js` 配置 dev 代理：`/api`、`/ws` 转发到网关 8000，本地开发 `npm run dev` 即可。
5. Kiosk 适配：全屏按钮（`document.documentElement.requestFullscreen()`），CSS 去掉滚动条，适应工控机全屏浏览器。
6. 构建：`npm run build` 产物由 FastAPI `StaticFiles(html=True)` 托管——无 CDN 依赖，离线可跑。

**验收标准**：浏览器打开页面，能看到曲线随时间滚动；修改目标温度后，阀门开度曲线随之变化，温度曲线向新目标收敛。

---

### 阶段五：Docker 化与模块拆分（约 0.5~1 天）

**目标**：满足 JD 中 Docker 部署与边缘网关模块化的要求。

**关键任务**：

1. 编写 `requirements.txt`：fastapi, uvicorn, pymodbus, simple-pid 等，建议锁定版本（如 `pymodbus==3.6.8`），避免 API 变动导致踩坑。
2. 两个 Dockerfile：simulator 和 gateway 运行时用 `python:3.11-slim`；gateway 为多阶段构建——第一阶段 `node:20-alpine` 执行 `npm run build` 构建前端，第二阶段把 `dist/` 拷入 python 镜像交给 FastAPI 托管。
3. `docker-compose.yml`：

```yaml
services:
  simulator:
    build: ./simulator
    ports: ["5020:5020"]
  gateway:
    build:
      context: .              # 上下文取项目根，多阶段构建才能读到 frontend/
      dockerfile: gateway/Dockerfile
    ports: ["8000:8000"]
    environment:
      - MODBUS_HOST=simulator   # 注意：容器内用服务名通信
    depends_on:
      - simulator
```

4. 修改连接逻辑：网关代码中，Modbus Host 从环境变量读取，默认 localhost，Compose 中设为 `simulator`（体现容器网络互访）。

**验收标准**：`docker-compose up --build` 一键启动，浏览器访问 `http://localhost:8000` 能看到 WebUI 正常工作；且停掉模拟器容器后，网关能记录异常但 Web 服务不崩溃（体现边缘网关的高可用设计）。

---

## 四、面试包装与扩展点（加分项）

如果面试官问起，可以这样延伸：

- **"为什么拆分模拟器和网关？"** → 体现边缘计算中"采集/控制/展示解耦"的架构意识。
- **"时序数据怎么存？"** → 说明 Demo 中用内存，真实项目中高频数据落 InfluxDB（通过 `influxdb-client` 库），报警记录存 SQLite。
- **"真实物理环境不稳定怎么办？"** → 提到代码中的异常重试机制（pymodbus 连接断开后重连）、CRC 错误重发、以及 PID 死区处理（防止现场干扰导致执行器频繁动作）。
- **"WebSocket 为什么不用轮询？"** → 工业实时监控要求低延迟，WebSocket 长连接比 HTTP 轮询更省资源，且推送更及时。

这个 Demo 做完，已覆盖 JD 中 80% 以上的硬性要求（Python/FastAPI/Linux/Docker/Modbus/PID/WebSocket/WebUI），剩下的硬件电路排障（极性接反等）可以在面试时用模拟器中学到的 Modbus 帧结构原理去推导回答。

---

## 五、实现记录（2026-11-30）

全部 5 个阶段已实现并在 Docker 中实测通过。除计划本身，落地过程中还发现并修正了几个真实问题，这些是面试里更有价值的素材：

1. **pymodbus 3.x API 与旧资料差异大**：`ModbusDeviceContext` → `ModbusSlaveContext`、`ModbusServerContext(devices=…)` → `slaves=…`、`StartTcpServer` 只接受关键字参数。印证了 requirements 锁版本的必要性。
2. **simple-pid 1.0.4 版本不存在**（PyPI 上无此版本），改用 2.0.1，API 兼容。
3. **PID 输出方向反转**：执行器是"开阀=降温"，直接用正向 PID 会出现温度越高阀门关得越紧的正反馈错误。改用负向输出映射 `output_limits=(-100, 0)` 再取反，既修正方向又天然完成 0~100 限幅兜底。
4. **稳态阀门不归零是正确行为**：PID 积分项补偿持续热负荷，稳态开度 ~57% 即维持热平衡所需制冷量，不是 bug。
5. **前端从 Chart.js 单页升级为 Vue3 + Vite + ECharts**：消除 CDN 外网依赖，多阶段 Docker 构建让整个 Demo 完全离线可跑，同时补上前端工程化叙事。
6. **网络受限环境的工程处理**：Docker Hub / PyPI / npm 直连被拦，分别用国内镜像站拉基础镜像、pip 清华源、npmmirror 解决——本身就是"边缘环境离线交付"话题的现成案例。
7. **BuildKit 细节**：`COPY` 指令不接受行尾注释（会被解析为额外参数），注释必须独立成行。

**验证结论**：43.5℃ → 25℃ 自动收敛；下发新目标即时生效并重新收敛；停掉模拟器容器后网关 `connected:false` 但 REST/WS/WebUI 正常响应，重启后自动恢复闭环。详细验证记录见 README。
