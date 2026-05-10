import { describe, expect, it } from 'vitest'
import { pdfRectToCss } from './pdfCoords'

describe('pdfRectToCss', () => {
  it('根据 viewport 返回归一化 CSS 矩形', () => {
    const viewport = {
      convertToViewportRectangle: () => [10, 20, 100, 60],
    } as unknown as Parameters<typeof pdfRectToCss>[0]
    const r = pdfRectToCss(viewport, 0, 0, 1, 1)
    expect(r).toEqual({ left: 10, top: 20, width: 90, height: 40 })
  })
})
