<script setup>
import { onMounted, onUnmounted, ref } from 'vue'
import * as echarts from 'echarts'

const temperature = ref(null)
const setpointView = ref(null)
const valve = ref(null)
const online = ref(false)

let ws = null
let reconnectTimer = null
let chart = null

const MAX_POINTS = 120
const labels = []
const temps = []
const valves = []
const sets = []

const option = {
  animation: false,
  tooltip: { trigger: 'axis' },
  legend: { data: ['当前温度 ℃', '阀门开度 %', '目标温度 ℃'], textStyle: { color: '#c8cfdb' } },
  grid: { left: 50, right: 50, top: 40, bottom: 30 },
  xAxis: { type: 'category', data: labels, axisLabel: { color: '#8a93a6' } },
  yAxis: [
    { type: 'value', min: 0, max: 50, axisLabel: { color: '#8a93a6' }, splitLine: { lineStyle: { color: '#1f2735' } } },
    { type: 'value', min: 0, max: 100, axisLabel: { color: '#8a93a6' }, splitLine: { show: false } },
  ],
  series: [
    { name: '当前温度 ℃', type: 'line', data: temps, smooth: true, showSymbol: false, itemStyle: { color: '#38bdf8' } },
    { name: '阀门开度 %', type: 'line', yAxisIndex: 1, data: valves, step: 'end', showSymbol: false, itemStyle: { color: '#f59e0b' } },
    { name: '目标温度 ℃', type: 'line', data: sets, showSymbol: false, lineStyle: { type: 'dashed', color: '#f87171' }, itemStyle: { color: '#f87171' } },
  ],
}

function push(d) {
  const now = new Date().toLocaleTimeString('zh', { hour12: false })
  labels.push(now)
  temps.push(d.temperature)
  valves.push(d.valve == null ? null : Number(d.valve.toFixed(1)))
  sets.push(d.setpoint)
  if (labels.length > MAX_POINTS) { labels.shift(); temps.shift(); valves.shift(); sets.shift() }
  chart?.setOption(option)
}

function connect() {
  ws = new WebSocket(`ws://${location.host}/ws`)
  ws.onmessage = e => {
    const d = JSON.parse(e.data)
    temperature.value = d.temperature
    setpointView.value = d.setpoint
    valve.value = d.valve
    if (d.temperature != null) push(d)
  }
  ws.onclose = () => { reconnectTimer = setTimeout(connect, 2000) } // 断线重连
}

async function refreshStatus() {
  try {
    const s = await (await fetch('/api/status')).json()
    online.value = s.connected
  } catch { online.value = false }
}

async function sendSetpoint() {
  const input = document.getElementById('setpoint-input')
  const value = parseFloat(input.value)
  if (isNaN(value)) return
  await fetch('/api/setpoint', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ setpoint: value }),
  })
}

function fullscreen() {
  document.documentElement.requestFullscreen()
}

onMounted(() => {
  chart = echarts.init(document.getElementById('chart'))
  window.addEventListener('resize', () => chart.resize())
  connect()
  refreshStatus()
  setInterval(refreshStatus, 3000)
})

onUnmounted(() => {
  clearTimeout(reconnectTimer)
  ws?.close()
})
</script>

<template>
  <div class="layout">
    <header>
      <h1>液冷机柜温度监控（Edge Gateway Demo）</h1>
      <div class="header-right">
        <span :class="['status', online ? 'ok' : 'bad']">{{ online ? '设备在线' : '设备离线' }}</span>
        <button @click="fullscreen">全屏</button>
      </div>
    </header>

    <div class="panel">
      <div class="card"><div class="label">当前温度</div><div class="value">{{ temperature != null ? temperature.toFixed(1) : '--' }}</div></div>
      <div class="card"><div class="label">目标温度</div><div class="value">{{ setpointView != null ? setpointView.toFixed(1) : '--' }}</div></div>
      <div class="card"><div class="label">阀门开度</div><div class="value">{{ valve != null ? valve.toFixed(1) : '--' }}</div></div>
      <div class="controls">
        <input id="setpoint-input" type="number" step="0.5" min="5" max="40" value="25">
        <button @click="sendSetpoint">下发目标</button>
      </div>
    </div>

    <div id="chart" class="chart-box"></div>
  </div>
</template>

<style scoped>
.layout { height: 100%; display: flex; flex-direction: column; padding: 16px; gap: 12px; }
header { display: flex; align-items: center; justify-content: space-between; }
h1 { font-size: 1.1rem; font-weight: 600; }
.header-right { display: flex; gap: 8px; align-items: center; }
.panel { display: flex; gap: 16px; align-items: flex-end; flex-wrap: wrap; }
.card { background: #1a2130; border-radius: 8px; padding: 10px 16px; min-width: 120px; }
.label { font-size: .75rem; color: #8a93a6; }
.value { font-size: 1.5rem; font-weight: 700; font-variant-numeric: tabular-nums; }
.controls { display: flex; gap: 8px; align-items: center; margin-left: auto; }
input { background: #10141c; border: 1px solid #2b3548; color: #e6e9f0;
        padding: 8px 10px; border-radius: 6px; width: 90px; font-size: 1rem; }
button { background: #2563eb; border: none; color: #fff; padding: 9px 16px;
         border-radius: 6px; cursor: pointer; font-size: .9rem; }
button:hover { background: #1d4ed8; }
.status { font-size: .8rem; padding: 4px 10px; border-radius: 999px; }
.ok { background: #143626; color: #4ade80; }
.bad { background: #3a1420; color: #f87171; }
.chart-box { flex: 1; min-height: 0; }
</style>
