import * as pdfjsLib from 'pdfjs-dist'
import type { PDFPageProxy } from 'pdfjs-dist'

type PageViewport = ReturnType<PDFPageProxy['getViewport']>

/** 将 PDF 用户空间矩形映射到与 canvas 一致的 CSS 像素（依赖当前 viewport）。 */
export function pdfRectToCss(
  viewport: PageViewport,
  x0: number,
  y0: number,
  x1: number,
  y1: number,
): { left: number; top: number; width: number; height: number } {
  const [vx1, vy1, vx2, vy2] = viewport.convertToViewportRectangle([x0, y0, x1, y1])
  const left = Math.min(vx1, vx2)
  const top = Math.min(vy1, vy2)
  const width = Math.abs(vx2 - vx1)
  const height = Math.abs(vy2 - vy1)
  return { left, top, width, height }
}

/** 将 canvas/overlay 上的 CSS 像素矩形还原为 PDF 用户空间 bbox。 */
export function cssRectToPdfBBox(
  viewport: PageViewport,
  left: number,
  top: number,
  width: number,
  height: number,
): { x0: number; y0: number; x1: number; y1: number } {
  const inv = pdfjsLib.Util.inverseTransform(viewport.transform)
  const p1 = pdfjsLib.Util.applyTransform(inv, [left, top]) as unknown as [number, number]
  const p2 = pdfjsLib.Util.applyTransform(inv, [left + width, top + height]) as unknown as [number, number]
  return {
    x0: Math.min(p1[0], p2[0]),
    y0: Math.min(p1[1], p2[1]),
    x1: Math.max(p1[0], p2[0]),
    y1: Math.max(p1[1], p2[1]),
  }
}
