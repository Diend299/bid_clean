type PdfPageViewport = {
  width: number
  convertToPdfPoint: (x: number, y: number) => number[]
}

export type MinimalPdfDoc = {
  getPage: (pageIndex: number) => Promise<{
    getViewport: (opts: { scale: number }) => PdfPageViewport
  }>
}

type AreaScaled = {
  x1: number
  y1: number
  x2: number
  y2: number
  width: number
  height: number
  pageNumber?: number
}

/**
 * 将 react-pdf-highlighter 区域框选得到的 Scaled（viewport 像素 + 页宽/页高）还原为 UDM PDF 用户空间 bbox。
 */
export async function areaScaledToPdfBBox(
  pdf: MinimalPdfDoc,
  scaled: AreaScaled,
  pageNumber: number,
): Promise<{ x0: number; y0: number; x1: number; y1: number }> {
  const page = await pdf.getPage(pageNumber - 1)
  const baseViewport = page.getViewport({ scale: 1 })
  const scale = scaled.width / baseViewport.width
  const viewport = page.getViewport({ scale })
  const left = Math.min(scaled.x1, scaled.x2)
  const right = Math.max(scaled.x1, scaled.x2)
  const top = Math.min(scaled.y1, scaled.y2)
  const bottom = Math.max(scaled.y1, scaled.y2)
  const [px0, py0] = viewport.convertToPdfPoint(left, top)
  const [px1, py1] = viewport.convertToPdfPoint(right, bottom)
  return {
    x0: Math.min(px0, px1),
    y0: Math.min(py0, py1),
    x1: Math.max(px0, px1),
    y1: Math.max(py0, py1),
  }
}
