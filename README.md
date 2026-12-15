# Permission System

權限系統開發專案：
- **Frontend**: React 19 + TypeScript + Vite + Tailwind CSS (`pnpm`)
- **Backend**: Python + FastAPI + SQLAlchemy (async) + Alembic + `authzed` (`uv`)
- **Database**: PostgreSQL 16 + SpiceDB (PostgreSQL datastore)

## 專案結構

```text
.
├── docker-compose.yml       # PostgreSQL + SpiceDB + SpiceDB migration
├── infra/postgres/          # PostgreSQL 初始資料庫建立腳本 (permission_app & spicedb)
├── spicedb/schema.zed       # SpiceDB ReBAC Schema 定義
├── backend/                 # FastAPI 後端 (uv)
├── frontend/                # React + TypeScript 前端 (pnpm)
└── Makefile                 # 常用開發指令
```

## 快速啟動

### 1. 啟動 PostgreSQL 與 SpiceDB

```bash
make up
```

預設連線埠（可在根目錄 `.env` 調整）：
- **PostgreSQL**: `localhost:5432`（含 `permission_app` 與 `spicedb` 兩個資料庫）
- **SpiceDB gRPC**: `localhost:50051`
- **SpiceDB HTTP**: `localhost:8443`

### 2. 執行資料庫遷移與推送 SpiceDB Schema

```bash
make db-migrate
make schema-push
```

### 3. 啟動後端（Hot Reload）

```bash
make dev-backend
```

- API 文件 (Swagger): `http://localhost:8000/docs`
- 健康檢查: `http://localhost:8000/api/v1/health`
- 首次啟動時若 `users` 資料表為空，會自動建立預設初始帳號（可在 `backend/.env` 修改）：`admin` / `admin123`

### 4. 啟動前端（Hot Reload）

另開一個終端機：

```bash
make dev-frontend
```

- 前端開發伺服器: `http://localhost:5173`（已設定 `/api` proxy 指向 `http://localhost:8000`）

## 常用指令

- `make db-migrate`：執行 Alembic 資料庫遷移
- `make schema-push`：將 `spicedb/schema.zed` 推送到 SpiceDB
- `make test`：執行後端 pytest
- `make lint`：執行 Ruff、TypeScript typecheck 與 ESLint
- `make down`：停止並移除 Docker 容器
