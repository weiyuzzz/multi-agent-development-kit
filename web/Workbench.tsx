import { ActivityChart } from "./ActivityChart";
import { useEffect, useRef, useState } from "react";
import { usePair } from "./ProgressPair";
import "./workbench.css";

type Worker = {
    agent_id: string;
    membership: string;
    availability: string;
    heartbeat_at?: string | null;
    freshness: string;
    quota_remaining_percent: number | "unknown";
};
type Task = {
    agent_id: string;
    assignment_id: string;
    issue_ref: string;
    status: string;
    session_id: string | null;
    lease_status: string;
};
type Session = {
    agent_id: string;
    session_id: string;
    status: string;
    control_status: string;
    freshness: string;
};
type Project = {
    project_id: string;
    revision: string;
    checked_at: string;
    event_count: number;
    activity?: number[];
    workers: Worker[];
    assignments: Task[];
    sessions: Session[];
};
const names: Record<string, string> = {
    unknown: "未知",
    waiting_input: "等待输入",
    ended: "已结束",
    created: "已创建",
    completed: "已完成",
    superseded: "已替代",
    ready: "就绪",
    rework_queued: "待返工",
    retiring: "退出中",
    removed: "已移除",
    release_requested: "申请释放",
    enabled: "已启用",
    disabled: "已禁用",
    active: "活跃",
    reserved: "已预留",
    blocked: "受阻",
    in_review: "评审中",
    handed_off: "已交接",
    cancelled: "已取消",
    held: "持有",
    released: "已释放",
    fresh: "新鲜",
    stale: "过期",
    online: "在线",
    offline: "离线",
    stopped: "已停止",
    pause_requested: "请求暂停",
    running: "运行中",
};
const label = (s: string) => (Object.hasOwn(names, s) ? names[s] : s);
function valid(p: Project) {
    return (
        p &&
        typeof p.project_id === "string" &&
        /^[0-9a-f]{40}$/.test(p.revision) &&
        Number.isFinite(Date.parse(p.checked_at)) &&
        Number.isInteger(p.event_count) &&
        (p.activity === undefined ||
            (Array.isArray(p.activity) &&
                p.activity.length === 60 &&
                p.activity.every((n) => Number.isSafeInteger(n) && n >= 0))) &&
        Array.isArray(p.workers) &&
        p.workers.every(
            (w) =>
                [w.agent_id, w.membership, w.availability, w.freshness].every(
                    (x) => typeof x === "string",
                ) &&
                (w.quota_remaining_percent === "unknown" ||
                    Number.isInteger(w.quota_remaining_percent)),
        ) &&
        Array.isArray(p.assignments) &&
        p.assignments.every(
            (t) =>
                [
                    t.agent_id,
                    t.assignment_id,
                    t.issue_ref,
                    t.status,
                    t.lease_status,
                ].every((x) => typeof x === "string") &&
                (t.session_id === null || typeof t.session_id === "string"),
        ) &&
        Array.isArray(p.sessions) &&
        p.sessions.every((s) =>
            [
                s.agent_id,
                s.session_id,
                s.status,
                s.control_status,
                s.freshness,
            ].every((x) => typeof x === "string"),
        )
    );
}

export function useProject() {
    const pair = usePair();
    const [data, set] = useState<Project | null>(null),
        [error, message] = useState(""),
        [busy, working] = useState(false);
    const pending = useRef<AbortController | null>(null);
    function clear() {
        pending.current?.abort();
        set(null);
        message("");
    }
    async function refresh() {
        const key = pair.key();
        if (!key || pending.current) return;
        const controller = new AbortController();
        pending.current = controller;
        working(true);
        const timeout = setTimeout(() => controller.abort(), 120000);
        try {
            const res = await fetch("/v1/workbench", {
                headers: { "X-MADK-Session": key },
                mode: "same-origin",
                credentials: "omit",
                cache: "no-store",
                redirect: "error",
                referrerPolicy: "no-referrer",
                signal: controller.signal,
            });
            if (key !== pair.key()) return;
            if (res.status === 403) {
                set(null);
                if (pair.code === "active") pair.rejected();
                message("尚未获授权或授权已过期，请在终端核对。");
                return;
            }
            if (!res.ok) throw Error();
            const next = await res.json();
            if (!valid(next)) throw Error();
            if (key !== pair.key() || controller.signal.aborted) return;
            set(next);
            message("");
            pair.confirmed();
        } catch {
            if (key === pair.key())
                message(
                    "无法同步项目，请检查网络和仓库权限。显示的历史记录可能已过期。",
                );
        } finally {
            clearTimeout(timeout);
            pending.current = null;
            working(false);
        }
    }
    useEffect(() => {
        window.addEventListener("pagehide", clear);
        return () => {
            window.removeEventListener("pagehide", clear);
            pending.current?.abort();
        };
    }, []);
    useEffect(() => {
        if (pair.code !== "active") return;
        const timer = setInterval(refresh, 30000);
        const expiry = setTimeout(() => {
            clear();
            void pair.logout();
        }, 15 * 60000);
        return () => {
            clearInterval(timer);
            clearTimeout(expiry);
        };
    }, [pair.code]);
    return {
        data,
        error,
        busy,
        refresh,
        pair,
        logout: () => {
            clear();
            void pair.logout();
        },
    };
}

