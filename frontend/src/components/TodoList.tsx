import { useEffect, useRef, useState } from 'react'
import { CheckCheck, ChevronDown, ChevronRight } from 'lucide-react'
import { formatDate } from '../format'

export type Todo = {
  id: number
  group: 'readiness' | 'check' | 'claim' | 'task'
  kind: string
  title: string
  detail: string
  action: string
  owner_role: string
  status: 'open' | 'done' | 'closed'
  completion_note: string
  completed_at: string | null
  link?: { type: string; key: string } | null
}

export type TodoListProps = {
  items: Todo[]
  loading?: boolean
  emptyText?: string
  // identity + callbacks — the parent owns all mutations so the component stays dumb
  onComplete: (todo: Todo, note: string) => void
  onReopen: (todo: Todo) => void
  onAdd: (title: string) => void
  /** Finish every open entry of this card in one go. */
  onCompleteAll?: (todos: Todo[], note: string) => void
  pendingId?: number | null
  // extra per-row actions (e.g. the checks panel needs 登记结论)
  renderActions?: (todo: Todo) => React.ReactNode
  highlightKey?: string | null
  // 面板标题上的「添加待办」按钮通过 requestTodoAdd(group) 唤起本列表的添加行
  group?: Todo['group']
}

/* 面板标题的「添加待办」按钮按分组唤起对应的添加行 */
const addRequests = new Map<Todo['group'], () => void>()

export function requestTodoAdd(group: Todo['group']) {
  addRequests.get(group)?.()
}

const TAG_TONES: Record<string, string> = {
  不匹配: 'danger',
  缺件: 'danger',
  过期: 'danger',
  与归档不一致: 'danger',
  已匹配: 'ok',
  与归档一致: 'ok',
  待核实: 'warn',
  部分匹配: 'warn',
  未生效: 'warn',
}

function toneFor(kind: string) {
  return TAG_TONES[kind] || ''
}

function matchText(todo: Todo) {
  const parts = [todo.title, todo.detail, todo.action, todo.kind]
  const key = todo.link?.key
  if (key && !/^\d+$/.test(key)) parts.push(key)
  return parts.filter(Boolean).join(' ')
}

export function flashElement(element: HTMLElement) {
  element.classList.remove('flash')
  void element.offsetWidth
  element.classList.add('flash')
  window.setTimeout(() => element.classList.remove('flash'), 1700)
}

