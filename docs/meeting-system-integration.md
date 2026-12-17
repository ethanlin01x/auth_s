# 權限系統串接會議

- **日期**：2026/__/__
- **與會**：LLM wiki、Canonical data、Chat system、PDP、Evaluate system、Platform FE
- **目標**：確認各系統的權限驗證分工、v0.5 SSO 串接的資料流、權限模型與 API 規格

---

## 1. 各系統的權限驗證分工

### 1.1 高階系統架構圖（草案）

```mermaid
flowchart LR
    User(["User"])
    Ext(["External data sources"])

    subgraph Platform["Platform"]
        FE["Platform FE"]
    end

    subgraph Services["Application Services"]
        Chat["Chat system"]
        Eval["Evaluate system"]
        Wiki["LLM wiki"]
    end

    subgraph Data["Data Layer"]
        Canon["Canonical data system"]
    end

    subgraph Authz["Authorization"]
        PDP["PDP<br/>(SpiceDB)"]
    end

    User --> FE

    FE -->|"① Query data"| Wiki
    Wiki -->|"① Get user's accessible resources"| PDP

    FE -->|"② Check edit permission before upload"| PDP

    FE -->|"③ Chat"| Chat
    Chat -->|"③ Get resource permissions"| Wiki

    FE -->|"④ Evaluate"| Eval
    Eval -->|"④ Check data permissions"| Wiki

    FE -->|"⑤ Internal: ingest data"| Canon
    Ext -->|"⑥ External: import data"| Canon
    Canon -->|"⑤⑥ Check permissions"| PDP
```

| # | 流程 | 呼叫鏈 | 可能用到的 API |
|---|---|---|---|
| ① | 查詢資料 | FE → LLM wiki → PDP | `lookupresource` |
| ② | 上傳前檢查編輯權限 | FE → PDP | `check`（`edit`） |
| ③ | 對話 | FE → Chat → LLM wiki →（PDP） | `lookupresource` / `checkbulk` |
| ④ | 評測 | FE → Evaluate → LLM wiki →（PDP） | `checkbulk` |
| ⑤ | 內部送入資料 | FE → Canonical → PDP | `check` + `write/object` |
| ⑥ | 外部資料匯入 | 外部來源 → Canonical → PDP | `write/object` / `write/relation` |

**圖上待確認**
- [ ] Chat、Evaluate 都透過 LLM wiki 查權限，不直接打 PDP？這樣 LLM wiki 就是唯一的權限查詢入口，它的可用性要特別注意
- [ ] Chat、Evaluate 呼叫 LLM wiki 時，使用者身分怎麼往下傳（轉傳使用者 token，還是用 APP API key 加上 user 參數）？
- [ ] ② FE 已經檢查過編輯權限，⑤ Canonical 收到資料時還要再檢查一次嗎？（建議要，不能只靠 FE 擋）
- [ ] ⑥ 外部匯入沒有使用者身分，Canonical 用什麼身分寫入？匯入後權限由誰設定（例如綁在 TKMS 底下）？
- [ ] Canonical 送 object 到 PDP（`write/object`）是同步呼叫，還是透過事件或佇列？

### 1.2 分工表

| 系統 | 角色（PEP / PDP / 純呼叫方） | 驗證時機（每次請求 / 批次 / 快取） | 呼叫的 API | 負責人 |
|---|---|---|---|---|
| LLM wiki | | | | |
| Canonical data | | | | |
| Chat system | | | | |
| PDP | 決策中心（SpiceDB） | — | — | |
| Evaluate system | | | | |
| Platform FE | | | | |

**待確認**
- [ ] 每個系統是自己呼叫 PDP 驗證，還是靠上游已經過濾好的結果？
- [ ] Chat system 用 RAG 撈資料時，要在撈之前過濾（lookup）還是撈完再過濾（check bulk）？
- [ ] Platform FE 只負責顯示和隱藏，還是也要驗證？（建議只看 API 回傳結果，FE 不自行判斷）

---

## 2. v0.5 SSO 認證串接

