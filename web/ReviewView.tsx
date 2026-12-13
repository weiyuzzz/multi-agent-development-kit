import { useState, useEffect, useRef, type ReactNode } from "react";
import Ajv from "ajv/dist/2020";
import formats from "ajv-formats";
import schema from "../schemas/review-inbox/report.json";
import "./review.css";

const labels = {
    success: "通过",
    pending: "等待",
    missing: "缺失",
    cancelled: "取消",
    failure: "失败",
    skipped: "跳过",
    timed_out: "超时",
    unknown: "未知",
};
const changes = {
    new: "首次出现",
    updated: "HEAD 变更",
    status_changed: "状态变化",
    duplicate: "无变化",
};
const reasons = new Map(
    Object.entries({
        closed: "已关闭的历史记录",
        cache_without_ci: "缓存不含 CI",
        draft: "草稿",
        other_target: "目标非 main",
        missing_run: "未找到运行记录",
        missing_jobs: "缺少检查任务",
        stale_run: "运行记录过期",
        ci_not_success: "CI 未全部通过",
        pr_drift: "观测期间 PR 发生变化",
        rate_limited: "请求限流",
        stale_or_missing_cache: "缓存过期或缺失",
    }),
);
type Row = {
    pr: number;
    head: string;
    draft: boolean | null;
    target: "main" | "other" | null;
    green: boolean;
    reasons: string[];
    change: keyof typeof changes;
    ci: Record<string, keyof typeof labels>;
};
type Report = {
    repository: string;
    observed_at: string | null;
    source: "cache" | "live";
    error: string | null;
    items: Row[];
};
const validate = formats(
    new Ajv({ strict: false, ownProperties: true }),
).compile<Report>(schema);
function parse(text: string) {
    const report: unknown = JSON.parse(text);
    if (!validate(report)) throw Error();
    const time = Date.parse(report.observed_at ?? "");
    if (
        report.observed_at === null
            ? !report.error
            : !Number.isFinite(time) || time > Date.now()
    )
        throw Error();
    const seen = new Set<number>();
    for (const row of report.items) {
        if (!Number.isSafeInteger(row.pr) || seen.has(row.pr)) throw Error();
        seen.add(row.pr);
    }
    return report;
}
function explain(code: string) {
    return reasons.get(code) ?? code;
}
function Entry({ row, history }: { row: Row; history: boolean }) {
    const notes = new Set(row.reasons.map(explain));
    if (row.target !== "main")
        notes.add(row.target ? "目标非 main" : "目标未知");
    if (row.draft !== false) notes.add(row.draft ? "草稿" : "草稿状态未知");
    if (Object.values(row.ci).some((s) => s !== "success"))
        notes.add("CI 未全部通过");
    if (history) notes.add("请重新核对当前状态");
    if (!row.green && !notes.size) notes.add("报告未确认 CI");
    return (
        <article>
            <div>
                <h2>
                    <a
                        href={
                            "https://github.com/weiyuzzz/multi-agent-development-kit/pull/" +
                            row.pr
                        }
                        target="_blank"
                        rel="noopener noreferrer"
                    >
                        PR #{row.pr}
                    </a>
                </h2>
                <p>
                    {row.draft === null
                        ? "草稿状态未知"
                        : row.draft
                          ? "草稿"
                          : "非草稿"}{" "}
                    ·{" "}
                    {row.target === "main"
                        ? "目标 main"
                        : row.target
                          ? "非 main"
                          : "目标未知"}
                </p>
                <p>{changes[row.change]}</p>HEAD <code>{row.head}</code>
            </div>
            <table aria-label={"PR " + row.pr + " 的 CI 检查"}>
                <thead>
                    <tr>
                        <th>Python</th>
                        <th>3.11</th>
                        <th>3.12</th>
                    </tr>
                </thead>
                <tbody>
                    {["ubuntu", "windows", "macos"].map((os, i) => (
                        <tr key={os}>
                            <th scope="row">
                                {["Ubuntu", "Windows", "macOS"][i]}
                            </th>
                            {["3.11", "3.12"].map((v) => {
                                const state =
                                    row.ci[
                                        "test (" + os + "-latest, " + v + ")"
                                    ];
                                return (
                                    <td
                                        key={v}
                                        className={
                                            state === "failure" ? "rvFail" : ""
                                        }
                                    >
                                        {labels[state]}
                                    </td>
                                );
                            })}
                        </tr>
                    ))}
                </tbody>
            </table>
            <div>
                <strong>需人工核查</strong>
                <p>{[...notes].join("、") || "六格通过，仍需审核"}</p>核对最新
                HEAD、交付回执、停工状态与审核意见。
            </div>
        </article>
    );
}
export function ReviewView({
    dark,
    mode,
    leave,
}: {
    dark: boolean;
    mode: ReactNode;
    leave: () => void;
}) {
    const input = useRef<HTMLInputElement>(null);
    const [report, set] = useState<Report>();
    const [invalid, fail] = useState(false);
    const [busy, lock] = useState(false);
    const [old, age] = useState(false);
    useEffect(() => {
        if (!report?.observed_at) return;
        const timer = setTimeout(
            () => age(true),
            Math.max(0, Date.parse(report.observed_at) + 300000 - Date.now()),
        );
        return () => clearTimeout(timer);
    }, [report]);
    async function load(file: File) {
        lock(true);
        try {
            const data = parse(
                new TextDecoder("utf-8", { fatal: true }).decode(
                    await file.arrayBuffer(),
                ),
            );
            age(
                !!data.observed_at &&
                    Date.now() - Date.parse(data.observed_at) >= 300000,
            );
            set(data);
            fail(false);
        } catch {
            fail(true);
        } finally {
            lock(false);
        }
    }
    return (
        <div className={"rv" + (dark ? " dark" : "")}>
            <div className="rvInner">
                <nav>
                    <button onClick={leave}>返回模拟工作台</button>
                    {mode}
                </nav>
                <div role="main">
                    <div className="rvTitle">
                        <h1>待审 PR</h1>
                        <input
                            hidden
                            type="file"
                            accept=".json,application/json"
                            ref={input}
                            onChange={(e) => {
                                const f = e.target.files?.[0];
                                e.target.value = "";
                                if (f) void load(f);
                            }}
                        />
                        <button
                            autoFocus
                            disabled={busy}
                            onClick={() => input.current?.click()}
                        >
                            {busy
                                ? "读取中…"
                                : report
                                  ? "更换报告"
                                  : "导入报告"}
                        </button>
                    </div>
                    <p>仅在本机读取。CI 通过不代表审核批准。</p>
                    {invalid && (
                        <p role="alert">
                            导入失败，请检查报告结构、仓库、编号和观测时间。
                            {report && "仍显示上次有效报告。"}
                        </p>
                    )}
                    {!report ? (
                        <div className="rvMeta">
                            请选择工具库 review_inbox 或 review_watch 导出的
                            report.json。
                        </div>
                    ) : (
                        <>
                            <div className="rvMeta" aria-live="polite">
                                <strong>{report.repository}</strong>
                                <p>
                                    {report.source === "live"
                                        ? "公开查询"
                                        : "缓存导出"}{" "}
                                    · 观测时间 {report.observed_at ?? "未知"}
                                </p>
                                {old && (
                                    <p>
                                        历史报告 ·
                                        观测已满五分钟，请更新后核查。
                                    </p>
                                )}
                                {report.error ? (
                                    <strong>
                                        观测不完整，总数未知 ·{" "}
                                        {explain(report.error)}
                                    </strong>
                                ) : (
                                    <strong>
                                        报告包含 {report.items.length} 条记录
                                    </strong>
                                )}
                            </div>
                            {!report.items.length && !report.error && (
                                <p>本次报告没有 PR 记录。</p>
                            )}
                            {report.items.map((row) => (
                                <Entry
                                    key={row.pr}
                                    row={row}
                                    history={
                                        old ||
                                        !!report.error ||
                                        report.source === "cache"
                                    }
                                />
                            ))}
                        </>
                    )}
                </div>
            </div>
        </div>
    );
}
