import type { Components } from 'react-markdown'

function resolveMdAssetSrc(apiBase: string, src: string): string {
  const s = (src || '').trim()
  if (!s) return ''
  if (/^https?:\/\//i.test(s) || s.startsWith('data:')) return s
  const rel = s.startsWith('/') ? s : `/${s}`
  const base = apiBase.replace(/\/$/, '')
  return base ? `${base}${rel}` : rel
}

/** Markdown 内图片：`/api/documents/...` 在开发时可经 Vite 代理加载 */
export function markdownComponentsFromApiBase(apiBase: string): Partial<Components> {
  return {
    img: ({ src, alt, className, ...rest }) => {
      const resolved = resolveMdAssetSrc(apiBase, String(src || ''))
      const extra = typeof className === 'string' && className.trim() ? ` ${className}` : ''
      return (
        <img
          {...rest}
          src={resolved}
          alt={alt ?? ''}
          loading="lazy"
          decoding="async"
          className={`md-inline-img${extra}`}
        />
      )
    },
  }
}