### 2.1 現有資料要由誰匯入？
- [ ] 使用者／群組：從 SSO（IdP）同步，還是第一次登入時才建立（JIT）？
- [ ] 既有的資料權限關係：由哪個系統、用什麼格式匯入？要一次性匯入還是可以重跑？
- [ ] 匯入前要不要先清洗資料？衝突時以誰為準？

### 2.2 之後由誰寫入？
- [ ] 新增或修改資料時，由誰呼叫 `write/object`、`write/relation`？
- [ ] 權限的 source of truth 在 PDP，還是在資料來源系統（例如 TKMS）？
- [ ] 刪除資料、人員離職、群組異動時，如何同步？

| 資料類型 | 初始匯入負責方 | 之後寫入負責方 | 同步方式（即時 / 批次） |
|---|---|---|---|
| User / Group | | | |
| Source | | | |
| Resource | | | |
| Document | | | |
| 權限關係 | | | |

---

## 3. 資料權限等級

| 權限 | 定義 | 包含 |
|---|---|---|
| `view` | 讀取或檢索資料 | — |
| `edit` | 修改內容 | view |
| `manage` | 授權或撤銷他人權限 | edit、view |
| `own` | 擁有者，可刪除或轉移 | manage、edit、view |

**待確認**
- [ ] 四個等級是否由高到低依序包含（own ⊃ manage ⊃ edit ⊃ view）？
- [ ] `manage` 能不能授出 `own`？
- [ ] 要固定這四個，還是保留各 Source 自訂動作的彈性？
  > 現況：schema 用的是通用的 `data_permission`，支援各 Source 自訂動作（例如 `export`），目前沒有固定的四級階層。

---

## 4. Data object 格式

```
Source
 └── Resource
      └── Document
```

- 下層自動繼承上層的權限（只做向下、正向的繼承）
  > 現況：已經透過 `parent->allowed` 實作。

**討論**
- **Resource 的定義**：從 TKMS 來的資料，權限之後一律綁在 TKMS 底下，新增或修改資料都跟 TKMS 連動
  - [ ] TKMS 對應到 Source 還是 Resource？
  - [ ] TKMS 自己的權限異動要怎麼同步過來（推或拉、頻率）？
  - [ ] 要不要允許在 TKMS 繼承之外另外加授權（例如單一 Document 分享給某人）？
- **KP**：_（待補充說明）_
- [ ] 要不要支援否定權限（deny，或排除某個子節點）？目前只做正向繼承
- [ ] Object ID 的命名規則（例如 `{system}:{type}:{id}`），避免跨系統撞號

---

## 5. API 規格

原則：**盡量 follow SpiceDB 的語意與命名**

| API | 用途 | 對應 SpiceDB |
|---|---|---|
| `check` | 單筆：某 subject 對某 object 有沒有某權限 | `CheckPermission` |
| `checkbulk` | 批次檢查（RAG 結果過濾） | `CheckBulkPermissions` |
| `lookupresource` | 列出某 subject 可存取的 objects（預先過濾） | `LookupResources` |
| `write/object` | 建立或更新 data object（含 parent） | `WriteRelationships`（parent） |
| `write/relation` | 授權或撤銷 | `WriteRelationships` |

**想討論**
- [ ] Request / response 格式：直接沿用 SpiceDB 的 `resource / permission / subject` 結構？
- [ ] 一致性：要不要讓呼叫方傳 ZedToken，避免剛寫入就讀不到？
- [ ] `checkbulk`、`lookupresource` 的筆數上限與分頁
- [ ] 錯誤碼與逾時：見第 6 節
- [ ] **Authentication 和 authorization 分開**
  - Authentication 放在 gateway（K8s + Kong？）處理 SSO token 和 API key
  - PDP 只負責 authorization，從 header 拿身分
  - [ ] Kong 傳給後端的身分 header 格式、信任邊界（只接受從 gateway 進來的流量）

> 現況：目前有 `/api/v1/pdp/data/check`、`app-check`、`permissions`、`user-permissions` 等 API，需要決定要改成 SpiceDB 風格，還是加一層對應。

