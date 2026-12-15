import type { Project } from "./Workbench";
import { label } from "./recordLabels";
import type { Business } from "./Business";

const comments = {
    matched: "与项目报告一致",
    missing: "未找到交接评论",
    duplicate: "交接标记重复",
    mismatch: "评论与项目报告不符",
    unavailable: "未能读取评论",
    limited: "评论清单可能不完整",
    skipped: "超出本次核对范围",
};
export type Evidence = {
    written_at?: string;
    comment?: keyof typeof comments;
    comment_id?: number;
    repository: string;
    branch?: string;
    created_at?: string | null;
    started_at?: string | null;
    lease_id?: string;
    kind?: "delivery" | "handoff";
    reported_at?: string | null;
    checkpoint?: string | null;
    report?: "matched" | "incomplete" | "missing" | "unavailable" | "mismatch";
    pull?: number | null;
    tests?: number;
    files?: number;
    remaining?: number;
    blockers?: number;
    handoff_id?: string;
    previous?: string;
    next?: string;
    transfer_conflict?: boolean;
    release_id?: string;
    released_by?: string;
    released_at?: string | null;
};

export function validEvidence(e: Evidence) {
    return (
        e &&
        typeof e.repository === "string" &&
        /^[A-Za-z0-9][A-Za-z0-9-]*\/[A-Za-z0-9][A-Za-z0-9_.-]*$/.test(
            e.repository,
        ) &&
        (e.comment === undefined ||
            (e.kind === "handoff" && Object.hasOwn(comments, e.comment))) &&
        (e.comment === "matched"
            ? e.report === "matched" &&
              Number.isSafeInteger(e.comment_id) &&
              e.comment_id! > 0
            : e.comment_id === undefined) &&
        [
            e.created_at,
            e.started_at,
            e.reported_at,
            e.released_at,
            e.written_at,
        ].every(
            (v) =>
                v == null ||
                (typeof v === "string" && Number.isFinite(Date.parse(v))),
        ) &&
        [
            e.branch,
            e.lease_id,
            e.handoff_id,
            e.previous,
            e.next,
            e.released_by,
            e.release_id,
        ].every((v) => v === undefined || typeof v === "string") &&
        [e.tests, e.files, e.remaining, e.blockers].every(
            (n) => n === undefined || (Number.isSafeInteger(n) && n >= 0),
        ) &&
        (e.report === undefined ||
            [
                "matched",
                "incomplete",
                "missing",
                "unavailable",
                "mismatch",
            ].includes(e.report)) &&
        (e.report !== "matched" || Boolean(e.kind && e.checkpoint)) &&
        (e.kind === undefined ||
            e.kind === "delivery" ||
            e.kind === "handoff") &&
        (e.pull == null || (Number.isSafeInteger(e.pull) && e.pull > 0)) &&
        (e.checkpoint == null ||
            (typeof e.checkpoint === "string" &&
                /^[a-f0-9]{40}([a-f0-9]{24})?$/.test(e.checkpoint)))
    );
}

export function linkedPull(e: Evidence | undefined, b?: Business | null) {
    if (
        e?.kind === "delivery" &&
        e.report === "matched" &&
        e.pull &&
        b?.repository.toLowerCase() === e.repository.toLowerCase()
    ) {
        return b.pulls?.rows.find((r) => r.number === e.pull);
    }
}

export function leaseLabel(task: { status: string; lease_status: string }) {
    if (task.status === "reserved") return "预留不占用租约";
    return label(task.lease_status);
}

type Task = Project["assignments"][number];

export function commentLabel(e: Evidence) {
    if (e.report !== "matched") return "项目报告未核实，无法比对";
    return e.comment ? comments[e.comment] : "未知，未核对该业务仓库";
}

export function successor(task: Task, project: Project) {
    const e = task.evidence;
    if (
        e?.kind !== "handoff" ||
        e.report !== "matched" ||
        !e.next ||
        e.transfer_conflict
    )
        return;
    return project.assignments.find(
        (r) =>
            r.assignment_id === e.next &&
            r.evidence?.previous === task.assignment_id &&
            r.evidence.repository.toLowerCase() ===
                e.repository.toLowerCase() &&
            r.issue_ref.toLowerCase() === task.issue_ref.toLowerCase() &&
            r.agent_id !== task.agent_id,
    );
}

export function reviewNote(task: Task, project: Project) {
    const e = task.evidence;
    if (!e?.kind) return "缺少交付或交接记录";
    if (!e.checkpoint) return "缺少完整 SHA";
    if (e.report !== "matched") return "项目报告待核实";
    if (e.kind === "delivery")
        return task.lease_status === "released" ? "已释放" : "待核实释放";
    const next = successor(task, project);
    return [
        next
            ? "接手派单 · " + next.agent_id
            : e.transfer_conflict
              ? "派单历史冲突"
              : "接手人未知",
        e.comment !== "matched" && commentLabel(e),
        task.lease_status !== "released" && "待核实释放",
    ]
        .filter(Boolean)
        .join(" · ");
}
