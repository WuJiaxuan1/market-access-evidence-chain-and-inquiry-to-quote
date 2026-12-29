import { useEffect, useState } from 'react'
import { Link, Route, Routes, useLocation } from 'react-router-dom'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Bell, Clipboard, FileCheck2, LayoutDashboard, ListFilter, LogOut, Package, Users } from 'lucide-react'
import { api, clearToken, message, post } from './api'
import Approvals from './pages/Approvals'
import Customers from './pages/Customers'
import CustomerDetail from './pages/CustomerDetail'
import Dashboard from './pages/Dashboard'
import EvidenceCatalog from './pages/EvidenceCatalog'
import Inquiries from './pages/Inquiries'
import NewInquiry from './pages/NewInquiry'
import Settings from './pages/Settings'
import SpecificationDetail from './pages/SpecificationDetail'
import InquiryWorkflow from './pages/InquiryWorkflow'
import './app.css'

export function useSession() {
  return useQuery<any>({ queryKey: ['session'], queryFn: () => api('session/') })
}

export function useCompany() {
  return useQuery<any>({ queryKey: ['company'], queryFn: () => api('company/'), retry: false })
}

function Login() {
  const cache = useQueryClient()
  const { data } = useSession()
  const { data: company } = useCompany()
  const [username, setUsername] = useState('')
  const [password, setPassword] = useState('')
  const [error, setError] = useState('')
  const accounts: { label: string; username: string; password: string }[] = data?.quick_accounts || []
  const login = useMutation({
    mutationFn: () => post('session/', { username, password }),
    onSuccess: () => cache.invalidateQueries(),
    onError: (problem: unknown) => setError(message(problem)),
  })
  useEffect(() => {
    setError('')
  }, [username, password])
  return (
    <main className="login-screen">
      <section className="login-panel">
        <div className="brand-mark">S</div>
        <h1>{company?.name || '销售工作区'}</h1>
        <p>{company?.tagline ? `${company.tagline}工作区` : '市场与销售工作区'}</p>
        {accounts.length > 0 && (
          <div className="quick-login">
            {accounts.map((account) => (
              <button key={account.username} type="button" onClick={() => { setUsername(account.username); setPassword(account.password) }}>
                {account.label}
              </button>
            ))}
          </div>
        )}
        <label>
          账号
          <input autoComplete="username" value={username} onChange={(event) => setUsername(event.target.value)} />
        </label>
        <label>
          密码
          <input type="password" autoComplete="current-password" value={password} onChange={(event) => setPassword(event.target.value)} onKeyDown={(event) => event.key === 'Enter' && username && password && login.mutate()} />
        </label>
        {error && <div className="error-banner">{error}</div>}
        <button className="button primary" disabled={!username || !password || login.isPending} onClick={() => login.mutate()}>
          登录
        </button>
      </section>
    </main>
  )
}

