import { useEffect, useState } from 'react'
import { createRoot } from 'react-dom/client'
import {
    Activity,
    ArrowRight,
    ChevronRight,
    CircleAlert,
    Clock3,
    Download,
    FolderOpen,
    Laptop,
    Layers,
    Link2Off,
    Monitor,
    Power,
    RefreshCw,
    ShieldCheck,
    SlidersHorizontal,
    Terminal,
} from 'lucide-react'
import './style.css'
import { Transfer, type Reply } from './transfer'
import { HubView, type Hub } from './hub'
import { Glance, Options, type GlanceState } from './glance'

export type Sample = {
    minutes: number
    remaining: number | null
    reset: number | null
    observedAt: number
    receivedAt: number
}
export type Reading = Sample & {
    state: string
    freshUntil: number
    coverage?: {
        count: number
        span: number
        covered: number
        gap: number
        net: number | null
        reason: string | null
    }
}
export type Snapshot = GlanceState & {
    hub: Hub
    transferIssue?: string
    status: string
    restricted?: boolean
    focus?: number
    instances?: { id: number; status: string; pool: number | null }[]
    options?: { id: number; note: string }[]
    pool?: number
    note?: string
    balance?: Reading
    history?: Sample[]
    legacy?: {
        observedAt: number | null
        validFrom: number
        expiresAt: number | null
        remaining: number | null
        state: string
    }
    source?: string
    workspace?: string
    identity?: number
    plan?: string
    quota?: Reading[]
    observedAt?: number
    bindUntil?: number
    refreshInMs?: number
    scheduled?: number
    glass: boolean
    canUseGlass: boolean
}
type Action = () => Promise<string | undefined>
declare global {
    interface Window {
        madk: {
            transfer: (action: 'clear' | 'preview' | 'confirm', ticket?: string) => Promise<Reply>
            status: () => Promise<Snapshot>
            hub: (action: 'connect' | 'disconnect') => ReturnType<Action>
            display: (name: string, value?: string | number | boolean) => ReturnType<Action>
            task: (id: number, url: string) => ReturnType<Action>
            visit: (id: number, url: string) => ReturnType<Action>
            choose: Action
            refresh: Action
            unlink: Action
            legacy: Action
            bind: (id: number, pool: number, at: number) => ReturnType<Action>
            note: (id: number, note: string) => ReturnType<Action>
            focus: (id: number) => ReturnType<Action>
            exportReport: Action
            toggleGlass: Action
            quit: Action
            subscribe: (fn: (value: Snapshot) => void) => () => void
        }
    }
}
const api = window.madk
const instructions: Record<string, string> = {
    storage: '无法安全保存本机历史，已停止监控。请检查 Windows 用户及目录权限。',
    login: '未识别到 ChatGPT 登录。请先在 Codex 登录，再重新选择实例。',
    unknown: '平台没有提供可核对的额度窗口。请稍后刷新。',
    changed: '登录身份、工作区或套餐不一致。已暂停采集，请重新选择实例。',
    disconnected: '本机采集服务已退出，请重新选择实例以恢复。',
    unavailable: '无法读取平台响应。请检查网络、实例目录和 Codex 状态。',
    missing: '未找到 Codex 桌面端附带的命令行工具。请先安装 Codex。',
    timeout: '读取超过 20 秒，已结束本次请求。请检查网络后重试。',
}
const notices: Record<string, string> = {
    noHub: '未配置受支持的私有 Hub。请核对启动环境中的 MADK_DESKTOP_HUB_ORIGIN。',
    badIssue: '请填写完整的 GitHub Issue 地址，不包含查询参数。',
    storage: instructions.storage,
    profileRestart: '本机存储还需一次重启核对，尚未开始采集。请在监控设置中退出监控，重新打开工作台并选择实例。',
    stale: '实例或读数已改变，请重新核对。',
    badLegacy: '无法识别这份文件。请选择 MADK 1.0 额度摘要。',
    saved: '诊断已保存。',
    invalid: '请选取本地、包含 config.toml 的 Codex 实例目录。',
    failed: '保存失败。请使用新的文件名并检查目录权限。',
    busy: '请先完成已打开的对话框。',
}
function time(value?: number | null) {
    return value
        ? new Date(value).toLocaleString('zh-CN', {
              month: '2-digit',
              day: '2-digit',
              hour: '2-digit',
              minute: '2-digit',
              second: '2-digit',
              hour12: false,
          })
        : '暂无'
}
function period(minutes: number) {
    if (minutes === 0) return '点数余额'
    if (minutes === 10080) return '每周'
    if (minutes === 1440) return '每日'
    if (minutes % 1440 === 0) return minutes / 1440 + ' 天'
    if (minutes % 60 === 0) return minutes / 60 + ' 小时'
    return minutes + ' 分钟'
}
const reasons: Record<string, string> = {
    future: '时间异常，请核对设备时钟',
    conflict: '同刻读数冲突，暂停采用',
    reset: '已重置，等待读取',
    stale: '读数已过期',
}
function ReadingCard({ item, now }: { item: Reading; now: number }) {
    const state =
        item.state !== 'current'
            ? item.state
            : now < item.receivedAt
              ? 'future'
              : item.reset && now >= item.reset * 1000
                ? 'reset'
                : now >= item.freshUntil
                  ? 'stale'
                  : 'current'
    const usable = state === 'current' && item.remaining !== null
    const percent = item.minutes !== 0
    const low = usable && percent && item.remaining! <= 15
    return (
        <section className={'reading' + (low ? ' low' : '')}>
            <div className="line">
                <h3>
                    {period(item.minutes)}
                    {percent ? '额度' : ''}
                </h3>
                <Clock3 size={16} />
            </div>
            <strong>{usable ? item.remaining + (percent ? '%' : ' 点') : '—'}</strong>
            <span>{usable ? '剩余' : reasons[state] || '需要重新核对'}</span>
            {usable && percent && (
                <progress value={item.remaining!} max="100" aria-label="剩余额度" />
            )}
            <small>
                观测 {time(item.observedAt)} · 接收 {time(item.receivedAt)}
            </small>
            {usable && <small>有效至 {time(item.freshUntil)}</small>}
            {item.coverage && (
                <>
                    <small>
                        本周期 {item.coverage.count} 次观测 · 覆盖{' '}
                        {Math.floor(item.coverage.covered / 60000)} 分钟 · 最大间隔{' '}
                        {Math.ceil(item.coverage.gap / 60000)} 分钟
                    </small>
                    <small>
                        {item.coverage.count >= 2 && item.coverage.net !== null
                            ? '净减少 ' + item.coverage.net + ' 个百分点 · '
                            : ''}
                        仅按固定阈值提醒，预测未开放
                    </small>
                </>
            )}
            {item.reset !== null && <small>重置于 {time(item.reset * 1000)}</small>}
            {low && (
                <p className="warning">
                    <CircleAlert />
                    {period(item.minutes)}额度{item.remaining === 0 ? '已用完' : '偏低'}
                </p>
            )}
        </section>
    )
}
function Route({ active }: { active: boolean }) {
    return (
        <div className={'route' + (active ? ' active' : '')} aria-label="本机只读链路">
            <div>
                <i>
                    <Terminal />
                </i>
                Codex
            </div>
            <div>
                <i>
                    <Activity />
                </i>
                本机采集
            </div>
            <div>
                <i>
                    <Monitor />
                </i>
                工作台
            </div>
        </div>
    )
}
function LegacyReading({ item, now }: { item: NonNullable<Snapshot['legacy']>; now: number }) {
    const state = item.state !== 'known' ? item.state
        : now < item.validFrom ? 'conflict'
        : item.expiresAt === null || now >= item.expiresAt ? 'expired' : 'known'
    const labels: Record<string, string> = {
        known: '历史读数', expired: '已过期', conflict: '时间或读数冲突',
        unknown: '未知', unverified: '待核实',
    }
    return (
        <p>
            未分窗 · 历史摘要{' '}
            {state === 'known' && item.remaining !== null ? item.remaining + '%' : '无可用读数'}
            （{labels[state]}） · 观测 {time(item.observedAt)}，不计入当前额度。
        </p>
    )
}

