/** 由 UDM 块构造 PDF 侧边目录（启发式），用于跳转页内锚点 bbox。 */

export type PdfTocItem = {
  chunk_id: string
  page_num: number
  label: string
}

const HEADING_LINE =
  /^(第[一二三四五六七八九十百千零]+[章节篇部])(\s|$)|^（[一二三四五六七八九十百千]+）|^附录\s*[A-Za-z一二三四五六七八九十]?|^附\s*[一二三四五六七八九十]|^\d+(\.|、|．)\s*\S.+/

/**
 * 从 chunk 中选可能是「章节标题」的块：Markdown 标题行，或常见中文招标/规范标题样式。
 */
export function pdfTocFromChunks(
  chunks: { chunk_id: string; page_num: number; content: string }[],
): PdfTocItem[] {
  const out: PdfTocItem[] = []
  for (const c of chunks) {
    const raw = (c.content || '').trim()
    if (!raw) continue
    const firstLine = (raw.split('\n')[0] ?? '').trim()
    if (!firstLine) continue

    const hash = raw.match(/^#{1,3}\s+(.+)$/m)
    if (hash) {
      const label = hash[1].trim().slice(0, 160)
      if (label) out.push({ chunk_id: c.chunk_id, page_num: c.page_num, label })
      continue
    }

    if (HEADING_LINE.test(firstLine) && firstLine.length >= 3) {
      out.push({
        chunk_id: c.chunk_id,
        page_num: c.page_num,
        label: firstLine.slice(0, 160),
      })
    }
  }
  return out
}