export default function TodoList({
  items,
  loading,
  emptyText,
  onComplete,
  onReopen,
  onAdd,
  onCompleteAll,
  pendingId,
  renderActions,
  highlightKey,
  group,
}: TodoListProps) {
  const containerRef = useRef<HTMLDivElement>(null)
  const addInputRef = useRef<HTMLInputElement>(null)
  const flashedRef = useRef<string | null>(null)
  const [showDone, setShowDone] = useState(false)
  const [adding, setAdding] = useState(false)
  const [draft, setDraft] = useState('')
  const [note, setNote] = useState('')
  const [selectAllOpen, setSelectAllOpen] = useState(false)

  useEffect(() => {
    if (!group) return
    const open = () => setAdding(true)
    addRequests.set(group, open)
    return () => {
      if (addRequests.get(group) === open) addRequests.delete(group)
    }
  }, [group])

  useEffect(() => {
    if (adding) addInputRef.current?.focus()
  }, [adding])

  useEffect(() => {
    if (!selectAllOpen) return
    const onMouseDown = (event: MouseEvent) => {
      const target = event.target
      if (!(target instanceof Element)) return
      if (target.closest('.todo-popover') || target.closest('.todo-toolbar')) return
      setSelectAllOpen(false)
      setNote('')
    }
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key !== 'Escape') return
      setSelectAllOpen(false)
      setNote('')
    }
    document.addEventListener('mousedown', onMouseDown)
    document.addEventListener('keydown', onKeyDown)
    return () => {
      document.removeEventListener('mousedown', onMouseDown)
      document.removeEventListener('keydown', onKeyDown)
    }
  }, [selectAllOpen])

  const openItems = items.filter((todo) => todo.status !== 'done' && todo.status !== 'closed')
  const doneItems = items.filter((todo) => todo.status === 'done' || todo.status === 'closed')

  const doneRef = useRef(doneItems)
  doneRef.current = doneItems

  useEffect(() => {
    if (!highlightKey) {
      flashedRef.current = null
      return
    }
    const root = containerRef.current
    if (!root) return
    const needle = highlightKey.trim().toLowerCase()
    if (!needle) return
    const rows = Array.from(root.querySelectorAll<HTMLElement>('[data-todo-match]'))
    const hit = rows.find((row) => (row.dataset.todoMatch || '').toLowerCase().includes(needle))
    if (hit) {
      if (flashedRef.current === highlightKey) return
      flashedRef.current = highlightKey
      hit.scrollIntoView({ behavior: 'smooth', block: 'center' })
      flashElement(hit)
      return
    }
    if (!showDone && doneRef.current.some((todo) => matchText(todo).toLowerCase().includes(needle))) {
      setShowDone(true)
    }
  }, [highlightKey, showDone])

  const submitAdd = () => {
    const title = draft.trim()
    if (!title) return
    onAdd(title)
    setDraft('')
    setAdding(false)
  }

  const renderItem = (todo: Todo, done: boolean) => {
    const busy = pendingId === todo.id
    return (
      <div className={done ? 'todo-item done' : 'todo-item'} key={todo.id} data-todo-match={matchText(todo)}>
        <div className="todo-row">
          <span className="todo-check">
            <input
              type="checkbox"
              checked={done}
              disabled={busy}
              aria-label={done ? `重新打开「${todo.title}」` : `完成「${todo.title}」`}
              onChange={(event) => {
                if (event.target.checked) onComplete(todo, '')
                else onReopen(todo)
              }}
            />
          </span>
          {todo.kind && <span className={'tag todo-tag' + (toneFor(todo.kind) ? ` ${toneFor(todo.kind)}` : '')}>{todo.kind}</span>}
          <div className="todo-body">
            <strong>{todo.title}</strong>
            {todo.detail && <small>{todo.detail}</small>}
            {(todo.owner_role || todo.action) && <small>{todo.owner_role ? `${todo.owner_role}：` : ''}{todo.action}</small>}
            {done && todo.completed_at && <small>完成于 {formatDate(todo.completed_at)}</small>}
            {done && todo.completion_note && <small>备注：{todo.completion_note}</small>}
          </div>
          <div className="row-actions todo-actions">
            {renderActions?.(todo)}
          </div>
        </div>
      </div>
    )
  }

  return (
    <div className="todo-list" ref={containerRef}>
      <div className="todo-toolbar">
        {onCompleteAll && openItems.length > 0 && (
          <button type="button" className="text-link" onClick={() => setSelectAllOpen((value) => !value)}>
            <CheckCheck size={15} />全选（{openItems.length}）
          </button>
        )}
      </div>
      {selectAllOpen && onCompleteAll && (
        <div className="resolve-box todo-popover">
          <strong>将完成本卡片 {openItems.length} 项待办</strong>
          <label className="field-label">备注（选填，统一记在每一条上）
            <input value={note} onChange={(event) => setNote(event.target.value)} placeholder="不填即按系统结论记录" />
          </label>
          <div className="button-row">
            <button
              type="button"
              className="button primary"
              disabled={pendingId !== null}
              onClick={() => {
                onCompleteAll(openItems, note)
                setNote('')
                setSelectAllOpen(false)
              }}
            >
              确认全选
            </button>
            <button type="button" className="button secondary" onClick={() => { setNote(''); setSelectAllOpen(false) }}>取消</button>
          </div>
        </div>
      )}
      {adding && (
        <div className="todo-add-row">
          <input
            ref={addInputRef}
            className="inline-input todo-add-input"
            value={draft}
            onChange={(event) => setDraft(event.target.value)}
            onKeyDown={(event) => {
              if (event.key === 'Enter') submitAdd()
            }}
            placeholder="描述需要跟进的事项"
          />
          <button type="button" className="button primary small" disabled={!draft.trim()} onClick={submitAdd}>添加</button>
          <button type="button" className="button secondary small" onClick={() => { setDraft(''); setAdding(false) }}>取消</button>
        </div>
      )}
      {loading && <div className="loading-row">正在载入待办…</div>}
      {!loading && items.length === 0 && <div className="empty-state">{emptyText || '暂无待办事项'}</div>}
      {openItems.map((todo) => renderItem(todo, false))}
      {doneItems.length > 0 && (
        <div className="todo-done">
          <button type="button" className="text-link todo-fold-toggle" onClick={() => setShowDone((value) => !value)}>
            {showDone ? <ChevronDown size={15} /> : <ChevronRight size={15} />}
            已完成 {doneItems.length} 项
          </button>
          {showDone && <div className="todo-done-body">{doneItems.map((todo) => renderItem(todo, true))}</div>}
        </div>
      )}
    </div>
  )
}