function App() {
    const [s, set] = useState<Snapshot & { refreshAt: number }>()
    const [now, tick] = useState(Date.now)
    const [notice, notify] = useState('')
    const [choosing, setChoosing] = useState(false)
    const [settings, configure] = useState(false)
    const [source, selectSource] = useState<'local' | 'hub' | 'transfer'>('local')
    const review = source === 'transfer' && s?.transferIssue
    const remote = source === 'hub'
    useEffect(() => {
        let received = false
        function receive(next: Snapshot) {
            tick(Date.now())
            set({ ...next, refreshAt: performance.now() + (next.refreshInMs || 0) })
        }
        const off = api.subscribe((next) => {
            received = true
            receive(next)
        })
        api.status().then((next) => {
            if (!received) receive(next)
        })
        const keyboard = (e: KeyboardEvent) => {
            if (e.ctrlKey && e.key.toLowerCase() === 'm') {
                e.preventDefault()
                api.display('mode', 'mini')
            }
            if (e.key === 'Escape') {
                configure(false)
                api.display('mode', 'hidden')
            }
        }
        window.addEventListener('keydown', keyboard)
        const t = setInterval(() => tick(Date.now()), 1000)
        return () => {
            off()
            window.removeEventListener('keydown', keyboard)
            clearInterval(t)
        }
    }, [])
    async function run(method: Action) {
        notify('')
        try {
            const result = await method()
            notify(notices[result || ''] || '')
        } catch {
            notify('操作未完成，请从托盘重新打开工作台。')
        }
    }
    if (!s) return <p>正在连接本机工作台…</p>
    if (s.display.panel) return <Glance s={s} now={now} />
    const idle = s.status === 'idle',
        busy = s.status === 'loading',
        ready = s.status === 'ready'
    const blocked = ['login', 'changed', 'disconnected', 'storage'].includes(s.status)
    const pools = new Set(s.instances?.map((i) => i.pool).filter(Boolean))
    const readings = s.balance ? [...(s.quota || []), s.balance] : s.quota
    const expired = !s.bindUntil || now >= s.bindUntil
    const cooldown = Math.max(0, Math.ceil((s.refreshAt - performance.now()) / 1000))
    return (
        <div className={s.glass ? 'surface glass' : 'surface'}>
            <header>
                <div className="brand">
                    <b>M</b>MADK
                </div>
                <span>本机工作台</span>
                <button
                    className="right"
                    title="Ctrl + M"
                    onClick={() => run(() => api.display('mode', 'mini'))}
                >
                    <Monitor />
                    额度小窗
                </button>
                <button aria-expanded={settings} onClick={() => configure(!settings)}>
                    <SlidersHorizontal />
                    监控设置
                </button>
            </header>
            <main>
                {settings && (
                    <aside>
                        <div className="line">
                            <h3>显示与隐私</h3>
                            <button onClick={() => configure(false)}>收起</button>
                        </div>
                        <Options {...s} />
                        <p>
                            {s.canUseGlass
                                ? '可在纯色和系统透明材质之间切换。'
                                : '当前系统不支持透明材质或已限制透明效果，使用纯色。'}
                        </p>
                        <div className="actions">
                            <button disabled={!s.canUseGlass} onClick={() => run(api.toggleGlass)}>
                                <Layers />
                                {s.glass ? '使用纯色' : '使用透明材质'}
                            </button>
                            <button onClick={() => run(api.exportReport)}>
                                <Download />
                                导出脱敏诊断
                            </button>
                            <button onClick={() => run(api.legacy)}>读取旧摘要</button>
                            <button onClick={() => run(api.quit)}>
                                <Power />
                                退出监控
                            </button>
                        </div>
                        {s.legacy && <LegacyReading item={s.legacy} now={now} />}
                        <small>
                            诊断仅含版本、平台、显示缩放、采集状态、观测时间与可见周期。不含身份、目录或额度值。
                        </small>
                    </aside>
                )}
                {notice && (
                    <p role="status" className="notice">
                        {notice}
                    </p>
                )}
                <nav className="actions sources" aria-label="选择数据来源">
                    <button aria-pressed={!remote && !review} onClick={() => selectSource('local')}>
                        本机 Codex
                    </button>
                    <button aria-pressed={remote} onClick={() => selectSource('hub')}>
                        私有 Hub
                    </button>
                    {s.transferIssue && (
                        <button aria-pressed={!!review} onClick={() => selectSource('transfer')}>
                            交接核对
                        </button>
                    )}
                </nav>
                {review ? (
                    <Transfer now={now} issue={review} />
                ) : remote ? (
                    <HubView hub={s.hub} now={now} run={run} />
                ) : (
                    <>
                        <div className="heading">
                            <div>
                                <div className="overline">
                                    <Laptop /> 本机 · WINDOWS
                                </div>
                                <h1>{idle ? '连接本机 Codex' : 'Codex 用量窗口'}</h1>
                            </div>
                            {!!s.focus && (
                                <div className="actions">
                                    <button onClick={() => run(api.unlink)}>
                                        <Link2Off />
                                        断开
                                    </button>
                                    {!blocked && (
                                        <button
                                            disabled={busy || !!cooldown}
                                            onClick={() => run(api.refresh)}
                                        >
                                            <RefreshCw />
                                            {busy
                                                ? '读取中'
                                                : cooldown
                                                  ? '刷新 · ' + cooldown + 's'
                                                  : '刷新'}
                                        </button>
                                    )}
                                </div>
                            )}
                        </div>
                        {!!s.instances?.length && (
                            <nav className="actions instances" aria-label="切换本机实例">
                                {s.instances.map((i) => (
                                    <button
                                        key={i.id}
                                        aria-pressed={s.focus === i.id}
                                        onClick={() => run(() => api.focus(i.id))}
                                    >
                                        实例 {i.id} ·{' '}
                                        {i.status === 'changed' || i.status === 'login'
                                            ? '需复核'
                                            : i.pool
                                              ? '池 ' + i.pool
                                              : '未绑定'}
                                    </button>
                                ))}
                                <small className="right">
                                    {s.instances.length} 个实例 · {pools.size} 个已确认额度池
                                </small>
                            </nav>
                        )}
                        <div className="columns">
                            <article>
                                <div className="line">
                                    <h2>
                                        {idle
                                            ? '首次连接'
                                            : s.pool
                                              ? '额度池 ' + s.pool
                                              : '当前实例'}
                                    </h2>
                                    <em className={ready ? 'live' : ''}>
                                        {idle
                                            ? '未连接'
                                            : ready
                                              ? '已读取'
                                              : busy
                                                ? '读取中'
                                                : '待核对'}
                                    </em>
                                </div>
                                {idle && <Route active={ready} />}
                                {idle ? (
                                    <>
                                        <h2>选择一个已获准的实例目录</h2>
                                        <p>
                                            找到该实例的 <code>CODEX_HOME</code>，其中应包含{' '}
                                            <code>config.toml</code>
                                            。默认每 3 分钟读取登录工作区与可见额度，读数最多有效 4
                                            分钟。若启用自适应采样，按窗口核对有效期。
                                        </p>
                                    </>
                                ) : (
                                    <>
                                        {instructions[s.status] && (
                                            <p className="warning">
                                                <CircleAlert />
                                                {s.restricted
                                                    ? '平台已限制当前用量。请在 Codex 核对使用权限和支出上限。'
                                                    : instructions[s.status]}
                                            </p>
                                        )}
                                        <dl>
                                            <dt>数据来源</dt>
                                            <dd>{s.source || 'Codex App Server'}</dd>
                                            {s.plan && (
                                                <>
                                                    <dt>套餐</dt>
                                                    <dd>{s.plan}</dd>
                                                </>
                                            )}
                                            {s.identity && (
                                                <>
                                                    <dt>本次登录标识</dt>
                                                    <dd>身份 {s.identity}</dd>
                                                </>
                                            )}
                                            <dt>登录工作区</dt>
                                            <dd>{s.workspace || '未提供'}</dd>
                                            <dt>观测时间</dt>
                                            <dd>{time(s.observedAt)}</dd>
                                            <dt>下次读取</dt>
                                            <dd>{time(s.scheduled)}</dd>
                                        </dl>
                                        {!!s.pool &&
                                            !s.display.privacy &&
                                            (s.task ? (
                                                <div className="actions alias">
                                                    <button
                                                        disabled={!ready}
                                                        onClick={() =>
                                                            run(() =>
                                                                api.visit(s.focus!, s.task!.url),
                                                            )
                                                        }
                                                    >
                                                        打开 {s.task.project} #{s.task.number}
                                                    </button>
                                                    {s.transferIssue && (
                                                        <button onClick={() => selectSource('transfer')}>
                                                            核对此任务交接
                                                        </button>
                                                    )}
                                                    <button
                                                        disabled={!ready}
                                                        onClick={() =>
                                                            run(() => api.task(s.focus!, ''))
                                                        }
                                                    >
                                                        解除关联
                                                    </button>
                                                </div>
                                            ) : (
                                                <form
                                                    key={'task' + s.focus}
                                                    className="actions alias"
                                                    onSubmit={(e) => {
                                                        e.preventDefault()
                                                        const url = String(
                                                            new FormData(e.currentTarget).get(
                                                                'issue',
                                                            ),
                                                        ).trim()
                                                        run(() => api.task(s.focus!, url))
                                                    }}
                                                >
                                                    <input
                                                        name="issue"
                                                        type="url"
                                                        placeholder="GitHub Issue 地址 · 仅本次连接"
                                                        required
                                                        maxLength={240}
                                                        aria-label="GitHub Issue 地址"
                                                    />
                                                    <button disabled={!ready}>确认关联</button>
                                                </form>
                                            ))}
                                        {!!s.pool && (
                                            <form
                                                key={s.pool}
                                                className="actions alias"
                                                onSubmit={(e) => {
                                                    e.preventDefault()
                                                    const value = String(
                                                        new FormData(e.currentTarget).get('alias'),
                                                    )
                                                    run(() => api.note(s.focus!, value))
                                                }}
                                            >
                                                <input
                                                    name="alias"
                                                    aria-label="本机额度池备注"
                                                    placeholder="本机额度池备注"
                                                    maxLength={48}
                                                    defaultValue={s.note}
                                                />
                                                <button>保存备注</button>
                                            </form>
                                        )}
                                    </>
                                )}
                                <button
                                    className="primary"
                                    disabled={busy || choosing}
                                    onClick={async () => {
                                        setChoosing(true)
                                        try {
                                            await run(api.choose)
                                        } finally {
                                            setChoosing(false)
                                        }
                                    }}
                                >
                                    <FolderOpen />
                                    {choosing ? '正在准备连接…' : idle ? '选择实例目录' : blocked ? '重新选择实例' : '添加实例'}
                                    <ChevronRight />
                                </button>
                            </article>
                            {idle ? (
                                <section className="privacy">
                                    <ShieldCheck size={29} />
                                    <h2>由你控制读取范围</h2>
                                    <p>
                                        未选择时不启动采集。不会扫描其他实例、读取对话内容或变更任务。确认后本机加密保存额度池绑定和备注，写入时清理超过
                                        14 天的读数。
                                    </p>
                                    <hr />
                                    <h3>关闭窗口后</h3>
                                    <p>工作台留在系统托盘，点击托盘图标即可重新打开。</p>
                                    <h3>退出监控后</h3>
                                    <p>
                                        只停止本机观察服务，Worker 继续运行。下次启动需要重新选择。
                                    </p>
                                </section>
                            ) : ready && !s.pool ? (
                                <section className="confirm">
                                    <ShieldCheck />
                                    <h2>确认额度归属</h2>
                                    <p>
                                        请核对当前账号与工作区。仅当两个实例使用同一份额度时，才选择已有池。确认后加密保存本机历史。
                                    </p>
                                    {expired && (
                                        <p role="status">读数已失效，请等待下次采集或刷新后再确认。</p>
                                    )}
                                    {s.options?.map((p) => (
                                        <button
                                            key={p.id}
                                            disabled={expired}
                                            onClick={() =>
                                                run(() => api.bind(s.focus!, p.id, s.observedAt!))
                                            }
                                        >
                                            确认共用池 {p.id} {p.note}
                                        </button>
                                    ))}
                                    <button
                                        className="primary"
                                        disabled={expired}
                                        onClick={() =>
                                            run(() => api.bind(s.focus!, 0, s.observedAt!))
                                        }
                                    >
                                        新建独立额度池
                                    </button>
                                </section>
                            ) : (
                                <div className="readings" aria-live="polite">
                                    {readings?.length ? (
                                        readings.map((item) => (
                                            <ReadingCard key={item.minutes} item={item} now={now} />
                                        ))
                                    ) : (
                                        <section className="reading">
                                            <Activity />
                                            <h2>{busy ? '正在读取额度' : '暂无可核对的读数'}</h2>
                                            <small>仅显示当前工作区实际提供的窗口。</small>
                                        </section>
                                    )}
                                </div>
                            )}
                        </div>
                        {!!s.history?.length && (
                            <details key={s.pool} className="history">
                                <summary>
                                    池 {s.pool} · 近期观测（{s.history.length} 条）
                                </summary>
                                <table>
                                    <thead>
                                        <tr>
                                            <th>窗口</th>
                                            <th>当时剩余</th>
                                            <th>观测</th>
                                            <th>接收</th>
                                            <th>重置</th>
                                        </tr>
                                    </thead>
                                    <tbody>
                                        {s.history.map((r, i) => (
                                            <tr key={i}>
                                                <td>{period(r.minutes)}</td>
                                                <td>
                                                    {r.remaining}
                                                    {r.minutes ? '%' : ' 点'}
                                                </td>
                                                <td>{time(r.observedAt)}</td>
                                                <td>{time(r.receivedAt)}</td>
                                                <td>{r.reset ? time(r.reset * 1000) : '—'}</td>
                                            </tr>
                                        ))}
                                    </tbody>
                                </table>
                            </details>
                        )}
                    </>
                )}
                {!remote && !review && (
                    <footer>
                        <ShieldCheck /> 仅在本机读取 <span>·</span> 不参与派单或释放租约
                        <button className="right" onClick={() => run(api.exportReport)}>
                            脱敏诊断 <ArrowRight />
                        </button>
                    </footer>
                )}
            </main>
        </div>
    )
}
createRoot(document.getElementById('root')!).render(<App />)
