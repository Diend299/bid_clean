const STORAGE_KEY = 'aiqb_clearing_model_v1'

export const CLEARING_MODEL_OPTIONS = [
  { id: 'deepseek-v4-flash' as const, label: 'DeepSeek V4 Flash（快）' },
  { id: 'deepseek-v4-pro' as const, label: 'DeepSeek V4 Pro（强）' },
]

export type ClearingModelId = (typeof CLEARING_MODEL_OPTIONS)[number]['id']

export function loadClearingModel(): ClearingModelId {
  try {
    const v = localStorage.getItem(STORAGE_KEY)
    if (v === 'deepseek-v4-pro' || v === 'deepseek-v4-flash') return v
  } catch {
    /* ignore */
  }
  return 'deepseek-v4-flash'
}

export function saveClearingModel(id: ClearingModelId): void {
  localStorage.setItem(STORAGE_KEY, id)
}
