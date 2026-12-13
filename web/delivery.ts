import Ajv from "ajv/dist/2020";
import schema from "../schemas/review-inbox/report.json";
import type { Row } from "./ReviewView";

export const deliveryReasons = {
    observed: "仅为交付声明，需核对最新状态",
    identity: "身份或会话不一致",
    order: "回执顺序异常",
    rework: "返工记录需复核",
    incomplete: "交付或停工证据不完整",
    request_budget: "超出请求预算，未核对 PR",
    declaration_only: "仅列声明，未查询 PR",
    head_drift: "声明 SHA 与观测 HEAD 不一致",
    review_incomplete: "目标或 CI 证据不完整",
};
const scopes: Record<string, number[]> = {
    mac: [52],
    "cloud-codex-02": [53],
    "zephyrlin72-source": [26, 28],
    weiyuzzz: [27, 48],
};
type Receipt = {
    comment_id: number;
    statements: string[];
    pr?: number;
    sha?: string;
};
export type Delivery = {
    assignment: number;
    task: string;
    events: Receipt[];
    pr?: number | null;
    sha?: string | null;
    status: string;
    reason: keyof typeof deliveryReasons;
    current: Pick<Row, "head" | "draft" | "target" | "ci" | "reasons"> | null;
};
export type DeliveryReport = {
    worker: string;
    issue: number;
    items: Delivery[];
};
const fields = schema.properties.items.items.properties;
const id = { type: "integer", minimum: 1, maximum: Number.MAX_SAFE_INTEGER };
const obj = (
    properties: Record<string, unknown>,
    required = Object.keys(properties),
) => ({ type: "object", properties, required, additionalProperties: false });
const event = obj(
    {
        comment_id: id,
        statements: {
            type: "array",
            minItems: 1,
            maxItems: 2,
            uniqueItems: true,
            items: { enum: ["ACCEPTED", "BLOCKED", "DELIVERED", "STOPPED"] },
        },
        pr: id,
        sha: fields.head,
    },
    ["comment_id", "statements"],
);
const current = obj({
    head: fields.head,
    draft: { type: "boolean" },
    target: { enum: ["main", "other"] },
    ci: fields.ci,
    reasons: {
        type: "array",
        uniqueItems: true,
        items: {
            enum: [
                "draft",
                "closed",
                "other_target",
                "missing_run",
                "missing_jobs",
                "stale_run",
                "ci_not_success",
                "inconsistent_jobs",
                "incomplete_page",
                "invalid_number",
            ],
        },
    },
});
const item = obj(
    {
        assignment: id,
        task: { type: "string", maxLength: 80 },
        events: { type: "array", maxItems: 3, items: event },
        reason: { enum: Object.keys(deliveryReasons) },
        status: { enum: ["未核", "已关闭历史", "草稿待审", "开放待审"] },
        current: { anyOf: [current, { type: "null" }] },
        pr: { anyOf: [id, { type: "null" }] },
        sha: { anyOf: [fields.head, { type: "null" }] },
    },
    ["assignment", "task", "events", "reason", "status", "current"],
);
const valid = new Ajv({
    strict: false,
    ownProperties: true,
}).compile<DeliveryReport>(
    obj({
        version: { const: 1 },
        merge_authorized: { const: false },
        worker: { enum: Object.keys(scopes) },
        issue: id,
        items: { type: "array", maxItems: 500, items: item },
    }),
);
export function parseDelivery(data: unknown) {
    if (!valid(data) || !scopes[data.worker].includes(data.issue))
        throw Error();
    const seen = new Set<number>();
    for (const d of data.items) {
        if (
            seen.has(d.assignment) ||
            !new RegExp(
                "^MADK-" + data.issue + "-R[1-9][0-9]*(-F[1-9][0-9]*)?$",
            ).test(d.task)
        )
            throw Error();
        seen.add(d.assignment);
        const delivered = d.events.filter((e) =>
            e.statements.includes("DELIVERED"),
        );
        for (const e of d.events) {
            if (
                seen.has(e.comment_id) ||
                (!e.statements.includes("DELIVERED") && (e.pr || e.sha))
            )
                throw Error();
            seen.add(e.comment_id);
        }
        if (
            delivered.length > 1 ||
            (d.pr ?? null) !== (delivered[0]?.pr ?? null) ||
            (d.sha ?? null) !== (delivered[0]?.sha ?? null) ||
            !!d.pr !== !!d.sha
        )
            throw Error();
        const c = d.current;
        if (!c) {
            if (
                d.status !== "未核" ||
                ["observed", "head_drift", "review_incomplete"].includes(
                    d.reason,
                )
            )
                throw Error();
            continue;
        }
        if (
            !d.pr ||
            !d.sha ||
            ![52, 53].includes(data.issue) ||
            d.events.flatMap((e) => e.statements).join() !==
                "ACCEPTED,DELIVERED,STOPPED"
        )
            throw Error();
        const closed = c.reasons.includes("closed");
        const complete =
            c.target === "main" &&
            Object.values(c.ci).every((x) => x === "success") &&
            c.reasons.every((r) => r === "draft");
        const status =
            c.head !== d.sha
                ? "未核"
                : closed
                  ? "已关闭历史"
                  : complete
                    ? c.draft
                        ? "草稿待审"
                        : "开放待审"
                    : "未核";
        const reason =
            c.head !== d.sha
                ? "head_drift"
                : status === "未核"
                  ? "review_incomplete"
                  : "observed";
        if (
            d.status !== status ||
            d.reason !== reason ||
            c.reasons.includes("draft") !== c.draft ||
            c.reasons.includes("other_target") !== (c.target === "other")
        )
            throw Error();
    }
    return data;
}
