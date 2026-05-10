import ReactMarkdown from 'react-markdown'
import remarkGfm from 'remark-gfm'

import { markdownComponentsFromApiBase } from './mdShared'

export type LayoutChunkView = {
  chunk_id: string
  type: string
  markdown: string
  page_num: number
}

type Props = {
  chunks: LayoutChunkView[]
  activeChunkIds: string[]
  onChunkClick: (chunkId: string) => void
  apiBase?: string
}

/**
 * 按 UDM `DocumentChunk` 逐块渲染 Markdown，每块可点击并与 PDF bbox、`chunk_id` 一一对应（plan3）。
 */
export function StructuredMarkdownViewer({
  chunks,
  activeChunkIds,
  onChunkClick,
  apiBase = '',
}: Props) {
  const activeSet = new Set(activeChunkIds)
  const imgComps = markdownComponentsFromApiBase(apiBase)

  return (
    <div className="markdown-container h-full min-h-0 overflow-y-auto rounded border border-zinc-200 bg-white p-2 text-sm leading-relaxed">
      {chunks.length === 0 ? (
        <p className="p-4 text-center text-xs text-zinc-500">暂无版面块 · 请先上传并解析 PDF</p>
      ) : (
        chunks.map((chunk) => (
          <div
            key={chunk.chunk_id}
            id={`md-node-${chunk.chunk_id}`}
            data-chunk-page={chunk.page_num}
            className={`mb-2 cursor-pointer rounded border p-2 transition-all duration-150 ${
              activeSet.has(chunk.chunk_id)
                ? 'border-amber-400 bg-amber-50 shadow-sm ring-1 ring-amber-300'
                : 'border-transparent hover:bg-zinc-50'
            }`}
            onClick={() => onChunkClick(chunk.chunk_id)}
          >
            <div className="mb-1 flex items-center gap-2 text-[10px] uppercase tracking-wide text-zinc-400">
              <span>{chunk.type}</span>
              <span className="font-mono text-zinc-500">p.{chunk.page_num}</span>
            </div>
            <div className="max-w-none text-zinc-800 [&_blockquote]:border-l-2 [&_blockquote]:border-zinc-300 [&_blockquote]:pl-3 [&_h1]:text-base [&_h2]:mt-2 [&_h2]:text-sm [&_h3]:text-sm [&_li]:my-0.5 [&_ol]:my-2 [&_p]:my-2 [&_pre]:overflow-x-auto [&_table]:border-collapse [&_table]:border [&_table]:border-zinc-300 [&_table]:text-xs [&_td]:border [&_td]:border-zinc-300 [&_td]:px-2 [&_td]:py-1 [&_th]:border [&_th]:border-zinc-300 [&_th]:px-2 [&_th]:py-1 [&_ul]:my-2">
              <ReactMarkdown remarkPlugins={[remarkGfm]} components={imgComps}>
                {chunk.markdown || '（空）'}
              </ReactMarkdown>
            </div>
          </div>
        ))
      )}
    </div>
  )
}
