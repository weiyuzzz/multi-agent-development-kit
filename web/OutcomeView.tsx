import "./outcomes.css";

const reasons = {
    occupied: "已有派单，先核实交付和租约",
    paused: "用户暂停，等待明确恢复",
    review: "Leader 正在评审，暂停新派单",
    accepted: "验收完成",
    reconcile: "证据与计划状态不一致，先对账",
    blocked: "阻塞，核实外部条件",
    deferred: "暂缓",
    replan: "偏移预警，先复盘",
    repair: "修复中，保留原主线",
    dependency: "等待前置验收",
    resume: "恢复原主线",
    ready: "待核实容量及授权",
};
const alerts = {
    stalled: "验收停滞",
    simulation_rounds: "连续模拟",
    forecast_rises: "预测增长",
    failures: "反复失败",
    budget: "预算超限",
};
type Row = {
    priority?: number;
    budget?: number;
    missing: string[];
    stale: string[];
    alerts: (keyof typeof alerts)[];
    reason: keyof typeof reasons;
    dependencies: string[];
    spent: number;
    remaining: number | null;
};
export type Outcomes = {
    candidate?: string | null;
    release_missing?: string[];
    milestone: string;
    baseline: string;
    accepted: number;
    total: number;
    percent: number | null;
    items: Record<string, Row>;
    execution_authorized: false;
};
const ids = (v: unknown): v is string[] =>
    Array.isArray(v) && v.every((s) => typeof s === "string");
const natural = (v: number) => Number.isSafeInteger(v) && v >= 0;

export function validOutcomes(v: Outcomes) {
    return (
        v &&
        v.execution_authorized === false &&
        (v.candidate == null ||
            (typeof v.candidate === "string" &&
                /^[0-9a-f]{40}$/.test(v.candidate))) &&
        (v.release_missing === undefined || ids(v.release_missing)) &&
        typeof v.baseline === "string" &&
        typeof v.milestone === "string" &&
        natural(v.total) &&
        natural(v.accepted) &&
        v.accepted <= v.total &&
        (v.percent === null || (natural(v.percent) && v.percent <= 100)) &&
        v.items &&
        typeof v.items === "object" &&
        !Array.isArray(v.items) &&
        Object.values(v.items).every(
            (r) =>
                r &&
                typeof r.reason === "string" &&
                Object.hasOwn(reasons, r.reason) &&
                ids(r.missing) &&
                ids(r.stale) &&
                ids(r.dependencies) &&
                ids(r.alerts) &&
                r.alerts.every((a) => Object.hasOwn(alerts, a)) &&
                (r.priority === undefined ||
                    (natural(r.priority) && r.priority <= 3)) &&
                (r.budget === undefined || natural(r.budget)) &&
                natural(r.spent) &&
                (r.remaining === null || natural(r.remaining)),
        )
    );
}

export function OutcomeView({ report: r }: { report: Outcomes }) {
    return (
        <section className="outcomeReview" aria-label="验收与决策">
            <header>
                <div>
                    <small>
                        {r.milestone} · 基线 {r.baseline}
                    </small>
                    <h2>验收与决策</h2>
                </div>
                <strong>
                    {r.accepted} / {r.total} 项
                    {r.percent === null ? "" : ` · 加权 ${r.percent}%`}
                </strong>
            </header>
            <progress
                value={r.percent ?? r.accepted}
                max={r.percent === null ? r.total : 100}
            />
            <p>项目计划快照 · 不授予执行或发布权限</p>
            {r.release_missing && (
                <p>
                    候选版本 {r.candidate?.slice(0, 10) ?? "未指定"} · 待复核{" "}
                    {r.release_missing.join("、") || "无缺项，仍需审批"}
                </p>
            )}
            {Object.entries(r.items).map(([issue, row]) => (
                <article key={issue}>
                    <b>
                        {row.priority !== undefined &&
                            "P" + row.priority + " · "}
                        {issue}
                    </b>
                    <span>{reasons[row.reason]}</span>
                    {row.missing.length > 0 && (
                        <p>未通过 · {row.missing.join("、")}</p>
                    )}
                    {row.stale.length > 0 && (
                        <p>版本不符，需复验 · {row.stale.join("、")}</p>
                    )}
                    {row.dependencies.length > 0 && (
                        <p>前置 · {row.dependencies.join("、")}</p>
                    )}
                    {row.alerts.length > 0 && (
                        <p role="status">
                            {row.alerts.map((a) => alerts[a]).join(" · ")}
                        </p>
                    )}
                    <small>
                        已投入 {row.spent}
                        {row.budget !== undefined && " / " + row.budget} 点 ·
                        剩余{" "}
                        {row.remaining === null
                            ? "未知"
                            : row.remaining + " 点"}
                    </small>
                </article>
            ))}
        </section>
    );
}