function Shell({ children }: { children: React.ReactNode }) {
  const location = useLocation()
  const cache = useQueryClient()
  const { data: session } = useSession()
  const { data: company } = useCompany()
  const { data: dashboard } = useQuery<any>({ queryKey: ['dashboard'], queryFn: () => api('dashboard/') })
  const [noticeOpen, setNoticeOpen] = useState(false)
  const logout = useMutation({
    mutationFn: () => post('logout/'),
    onSuccess: () => {
      clearToken()
      cache.setQueryData(['session'], (old: any) => ({ ...(old || {}), authenticated: false, username: null, role: null }))
      cache.removeQueries({ predicate: (query) => query.queryKey[0] !== 'session' })
    },
  })
  const isManager = session?.role === 'manager'
  const links: [string, string, any][] = [
    ['工作台', '/', LayoutDashboard],
    ...(isManager ? [['待审报价', '/approvals', FileCheck2] as [string, string, any]] : []),
    ['询盘报价', '/inquiries', Clipboard],
    ['资质和历史成交价', '/products', Package],
    ['客户与订单', '/customers', Users],
    ...(isManager ? [['系统管理', '/settings', ListFilter] as [string, string, any]] : []),
  ]
  /* A section stays highlighted while the user is inside it, not only on its own index page. */
  const isActive = (to: string) => location.pathname === to || location.pathname.startsWith(to + '/')
  const overdue = (dashboard?.urgent || []).filter((item: any) => item.late)
  const pending = (dashboard?.urgent || []).filter((item: any) => item.pending_approval > 0)
  const notices: any[] = dashboard?.notices || []
  const count = notices.length
  useEffect(() => {
    setNoticeOpen(false)
  }, [location.pathname])
  return (
    <div className="app-shell">
      <aside className="sidebar">
        <div className="brand">
          <div className="brand-mark">S</div>
          <div className="brand-name">
            {company?.name || '销售工作区'}<span>{company?.tagline || '市场与销售'}</span>
          </div>
          <div className="notification-wrap">
            <button className="icon-button brand-notice" aria-label="提醒" aria-expanded={noticeOpen} onClick={() => setNoticeOpen(!noticeOpen)}>
              <Bell size={20} />
              {count > 0 && <b className="notice-count">{count}</b>}
            </button>
            {noticeOpen && (
              <section className="notification-panel">
                <h2>待处理提醒</h2>
                {notices.map((item, index) => (
                  <Link key={index} to={'/inquiries/' + item.inquiry_id} onClick={() => setNoticeOpen(false)}>
                    <span className={item.kind === '逾期' ? 'tag danger' : item.kind === '待审批' ? 'tag warn' : 'tag'}>{item.kind}</span>
                    <span className="notice-text"><strong>{item.title}</strong>{item.detail && <small>{item.detail}</small>}</span>
                  </Link>
                ))}
                {count === 0 && <p>当前没有需要处理的事项</p>}
              </section>
            )}
          </div>
        </div>
        <nav>
          {links.map(([label, to, Icon]) => (
            <Link key={to} to={to} className={isActive(to) ? 'nav-link active' : 'nav-link'}>
              <Icon size={20} />
              <span>{label}</span>
            </Link>
          ))}
        </nav>
        <div className="sidebar-bottom">
          <div className="user-chip">
            <div>
              <strong>{isManager ? '销售经理' : '销售业务员'}</strong>
              <small>{session?.username}</small>
            </div>
            <button className="icon-button" aria-label="退出登录" onClick={() => logout.mutate()}>
              <LogOut size={18} />
            </button>
          </div>
        </div>
      </aside>
      <main className="main-area">
        <div className="page-content">{children}</div>
      </main>
    </div>
  )
}

export default function App() {
  const { data, isLoading, error } = useSession()
  if (isLoading) {
    return (
      <main className="login-screen">
        <div className="loading-row">正在连接工作区…</div>
      </main>
    )
  }
  if (error) {
    return (
      <main className="login-screen">
        <div className="error-banner">无法连接业务服务。请启动后端服务后刷新页面。</div>
      </main>
    )
  }
  if (!data?.authenticated) return <Login />
  return (
    <Routes>
      <Route path="/" element={<Shell><Dashboard /></Shell>} />
      <Route path="/approvals" element={<Shell><Approvals /></Shell>} />
      <Route path="/inquiries" element={<Shell><Inquiries /></Shell>} />
      <Route path="/inquiries/new" element={<Shell><NewInquiry /></Shell>} />
      <Route path="/inquiries/:id" element={<Shell><InquiryWorkflow /></Shell>} />
      <Route path="/products" element={<Shell><EvidenceCatalog /></Shell>} />
      <Route path="/products/:code/specifications/:specId" element={<Shell><SpecificationDetail /></Shell>} />
      <Route path="/customers" element={<Shell><Customers /></Shell>} />
      <Route path="/customers/:id" element={<Shell><CustomerDetail /></Shell>} />
      <Route path="/settings" element={<Shell><Settings /></Shell>} />
      <Route path="*" element={<Shell><Dashboard /></Shell>} />
    </Routes>
  )
}
