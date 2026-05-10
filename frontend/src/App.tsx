import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { Allotment } from 'allotment'
import 'allotment/dist/style.css'

import { PdfHighlighterViewer, type ChunkHighlight } from './components/PdfHighlighterViewer'
import { RequiredChecklistSettings } from './components/RequiredChecklistSettings'
import { StructuredMarkdownViewer, type LayoutChunkView } from './components/StructuredMarkdownViewer'
import type { ClearingModelId } from './lib/clearingModelStorage'
import { CLEARING_MODEL_OPTIONS, loadClearingModel, saveClearingModel } from './lib/clearingModelStorage'
import { pdfTocFromChunks } from './lib/pdfOutlineFromChunks'
import { postFormUploadJson } from './lib/postFormUpload'
import {
  loadRequiredChecklist,
  saveRequiredChecklist,
  type RequiredFieldDef,
} from './lib/requiredChecklistStorage'

const API_BASE = import.meta.env.VITE_API_BASE ?? ''

type PdfIngestState =
  | {
      fileName: string
      stage: 'uploading'
      uploadPercent: number | null
      startedAt: number
    }
  | {
      fileName: string
      stage: 'parsing'
      uploadPercent: 100
      startedAt: number
      parseStartedAt: number
    }

type Bbox = { x0: number; y0: number; x1: number; y1: number }

type Chunk = {
  chunk_id: string
  page_num: number
  type: string
  content: string
  bbox: Bbox
  engine: string
}

type ExtractionField = {
  value: string
  source_chunk_ids: string[]
  confidence: 'high' | 'medium' | 'low'
}

type TenderInsightItem = {
  category: string
  title: string
  summary: string
  source_chunk_ids: string[]
  confidence: 'high' | 'medium' | 'low'
}

type NamedChecklistRow = {
  field_key: string
  value: string
  source_chunk_ids: string[]
  confidence: 'high' | 'medium' | 'low'
}

type Extraction = {
  tender_name?: ExtractionField | null
  bidder_name?: ExtractionField | null
  budget_amount?: ExtractionField | null
  project_duration?: ExtractionField | null
  deposit_amount?: ExtractionField | null
  required_checklist_extractions?: NamedChecklistRow[] | null
  /** 服务端写入的本次清标模型 slug */
  clearing_model?: string | null
  discretionary_insights?: TenderInsightItem[] | null
}

type Override = {
  field_key: string
  value: string
  bbox: Bbox
  source_chunk_ids: string[]
  human_verified: boolean
}

const LEGACY_FIELD_LABELS: Record<string, string> = {
  tender_name: '招标项目名称',
  bidder_name: '投标人名称',
  budget_amount: '预算金额',
  project_duration: '工期',
  deposit_amount: '投标保证金',
}

function checklistLabel(defs: RequiredFieldDef[], fieldKey: string): string {
  return defs.find((d) => d.field_key === fieldKey)?.label_zh ?? LEGACY_FIELD_LABELS[fieldKey] ?? fieldKey
}

function isExtractionField(x: unknown): x is ExtractionField {
  return !!x && typeof x === 'object' && 'value' in x && 'confidence' in x && 'source_chunk_ids' in x
}

type DocumentHistoryItem = {
  id: string
  original_name: string
  created_at: string
  chunk_count: number
  parser_engine: string | null
}

function formatDocTime(iso: string) {
  if (!iso) return ''
  const d = new Date(iso)
  return Number.isNaN(d.getTime()) ? iso : d.toLocaleString('zh-CN', { dateStyle: 'short', timeStyle: 'short' })
}

function mergeField(
  extraction: Extraction | null,
  overrides: Override[],
  fieldKey: string,
): (ExtractionField & { human_verified?: boolean }) | null {
  const ov = overrides.find((o) => o.field_key === fieldKey)
  if (ov) {
    return {
      value: ov.value,
      source_chunk_ids: ov.source_chunk_ids,
      confidence: 'high',
      human_verified: ov.human_verified,
    }
  }
  const fromCheck = extraction?.required_checklist_extractions?.find((e) => e.field_key === fieldKey)
  if (fromCheck && (fromCheck.value || '').trim()) {
    return {
      value: fromCheck.value,
      source_chunk_ids: fromCheck.source_chunk_ids,
      confidence: fromCheck.confidence,
      human_verified: false,
    }
  }
  const legacyRaw =
    extraction && fieldKey in (extraction as object)
      ? (extraction as Record<string, unknown>)[fieldKey]
      : undefined
  if (isExtractionField(legacyRaw)) {
    return { ...legacyRaw, human_verified: false }
  }
  return null
}

function chunksToLayout(chunks: Chunk[]): LayoutChunkView[] {
  return chunks.map((c) => ({
    chunk_id: c.chunk_id,
    type: c.type,
    markdown: c.content,
    page_num: c.page_num,
  }))
}

