import { useState } from 'react'

import {
  DEFAULT_REQUIRED_CHECKLIST,
  type RequiredFieldDef,
  validateFieldKey,
} from '../lib/requiredChecklistStorage'

type Props = {
  initial: RequiredFieldDef[]
  onSave: (items: RequiredFieldDef[]) => void
  onCancel: () => void
}

export function RequiredChecklistSettings({ initial, onSave, onCancel }: Props) {
  const [rows, setRows] = useState<RequiredFieldDef[]>(() =>
    initial.length ? initial.map((r) => ({ ...r })) : [...DEFAULT_REQUIRED_CHECKLIST],
  )
  const [err, setErr] = useState<string | null>(null)

  const addRow = () => {
    setRows((prev) => [
      ...prev,
      { id: crypto.randomUUID(), field_key: '', label_zh: '' },
    ])
  }

  const removeRow = (id: string) => {
    setRows((prev) => prev.filter((r) => r.id !== id))
  }

  const updateRow = (id: string, patch: Partial<Pick<RequiredFieldDef, 'field_key' | 'label_zh'>>) => {
    setRows((prev) => prev.map((r) => (r.id === id ? { ...r, ...patch } : r)))
  }

  const handleSave = () => {
    setErr(null)
    const keys = new Set<string>()
    for (const r of rows) {
      const fk = r.field_key.trim().toLowerCase()
      const msg = fk ? validateFieldKey(fk) : '每项须填写字段键'
      if (msg) {
        setErr(msg)
        return
      }
      if (keys.has(fk)) {
        setErr(`字段键重复：${fk}`)
        return
      }
      keys.add(fk)
      const lz = r.label_zh.trim()
      if (!lz) {
        setErr(`「${fk}」须填写中文说明（将给 LLM 作提示）`)
        return
      }
    }
    if (rows.length === 0) {
      setErr('至少保留一项必查字段')
      return
    }
    onSave(rows.map((r) => ({ ...r, field_key: r.field_key.trim().toLowerCase(), label_zh: r.label_zh.trim() })))
  }

  const resetDefaults = () => {
    setErr(null)
    setRows(DEFAULT_REQUIRED_CHECKLIST.map((r) => ({ ...r, id: crypto.randomUUID() })))
  }

  return (
    <div className="mx-auto flex min-h-0 max-w-3xl flex-col gap-4 p-4 sm:p-6">
      <header>
        <h1 className="text-lg font-semibold text-zinc-900">必查清标项清单</h1>
        <p className="mt-1 text-sm leading-relaxed text-zinc-600">
          此处维护的每一项会传入后端，用于在{' '}
          <code className="rounded bg-zinc-100 px-1 text-xs">backend/app/llm/extract.py</code>{' '}
          中<strong>动态拼接</strong>「必查清单」提示段；字段键 <code className="text-xs">field_key</code>{' '}
          用于存库与框选修正，须稳定（小写蛇形）。保存后仅对新一次「运行 LLM 抽取」生效；已落库的抽取结果不会自动改写。
        </p>
      </header>

      {err ? (
        <p className="rounded border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-800">{err}</p>
      ) : null}

      <div className="overflow-x-auto rounded-lg border border-zinc-200 bg-white shadow-sm">
        <table className="w-full min-w-[28rem] text-left text-sm">
          <thead className="border-b border-zinc-200 bg-zinc-50 text-xs text-zinc-600">
            <tr>
              <th className="px-3 py-2 font-medium">字段键 field_key</th>
              <th className="px-3 py-2 font-medium">含义说明（中文，给模型看）</th>
              <th className="w-20 px-2 py-2 font-medium">操作</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((r) => (
              <tr key={r.id} className="border-b border-zinc-100 last:border-0">
                <td className="px-3 py-2 align-top">
                  <input
                    className="w-full rounded border border-zinc-200 px-2 py-1 font-mono text-xs"
                    placeholder="如 tender_name"
                    value={r.field_key}
                    onChange={(e) => updateRow(r.id, { field_key: e.target.value })}
                  />
                </td>
                <td className="px-3 py-2 align-top">
                  <input
                    className="w-full rounded border border-zinc-200 px-2 py-1"
                    placeholder="如 招标项目名称"
                    value={r.label_zh}
                    onChange={(e) => updateRow(r.id, { label_zh: e.target.value })}
                  />
                </td>
                <td className="px-2 py-2 align-top">
                  <button
                    type="button"
                    className="text-xs text-red-600 hover:underline"
                    onClick={() => removeRow(r.id)}
                    disabled={rows.length <= 1}
                  >
                    删除
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      <div className="flex flex-wrap gap-2">
        <button
          type="button"
          className="rounded bg-zinc-800 px-3 py-1.5 text-sm text-white hover:bg-zinc-700"
          onClick={addRow}
        >
          添加一项
        </button>
        <button
          type="button"
          className="rounded border border-zinc-300 bg-white px-3 py-1.5 text-sm text-zinc-700 hover:bg-zinc-50"
          onClick={resetDefaults}
        >
          恢复默认五项
        </button>
      </div>

      <footer className="mt-auto flex flex-wrap gap-2 border-t border-zinc-200 pt-4">
        <button
          type="button"
          className="rounded bg-emerald-600 px-4 py-2 text-sm font-medium text-white hover:bg-emerald-500"
          onClick={handleSave}
        >
          保存并返回工作台
        </button>
        <button
          type="button"
          className="rounded border border-zinc-300 bg-white px-4 py-2 text-sm text-zinc-700 hover:bg-zinc-50"
          onClick={onCancel}
        >
          取消
        </button>
      </footer>
    </div>
  )
}
