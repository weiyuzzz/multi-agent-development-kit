import { Facts, localTime, TaskEvidence } from "./TaskEvidence";
import { leaseLabel } from "./evidence";
import { useLayoutEffect, useRef, useState, type ReactNode } from "react";
import { ArrowLeft, ChevronRight, X } from "lucide-react";
import { TurnPanel } from "./Management";
import type { Project } from "./Workbench";
import { issueUrl, label } from "./recordLabels";

type Task = Project["assignments"][number];
export type RecordTarget =
    | { kind: "task"; id: string }
    | { kind: "worker"; id: string }
    | { kind: "session"; id: string; agent: string };

export function RecordRow({
    name,
    open,
    children,
}: {
    name: string;
    open: () => void;
    children: ReactNode;
}) {
    return (
        <div className="wbRecord">
            <details>{children}</details>
            <button
                className="wbInspect"
                aria-haspopup="dialog"
                aria-label={name}
                onClick={open}
            >
                详情
            </button>
        </div>
    );
}

const headings = { task: "任务详情", worker: "成员详情", session: "会话详情" };
export function RecordDrawer({
    initial,
    readOnly,
    project: p,
    workers,
    stale,
    title,
    dismiss,
}: {
    initial: RecordTarget;
    readOnly: boolean;
    project: Project;
    workers: Project["workers"];
    stale: boolean;
    title: (t: Task) => string;
    dismiss: () => void;
}) {
    // Hold identifiers only. Re-resolve every link against the current paired snapshot.
    const [path, setPath] = useState([initial]);
    const current = path[path.length - 1];
    const dialog = useRef<HTMLDialogElement>(null);
    const heading = useRef<HTMLHeadingElement>(null);
    useLayoutEffect(() => {
        const node = dialog.current!;
        node.showModal();
        return () => node.close();
    }, []);
    useLayoutEffect(() => {
        dialog.current!.scrollTop = 0;
        heading.current!.focus({ preventScroll: true });
    }, [current]);
    function link(target: RecordTarget, name: string, note: ReactNode) {
        return (
            <button
                className="wbRelated"
                key={target.kind + target.id}
                onClick={() => setPath([...path, target])}
            >
                <span>
                    <bdi>{name}</bdi>
                    <small>{note}</small>
                </span>
                <ChevronRight size={16} aria-hidden="true" />
            </button>
        );
    }
    function workerLink(id: string) {
        const member = workers.find((w) => w.agent_id === id);
        return member ? (
            link(
                { kind: "worker", id },
                id,
                label(member.membership) +
                    " · Host " +
                    label(member.availability),
            )
        ) : (
            <p>{id} · 当前快照无成员记录</p>
        );
    }
    function sessionLink(s: Project["sessions"][number]) {
        return link(
            { kind: "session", id: s.session_id, agent: s.agent_id },
            s.session_id,
            label(s.status) + " · 心跳 " + label(s.freshness),
        );
    }
    function taskLinks(rows: Task[]) {
        return rows.length ? (
            rows.map((t) =>
                link(
                    { kind: "task", id: t.assignment_id },
                    title(t) || t.issue_ref,
                    <>
                        {[
                            title(t) && t.issue_ref,
                            t.assignment_id,
                            !["active", "reserved"].includes(t.status) &&
                                label(t.status),
                        ]
                            .filter(Boolean)
                            .join(" · ")}
                        <span className="wbBinding">
                            {t.session_id &&
                                p.sessions.some(
                                    (s) =>
                                        s.agent_id === t.agent_id &&
                                        s.session_id === t.session_id,
                                ) && <>{t.session_id} · </>}
                            {t.status === "reserved"
                                ? leaseLabel(t)
                                : "租约 " + leaseLabel(t)}
                            {t.evidence?.kind &&
                                t.lease_status !== "released" &&
                                " · 待核实释放"}
                        </span>
                    </>,
                ),
            )
        ) : (
            <p>暂无关联派单</p>
        );
    }
    function content() {
        if (current.kind === "task") {
            const t = p.assignments.find((t) => t.assignment_id === current.id);
            if (!t) return null;
            const local = p.management?.control;
            const localSession =
                t.session_id === null &&
                local?.assignment === t.assignment_id &&
                local.agent === t.agent_id
                    ? local.session
                    : undefined;
            const session = p.sessions.find(
                (s) =>
                    s.session_id === (t.session_id ?? localSession) &&
                    s.agent_id === t.agent_id,
            );
            const href = issueUrl(t.issue_ref);
            return (
                <>
                    <h3>{title(t) || t.issue_ref}</h3>
                    {href && (
                        <a
                            href={href}
                            target="_blank"
                            rel="noopener noreferrer"
                        >
                            {title(t) ? t.issue_ref : "在 GitHub 查看 Issue"} ↗
                        </a>
                    )}
                    <Facts
                        rows={[
                            ["派单编号", <code>{t.assignment_id}</code>],
                            ["派单状态", label(t.status)],
                            ["执行租约", leaseLabel(t)],
                            ["派单时间", localTime(t.evidence?.created_at)],
                        ]}
                    />
                    {t.status === "active" &&
                        t.lease_status !== "released" &&
                        t.agent_id === p.leader && (
                            <p role="alert">
                                当前 Leader 名下仍有活跃派单，请核对角色变更。
                            </p>
                        )}
                    <TaskEvidence
                        task={t}
                        project={p}
                        related={(row) => taskLinks([row])}
                    />
                    {!readOnly && (
                        <TurnPanel
                            assignment={t.assignment_id}
                            agent={t.agent_id}
                        />
                    )}
                    <h4>执行成员</h4>
                    {workerLink(t.agent_id)}
                    <h4>{localSession ? "终端指定会话" : "绑定会话"}</h4>
                    {session ? (
                        sessionLink(session)
                    ) : (
                        <p>
                            {t.session_id
                                ? t.session_id + " · 未找到与该成员匹配的会话"
                                : "尚未绑定会话"}
                        </p>
                    )}
                </>
            );
        }
        if (current.kind === "worker") {
            const w = workers.find((w) => w.agent_id === current.id);
            if (!w) return null;
            const tasks = p.assignments.filter(
                (t) => t.agent_id === w.agent_id,
            );
            const sessions = p.sessions.filter(
                (s) => s.agent_id === w.agent_id,
            );
            const active = tasks.filter((t) => t.status === "active");
            const reserved = tasks.filter((t) => t.status === "reserved");
            const history = tasks.filter(
                (t) => !["active", "reserved"].includes(t.status),
            );
            const source =
                w.heartbeat_source === "local"
                    ? "本机"
                    : w.heartbeat_source === "synced"
                      ? "跨设备"
                      : "";
            return (
                <>
                    <h3>{w.agent_id}</h3>
                    <Facts
                        rows={[
                            ["成员状态", label(w.membership)],
                            ["Host 状态", label(w.availability)],
                            [
                                "心跳",
                                [
                                    source,
                                    label(w.freshness),
                                    w.heartbeat_at && localTime(w.heartbeat_at),
                                ]
                                    .filter(Boolean)
                                    .join(" · "),
                            ],
                            ["设备采样", localTime(w.heartbeat_observed_at)],
                            [
                                "剩余额度",
                                w.quota_remaining_percent === "unknown"
                                    ? "未知"
                                    : w.quota_remaining_percent + "%",
                            ],
                            [
                                "重置时间",
                                w.quota?.reset_at
                                    ? localTime(w.quota.reset_at)
                                    : "未知",
                            ],
                        ]}
                    />
                    {w.quota?.hint === "pause" && (
                        <p role="alert">剩余额度不高于 15%，建议暂停派单</p>
                    )}
                    {w.quota?.hint === "verify" && <p>额度需要核实</p>}
                    {w.freshness === "unknown" && (
                        <p>未取得有效设备心跳，会话和租约需单独核对。</p>
                    )}
                    {w.freshness === "stale" && (
                        <p className="wbCaution">
                            设备心跳已过期。请单独核对会话和租约。
                        </p>
                    )}
                    {(active.length > 1 || reserved.length > 1) && (
                        <p role="alert">同一成员存在重复派单，请核对冲突。</p>
                    )}
                    {active.length || reserved.length ? (
                        <>
                            <h4>活跃派单 Active · {active.length}</h4>
                            {taskLinks(active)}
                            <h4>预留派单 Reserved · {reserved.length}</h4>
                            {taskLinks(reserved)}
                        </>
                    ) : (
                        <p>活跃 Active · 0　预留 Reserved · 0</p>
                    )}
                    <h4>登记会话 · {sessions.length}</h4>
                    {sessions.length ? (
                        sessions.map(sessionLink)
                    ) : (
                        <p>暂无登记会话</p>
                    )}
                    {history.length > 0 && (
                        <>
                            <h4>其他派单 · {history.length}</h4>
                            {taskLinks(history)}
                        </>
                    )}
                </>
            );
        }
        const session = p.sessions.find(
            (s) => s.session_id === current.id && s.agent_id === current.agent,
        );
        if (!session) return null;
        const local = p.management?.control;
        const localTask =
            local?.session === session.session_id &&
            local.agent === session.agent_id
                ? local.assignment
                : undefined;
        const tasks = p.assignments.filter(
            (t) =>
                (t.session_id === session.session_id ||
                    (t.session_id === null && t.assignment_id === localTask)) &&
                t.agent_id === session.agent_id,
        );
        return (
            <>
                <h3>{session.session_id}</h3>
                {localTask && <h4>项目会话记录</h4>}
                <Facts
                    rows={[
                        ["会话状态", label(session.status)],
                        ["状态记录时间", localTime(session.status_at)],
                        ["控制状态", label(session.control_status)],
                        ["心跳", label(session.freshness)],
                    ]}
                />
                <h4>执行成员</h4>
                {workerLink(session.agent_id)}
                {!readOnly && (
                    <TurnPanel
                        session={session.session_id}
                        agent={session.agent_id}
                    />
                )}
                <h4>
                    {localTask ? "关联派单（含终端指定）" : "绑定派单"} ·{" "}
                    {tasks.length}
                </h4>
                {taskLinks(tasks)}
            </>
        );
    }
    return (
        <dialog
            ref={dialog}
            className="drawer wbDrawer"
            aria-labelledby="record-heading"
            onClose={dismiss}
            onClick={(e) => {
                if (
                    e.target === e.currentTarget &&
                    e.clientX < e.currentTarget.getBoundingClientRect().left
                )
                    e.currentTarget.close();
            }}
        >
            <header>
                {path.length > 1 && (
                    <button
                        onClick={() => setPath(path.slice(0, -1))}
                        aria-label="返回上一条详情"
                    >
                        <ArrowLeft size={18} />
                    </button>
                )}
                <h2 id="record-heading" ref={heading} tabIndex={-1}>
                    {headings[current.kind]}
                </h2>
                <button
                    onClick={() => dialog.current?.close()}
                    aria-label="关闭详情"
                >
                    <X size={18} />
                </button>
            </header>
            <article>
                <small>
                    {p.project_id} · 上次核对 {localTime(p.checked_at)}
                </small>
                {stale && (
                    <p role="alert">同步失败，以下为上次成功读取的记录。</p>
                )}
                {content() ?? (
                    <p role="alert">
                        当前快照中已找不到此记录，请返回列表核对。
                    </p>
                )}
            </article>
        </dialog>
    );
}
