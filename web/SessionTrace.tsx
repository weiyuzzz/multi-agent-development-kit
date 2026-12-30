import { useState } from "react";
import type { Project } from "./Workbench";
import "./trace.css";

const activity = {
    ended: "已结束",
    waiting_input: "等待输入",
    disconnected: "观测失联",
    running: "执行中",
    unknown: "活动未知",
};
const kinds = { root: "登记", resume: "续接", child: "子会话" };
type Row = {
    assignment_id: string;
    session_id: string;
    device_id: string | null;
    observed_at: string | null;
    thread: number | null;
    shared: boolean;
    relation: keyof typeof kinds;
    activity: keyof typeof activity;
    previous_session_id: string | null;
};
export type SessionFlow = {
    project_id: string;
    repository: string;
    revision: string;
    evidence: "verified" | "absent" | "rejected";
    rows: Row[];
    attempts: number;
    sessions: number;
    unassigned: number;
    threads: number;
};
const id = (v: unknown) =>
    typeof v === "string" && /^[A-Za-z0-9][A-Za-z0-9_.-]{0,127}$/.test(v);
export function validTrace(p: Project) {
    const t = p.trace;
    if (t === undefined) return true;
    if (
        !t ||
        t.project_id !== p.project_id ||
        t.revision !== p.revision ||
        !Array.isArray(t.rows) ||
        !["verified", "absent", "rejected"].includes(t.evidence) ||
        !/^[-A-Za-z0-9]+\/[A-Za-z0-9_.-]+$/.test(t.repository)
    )
        return false;
    const tasks = new Map(p.assignments.map((a) => [a.assignment_id, a]));
    const sessions = new Map(p.sessions.map((s) => [s.session_id, s]));
    const unique = new Set<string>();
    const edges = new Map<string, Row>();
    const threads = new Set<number>();
    for (const row of t.rows) {
        const task = tasks.get(row.assignment_id);
        const session = sessions.get(row.session_id);
        const k = row.assignment_id + "/" + row.session_id;
        if (
            !task ||
            !session ||
            session.agent_id !== task.agent_id ||
            edges.has(k) ||
            !id(row.assignment_id) ||
            !id(row.session_id) ||
            !Object.hasOwn(activity, row.activity) ||
            !Object.hasOwn(kinds, row.relation) ||
            typeof row.shared !== "boolean"
        )
            return false;
        if (
            row.relation === "root"
                ? task.session_id !== row.session_id ||
                  row.previous_session_id !== null
                : !id(row.previous_session_id)
        )
            return false;
        if (row.thread === null) {
            if (
                row.device_id !== null ||
                row.observed_at !== null ||
                row.relation !== "root" ||
                row.shared
            )
                return false;
        } else {
            if (
                t.evidence !== "verified" ||
                !Number.isSafeInteger(row.thread) ||
                row.thread < 1 ||
                !id(row.device_id) ||
                !row.observed_at ||
                !Number.isFinite(Date.parse(row.observed_at))
            )
                return false;
            threads.add(row.thread);
        }
        unique.add(row.session_id);
        edges.set(k, row);
    }
    const verified = new Set<string>();
    for (const key of edges.keys()) {
        let k = key;
        const trail = new Set<string>();
        while (!verified.has(k)) {
            const row = edges.get(k);
            if (!row || trail.has(k)) return false;
            trail.add(k);
            if (!row.previous_session_id) break;
            k = row.assignment_id + "/" + row.previous_session_id;
        }
        for (const item of trail) verified.add(item);
    }
    return (
        tasks.size === t.attempts &&
        unique.size === t.sessions &&
        sessions.size - unique.size === t.unassigned &&
        threads.size === t.threads
    );
}
export function SessionTrace({
    project,
    trace,
    now,
}: {
    project: Project;
    trace: SessionFlow;
    now: number;
}) {
    const [graph, switchView] = useState(true);
    const [device, filter] = useState("");
    const devices = [
        ...new Set(
            trace.rows.map((r) => r.device_id).filter((d): d is string => !!d),
        ),
    ];
    const grouped = new Map<string, Row[]>();
    for (const row of trace.rows) {
        const list = grouped.get(row.assignment_id) ?? [];
        list.push(row);
        grouped.set(row.assignment_id, list);
    }
    const selected = devices.includes(device) ? device : "";
    const tasks = project.assignments.filter(
        (a) =>
            !selected ||
            grouped.get(a.assignment_id)?.some((s) => s.device_id === selected),
    );
    return (
        <section className="sessionTrace" aria-label="协作路径">
            <div className="wbLine">
                <h2>协作路径</h2>
                <div className="traceButtons">
                    <button
                        aria-pressed={graph}
                        onClick={() => switchView(true)}
                    >
                        关系图
                    </button>
                    <button
                        aria-pressed={!graph}
                        onClick={() => switchView(false)}
                    >
                        列表
                    </button>
                </div>
            </div>
            <p>
                {trace.repository} · {trace.project_id}
            </p>
            <p className="traceCount">
                全部 {trace.attempts} 次派单 · {trace.sessions} 个已关联会话 ·{" "}
                {trace.threads} 个原生线程 · 未归属 {trace.unassigned}
            </p>
            <div className="wbLine">
                <label>
                    按设备定位{" "}
                    <select
                        value={selected}
                        onChange={(e) => filter(e.target.value)}
                    >
                        <option value="">全部设备</option>
                        {devices.map((d) => (
                            <option key={d}>{d}</option>
                        ))}
                    </select>
                </label>
                <small>会话活动不代表租约已释放</small>
            </div>
            {trace.evidence !== "verified" && (
                <p>
                    {trace.evidence === "absent"
                        ? "未提供设备与线程证据"
                        : "关联证据未通过，已隐藏设备和线程"}
                    ，仅展示登记记录。
                </p>
            )}
            <div className={graph ? "traceGraph" : "traceList"}>
                {tasks.map((a) => {
                    const items = grouped.get(a.assignment_id) ?? [];
                    const released = a.lease_status === "released";
                    return (
                        <details key={a.assignment_id} open={!graph}>
                            <summary>
                                <b>{a.issue_ref}</b> · {a.agent_id} ·{" "}
                                {a.assignment_id} · {items.length} 个会话
                                {released && " · 执行权已释放"}
                            </summary>
                            {!items.length && <p>未归属</p>}
                            {items.map((r) => {
                                const time = r.observed_at
                                    ? Date.parse(r.observed_at)
                                    : null;
                                const status =
                                    r.activity !== "running"
                                        ? r.activity
                                        : !time || time > now
                                          ? "unknown"
                                          : now - time >= 300000
                                            ? "disconnected"
                                            : "running";
                                return (
                                    <div
                                        key={r.session_id}
                                        className="traceRow"
                                    >
                                        <span>
                                            {r.device_id ?? "设备未归属"}
                                        </span>
                                        <span>
                                            {r.previous_session_id &&
                                                r.previous_session_id + " → "}
                                            {kinds[r.relation]} {r.session_id}
                                        </span>
                                        <span>
                                            {r.thread
                                                ? "线程 " +
                                                  r.thread +
                                                  (r.shared ? " · 跨任务" : "")
                                                : "线程未归属"}
                                        </span>
                                        <span>
                                            {released && status !== "ended"
                                                ? "历史关联"
                                                : activity[status]}
                                            {time && (
                                                <small>
                                                    {" "}
                                                    ·{" "}
                                                    {new Date(
                                                        time,
                                                    ).toLocaleString()}
                                                </small>
                                            )}
                                        </span>
                                    </div>
                                );
                            })}
                        </details>
                    );
                })}
            </div>
        </section>
    );
}
