# ---- 阶段1：构建前端（Vue3 + Vite + ECharts） ----
FROM node:20-alpine AS ui
WORKDIR /ui
COPY frontend/package.json ./
RUN npm config set registry https://registry.npmmirror.com && npm install
COPY frontend/ ./
RUN npm run build

# ---- 阶段2：网关运行时 ----
FROM python:3.11-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -i https://pypi.tuna.tsinghua.edu.cn/simple -r requirements.txt
COPY gateway/ .
# 构建产物交给 FastAPI 托管
COPY --from=ui /ui/dist ./static
EXPOSE 8000
CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000"]