export default function App() {
  const [docId, setDocId] = useState<string | null>(null)
  const [originalName, setOriginalName] = useState<string>('')
  const [chunks, setChunks] = useState<Chunk[]>([])
  const [layoutChunks, setLayoutChunks] = useState<LayoutChunkView[]>([])
  const [extraction, setExtraction] = useState<Extraction | null>(null)
  const [overrides, setOverrides] = useState<Override[]>([])
  const [busy, setBusy] = useState(false)
  const [msg, setMsg] = useState<string | null>(null)

  const [selectedField, setSelectedField] = useState<string | null>(null)
  const [selectFieldKey, setSelectFieldKey] = useState<string | null>(null)
  const [requiredDefs, setRequiredDefs] = useState<RequiredFieldDef[]>(() => loadRequiredChecklist())
  const [extractModel, setExtractModel] = useState<ClearingModelId>(() => loadClearingModel())
  const [appPage, setAppPage] = useState<'workspace' | 'checklist'>('workspace')
  /** PDF 左栏：`page-width` 自适应栏宽；manual 时为固定缩放（倍率防抖后作用于 viewer） */
  const [pdfFitMode, setPdfFitMode] = useState<'width' | 'manual'>('width')
  const [manualScale, setManualScale] = useState(1.25)
  const [committedManualScale, setCommittedManualScale] = useState(1.25)
  const pdfScaleCommitTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null)
  const [verified, setVerified] = useState<Record<string, boolean>>({})
  const [selectedInsightKey, setSelectedInsightKey] = useState<string | null>(null)

  const [activeChunkIds, setActiveChunkIds] = useState<string[]>([])
  /** 仅在点击右侧字段溯源时点亮 PDF 上的块高亮（中间栏点选不改变此项） */
  const [pdfTraceChunkIds, setPdfTraceChunkIds] = useState<string[]>([])
  const [jumpPdfToChunkId, setJumpPdfToChunkId] = useState<string | null>(null)
  const [showPdfPane, setShowPdfPane] = useState(true)
  const [showMdPane, setShowMdPane] = useState(true)
  /** 有目录条目时可折叠；隐藏时不渲染侧边栏，不占占位 */
  const [showPdfToc, setShowPdfToc] = useState(true)
  /** 上传字节进度 + 后端解析等待（Docling / MinerU） */
  const [pdfIngest, setPdfIngest] = useState<PdfIngestState | null>(null)
  const [ingestClock, setIngestClock] = useState(0)
  /** GET /api/health 返回的生效引擎：mineru | docling */
  const [serverPdfParser, setServerPdfParser] = useState<string | null>(null)
  const [documentParserEngine, setDocumentParserEngine] = useState<string | null>(null)
  const [historyItems, setHistoryItems] = useState<DocumentHistoryItem[]>([])
  const [resultsSubdirHint, setResultsSubdirHint] = useState('result')

  const pdfUrl = docId ? `${API_BASE}/api/documents/${docId}/pdf` : ''

  const refreshHistory = useCallback(async () => {
    try {
      const r = await fetch(`${API_BASE}/api/documents`)
      if (!r.ok) return
      const d = (await r.json()) as { items?: DocumentHistoryItem[]; results_subdir?: string }
      setHistoryItems(Array.isArray(d.items) ? d.items : [])
      if (typeof d.results_subdir === 'string') setResultsSubdirHint(d.results_subdir)
    } catch {
      /* ignore */
    }
  }, [])

  useEffect(() => {
    void refreshHistory()
  }, [refreshHistory])

  useEffect(() => {
    setPdfFitMode('width')
    setManualScale(1.25)
    setCommittedManualScale(1.25)
    setShowPdfToc(true)
  }, [docId])

  useEffect(() => {
    return () => {
      if (pdfScaleCommitTimerRef.current) window.clearTimeout(pdfScaleCommitTimerRef.current)
    }
  }, [])

  const onManualScaleSlider = useCallback((v: number) => {
    setManualScale(v)
    if (pdfScaleCommitTimerRef.current) window.clearTimeout(pdfScaleCommitTimerRef.current)
    pdfScaleCommitTimerRef.current = window.setTimeout(() => setCommittedManualScale(v), 200)
  }, [])

  const onManualScaleCommit = useCallback((v: number) => {
    if (pdfScaleCommitTimerRef.current) window.clearTimeout(pdfScaleCommitTimerRef.current)
    pdfScaleCommitTimerRef.current = null
    setManualScale(v)
    setCommittedManualScale(v)
  }, [])

  const pdfScaleProps = useMemo((): { pdfScaleValue: string; pdfScaleKey: string } => {
    if (pdfFitMode === 'width') {
      return { pdfScaleValue: 'page-width', pdfScaleKey: `${pdfUrl}::pw` }
    }
    return {
      pdfScaleValue: committedManualScale.toFixed(4),
      pdfScaleKey: `${pdfUrl}::${committedManualScale.toFixed(3)}`,
    }
  }, [pdfFitMode, pdfUrl, committedManualScale])

  const highlights: ChunkHighlight[] = useMemo(
    () =>
      chunks.map((c) => ({
        chunk_id: c.chunk_id,
        page_num: c.page_num,
        bbox: c.bbox,
      })),
    [chunks],
  )

  const pdfToc = useMemo(() => pdfTocFromChunks(chunks), [chunks])

  const applyFieldTrace = useCallback((ids: string[]) => {
    const unique = [...new Set(ids.filter(Boolean))]
    setActiveChunkIds(unique)
    setPdfTraceChunkIds(unique)
    setJumpPdfToChunkId(unique[0] ?? null)
  }, [])

  const clearDocumentTrace = useCallback(() => {
    setActiveChunkIds([])
    setPdfTraceChunkIds([])
    setJumpPdfToChunkId(null)
    setSelectedInsightKey(null)
  }, [])

  useEffect(() => {
    const id = activeChunkIds[0]
    if (!id) return
    requestAnimationFrame(() => {
      document.getElementById(`md-node-${id}`)?.scrollIntoView({ behavior: 'smooth', block: 'center' })
    })
  }, [activeChunkIds])

  useEffect(() => {
    if (!pdfIngest) return
    const id = window.setInterval(() => setIngestClock((c) => c + 1), 500)
    return () => clearInterval(id)
  }, [pdfIngest])

  useEffect(() => {
    void fetch(`${API_BASE}/api/health`)
      .then((r) => r.json())
      .then((d: { pdf_parser?: string | null }) => {
        setServerPdfParser(typeof d.pdf_parser === 'string' ? d.pdf_parser : null)
      })
      .catch(() => setServerPdfParser(null))
  }, [])

  const loadDocument = useCallback(async (id: string) => {
    const r = await fetch(`${API_BASE}/api/documents/${id}`)
    if (!r.ok) throw new Error(await r.text())
    const data = await r.json()
    const rawChunks: Chunk[] = data.chunks ?? []
    setChunks(rawChunks)
    const layouts: LayoutChunkView[] = data.layout_chunks?.length
      ? (data.layout_chunks as LayoutChunkView[])
      : chunksToLayout(rawChunks)
    setLayoutChunks(layouts)
    setExtraction(data.extraction ?? null)
    setOverrides(data.overrides ?? [])
    setDocumentParserEngine(
      typeof data.parser_engine === 'string' ? data.parser_engine : null,
    )
  }, [])

  const openHistoryDocument = useCallback(
    async (id: string, name: string) => {
      setMsg(null)
      setDocumentParserEngine(null)
      setPdfIngest(null)
      setDocId(id)
      setOriginalName(name)
      clearDocumentTrace()
      await loadDocument(id)
    },
    [loadDocument, clearDocumentTrace],
  )

  const onUpload = async (file: File | null) => {
    if (!file) return
    setDocumentParserEngine(null)
    setMsg(null)
    const startedAt = Date.now()
    setPdfIngest({
      fileName: file.name,
      stage: 'uploading',
      uploadPercent: 0,
      startedAt,
    })
    try {
      const fd = new FormData()
      fd.append('file', file)
      const data = await postFormUploadJson<{
        id: string
        original_name?: string
        chunk_count?: number
      }>(`${API_BASE}/api/documents/upload`, fd, (e) => {
        if (e.kind === 'upload') {
          const pct =
            e.total != null && e.total > 0 ? Math.min(100, Math.round((100 * e.loaded) / e.total)) : null
          setPdfIngest((prev) =>
            prev && prev.stage === 'uploading' ? { ...prev, uploadPercent: pct } : prev,
          )
        } else {
          setPdfIngest((prev) =>
            prev && prev.stage === 'uploading'
              ? {
                  fileName: prev.fileName,
                  stage: 'parsing',
                  uploadPercent: 100,
                  startedAt: prev.startedAt,
                  parseStartedAt: Date.now(),
                }
              : prev,
          )
        }
      })
      setDocId(data.id)
      setOriginalName(file.name)
      clearDocumentTrace()
      setPdfIngest(null)
      await loadDocument(data.id)
      await refreshHistory()
    } catch (e) {
      setMsg(e instanceof Error ? e.message : String(e))
      setPdfIngest(null)
    }
  }

  const onExtract = async () => {
    if (!docId) return
    setBusy(true)
    setMsg(null)
    try {
      const r = await fetch(`${API_BASE}/api/documents/${docId}/extract`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          clearing_model: extractModel,
          required_fields: requiredDefs.map(({ field_key, label_zh }) => ({ field_key, label_zh })),
        }),
      })
      if (!r.ok) throw new Error(await r.text())
      const data = await r.json()
      setExtraction(data.extraction ?? null)
      await loadDocument(docId)
    } catch (e) {
      setMsg(e instanceof Error ? e.message : String(e))
    } finally {
      setBusy(false)
    }
  }

  const onFieldClick = (key: string) => {
    setSelectedInsightKey(null)
    setSelectedField(key)
    const f = mergeField(extraction, overrides, key)
    const ids = f?.source_chunk_ids ?? []
    applyFieldTrace(ids)
  }

  const onSelectBbox = async (pageNum: number, bbox: Bbox) => {
    if (!docId || !selectFieldKey) return
    setBusy(true)
    setMsg(null)
    try {
      const r = await fetch(`${API_BASE}/api/documents/${docId}/fields`, {
        method: 'PATCH',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          field_key: selectFieldKey,
          page_num: pageNum,
          bbox,
          value: '',
          source_chunk_ids: [],
          human_verified: true,
        }),
      })
      if (!r.ok) throw new Error(await r.text())
      const data = await r.json()
      setOverrides(data.overrides ?? [])
      setSelectFieldKey(null)
      await loadDocument(docId)
    } catch (e) {
      setMsg(e instanceof Error ? e.message : String(e))
    } finally {
      setBusy(false)
    }
  }

  const handleAreaBbox = async (pageNum: number, bbox: Bbox) => {
    if (!docId) return
    if (selectFieldKey) {
      await onSelectBbox(pageNum, bbox)
      return
    }
    setBusy(true)
    setMsg(null)
    try {
      const r = await fetch(`${API_BASE}/api/documents/${docId}/resolve-bbox`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ page_num: pageNum, bbox }),
      })
      if (!r.ok) throw new Error(await r.text())
      const data = await r.json()
      const ids: string[] = data.source_chunk_ids ?? []
      if (ids.length) {
        setActiveChunkIds(ids)
        setPdfTraceChunkIds([])
        setJumpPdfToChunkId(null)
        const preview = typeof data.text === 'string' ? data.text.replace(/\s+/g, ' ').slice(0, 120) : ''
        setMsg(preview ? `框选溯源：「${preview}${preview.length >= 120 ? '…' : ''}」` : '已定位到重叠版面块')
      } else {
        setMsg('该选区未与任何版面块相交，可换区域或先运行解析')
      }
    } catch (e) {
      setMsg(e instanceof Error ? e.message : String(e))
    } finally {
      setBusy(false)
    }
  }

  const confirmHuman = async (key: string) => {
    if (!docId) return
    const f = mergeField(extraction, overrides, key)
    if (!f) return
    const existingOv = overrides.find((o) => o.field_key === key)
    const firstChunk = f.source_chunk_ids.length
      ? chunks.find((c) => c.chunk_id === f.source_chunk_ids[0])
      : undefined
    const bbox = existingOv?.bbox ?? firstChunk?.bbox
    const pageNum = firstChunk?.page_num ?? 1
    if (!bbox) {
      setVerified((v) => ({ ...v, [key]: true }))
      return
    }
    setBusy(true)
    try {
      const r = await fetch(`${API_BASE}/api/documents/${docId}/fields`, {
        method: 'PATCH',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          field_key: key,
          page_num: pageNum,
          bbox,
          value: f.value,
          source_chunk_ids: f.source_chunk_ids,
          human_verified: true,
        }),
      })
      if (!r.ok) throw new Error(await r.text())
      const data = await r.json()
      setOverrides(data.overrides ?? [])
      setVerified((v) => ({ ...v, [key]: true }))
      await loadDocument(docId)
    } catch (e) {
      setMsg(e instanceof Error ? e.message : String(e))
    } finally {
      setBusy(false)
    }
  }

  const discretionaryInsights: TenderInsightItem[] = useMemo(() => {
    const raw = extraction?.discretionary_insights
    return Array.isArray(raw) ? raw : []
  }, [extraction])

  const ingestTotalSec = pdfIngest ? Math.floor((Date.now() - pdfIngest.startedAt) / 1000) : 0
  const ingestParseSec =
    pdfIngest && pdfIngest.stage === 'parsing'
      ? Math.floor((Date.now() - pdfIngest.parseStartedAt) / 1000)
      : 0

  if (appPage === 'checklist') {
    return (
      <div className="flex h-[100dvh] min-h-0 flex-col overflow-auto bg-zinc-100 text-zinc-900">
        <div className="shrink-0 border-b border-zinc-200 bg-white px-4 py-2">
          <button
            type="button"
            className="text-sm text-zinc-600 hover:text-zinc-900"
            onClick={() => setAppPage('workspace')}
          >
            ← 返回工作台
          </button>
        </div>
        <RequiredChecklistSettings
          initial={requiredDefs}
          onSave={(items) => {
            saveRequiredChecklist(items)
            setRequiredDefs(items)
            setAppPage('workspace')
          }}
          onCancel={() => setAppPage('workspace')}
        />
      </div>
    )
  }

  return (
    <div className="flex h-[100dvh] min-h-0 flex-col overflow-hidden bg-zinc-100 text-zinc-900">
      <header className="shrink-0 border-b border-zinc-200 bg-white px-4 py-2 shadow-sm">
        <h1 className="text-lg font-semibold">AI 清标工作台</h1>
        <p className="text-xs text-zinc-500">
          PDF 目录跳转章节 · 中间栏版面阅读 · 右侧字段可追溯至 PDF 块
        </p>
      </header>

      <div className="flex shrink-0 flex-wrap items-center gap-1.5 border-b border-zinc-200 bg-white px-3 py-1.5">
        <label
          className={`rounded bg-zinc-900 px-3 py-1.5 text-sm text-white hover:bg-zinc-800 ${pdfIngest ? 'cursor-wait opacity-60 pointer-events-none' : 'cursor-pointer'}`}
        >
          {pdfIngest ? '上传/解析进行中…' : '上传 PDF'}
          <input
            type="file"
            accept="application/pdf"
            className="hidden"
            disabled={!!pdfIngest}
            onChange={(e) => void onUpload(e.target.files?.[0] ?? null)}
          />
        </label>
        {docId && (
          <span className="truncate text-xs text-zinc-500" title={originalName}>
            {originalName} · id={docId.slice(0, 8)}…
            {documentParserEngine ? (
              <span className="ml-1 font-mono text-[10px] text-emerald-700">
                · UDM/{documentParserEngine}
              </span>
            ) : null}
          </span>
        )}
        {!docId && serverPdfParser ? (
          <span className="text-[10px] font-mono text-zinc-500">默认解析：{serverPdfParser}</span>
        ) : null}
        <label className="flex min-w-0 max-w-[min(100vw-6rem,22rem)] shrink-0 items-center gap-1.5">
          <span className="shrink-0 whitespace-nowrap text-[11px] text-zinc-500">
            解析记录{historyItems.length ? ` (${historyItems.length})` : ''}
          </span>
          <select
            className="min-w-[9rem] max-w-[min(18rem,calc(100vw-8rem))] flex-1 cursor-pointer truncate rounded border border-zinc-300 bg-zinc-50 px-1.5 py-1 text-left text-[11px] text-zinc-800 shadow-sm hover:border-zinc-400 focus:border-amber-400 focus:outline-none focus:ring-1 focus:ring-amber-300 disabled:cursor-not-allowed disabled:opacity-50"
            title={`服务端留档：backend/data/${resultsSubdirHint}/<文档 id>/（含 PDF、快照、MinerU 在 mineru/）`}
            value={docId || ''}
            disabled={!!pdfIngest}
            onChange={(e) => {
              const id = e.target.value
              if (!id || id === docId) return
              const h = historyItems.find((x) => x.id === id)
              if (h) void openHistoryDocument(h.id, h.original_name)
            }}
          >
            <option value="">
              {historyItems.length ? '— 选择历史文档 —' : '暂无解析记录，请先上传'}
            </option>
            {docId && !historyItems.some((h) => h.id === docId) ? (
              <option value={docId} title={originalName || docId}>
                {originalName ? `${originalName.slice(0, 48)}${originalName.length > 48 ? '…' : ''}` : docId}（当前）
              </option>
            ) : null}
            {historyItems.map((h) => {
              const t = formatDocTime(h.created_at)
              const eng = h.parser_engine ? ` · ${h.parser_engine}` : ''
              const label = `${h.original_name.slice(0, 48)}${h.original_name.length > 48 ? '…' : ''} · ${t}${eng}`
              return (
                <option
                  key={h.id}
                  value={h.id}
                  title={`${h.original_name}\n${t} · ${h.chunk_count} 块${eng}\nid: ${h.id}`}
                >
                  {label}
                </option>
              )
            })}
          </select>
        </label>
        <span className="mx-1 h-4 w-px bg-zinc-200" />
        <button
          type="button"
          className={`rounded px-2 py-1 text-xs ${showPdfPane ? 'bg-amber-100 text-amber-900' : 'bg-zinc-100 text-zinc-600'}`}
          onClick={() => setShowPdfPane((v) => !v)}
        >
          {showPdfPane ? '隐藏 PDF' : '显示 PDF'}
        </button>
        <button
          type="button"
          className={`rounded px-2 py-1 text-xs ${showMdPane ? 'bg-amber-100 text-amber-900' : 'bg-zinc-100 text-zinc-600'}`}
          onClick={() => setShowMdPane((v) => !v)}
        >
          {showMdPane ? '隐藏 Markdown' : '显示 Markdown'}
        </button>
        <button
          type="button"
          className="rounded px-2 py-1 text-xs bg-zinc-100 text-zinc-700 hover:bg-zinc-200"
          onClick={() => setAppPage('checklist')}
        >
          必查项清单
        </button>
        <label className="flex items-center gap-1 text-[11px] text-zinc-600">
          清标模型
          <select
            className="max-w-[11rem] rounded border border-zinc-300 bg-white px-1.5 py-0.5 font-mono text-[10px]"
            value={extractModel}
            disabled={!!busy || !!pdfIngest}
            onChange={(e) => {
              const v = e.target.value as ClearingModelId
              setExtractModel(v)
              saveClearingModel(v)
            }}
          >
            {CLEARING_MODEL_OPTIONS.map((o) => (
              <option key={o.id} value={o.id}>
                {o.label}
              </option>
            ))}
          </select>
        </label>
        {selectFieldKey && (
          <span className="rounded bg-blue-100 px-2 py-0.5 text-xs text-blue-900">
            框选修正：{checklistLabel(requiredDefs, selectFieldKey)} — 在 PDF 上拖拽矩形
          </span>
        )}
        {!selectFieldKey && (
          <span className="text-[11px] text-zinc-500">探索：Shift + 在 PDF 上拖拽可在中间栏定位对应块（不跳转 PDF）</span>
        )}
      </div>

      {pdfIngest ? (
        <div
          className="shrink-0 border-b border-amber-200 bg-amber-50 px-4 py-3 text-sm text-amber-950"
          data-ingest-clock={ingestClock}
        >
          <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1">
            <span className="font-medium">
              {pdfIngest.stage === 'uploading'
                ? '正在上传 PDF …'
                : serverPdfParser === 'mineru'
                  ? '正在解析版面（MinerU 云端 v4）…'
                  : '正在解析版面（本地 Docling）…'}
            </span>
            <span className="text-xs opacity-90">
              文件：{pdfIngest.fileName.slice(0, 48)}
              {pdfIngest.fileName.length > 48 ? '…' : ''}
            </span>
            <span className="font-mono text-xs tabular-nums" aria-live="polite">
              总已用时：{ingestTotalSec}s
              {pdfIngest.stage === 'parsing' ? ` · 解析阶段：${ingestParseSec}s` : null}
            </span>
          </div>
          <p className="mt-1 text-xs text-amber-900/80">
            {serverPdfParser === 'mineru'
              ? '进度：MinerU 在云端排队与解析，时间与页数相关，控制台可查看服务端日志与 MinerU 错误码。'
              : '进度：上传百分比见上；Docling 在本地执行，大图可能占满内存导致部分页失败（见服务端日志）。'}
          </p>
          <div className="mt-2 h-2 w-full overflow-hidden rounded-full bg-amber-200/80">
            {pdfIngest.stage === 'uploading' &&
            pdfIngest.uploadPercent != null &&
            pdfIngest.uploadPercent < 100 ? (
              <div
                className="h-full rounded-full bg-amber-600 transition-[width] duration-200 ease-out"
                style={{ width: `${Math.max(2, pdfIngest.uploadPercent)}%` }}
              />
            ) : (
              <div className="flex h-full w-full overflow-hidden rounded-full bg-amber-200/80">
                <div className="pdf-progress-indeterminate-inner h-full rounded-full bg-amber-600" />
              </div>
            )}
          </div>
          <div className="mt-1 text-right font-mono text-[11px] text-amber-900/85">
            {pdfIngest.stage === 'uploading' && pdfIngest.uploadPercent != null
              ? `上传进度：${pdfIngest.uploadPercent}%`
              : pdfIngest.stage === 'uploading'
                ? '上传进度：计算中 …'
                : '解析进度：进行中（服务器未提供百分比）'}
          </div>
        </div>
      ) : null}

      <main className="flex min-h-0 flex-1 flex-col overflow-hidden px-2 py-2 sm:px-3 sm:py-2">
        <Allotment className="min-h-[280px] h-full flex-1" defaultSizes={[32, 38, 30]} proportionalLayout>
          <Allotment.Pane minSize={160} visible={showPdfPane} preferredSize="32%">
            <section className="flex h-full min-h-0 flex-col rounded-lg border border-zinc-200 bg-white p-2 shadow-sm">
              <div className="mb-2 flex flex-wrap items-center gap-x-3 gap-y-1.5">
                <span className="text-xs font-medium text-zinc-600">PDF 阅读</span>
                <div className="ml-auto flex flex-wrap items-center justify-end gap-1.5">
                  {pdfToc.length > 0 ? (
                    <button
                      type="button"
                      title={showPdfToc ? '收起侧边目录，腾出阅读宽度' : '展开侧边目录跳转章节'}
                      className={`rounded px-2 py-0.5 text-[11px] ${showPdfToc ? 'bg-amber-100 text-amber-950' : 'bg-zinc-100 text-zinc-600 hover:bg-zinc-200'}`}
                      onClick={() => setShowPdfToc((v) => !v)}
                    >
                      {showPdfToc ? '隐藏目录' : '显示目录'}
                    </button>
                  ) : null}
                  <button
                    type="button"
                    className={`rounded px-2 py-0.5 text-[11px] ${pdfFitMode === 'width' ? 'bg-amber-100 text-amber-950' : 'bg-zinc-100 text-zinc-600 hover:bg-zinc-200'}`}
                    title="宽度随左侧分栏自适应，便于阅读"
                    onClick={() => setPdfFitMode('width')}
                  >
                    适应宽度
                  </button>
                  <button
                    type="button"
                    className={`rounded px-2 py-0.5 text-[11px] ${pdfFitMode === 'manual' ? 'bg-amber-100 text-amber-950' : 'bg-zinc-100 text-zinc-600 hover:bg-zinc-200'}`}
                    title="固定缩放倍率"
                    onClick={() => setPdfFitMode('manual')}
                  >
                    自定义
                  </button>
                  {pdfFitMode === 'manual' ? (
                    <label className="flex items-center gap-1 text-[11px] text-zinc-600">
                      倍率
                      <input
                        type="range"
                        min={0.65}
                        max={2.8}
                        step={0.05}
                        value={manualScale}
                        onChange={(e) => onManualScaleSlider(Number(e.target.value))}
                        onPointerUp={(e) =>
                          onManualScaleCommit(Number((e.target as HTMLInputElement).value))
                        }
                      />
                      <span className="w-11 tabular-nums">{manualScale.toFixed(2)}×</span>
                    </label>
                  ) : null}
                </div>
              </div>
              {pdfUrl ? (
                <div
                  className={`flex min-h-0 flex-1 overflow-hidden ${showPdfToc && pdfToc.length > 0 ? 'gap-2' : ''}`}
                >
                  {showPdfToc && pdfToc.length > 0 ? (
                    <nav
                      className="flex w-[11rem] shrink-0 flex-col overflow-hidden rounded border border-zinc-100 bg-zinc-50/90"
                      aria-label="文档目录"
                    >
                      <div className="shrink-0 border-b border-zinc-200 px-2 py-1.5 text-[11px] font-medium text-zinc-600">
                        目录
                      </div>
                      <div className="min-h-0 flex-1 overflow-y-auto p-1">
                        {pdfToc.map((item) => (
                          <button
                            key={item.chunk_id}
                            type="button"
                            title={`第 ${item.page_num} 页 · ${item.label}`}
                            className="mb-1 w-full rounded px-1.5 py-1 text-left text-[11px] leading-snug text-zinc-700 hover:bg-amber-100/90"
                            onClick={() => setJumpPdfToChunkId(item.chunk_id)}
                          >
                            <span className="font-mono text-[10px] text-zinc-400">p.{item.page_num}</span>{' '}
                            <span className="break-words">{item.label}</span>
                          </button>
                        ))}
                      </div>
                    </nav>
                  ) : null}
                  <div className="min-h-0 min-w-0 flex-1 overflow-hidden">
                    <PdfHighlighterViewer
                      pdfUrl={pdfUrl}
                      highlights={highlights}
                      pdfTraceChunkIds={pdfTraceChunkIds}
                      jumpToChunkId={jumpPdfToChunkId}
                      onJumpHandled={() => setJumpPdfToChunkId(null)}
                      selectFieldMode={!!selectFieldKey}
                      pdfScaleValue={pdfScaleProps.pdfScaleValue}
                      pdfScaleKey={pdfScaleProps.pdfScaleKey}
                      onPdfChunkClick={(id) => setActiveChunkIds([id])}
                      onAreaBbox={(pageNum, bbox) => void handleAreaBbox(pageNum, bbox)}
                    />
                  </div>
                </div>
              ) : (
                <div className="flex flex-1 items-center justify-center text-sm text-zinc-500">
                  请先上传招标文件 PDF
                </div>
              )}
            </section>
          </Allotment.Pane>

          <Allotment.Pane minSize={200} visible={showMdPane} preferredSize="38%">
            <section className="flex h-full min-h-0 flex-col rounded-lg border border-zinc-200 bg-white p-2 shadow-sm">
              <div className="mb-2 flex flex-wrap items-center gap-2">
                <span className="text-xs font-medium text-zinc-600">版面 Markdown（阅读）</span>
              </div>
              <div className="min-h-0 flex-1">
                <StructuredMarkdownViewer
                  chunks={layoutChunks}
                  activeChunkIds={activeChunkIds}
                  apiBase={API_BASE}
                  onChunkClick={(chunkId) => setActiveChunkIds([chunkId])}
                />
              </div>
            </section>
          </Allotment.Pane>

          <Allotment.Pane minSize={200} preferredSize="30%">
            <aside className="flex h-full min-h-0 flex-col gap-2 rounded-lg border border-zinc-200 bg-white p-3 shadow-sm">
              <div className="flex flex-wrap items-center gap-2">
                <button
                  type="button"
                  disabled={!docId || busy || !!pdfIngest}
                  onClick={() => void onExtract()}
                  className="rounded bg-emerald-600 px-3 py-1.5 text-sm font-medium text-white disabled:opacity-50"
                >
                  运行 LLM 抽取
                </button>
                {busy && <span className="text-xs text-zinc-500">处理中…</span>}
                {extraction?.clearing_model ? (
                  <span className="text-[10px] text-zinc-400" title="本次落库记录的模型 slug">
                    已抽取模型：<span className="font-mono text-zinc-600">{extraction.clearing_model}</span>
                  </span>
                ) : null}
              </div>
              {msg && <p className="text-xs text-zinc-600">{msg}</p>}

              <div className="min-h-0 flex-1 space-y-2 overflow-y-auto">
                <div className="sticky top-0 z-[1] mb-1 border-b border-zinc-200 bg-white pb-1.5 text-[11px] font-medium text-zinc-500">
                  必查清标项
                </div>
                {requiredDefs.map(({ field_key: key }) => {
                  const f = mergeField(extraction, overrides, key)
                  const low = f && (f.confidence === 'low' || !f.value)
                  const needReview = low && !f.human_verified && !verified[key]
                  return (
                    <div
                      key={key}
                      role="button"
                      tabIndex={0}
                      aria-pressed={selectedField === key}
                      onClick={() => onFieldClick(key)}
                      onKeyDown={(e) => {
                        if (e.key === 'Enter' || e.key === ' ') {
                          e.preventDefault()
                          onFieldClick(key)
                        }
                      }}
                      className={`w-full rounded border p-2 text-left text-sm transition outline-none focus-visible:ring-2 focus-visible:ring-amber-500 ${
                        selectedField === key ? 'border-amber-500 ring-1 ring-amber-400' : 'border-zinc-200'
                      } ${needReview ? 'border-red-400 bg-red-50' : 'bg-zinc-50'} cursor-pointer`}
                    >
                      <div className="flex items-center justify-between gap-2">
                        <span className="font-medium text-zinc-800">{checklistLabel(requiredDefs, key)}</span>
                        {f && <span className="text-[10px] uppercase text-zinc-500">{f.confidence}</span>}
                      </div>
                      <div className="mt-1 break-all text-xs text-zinc-600">{f?.value || '— 未抽取 —'}</div>
                      {f?.source_chunk_ids?.length ? (
                        <div className="mt-1 text-[10px] text-zinc-400">来源 chunk: {f.source_chunk_ids.join(', ')}</div>
                      ) : null}
                      <div className="mt-2 flex flex-wrap gap-2">
                        <button
                          type="button"
                          className="rounded border border-zinc-300 px-2 py-0.5 text-xs hover:bg-white"
                          onClick={(e) => {
                            e.stopPropagation()
                            setSelectedField(key)
                            setSelectFieldKey(key)
                          }}
                        >
                          框选修正
                        </button>
                        {needReview && (
                          <label
                            className="flex cursor-pointer items-center gap-1 text-xs text-red-700"
                            onClick={(e) => e.stopPropagation()}
                            onKeyDown={(e) => e.stopPropagation()}
                          >
                            <input
                              type="checkbox"
                              checked={!!f.human_verified || !!verified[key]}
                              onChange={(e) => {
                                e.stopPropagation()
                                if (e.target.checked) void confirmHuman(key)
                              }}
                              onClick={(e) => e.stopPropagation()}
                            />
                            已人工复核
                          </label>
                        )}
                      </div>
                    </div>
                  )
                })}
                <div className="mt-3 border-t border-zinc-200 pt-2">
                  <div className="mb-1.5 text-[11px] font-medium text-zinc-500">
                    条款与细则（模型补充）
                  </div>
                  <p className="mb-2 text-[10px] leading-relaxed text-zinc-400">
                    除上表固定项外，由模型归纳：废标条款、技术/商务评分细则、资格条件、评标办法等对投标有影响的要点；点击可在
                    PDF/Markdown 溯源。
                  </p>
                  {!discretionaryInsights.length ? (
                    <p className="rounded border border-dashed border-zinc-200 bg-zinc-50 px-2 py-2 text-xs text-zinc-400">
                      运行「LLM 抽取」后显示；若本分窗无相关内容也会为空。
                    </p>
                  ) : (
                    discretionaryInsights.map((it, idx) => {
                      const k = `insight-${idx}-${it.title?.slice(0, 24) ?? ''}`
                      const ids = it.source_chunk_ids ?? []
                      const low = it.confidence === 'low' || !it.summary?.trim()
                      return (
                        <div
                          key={k}
                          role="button"
                          tabIndex={0}
                          aria-pressed={selectedInsightKey === k}
                          onClick={() => {
                            setSelectedField(null)
                            setSelectedInsightKey(k)
                            applyFieldTrace(ids)
                          }}
                          onKeyDown={(e) => {
                            if (e.key === 'Enter' || e.key === ' ') {
                              e.preventDefault()
                              setSelectedField(null)
                              setSelectedInsightKey(k)
                              applyFieldTrace(ids)
                            }
                          }}
                          className={`mb-2 w-full rounded border p-2 text-left text-sm transition outline-none focus-visible:ring-2 focus-visible:ring-amber-500 ${
                            selectedInsightKey === k
                              ? 'border-amber-500 ring-1 ring-amber-400'
                              : 'border-zinc-200'
                          } ${low ? 'border-amber-100 bg-amber-50/50' : 'bg-white'} cursor-pointer`}
                        >
                          <div className="flex flex-wrap items-center justify-between gap-x-2 gap-y-0.5">
                            <span className="rounded bg-zinc-100 px-1.5 py-0.5 text-[10px] font-medium text-zinc-600">
                              {it.category || '未分类'}
                            </span>
                            <span className="text-[10px] uppercase text-zinc-400">{it.confidence}</span>
                          </div>
                          <div className="mt-1 font-medium text-zinc-800">{it.title || '—'}</div>
                          <div className="mt-1 whitespace-pre-wrap break-words text-xs leading-relaxed text-zinc-600">
                            {it.summary || '—'}
                          </div>
                          {ids.length > 0 ? (
                            <div className="mt-1 text-[10px] text-zinc-400">来源 chunk: {ids.join(', ')}</div>
                          ) : null}
                        </div>
                      )
                    })
                  )}
                </div>
              </div>
            </aside>
          </Allotment.Pane>
        </Allotment>
      </main>
    </div>
  )
}
