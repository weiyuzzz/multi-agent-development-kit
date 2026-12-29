import { useState } from 'react'
import { BellOff, Bell, X, Pin, PanelLeft, PanelRight, Monitor, Shrink, EyeOff } from 'lucide-react'
import type { Reading, Sample, Snapshot } from './main'
import './glance.css'

type Card = { id: number; pool: number; windows: Reading[]; history: Sample[]; linked: boolean }
export type GlanceState = {
    cards: Card[]
    display: {
        mode: string
        expanded: boolean
        pinned: boolean
        onTop: boolean
        privacy: boolean
        quiet: boolean
        panel: boolean
    }
    task?: { url: string; project: string; number: string }
}
const action = (name: string, value?: string | number | boolean) => window.madk.display(name, value)
const clock = (time: number) => new Date(time).toTimeString().slice(0, 8)
function period(m: number) {
    if (m === 10080) return '周'
    if (!m) return '点数'
    return m % 60 === 0 ? m / 60 + 'h' : m + 'm'
}
const fresh = (s: Reading, now: number) =>
    s.state === 'current' && s.remaining != null && s.receivedAt <= now && now < s.freshUntil
const low = (s: Reading, now: number) => fresh(s, now) && s.minutes > 0 && s.remaining! <= 15
const value = (s: Sample) => s.remaining + (s.minutes ? '%' : ' 点')
function lane(c: Card, now: number) {
    return (
        c.windows
            .filter((w) => fresh(w, now) && w.minutes)
            .sort((a, b) => a.remaining! - b.remaining!)[0] ?? c.windows[0]
    )
}
function Pool({ card, now }: { card: Card; now: number }) {
    const [active, set] = useState(false)
    return (
        <div
            className="glancePool"
            onMouseEnter={() => set(true)}
            onMouseLeave={() => set(false)}
            onFocus={() => set(true)}
            onBlur={() => set(false)}
        >
            <button
                onClick={() => action('main', card.id)}
                aria-label={'查看池 ' + card.pool + ' 的任务'}
            >
                <div className="line">
                    <b>额度池 {card.pool}</b>
                    <small>{card.linked ? '任务详情 →' : '未关联'}</small>
                </div>
                {card.windows.map((s) => (
                    <div className={'meter' + (low(s, now) ? ' risk' : '')} key={s.minutes}>
                        <span>{period(s.minutes)}</span>
                        <strong>{fresh(s, now) ? value(s) : '待核对'}</strong>
                        {s.minutes > 0 && fresh(s, now) ? (
                            <progress max="100" value={s.remaining!} />
                        ) : (
                            <i />
                        )}
                        <time>{clock(s.observedAt)}</time>
                    </div>
                ))}
                {!card.windows.length && <small>暂无当前读数</small>}
            </button>
            {active && (
                <div className="samples">
                    <b>最近观测</b>
                    {card.history.map((s, i) => (
                        <div key={i} className="line">
                            <time>{clock(s.observedAt)}</time>
                            <span>{period(s.minutes)}</span>
                            <span>{value(s)}</span>
                        </div>
                    ))}
                </div>
            )}
        </div>
    )
}
export function Glance({ s, now }: { s: Snapshot; now: number }) {
    const { display: d, cards } = s
    const edge = d.mode === 'left' || d.mode === 'right'
    if (edge && !d.expanded)
        return (
            <div
                className="dock"
                onMouseEnter={() => action('expand', true)}
                onFocus={() => action('expand', true)}
            >
                <button aria-label="展开额度栏" onClick={() => action('expand', true)}>
                    M
                </button>
                {cards.slice(0, 4).map((c) => {
                    const item = lane(c, now)
                    return (
                        <button
                            className={item && low(item, now) ? 'risk' : ''}
                            key={c.pool}
                            onClick={() => action('main', c.id)}
                        >
                            <small>
                                {c.pool} · {item ? period(item.minutes) : '—'}
                            </small>
                            <b>{item && fresh(item, now) ? value(item) : '—'}</b>
                        </button>
                    )
                })}
                {cards.length > 4 && <small>+{cards.length - 4}</small>}
                {!cards.length && (
                    <button aria-label="打开工作台" onClick={() => action('main')}>
                        <Monitor />
                    </button>
                )}
            </div>
        )
    return (
        <div
            className="glance"
            onMouseLeave={() => {
                if (edge) action('expand', false)
            }}
            onMouseEnter={() => {
                if (edge) action('expand', true)
            }}
        >
            <div className="line bar">
                <b className={edge ? '' : 'drag'}>MADK · 本机</b>
                <button title="打开工作台" aria-label="打开工作台" onClick={() => action('main')}>
                    <Monitor />
                </button>
                <button
                    title={edge ? '固定展开' : '窗口置顶'}
                    aria-label={edge ? '固定展开' : '窗口置顶'}
                    aria-pressed={edge ? d.pinned : d.onTop}
                    onClick={() => action(edge ? 'pin' : 'top')}
                >
                    <Pin />
                </button>
                <button
                    title={edge ? '进入小窗' : '贴到右侧'}
                    aria-label={edge ? '进入小窗' : '贴到右侧'}
                    onClick={() => action('mode', edge ? 'mini' : 'right')}
                >
                    {edge ? <Shrink /> : <PanelRight />}
                </button>
                <button
                    title="隐藏浮窗"
                    aria-label="隐藏浮窗"
                    onClick={() => action('mode', 'hidden')}
                >
                    <X />
                </button>
            </div>
            {d.privacy ? (
                <p>已隐藏额度信息</p>
            ) : !cards.length ? (
                <p>请在工作台连接实例并确认额度归属。</p>
            ) : (
                cards.map((c) => <Pool key={c.pool} card={c} now={now} />)
            )}
            <small>{d.quiet ? '勿扰开启' : '提醒开启'} · 悬停或聚焦查看历史</small>
        </div>
    )
}
export function Options({ display: d }: GlanceState) {
    return (
        <div className="actions options">
            <button aria-pressed={d.mode === 'left'} onClick={() => action('mode', 'left')}>
                <PanelLeft />
                左侧贴边
            </button>
            <button aria-pressed={d.mode === 'right'} onClick={() => action('mode', 'right')}>
                <PanelRight />
                右侧贴边
            </button>
            <button onClick={() => action('mode', 'hidden')}>隐藏浮窗</button>
            <button aria-pressed={d.onTop} onClick={() => action('top')}>
                <Pin />
                置顶
            </button>
            <button aria-pressed={d.privacy} onClick={() => action('privacy')}>
                <EyeOff />
                浮窗隐私
            </button>
            <button aria-pressed={d.quiet} onClick={() => action('quiet')}>
                {d.quiet ? <BellOff /> : <Bell />}
                {d.quiet ? '勿扰已开' : '提醒已开'}
            </button>
        </div>
    )
}