export function ProjectPanel({
    source,
    page,
    navigate,
}: {
    source: ReturnType<typeof useProject>;
    page: number;
    navigate: (n: number) => void;
}) {
    const { data, pair, error, busy } = source;
    return (
        <div className="wb">
            {!data && (
                <section className="wbConnect">
                    <h2>连接 GitHub 项目</h2>
                    <p>
                        用本机启动器指定项目仓库，在私人终端输入{" "}
                        <code>pair</code> 后申请配对。
                    </p>
                    {!pair.code ? (
                        <button
                            className="primary"
                            disabled={pair.working}
                            onClick={pair.request}
                        >
                            申请工作台配对
                        </button>
                    ) : (
                        <>
                            <p>
                                请在终端输入 <code>confirm-workbench</code>
                                ，核对项目和八位码 <strong>
                                    {pair.code}
                                </strong>{" "}
                                后读取。授权只读，有效期 15 分钟。
                            </p>
                            <button disabled={busy} onClick={source.refresh}>
                                读取项目
                            </button>
                        </>
                    )}
                </section>
            )}
            {pair.notice && <p role="status">{pair.notice}</p>}
            {error && <p role="alert">{error}</p>}
            <div className="wbLine">
                {data && (
                    <small>
                        上次核对 {new Date(data.checked_at).toLocaleString()} ·{" "}
                        {data.revision.slice(0, 12)} · {data.event_count} 条事件
                        · 每 30 秒同步
                    </small>
                )}
                {pair.code && <button onClick={source.logout}>断开连接</button>}
            </div>
            {data && (
                <Records
                    key={data.project_id + page}
                    project={data}
                    page={page}
                    navigate={navigate}
                />
            )}
        </div>
    );
}

