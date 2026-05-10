import { useCallback, useEffect, useMemo, useRef } from 'react'
import {
  AreaHighlight,
  Highlight,
  PdfHighlighter,
  PdfLoader,
} from 'react-pdf-highlighter'
import type { IHighlight, ScaledPosition, ViewportHighlight } from 'react-pdf-highlighter'
import 'react-pdf-highlighter/dist/style.css'

import { areaScaledToPdfBBox, type MinimalPdfDoc } from '../lib/areaScaledToPdfBBox'

import pdfWorkerSrc from '../../node_modules/react-pdf-highlighter/node_modules/pdfjs-dist/build/pdf.worker.min.mjs?url'

export type ChunkHighlight = {
  chunk_id: string
  page_num: number
  bbox: { x0: number; y0: number; x1: number; y1: number }
}

type Props = {
  pdfUrl: string
  highlights: ChunkHighlight[]
  /**
   * 仅在这些 chunk 上绘制 PDF 底纹高亮（通常为右侧字段溯源）。
   * 空数组：不绘制块级高亮；跳目录 / 临时 jump 仍可滚动到对应 bbox。
   */
  pdfTraceChunkIds: string[]
  jumpToChunkId: string | null
  onJumpHandled: () => void
  selectFieldMode: boolean
  /** Shift+拖拽亦可框选溯源（不写库） */
  allowExploreAreaSelect?: boolean
  /**
   * 传给 pdf.js：`page-width` 随容器宽度自适应；或数字字符串固定倍率。
   * react-pdf-highlighter 在部分情况下需 remount 才应用自定义倍率，故由父级配合 debouncedScaleKey。
   */
  pdfScaleValue: string
  /** 自定义缩放时用于强制 remount 的键（debounce 后的值）；`page-width` 时可沿用 pdfUrl */
  pdfScaleKey: string
  onPdfChunkClick: (chunkId: string) => void
  onAreaBbox?: (pageNum: number, bbox: { x0: number; y0: number; x1: number; y1: number }) => void
}

function chunkToPdfHighlight(chunk: ChunkHighlight): IHighlight {
  const br = {
    x1: chunk.bbox.x0,
    y1: chunk.bbox.y0,
    x2: chunk.bbox.x1,
    y2: chunk.bbox.y1,
    width: 1,
    height: 1,
    pageNumber: chunk.page_num,
  }
  return {
    id: chunk.chunk_id,
    position: {
      pageNumber: chunk.page_num,
      boundingRect: br,
      rects: [br],
      usePdfCoordinates: true,
    },
    content: {},
    comment: { text: '', emoji: '' },
  }
}

export function PdfHighlighterViewer({
  pdfUrl,
  highlights,
  pdfTraceChunkIds,
  jumpToChunkId,
  onJumpHandled,
  selectFieldMode,
  allowExploreAreaSelect = true,
  pdfScaleValue,
  pdfScaleKey,
  onPdfChunkClick,
  onAreaBbox,
}: Props) {
  const pdfRef = useRef<MinimalPdfDoc | null>(null)
  const scrollViewerTo = useRef<(h: IHighlight) => void>(() => {})

  const visibleIds = useMemo(() => {
    const s = new Set(pdfTraceChunkIds)
    if (jumpToChunkId) s.add(jumpToChunkId)
    return s
  }, [pdfTraceChunkIds, jumpToChunkId])

  const list = useMemo(() => {
    if (visibleIds.size === 0) return []
    return highlights.filter((h) => visibleIds.has(h.chunk_id)).map(chunkToPdfHighlight)
  }, [highlights, visibleIds])

  const scrollToIfNeeded = useCallback(() => {
    if (!jumpToChunkId) return
    const ch = highlights.find((h) => h.chunk_id === jumpToChunkId)
    if (ch) {
      scrollViewerTo.current(chunkToPdfHighlight(ch))
    }
    onJumpHandled()
  }, [jumpToChunkId, highlights, onJumpHandled])

  useEffect(() => {
    if (!jumpToChunkId) return
    const t = window.setTimeout(scrollToIfNeeded, 80)
    return () => window.clearTimeout(t)
  }, [jumpToChunkId, scrollToIfNeeded])

  const enableAreaSelection = (event: MouseEvent) => {
    if (selectFieldMode) return true
    if (allowExploreAreaSelect && event.shiftKey) return true
    return false
  }

  return (
    <div className="pdf-highlighter-root flex h-full min-h-0 flex-col">
      <PdfLoader
        url={pdfUrl}
        workerSrc={pdfWorkerSrc}
        beforeLoad={<p className="p-3 text-sm text-zinc-500">加载 PDF…</p>}
        onError={() => {
          /* 由 errorMessage 展示 */
        }}
        errorMessage={
          <p className="p-3 text-sm text-red-600">未能加载 PDF，请检查网络或文件。</p>
        }
      >
        {(pdfDocument) => {
          pdfRef.current = pdfDocument as MinimalPdfDoc
          return (
            <PdfHighlighter
              key={pdfScaleKey}
              pdfDocument={pdfDocument as never}
              pdfScaleValue={pdfScaleValue}
              onScrollChange={() => undefined}
              scrollRef={(scrollTo) => {
                scrollViewerTo.current = scrollTo
              }}
              enableAreaSelection={enableAreaSelection}
              onSelectionFinished={(position: ScaledPosition, content, hideTipAndSelection) => {
                if (content.text && !content.image) {
                  queueMicrotask(hideTipAndSelection)
                  return null
                }
                if (content.image && onAreaBbox && pdfRef.current) {
                  const pageNum = position.pageNumber
                  void (async () => {
                    try {
                      const bbox = await areaScaledToPdfBBox(pdfRef.current!, {
                        ...position.boundingRect,
                        pageNumber: pageNum,
                      }, pageNum)
                      onAreaBbox(pageNum, bbox)
                    } finally {
                      hideTipAndSelection()
                    }
                  })()
                  return (
                    <span className="rounded bg-zinc-900 px-2 py-1 text-xs text-white">
                      已提交选区坐标
                    </span>
                  )
                }
                queueMicrotask(hideTipAndSelection)
                return null
              }}
              highlightTransform={(
                highlight: ViewportHighlight,
                _index: number,
                _setTip,
                hideTip,
                _viewportToScaled,
                _screenshot,
                isScrolledTo,
              ) => {
                const hid = String((highlight as unknown as IHighlight).id)
                const pulse = visibleIds.has(hid)
                const hot = isScrolledTo || pulse
                if (highlight.content?.image) {
                  return (
                    <AreaHighlight
                      highlight={highlight}
                      isScrolledTo={hot}
                      onChange={() => hideTip()}
                    />
                  )
                }
                return (
                  <Highlight
                    position={highlight.position}
                    isScrolledTo={hot}
                    comment={{ text: '', emoji: '' }}
                    onClick={() => {
                      onPdfChunkClick(hid)
                    }}
                  />
                )
              }}
              highlights={list}
            />
          )
        }}
      </PdfLoader>
    </div>
  )
}
