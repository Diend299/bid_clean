/**
 * 使用 XMLHttpRequest 上传 multipart，便于获得上传字节进度；
 * 上传结束后连接仍保持直到服务端完成解析并返回 JSON。
 */

export type UploadStageEvent =
  | { kind: 'upload'; loaded: number; total: number | null }
  | { kind: 'parsing_started' }

export function postFormUploadJson<T>(
  url: string,
  formData: FormData,
  onStage: (e: UploadStageEvent) => void,
): Promise<T> {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest()
    xhr.open('POST', url)
    xhr.responseType = 'text'

    xhr.upload.addEventListener('progress', (e) => {
      if (e.lengthComputable) {
        onStage({ kind: 'upload', loaded: e.loaded, total: e.total })
      } else {
        onStage({ kind: 'upload', loaded: e.loaded, total: null })
      }
    })

    xhr.upload.addEventListener('loadend', () => {
      onStage({ kind: 'parsing_started' })
    })

    xhr.onload = () => {
      const body = xhr.responseText
      if (xhr.status >= 200 && xhr.status < 300) {
        try {
          resolve(JSON.parse(body) as T)
        } catch {
          reject(new Error('服务器返回了非 JSON 内容'))
        }
      } else {
        reject(new Error(body || `HTTP ${xhr.status}`))
      }
    }

    xhr.onerror = () => reject(new Error('网络错误，请检查代理与后端是否已启动'))
    xhr.onabort = () => reject(new Error('上传已取消'))

    xhr.send(formData)
  })
}
