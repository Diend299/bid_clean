# AI 清标工作台 — 项目进度与 PDF 处理说明

更新时间：以对仓库当前代码为准。

---

## 1. 总览：当前做到哪一步

| 蓝图阶段（参见 `plan.md`） | 状态 | 备注 |
|---------------------------|------|------|
| UDM（`schemas.py`） | 已落地 | `DocumentChunk`、`Bbox`、抽取/覆盖模型齐全；坐标约定见 `schemas.py` 注释 |
| 解析路由（多引擎） | **可选** | **`PDF_PARSER_ENGINE`**：`docling`（本地 Docling）或 **`mineru`**（[MinerU v4 云端](https://mineru.net/apiManage/docs) 批量上传 → zip → `content_list` → UDM）；`pymupdf_extract` / `pdfplumber` 仍未挂路由 |
| LLM 结构化抽取 | 已落地 | `POST /api/documents/{id}/extract`，`extract_tender_fields` + 窗口分片 |
| 前端 PDF + 溯源 | 已迭代 | **三栏 Allotment**；左侧 **react-pdf-highlighter**（pdf.js 4）+ bbox 高亮；中间 **`layout_chunks` + MarkdownViewer**；右侧字段与 `chunk_id` 联动 |
| 人工框选兜底 | 已落地 | `resolve-bbox`、`PATCH /fields`；Shift+拖拽探索溯源 / 字段「框选修正」 |
| 上传解析进度 UX | 已落地 | XHR 上传百分比 + 服务端解析等待条与计时 |
| 异步解析 / 作业队列 | **未做** | 仍为「单次 HTTP 阻塞至 Docling 完成」 |

---

## 2. PDF 处理路径

端到端：**浏览器 → FastAPI → 落盘 PDF →（Docling 或 MinerU）→ UDM → SQLite → 前端**。

由 **`PDF_PARSER_ENGINE`**（默认 `docling`）切换：

- **docling**：本地 `DocumentConverter`，`engine`=`docling`，`chunk_id` 形如 `page_{n}_layout_{i}`。  
- **mineru**：`POST /api/v4/file-urls/batch` → `PUT` PDF → 轮询 **`/api/v4/extract-results/batch/{batch_id}`** → 下载 **`full_zip_url`** → 解析 `content_list.json`（或 v2）；bbox 为 0–1000 归一化，按页 **MediaBox 宽高** 换算为 PDF point；`engine`=`mineru`，`chunk_id` 形如 `page_{n}_mineru_{i}`。

环境变量（MinerU）：`MINERU_API_TOKEN` 或 `MINERU_API_KEY`，`MINERU_MODEL_VERSION`（默认 `vlm`），及其它见 `backend/app/config.py`。  
**`PDF_PARSER_ENGINE`** 默认 **`auto`**（有 Token → MinerU，无 → Docling）；亦可显式 `mineru` / `docling`。  
**`GET /api/health`** 返回 `pdf_parser`（生效引擎）、`pdf_parser_config`、`mineru_token_configured`；**文档详情**含 `parser_engine`（如 `mineru` / `docling`）。

```mermaid
flowchart LR
  subgraph client [前端 Vite/React]
    A[选择 PDF]
    B[XHR 上传 multipart]
    C[进度条：上传百分比 + 解析等待]
    D[GET /api/documents/id]
    E[GET /api/documents/id/pdf]
    F[react-pdf-highlighter 渲染与高亮]
    G[MarkdownViewer 渲染 layout_chunks]
  end
  subgraph api [FastAPI]
    U[POST /api/documents/upload]
    R[parse_pdf_to_udm_async]
  end
  subgraph parse [解析二选一]
    D1[Docling]
    M1[MinerU v4 批量上传]
    MZ[zip 内 content_list]
  end
  subgraph store [存储]
    FS[(data/uploads/id.pdf)]
    DB[(SQLite documents 表 chunks_json)]
  end
  A --> B --> U
  U --> FS
  U --> R
  R --> D1
  R --> M1 --> MZ
  D1 --> DB
  MZ --> DB
  U -->|JSON id, chunk_count| C
  C --> D
  D --> G
  C --> E --> F
```

### 2.1 后端逐步说明

1. **`POST /api/documents/upload`**（`main.py`）  
   - 校验扩展名为 `.pdf`。  
   - 写入 `settings.data_dir / "uploads" / {doc_id}.pdf`。  
   - 调用 **`parse_pdf_to_udm_async(dest, mineru_data_id=doc_id)`**（`parsing/router.py`）。  
   - `PDF_PARSER_ENGINE=docling`：本地 Docling；**`mineru`**：云端异步解析 + zip 转 UDM。  
   - 将 `DocumentChunk` 列表序列化进 **`DocumentStore.create_document`**（SQLite `chunks_json`）。  
   - 返回 `id`、`original_name`、`chunk_count`。

2. **`Docling` 具体做什么**（`parsing/docling_extract.py`）  
   - `DocumentConverter().convert(pdf_path)` → 遍历文档项（**跳过 `PictureItem`**；**不遍历图片组** `traverse_pictures=False`）。  
   - `TextItem` → `type: text`，正文进 `content`；`TableItem` → `type: table`，`export_to_markdown(doc)` 进 `content`。  
   - 由 `provenance` + 页面 `size` 计算 **左上角原点 PDF 点坐标** `bbox`，与前端 pdf.js 高亮一致。  
   - `chunk_id` 形如 `page_{n}_layout_{i}`，`engine` 固定为 **`docling`**。

2b. **`MinerU 云端`（`mineru_client.py` / `mineru_udm.py`，需 `PDF_PARSER_ENGINE=mineru` + Token）  
   - [官方文档](https://mineru.net/apiManage/docs)：**`POST /api/v4/file-urls/batch`** → **`PUT`** 上传到返回的预签名 URL → **`GET /api/v4/extract-results/batch/{batch_id}`** 轮询至 `done` → 下载 **`full_zip_url`**。  
   - 从 zip 内优先读取 **`content_list.json`**（否则 **`content_list_v2.json`**），将 **0–1000 归一化 bbox** 按本地 PDF 各页宽高转为 PDF point。  
   - `chunk_id` 形如 `page_{n}_mineru_{i}`，`engine` 为 **`mineru`**。

3. **读回与衍生**  
   - **`GET /api/documents/{id}`**：返回原始 `chunks` + 为方便中间栏而生的 **`layout_chunks`**（每条把 `content` 映射为 **`markdown`** 字段，语义与内容相同）。  
   - **`GET /api/documents/{id}/pdf`**：`FileResponse` 原始上传文件。

4. **不经 Docling 的辅助路径（仍依赖已有 UDM）**  
   - **`POST /api/documents/{id}/extract`**：用已存 chunks 调 LLM。  
   - **`POST .../resolve-bbox`**：**几何相交**聚合与矩形重叠的 chunk 文本与 `source_chunk_ids`。  
   - **`PATCH .../fields`**：人工框选覆盖字段；空 `value` 时用 bbox 做 `resolve_text_from_bbox`。

### 2.2 前端逐步说明

1. 使用 **`postFormUpload`（XHR）** 调 **`/api/documents/upload`**：先显示上传百分比，字节发完后切换到「服务端解析」不确定进度条，并计时。开发环境下 **`/api` 由 Vite 代理到后端**（`vite.config.ts`）。  
2. 成功后 **`GET /api/documents/{id}`** 拉取 `chunks` / `layout_chunks` / `extraction` / `overrides`。  
3. PDF URL 一般为 **`/api/documents/{id}/pdf`**（或带 `VITE_API_BASE` 的绝对前缀）。  
4. **左侧**：`react-pdf-highlighter`，高亮位置使用 **`usePdfCoordinates: true`** 的后端 bbox。  
5. **中间**：按 `chunk_id` 锚点渲染 Markdown（GFM）；与左侧、右侧共用 **`activeChunkIds` 金线**。

### 2.3 坐标系（简述）

权威说明在 **`backend/app/models/schemas.py` 顶部注释**：PDF 点、左上原点、\(x\) 向右、\(y\) 向下，与 pdf.js/`convertToViewportRectangle` 对齐。

---

## 3. 与最初蓝图（`plan.md`）的差异

- **蓝图**：PyMuPDF 探测分页 + pdfplumber/Docling/MinerU 分流。  
- **现状**：`router` **二选一**：本地 **Docling** 或云端 **MinerU v4（见 `plan2.md`）**；未实现按页的 PyMuPDF/MinerU 自动分流。  
- **蓝图**：前端手写 pdf.js 画布。  
- **现状**：**react-pdf-highlighter**，底层仍为 pdf.js，Worker 与其依赖的 pdfjs 4.x 对齐。

---

## 4. 已知限制与运维提示

1. **解析与时间**：上传请求在服务端 **同步阻塞**直至解析结束（Docling 或 MinerU 轮询）；大文件可能 **数分钟**；MinerU 轮询可调 `MINERU_POLL_*`。  
2. **内存**：本地 Docling 可能出现 **`std::bad_alloc`**；换 **MinerU 云端** 可减轻本机内存压力，受云端配额与网络影响。  
3. **备选解析器**：`pymupdf_extract`、`pdfplumber` 相关脚本尚在仓库内，适合作为 **Docling 失败时的降级路径**（需在 `router.py` 中有策略地接入）。

---

## 5. 建议的近期迭代（路线图草案）

| 优先级 | 项 |
|--------|-----|
| P0 | 上传与解析 **异步化**（任务 ID + 轮询/SSE 进度与错误详情） |
| P1 | Docling 失败时 **降级**（如 PyMuPDF 文本块）或 **按页捕获异常** 继续出 UDM |
| P2 | 后端统一 **结构化日志**（文档 id、页码、异常栈、chunk 数） |
| P3 | 与 `plan3.md` 进一步对齐：右侧「探索框选」文本草案区、多 `chunk` 同时高亮等 |

---

## 6. 关键文件索引

| 用途 | 路径 |
|------|------|
| 上传与 API | `backend/app/main.py` |
| 解析入口 | `backend/app/parsing/router.py` |
| MinerU 云端 + zip → UDM | `backend/app/parsing/mineru_client.py`、`mineru_udm.py` |
| Docling → UDM | `backend/app/parsing/docling_extract.py` |
| 解析与 MinerU 相关配置 | `backend/app/config.py` |
| 数据模型 | `backend/app/models/schemas.py` |
| 存储 | `backend/app/storage/store.py` |
| bbox 兜底 | `backend/app/hitl/bbox_resolve.py` |
| LLM 抽取 | `backend/app/llm/extract.py` |
| 三栏与上传进度 | `frontend/src/App.tsx` |
| PDF 高亮封装 | `frontend/src/components/PdfHighlighterViewer.tsx` |
| 中间栏 | `frontend/src/components/MarkdownViewer.tsx` |
| XHR 上传 | `frontend/src/lib/postFormUpload.ts` |

---

*文档随实现变更时请同步更新本节与表格。*
