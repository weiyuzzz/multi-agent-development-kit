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

type Reading = { minutes: number; remaining: number; reset: number }
type Snapshot = {
    status: string
    source?: string
    workspace?: string
    plan?: string
    quota?: Reading[]
    observedAt?: number
    next?: number
    scheduled?: number
    glass: boolean
    canUseGlass: boolean
}
type Action = () => Promise<string | undefined>
declare global {
    interface Window {
        madk: {
            status: () => Promise<Snapshot>
            choose: Action
            refresh: Action
            unlink: Action
            exportReport: Action
            toggleGlass: Action
            quit: Action
            subscribe: (fn: (value: Snapshot) => void) => () => void
        }
    }
}
const api = window.madk
const instructions: Record<string, string> = {
    login: '未识别到 ChatGPT 登录。请先在 Codex 登录，再重新选择实例。',
    unknown: '平台没有提供可核对的额度窗口。请稍后刷新。',
    changed: '登录身份或工作区已改变。已暂停采集，请重新选择实例。',
    disconnected: '本机采集服务已退出，请重新选择实例以恢复。',
    unavailable: '无法读取平台响应。请检查网络、实例目录和 Codex 状态。',
    missing: '未找到 Codex 桌面端附带的命令行工具。请先安装 Codex。',
    timeout: '读取超过 20 秒，已结束本次请求。请检查网络后重试。',
}
const notices: Record<string, string> = {
    saved: '诊断已保存。',
    invalid: '请选取本地、包含 config.toml 的 Codex 实例目录。',
    failed: '保存失败。请使用新的文件名并检查目录权限。',
    busy: '请先完成已打开的对话框。',
}
function time(value?: number) {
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
    if (minutes === 10080) return '每周'
    if (minutes === 1440) return '每日'
    if (minutes % 1440 === 0) return minutes / 1440 + ' 天'
    if (minutes % 60 === 0) return minutes / 60 + ' 小时'
    return minutes + ' 分钟'
}
function ReadingCard({ item, snapshot, now }: { item: Reading; snapshot: Snapshot; now: number }) {
    const usable =
        item.reset * 1000 > now &&
        !!snapshot.observedAt &&
        now - snapshot.observedAt <= 600000 &&
        now >= snapshot.observedAt
    return (
        <section className={'reading' + (usable && item.remaining <= 15 ? ' low' : '')}>
            <div className="line">
                <h3>{period(item.minutes)}额度</h3>
                <Clock3 size={16} />
            </div>
            <strong>{usable ? item.remaining + '%' : '—'}</strong>
            <span>{usable ? '剩余' : '需要重新核对'}</span>
            {usable && <progress value={item.remaining} max="100" aria-label="剩余额度" />}
            <small>{usable ? '重置于 ' + time(item.reset * 1000) : '窗口已重置或观测已过期'}</small>
            {usable && item.remaining <= 15 && (
                <p className="warning">
                    <CircleAlert />
                    剩余额度较低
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
function App() {
    const [s, set] = useState<Snapshot>()
    const [now, tick] = useState(Date.now)
    const [notice, notify] = useState('')
    const [settings, configure] = useState(false)
    useEffect(() => {
        let received = false
        const off = api.subscribe((next) => {
            received = true
            tick(Date.now())
            set(next)
        })
        api.status().then((next) => {
            if (!received) set(next)
        })
        const t = setInterval(() => tick(Date.now()), 1000)
        return () => {
            off()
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
    const idle = s.status === 'idle',
        busy = s.status === 'loading',
        ready = s.status === 'ready'
    const blocked = ['login', 'changed', 'disconnected'].includes(s.status)
    const cooldown = Math.max(0, Math.ceil(((s.next || 0) - now) / 1000))
    return (
        <div className={s.glass ? 'surface glass' : 'surface'}>
            <header>
                <div className="brand">
                    <b>M</b>MADK
                </div>
                <span>本机工作台</span>
                <button
                    className="right"
                    aria-expanded={settings}
                    onClick={() => configure(!settings)}
                >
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
                            <button onClick={() => run(api.quit)}>
                                <Power />
                                退出监控
                            </button>
                        </div>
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
                <div className="heading">
                    <div>
                        <div className="overline">
                            <Laptop /> 本机 · WINDOWS
                        </div>
                        <h1>{idle ? '连接本机 Codex' : 'Codex 用量窗口'}</h1>
                    </div>
                    {!idle && (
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
                <div className="columns">
                    <article>
                        <div className="line">
                            <h2>{idle ? '首次连接' : '当前实例'}</h2>
                            <em className={ready ? 'live' : ''}>
                                {idle ? '未连接' : ready ? '已读取' : busy ? '读取中' : '待核对'}
                            </em>
                        </div>
                        <Route active={ready} />
                        {idle ? (
                            <>
                                <h2>选择一个已获准的实例目录</h2>
                                <p>
                                    找到该实例的 <code>CODEX_HOME</code>，其中应包含{' '}
                                    <code>config.toml</code>
                                    。选择后会读取登录工作区与平台可见的额度，每 5 分钟更新一次。
                                </p>
                            </>
                        ) : (
                            <>
                                {instructions[s.status] && (
                                    <p className="warning">
                                        <CircleAlert />
                                        {instructions[s.status]}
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
                                    <dt>登录工作区</dt>
                                    <dd>{s.workspace || '未提供'}</dd>
                                    <dt>观测时间</dt>
                                    <dd>{time(s.observedAt)}</dd>
                                    <dt>下次读取</dt>
                                    <dd>{time(s.scheduled)}</dd>
                                </dl>
                            </>
                        )}
                        <button className="primary" disabled={busy} onClick={() => run(api.choose)}>
                            <FolderOpen />
                            {idle ? '选择实例目录' : blocked ? '重新选择实例' : '切换实例'}
                            <ChevronRight />
                        </button>
                    </article>
                    {idle ? (
                        <section className="privacy">
                            <ShieldCheck size={29} />
                            <h2>由你控制读取范围</h2>
                            <p>未选择时不启动采集。不会扫描其他实例、读取对话内容或变更任务。</p>
                            <hr />
                            <h3>关闭窗口后</h3>
                            <p>工作台留在系统托盘，点击托盘图标即可重新打开。</p>
                            <h3>退出监控后</h3>
                            <p>只停止本机观察服务，Worker 继续运行。下次启动需要重新选择。</p>
                        </section>
                    ) : (
                        <div className="readings" aria-live="polite">
                            {s.quota?.length ? (
                                s.quota.map((item) => (
                                    <ReadingCard
                                        key={item.minutes}
                                        item={item}
                                        snapshot={s}
                                        now={now}
                                    />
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
                <footer>
                    <ShieldCheck /> 仅在本机读取 <span>·</span> 不参与派单或释放租约
                    <button className="right" onClick={() => run(api.exportReport)}>
                        脱敏诊断 <ArrowRight />
                    </button>
                </footer>
            </main>
        </div>
    )
}
createRoot(document.getElementById('root')!).render(<App />)