---

## 6. Error code 規範與處理流程

> 現況：後端直接用 FastAPI `HTTPException`，只回 HTTP status 加上一段 `detail` 文字（主要是 404、409、401、403、422），沒有統一的 error code 欄位，呼叫方無法用程式判斷錯誤原因。

### 6.1 討論流程

1. **先分清楚「拒絕」和「錯誤」**：`check` 的結果是不允許時，算正常回應（HTTP 200、`allowed: false`），還是回 403？
2. **訂出統一的錯誤回應格式**（見 6.2）
3. **列出錯誤分類與 error code**（見 6.3），各系統確認自己會遇到哪些
4. **決定呼叫方怎麼處理**：哪些要重試、哪些 fail-closed、哪些要提示使用者
5. **Gateway（Kong）和 PDP 的錯誤怎麼分**：401 由 gateway 回，403 以後由 PDP 回？兩邊格式要一致
6. **批次 API 的部分失敗**：`checkbulk` 某幾筆失敗時，整批回錯，還是逐筆帶 error？
7. **記錄與追查**：每次回應帶 `request_id`，各系統的 log 都要記下來，方便串起來查
8. **定案以後**：寫進 integration guide，排入實作時程

### 6.2 回應格式（草案）

```json
{
  "error": {
    "code": "PERMISSION_OBJECT_NOT_FOUND",
    "message": "Resource 'tkms:resource:123' does not exist",
    "request_id": "c0a8...",
    "details": {}
  }
}
```

- [ ] `code` 用字串常數（例如 `PERMISSION_OBJECT_NOT_FOUND`）還是數字碼（例如 `40401`）？
- [ ] `message` 給開發者看就好，還是也要能直接顯示給使用者（需要多語系）？

### 6.3 錯誤分類（草案）

| HTTP | 類別 | Error code 範例 | 呼叫方處理 | 可重試 |
|---|---|---|---|---|
| 400 / 422 | 請求格式錯誤 | `INVALID_REQUEST`、`UNKNOWN_PERMISSION` | 修正呼叫方程式 | 否 |
| 401 | 未認證（token 或 API key 無效、過期） | `UNAUTHENTICATED`、`TOKEN_EXPIRED` | 重新登入或換 token | 換 token 後可以 |
| 403 | 呼叫方沒有權限呼叫這支 API（不是查詢結果的拒絕） | `CALLER_FORBIDDEN` | 檢查 APP 設定 | 否 |
| 404 | 找不到 object 或 subject | `OBJECT_NOT_FOUND`、`SUBJECT_NOT_FOUND` | 一律視為拒絕？還是先補寫 object？ | 否 |
| 409 | 寫入衝突（重複建立、parent 不一致） | `OBJECT_ALREADY_EXISTS`、`PARENT_CONFLICT` | 改成更新，或先讀再寫 | 視情況 |
| 429 | 超過流量限制 | `RATE_LIMITED` | 依 `Retry-After` 退避 | 是 |
| 503 / 504 | PDP 或 SpiceDB 無法使用、逾時 | `PDP_UNAVAILABLE`、`PDP_TIMEOUT` | **fail-closed**（預設拒絕）？ | 是（退避） |

**待確認**
- [ ] PDP 掛掉時，各系統一律 fail-closed？有沒有系統需要例外（例如 Evaluate system 的離線批次）？
- [ ] 查詢 object 不存在時回 404，還是回 `allowed: false`？（回 404 等於透露資料存在與否）
- [ ] 逾時要設多久？重試次數上限多少？
- [ ] Error code 清單由誰維護、放在哪裡（integration guide 或 OpenAPI）？

---

## 7. 後續時程

- [ ] **2026/02 前**：補上 APP 層級的權限設定，並完成 GAM 綁定
- [ ] _其他里程碑待補_

---

## 會議決議

| # | 決議 | 備註 |
|---|---|---|
| 1 | | |

## Action Items

| # | 項目 | 負責人 | 期限 |
|---|---|---|---|
| 1 | | | |
