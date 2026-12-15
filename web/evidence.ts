import { label } from "./recordLabels";
import type { Business } from "./Business";

export type Evidence = {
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
        [e.created_at, e.started_at, e.reported_at, e.released_at].every(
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
