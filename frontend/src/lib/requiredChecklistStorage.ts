/**
 * 用户维护的「必查清标项」清单（field_key + 中文含义），保存在浏览器 localStorage。
 * 服务端抽取时将该清单传入，动态生成 LLM system 提示中的「必查清单」段落。
 */

export type RequiredFieldDef = {
  id: string
  field_key: string
  label_zh: string
}

const STORAGE_KEY = 'aiqb_required_checklist_v1'

export const DEFAULT_REQUIRED_CHECKLIST: RequiredFieldDef[] = [
  { id: 'd-tn', field_key: 'tender_name', label_zh: '招标项目名称' },
  { id: 'd-bn', field_key: 'bidder_name', label_zh: '招标人姓名' },
  { id: 'd-bp', field_key: 'bidder_phone', label_zh: '招标人联系方式' },
  { id: 'd-ba', field_key: 'budget_amount', label_zh: '预算金额' },
  { id: 'd-pd', field_key: 'project_duration', label_zh: '工期' },
  { id: 'd-da', field_key: 'deposit_amount', label_zh: '投标保证金' },
]

const FIELD_KEY_RE = /^[a-z][a-z0-9_]{0,62}$/

export function validateFieldKey(k: string): string | null {
  const s = k.trim().toLowerCase()
  if (!FIELD_KEY_RE.test(s)) return '键名须以小写字母开头，仅含小写字母、数字、下划线，长度≤63'
  return null
}

export function loadRequiredChecklist(): RequiredFieldDef[] {
  try {
    const raw = localStorage.getItem(STORAGE_KEY)
    if (!raw) return [...DEFAULT_REQUIRED_CHECKLIST]
    const parsed = JSON.parse(raw) as unknown
    if (!Array.isArray(parsed) || parsed.length === 0) return [...DEFAULT_REQUIRED_CHECKLIST]
    const out: RequiredFieldDef[] = []
    for (const row of parsed) {
      if (!row || typeof row !== 'object') continue
      const r = row as Record<string, unknown>
      const field_key = typeof r.field_key === 'string' ? r.field_key.trim().toLowerCase() : ''
      const label_zh = typeof r.label_zh === 'string' ? r.label_zh.trim() : ''
      const id = typeof r.id === 'string' ? r.id : crypto.randomUUID()
      if (!field_key || !label_zh) continue
      if (validateFieldKey(field_key)) continue
      out.push({ id, field_key, label_zh })
    }
    return out.length ? out : [...DEFAULT_REQUIRED_CHECKLIST]
  } catch {
    return [...DEFAULT_REQUIRED_CHECKLIST]
  }
}

export function saveRequiredChecklist(items: RequiredFieldDef[]): void {
  localStorage.setItem(STORAGE_KEY, JSON.stringify(items))
}
