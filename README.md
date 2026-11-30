# IoT 边缘网关 Demo：液冷机柜温度控制

一个**无硬件**即可运行的工业物联网边缘网关最小闭环 Demo，覆盖核心技术点：
Python / FastAPI / Linux / Docker / Modbus TCP / PID / WebSocket / Vue3 + ECharts / WebUI。

## 一键启动

```bash
docker compose up --build -d
# 浏览器打开 http://localhost:8000
```

停止：

```bash
docker compose down
```

## 系统架构

```mermaid
flowchart LR
    subgraph browser["浏览器（Vue3 + ECharts）"]
        UI[实时曲线 / 下发目标]
    end
    subgraph gateway["gateway 容器（边缘网关）"]
        API[FastAPI<br>REST + WebSocket]
        PID[PID 控制线程<br>500ms 周期]
        MB[modbus_client<br>断线自动重连]
        PID <--> MB
        API --- PID
    end
    subgraph simulator["simulator 容器（模拟硬件）"]
        DEV[Modbus TCP Server<br>一阶惯性温度模拟]
    end
    UI <-- "HTTP :8000 / WebSocket /ws" --> API
    MB <-- "Modbus TCP :502<br>读温度 / 写阀门" --> DEV
```

- **simulator**（模拟硬件）：Modbus TCP Server，后台线程按阀门开度做一阶惯性温度模拟（开阀→降温，关阀→升温）
- **gateway**（边缘网关）：500ms 控制循环 读温度 → PID → 限幅 → 死区防抖 → 写阀门；FastAPI 提供 REST + WebSocket；断线自动重连，Modbus 掉线不影响 Web 服务
- **frontend**（Vue3 + Vite + ECharts）：Docker 多阶段构建，产物由 FastAPI 托管，无 CDN 依赖，完全离线可跑

### 控制闭环

```mermaid
sequenceDiagram
    participant S as simulator
    participant G as gateway 控制线程
    participant W as WebUI
    loop 每 500ms
        G->>S: FC04 读当前温度
        G->>G: PID(setpoint - temp) → 负向映射取反 → 0~100 限幅
        G->>G: 死区判断（|误差| ≤ 0.2℃ 不动作）
        G->>S: FC06 写阀门开度
        S->>S: 物理模拟：开度大→降温，开度小→升温
    end
    loop 每 1s
        W->>G: WebSocket /ws
        G-->>W: 推送 temperature / valve / setpoint
    end
    W->>G: POST /api/setpoint 下发新目标
    G->>S: 写保持寄存器 0（目标温度）
```

## Modbus 寄存器映射（统一 0 偏移，从站地址 1）

| 寄存器 | 地址 | 功能码 | 说明 |
|---|---|---|---|
| Input Register 0 | 0 | FC04（读） | 当前温度 ×10 存储（253 = 25.3℃） |
| Holding Register 0 | 0 | FC03/06 | 目标温度 ×10（默认 250 = 25.0℃） |
| Holding Register 1 | 1 | FC03/06 | 水阀开度 0~100 |

## 接口

| 接口 | 方法 | 说明 |
|---|---|---|
| `/api/status` | GET | 当前温度、阀门开度、目标温度、设备连接状态 |
| `/api/setpoint` | POST | 下发目标温度，Body：`{"setpoint": 24.0}`（限幅 5~40℃） |
| `/ws` | WebSocket | 每秒推送 `{ts, temperature, valve, setpoint}` |

```bash
curl http://localhost:8000/api/status
curl -X POST http://localhost:8000/api/setpoint \
     -H 'Content-Type: application/json' -d '{"setpoint": 22}'
wscat -c ws://localhost:8000/ws     # 持续收数据流
```

## 目录结构

```
iot-edge-demo/
├── docker-compose.yml        # simulator + gateway 双容器，容器间用服务名通信
├── requirements.txt          # 锁定版本：pymodbus 3.6.8 / simple-pid / fastapi / uvicorn
├── DEMO_PLAN.md              # 5 阶段实现计划与验收标准
├── frontend/                 # Vue3 + Vite + ECharts 源码
│   ├── package.json
│   ├── vite.config.js        # dev 模式将 /api、/ws 代理到网关 8000
│   └── src/
│       ├── App.vue           # 实时曲线 + 数据卡片 + 下发 + 全屏(Kiosk) + 断线重连
│       └── main.js
├── gateway/                  # 边缘网关
│   ├── Dockerfile            # 多阶段：node 构建前端 → python 运行时
│   ├── main.py               # FastAPI 入口、REST、WebSocket、静态托管
│   ├── modbus_client.py      # pymodbus 封装（线程安全、断线重连）
│   ├── pid_controller.py     # PID 控制线程 + shared_state 单写多读
│   └── requirements.txt
└── simulator/                # 模拟硬件
    ├── Dockerfile
    └── server.py             # Modbus Server + 物理惯性模拟线程
```

## 本地开发（不用 Docker）

```bash
# 1. 启动模拟器
cd simulator && pip install -r requirements.txt
python server.py                       # 监听 502

# 2. 启动网关（另开终端）
cd gateway && pip install -r ../requirements.txt
MODBUS_HOST=localhost uvicorn main:app --port 8000

# 3. 前端开发模式（另开终端，热更新）
cd frontend && npm install && npm run dev   # http://localhost:5173
```

## 设计要点

- **为什么拆 simulator / gateway 两个容器？**
  采集、控制、展示解耦：模拟器对应"现场设备"，网关对应"边缘计算节点"，故障域隔离。停掉模拟器，网关记录异常但 Web 服务不崩（`connected:false` + 自动重连），体现边缘网关高可用设计。
- **PID 细节**
  `output_limits` 限幅是安全兜底，无论积分涨多大，阀门开度永远在 0~100；±0.2℃ 死区防止执行器频繁微调；执行器是"开阀=降温"，用负向输出映射再取反。稳态时阀门不为 0（约 50~60%），是积分项在补偿持续热负荷——维持热平衡所需的持续制冷量。
- **时序数据怎么存？**
  Demo 用内存 `shared_state`（单写多读）；生产环境中高频数据落 InfluxDB（`influxdb-client`），报警记录存 SQLite。
- **WebSocket 为什么不用轮询？**
  工业监控要求低延迟，长连接推送比 HTTP 轮询更省资源、更及时。前端 2s 自动重连保证页面自愈。
- **WebUI 工程化**
  Vue3 组合式 API + Vite 构建 + ECharts 双 Y 轴曲线；多阶段 Docker 构建把前端产物交给 FastAPI 托管，无 CDN 依赖，适配工控机离线 Kiosk 全屏场景。
- **现场环境不稳定怎么办？**
  pymodbus 客户端线程安全封装 + 断线重连；控制循环任何一次读写失败都不终止线程，下个周期重试；死区抗干扰。

## 验证记录（实测通过）

- 温度从 43.5℃ 自动收敛到目标 25℃，阀门稳定在 ~57%
- 下发新目标温度后阀门立即动作、温度向新目标收敛
- 停掉模拟器容器：网关持续报 `connected:false`，`/` 与 REST/WS 正常响应；重启模拟器后自动恢复闭环
- 修改目标温度在 WebUI 曲线上可观察到完整的调节过程（温度爬升/回落，阀门先大幅动作再回落稳态）