function Records({
    project: p,
    page,
    navigate,
}: {
    project: Project;
    page: number;
    navigate: (n: number) => void;
}) {
    const [query, search] = useState(""),
        [filter, select] = useState("");
    const match = (...values: string[]) =>
        values.join(" ").toLowerCase().includes(query.trim().toLowerCase());
    const tasks = p.assignments;
    const active = tasks.filter((t) => t.status === "active");
    const handoffs = tasks.filter((t) =>
        ["handed_off", "in_review"].includes(t.status),
    );
    const list = (page === 7 ? handoffs : tasks)
        .filter(
            (t) =>
                (!filter || filter === t.status) &&
                match(
                    t.issue_ref,
                    t.agent_id,
                    t.assignment_id,
                    t.session_id ?? "",
                ),
        )
        .sort(
            (a, b) =>
                Number(b.status === "active") - Number(a.status === "active") ||
                b.issue_ref.localeCompare(a.issue_ref, "en", { numeric: true }),
        );
    const people = p.workers.filter((w) => match(w.agent_id));
    const sessions = p.sessions.filter((s) => match(s.session_id, s.agent_id));
    const counts = [
        p.workers.length,
        tasks.length,
        active.length,
        handoffs.length,
        p.sessions.length,
    ];
    return (
        <>
            {page === 0 && (
                <div className="summary">
                    {[
                        "登记成员",
                        "全部派单",
                        "活跃派单",
                        "交接与评审",
                        "登记会话",
                    ].map((name, i) => (
                        <button
                            key={name}
                            onClick={() => {
                                if (i === 2) {
                                    search("");
                                    select("active");
                                    return;
                                }
                                navigate([2, 3, 3, 7, 4][i]);
                            }}
                        >
                            {name}
                            <b>{counts[i]}</b>
                        </button>
                    ))}
                </div>
            )}
            {page === 0 && p.activity && (
                <ActivityChart values={p.activity} end={p.checked_at} />
            )}
            {page === 1 ? (
                <section>
                    <h2>{p.project_id}</h2>
                    <p>项目版本 {p.revision}</p>
                    <p>
                        事件 {p.event_count} · 派单 {tasks.length} · 会话{" "}
                        {p.sessions.length}
                    </p>
                    <button onClick={() => navigate(3)}>查看任务看板</button>
                </section>
            ) : (
                <>
                    <div className="tools">
                        <input
                            aria-label="搜索记录"
                            placeholder="搜索 Worker、Issue 或编号"
                            value={query}
                            onChange={(e) => search(e.target.value)}
                        />
                        {[0, 3, 7].includes(page) && (
                            <select
                                aria-label="派单状态"
                                value={filter}
                                onChange={(e) => select(e.target.value)}
                            >
                                <option value="">全部状态</option>
                                {Array.from(
                                    new Set(
                                        (page === 7 ? handoffs : tasks).map(
                                            (t) => t.status,
                                        ),
                                    ),
                                ).map((s) => (
                                    <option key={s} value={s}>
                                        {label(s)}
                                    </option>
                                ))}
                            </select>
                        )}
                    </div>
                    <div className={page === 0 ? "wbColumns" : ""}>
                        {[0, 3, 7].includes(page) && (
                            <section>
                                <h2>派单队列 · {list.length}</h2>
                                {!list.length && <p>暂无匹配派单</p>}
                                {list.map((t) => (
                                    <details key={t.assignment_id}>
                                        <summary>
                                            <span>{t.issue_ref}</span>
                                            <small>{t.agent_id}</small>
                                            <span
                                                className={
                                                    "tag " +
                                                    (t.status === "blocked"
                                                        ? "red"
                                                        : t.status === "active"
                                                          ? "orange"
                                                          : "")
                                                }
                                            >
                                                {label(t.status)}
                                            </span>
                                        </summary>
                                        <p>派单 {t.assignment_id}</p>
                                        {/^[A-Za-z0-9][A-Za-z0-9-]*\/[A-Za-z0-9][A-Za-z0-9_.-]*#[1-9][0-9]*$/.test(
                                            t.issue_ref,
                                        ) && (
                                            <a
                                                href={
                                                    "https://github.com/" +
                                                    t.issue_ref.replace(
                                                        "#",
                                                        "/issues/",
                                                    )
                                                }
                                                target="_blank"
                                                rel="noopener noreferrer"
                                            >
                                                在 GitHub 查看 Issue ↗
                                            </a>
                                        )}
                                        <p>
                                            会话 {t.session_id ?? "未绑定"} ·
                                            租约 {label(t.lease_status)}
                                        </p>
                                    </details>
                                ))}
                            </section>
                        )}
                        {[0, 2, 6].includes(page) && (
                            <section>
                                <h2>Worker 状态 · {people.length}</h2>
                                <p>
                                    最近观测到{" "}
                                    {
                                        people.filter(
                                            (w) => w.availability === "online",
                                        ).length
                                    }{" "}
                                    位在线，
                                    {
                                        people.filter(
                                            (w) => w.availability === "unknown",
                                        ).length
                                    }{" "}
                                    位未知。Host 心跳不代表任务正在执行。
                                </p>
                                {!people.length && <p>暂无 Worker</p>}
                                {people.map((w) => {
                                    const held = active.filter(
                                        (t) => t.agent_id === w.agent_id,
                                    );
                                    return (
                                        <details key={w.agent_id}>
                                            <summary>
                                                <b>{w.agent_id}</b>
                                                <small>
                                                    {label(w.membership)}
                                                </small>
                                                <span className="tag">
                                                    {label(w.availability)}
                                                </span>
                                            </summary>
                                            <p>
                                                心跳 {label(w.freshness)}{" "}
                                                {w.heartbeat_at &&
                                                typeof w.heartbeat_at ===
                                                    "string"
                                                    ? new Date(
                                                          w.heartbeat_at,
                                                      ).toLocaleString()
                                                    : ""}{" "}
                                                · 剩余额度{" "}
                                                {w.quota_remaining_percent ===
                                                "unknown"
                                                    ? "未知"
                                                    : w.quota_remaining_percent +
                                                      "%"}
                                            </p>
                                            {held.map((t) => (
                                                <p key={t.assignment_id}>
                                                    {t.issue_ref} ·{" "}
                                                    {t.assignment_id}
                                                </p>
                                            ))}
                                        </details>
                                    );
                                })}
                                {people
                                    .filter(
                                        (w) =>
                                            active.filter(
                                                (t) =>
                                                    t.agent_id === w.agent_id,
                                            ).length > 1,
                                    )
                                    .map((w) => (
                                        <p key={w.agent_id} role="alert">
                                            {w.agent_id} 有多条活跃派单，需核对
                                        </p>
                                    ))}
                            </section>
                        )}
                        {page === 4 && (
                            <section>
                                <h2>会话记录 · {sessions.length}</h2>
                                {!sessions.length && <p>暂无匹配会话</p>}
                                {sessions.map((s) => (
                                    <details key={s.session_id}>
                                        <summary>
                                            <span>{s.session_id}</span>
                                            <small>{s.agent_id}</small>
                                            <span className="tag">
                                                {label(s.status)}
                                            </span>
                                        </summary>
                                        <p>
                                            心跳 {label(s.freshness)} · 控制状态{" "}
                                            {label(s.control_status)}
                                        </p>
                                    </details>
                                ))}
                            </section>
                        )}
                    </div>
                </>
            )}
        </>
    );
}
