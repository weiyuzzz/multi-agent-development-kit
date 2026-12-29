import { usePair } from "./ProgressPair";
import { useState, useEffect, useRef, type ReactNode } from "react";
import Ajv from "ajv/dist/2020";
import formats from "ajv-formats";
import schema from "../schemas/review-inbox/report.json";
import "./review.css";
import {
    parseDelivery,
    deliveryReasons,
    type DeliveryReport,
    type Delivery,
} from "./delivery";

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
export type Row = {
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
function parse(report: unknown) {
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
function HeadCopy({ head, pr }: Pick<Row, "head" | "pr">) {
    const [message, setMessage] = useState("");
    const attempt = useRef(0);
    async function copy() {
        const current = ++attempt.current;
        setMessage("");
        try {
            await navigator.clipboard.writeText(head);
            if (current === attempt.current) setMessage("已复制完整 HEAD");
        } catch {
            if (current === attempt.current)
                setMessage("未能复制，请手动选取上方完整 HEAD。");
        }
    }
    return (
        <>
            HEAD <code>{head}</code>
            <div className="rvHeadCopy">
                <button
                    type="button"
                    aria-label={`复制 HEAD（PR #${pr}）`}
                    onClick={copy}
                >
                    复制 HEAD
                </button>
                <span aria-live="polite" aria-atomic="true">
                    {message}
                </span>
            </div>
        </>
    );
}

function Entry({
    row,
    history,
    delivery,
}: {
    row: Row;
    history: boolean;
    delivery?: Delivery;
}) {
    const notes = new Set(row.reasons.map(explain));
    if (row.target !== "main")
        notes.add(row.target ? "目标非 main" : "目标未知");
    if (row.draft !== false) notes.add(row.draft ? "草稿" : "草稿状态未知");
    if (Object.values(row.ci).some((s) => s !== "success"))
        notes.add("CI 未全部通过");
    if (delivery) notes.add(deliveryReasons[delivery.reason]);
    if (history) notes.add("请重新核对当前状态，仍需审核");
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
                {delivery ? (
                    <>
                        <p>声明 SHA</p>
                        <code>{delivery.sha}</code>
                        <p>观测记录</p>
                    </>
                ) : (
                    <p>{changes[row.change]}</p>
                )}
                <HeadCopy key={row.head} head={row.head} pr={row.pr} />
            </div>
            {"scope" in row.ci ? (
                <table aria-label={"PR " + row.pr + " 的 CI 检查"}>
                    <thead><tr><th>本轮检查</th><th>结果</th></tr></thead>
                    <tbody>
                        {Object.entries(row.ci).map(([job, result]) => (
                            <tr key={job}>
                                <th scope="row">{job}</th>
                                <td className={result === "failure" ? "rvFail" : ""}>
                                    {labels[result]}
                                </td>
                            </tr>
                        ))}
                    </tbody>
                </table>
            ) : (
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
            )}
            <div>
                <strong>需人工核查</strong>
                <p>{[...notes].join("、") || "本轮检查通过，仍需审核"}</p>核对最新
                HEAD、交付回执、停工状态与审核意见。
            </div>
        </article>
    );
}
function Deliveries({ data }: { data: DeliveryReport }) {
    return (
        <>
            <div className="rvMeta" aria-live="polite">
                <strong>
                    交付报告 · {data.worker} · #{data.issue}
                </strong>
                <p className="rvSource">
                    来源：本地文件 · {data.items.length} 条记录
                </p>
                <p>
                    weiyuzzz/multi-agent-development-kit ·
                    无观测时间，仅供历史核对。
                </p>
            </div>
            {data.items.map((d) => (
                <section className="rvDelivery" key={d.assignment}>
                    <header>
                        <a
                            href={
                                "https://github.com/weiyuzzz/multi-agent-development-kit/issues/" +
                                data.issue +
                                "#issuecomment-" +
                                d.assignment
                            }
                            target="_blank"
                            rel="noopener noreferrer"
                        >
                            {d.task} · 派单 {d.assignment}
                        </a>
                        <b>{d.status}</b>
                    </header>
                    {d.current && d.pr ? (
                        <Entry
                            history
                            delivery={d}
                            row={{
                                ...d.current,
                                pr: d.pr,
                                green: false,
                                change: "duplicate",
                            }}
                        />
                    ) : (
                        <article>
                            <div>
                                {d.pr ? (
                                    <h2>
                                        <a
                                            href={
                                                "https://github.com/weiyuzzz/multi-agent-development-kit/pull/" +
                                                d.pr
                                            }
                                            target="_blank"
                                            rel="noopener noreferrer"
                                        >
                                            PR #{d.pr}
                                        </a>
                                    </h2>
                                ) : (
                                    "PR 未核实"
                                )}
                                <p>声明 SHA</p>
                                <code>{d.sha ?? "缺失"}</code>
                            </div>
                            <p>观测 HEAD 与 CI 未核实</p>
                            <div>
                                <strong>需人工核查</strong>
                                <p>{deliveryReasons[d.reason]}</p>
                            </div>
                        </article>
                    )}
                </section>
            ))}
        </>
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
    const [delivery, setDelivery] = useState<DeliveryReport>();
    const [report, set] = useState<Report>();
    const [query, setQuery] = useState("");
    const [changesOnly, setChangesOnly] = useState(false);
    const filterInput = useRef<HTMLInputElement>(null);
    const term = query.trim();
    const prNumber = term.match(/^#?([0-9]+)$/)?.[1];
    const rows = report?.items ?? [];
    const matches = rows.filter(
        (row) =>
            (!term || row.pr === Number(prNumber)) &&
            (!changesOnly || row.change === "new" || row.change === "updated"),
    );
    function clearFilter() {
        setQuery("");
        setChangesOnly(false);
        filterInput.current?.focus();
    }
    const [invalid, fail] = useState("");
    const [local, setLocal] = useState(false);
    const pair = usePair();
    const allowed =
        location.protocol === "http:" &&
        location.hostname === "127.0.0.1" &&
        !!location.port;
    const active = useRef<AbortController | null>(null);
    useEffect(() => {
        const cancel = () => active.current?.abort();
        window.addEventListener("pagehide", cancel);
        return () => {
            window.removeEventListener("pagehide", cancel);
            cancel();
        };
    }, []);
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
    async function load(file?: File) {
        if (active.current || busy || (!file && (!allowed || !pair.key())))
            return;
        const controller = new AbortController();
        active.current = controller;
        const timer = window.setTimeout(() => controller.abort(), 10000);
        lock(true);
        try {
            let bytes: ArrayBuffer;
            if (file) bytes = await file.arrayBuffer();
            else {
                const response = await fetch(
                    location.origin + "/v1/projects/madk/reviews",
                    {
                        credentials: "omit",
                        cache: "no-store",
                        mode: "same-origin",
                        redirect: "error",
                        referrerPolicy: "no-referrer",
                        signal: controller.signal,
                        headers: { "X-MADK-Session": pair.key() },
                    },
                );
                controller.signal.throwIfAborted();
                const status = response.headers.get("X-MADK-Review-Status");
                if (response.status === 403) {
                    pair.rejected();
                    fail(
                        "刷新失败（403）。待审授权未确认、已过期、已撤销或权限不符。",
                    );
                    return;
                }
                if (response.status === 503) {
                    fail(
                        status === "stale"
                            ? "报告已过期（503），请在本机重新发布。"
                            : "报告不可用（503），请检查发布目录和报告完整性。",
                    );
                    return;
                }
                if (
                    response.status !== 200 ||
                    status !== "fresh" ||
                    response.headers.get("X-MADK-Review-Max-Age") !== "300"
                )
                    throw Error();
                bytes = await response.arrayBuffer();
            }
            controller.signal.throwIfAborted();
            const raw = JSON.parse(
                new TextDecoder("utf-8", { fatal: true }).decode(bytes),
            );
            if (file && raw?.version === 1) {
                const checked = parseDelivery(raw);
                setDelivery(checked);
                set(undefined);
                setLocal(false);
                fail("");
                return;
            }
            const data = parse(raw);
            const expired =
                !!data.observed_at &&
                Date.now() - Date.parse(data.observed_at) >= 300000;
            if (!file) {
                if (expired || !data.observed_at || data.error) {
                    fail("本机报告已过期或不完整，请重新发布。");
                    return;
                }
                pair.confirmed();
            }
            age(expired);
            setDelivery(undefined);
            set(data);
            setLocal(!file);
            fail("");
        } catch {
            fail(
                file
                    ? "导入失败，请检查报告结构、仓库、编号和观测时间。"
                    : "刷新失败，请检查本机服务、--review-dir 参数及报告格式。",
            );
        } finally {
            window.clearTimeout(timer);
            active.current = null;
            lock(false);
        }
    }
    return (
        <div className={"rv" + (dark ? " dark" : "")}>
            <div className="rvInner">
                <nav>
                    <button onClick={leave}>返回工作台</button>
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
                                : report || delivery
                                  ? "更换报告"
                                  : "导入报告"}
                        </button>
                    </div>
                    <p>仅在本机读取。CI 通过不代表审核批准。</p>
                    {allowed && (
                        <div className="rvPair">
                            <div>
                                <strong>待审报告配对</strong>
                                <p>
                                    与进度授权互斥。仅手动读取已发布报告，不触发
                                    GitHub 同步。
                                </p>
                                {!pair.code ? (
                                    <p>在私人终端输入 pair，再申请待审配对。</p>
                                ) : pair.code === "active" ? (
                                    <p>
                                        待审授权自终端确认起有效 60
                                        秒，刷新不续期。
                                    </p>
                                ) : (
                                    <p>
                                        核对码 <b>{pair.code}</b>。请在终端输入
                                        confirm-reviews，核对并输入此码，再刷新待审报告。
                                    </p>
                                )}
                                {pair.notice && (
                                    <p aria-live="polite">{pair.notice}</p>
                                )}
                            </div>
                            <div className="rvPairActions">
                                {!pair.code ? (
                                    <button
                                        disabled={busy || pair.working}
                                        onClick={pair.request}
                                    >
                                        申请待审配对
                                    </button>
                                ) : (
                                    <>
                                        <button
                                            disabled={busy}
                                            onClick={() => void load()}
                                        >
                                            刷新待审报告
                                        </button>
                                        <button
                                            disabled={busy}
                                            onClick={pair.logout}
                                        >
                                            退出配对
                                        </button>
                                    </>
                                )}
                            </div>
                        </div>
                    )}
                    {invalid && (
                        <p role="alert">
                            {invalid}
                            {(report || delivery) &&
                                "仍显示上次有效报告。仅供历史参考。"}
                        </p>
                    )}
                    {delivery ? (
                        <Deliveries data={delivery} />
                    ) : !report ? (
                        <div className="rvMeta">
                            请选择工具库 review_inbox、review_watch 或交付提醒
                            导出的 report.json。
                        </div>
                    ) : (
                        <>
                            <div className="rvMeta" aria-live="polite">
                                <strong>{report.repository}</strong>
                                <p className="rvSource">
                                    {local
                                        ? "来源：本机服务"
                                        : "来源：本地文件"}
                                </p>
                                <p>
                                    {report.source === "live"
                                        ? "公开查询"
                                        : "缓存导出"}{" "}
                                    · 观测时间{" "}
                                    {report.observed_at ? (
                                        <time dateTime={report.observed_at}>
                                            {new Date(report.observed_at)
                                                .toISOString()
                                                .slice(0, 19)
                                                .replace("T", " ")}{" "}
                                            UTC
                                        </time>
                                    ) : (
                                        "未知"
                                    )}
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
                            {(rows.length > 0 || query || changesOnly) && (
                                <div className="rvFilter">
                                    <label htmlFor="review-pr">PR 编号</label>
                                    <input
                                        id="review-pr"
                                        ref={filterInput}
                                        placeholder="12 或 #12"
                                        autoComplete="off"
                                        value={query}
                                        onChange={(event) =>
                                            setQuery(event.target.value)
                                        }
                                        onKeyDown={(event) => {
                                            if (event.key === "Escape")
                                                clearFilter();
                                        }}
                                    />
                                    <button
                                        type="button"
                                        disabled={!query && !changesOnly}
                                        onClick={clearFilter}
                                    >
                                        清除筛选
                                    </button>
                                    <label className="rvChanges">
                                        <input
                                            type="checkbox"
                                            checked={changesOnly}
                                            onChange={(event) =>
                                                setChangesOnly(
                                                    event.target.checked,
                                                )
                                            }
                                        />
                                        只看新增或 HEAD 变动
                                    </label>
                                    <span aria-live="polite" aria-atomic="true">
                                        匹配 {matches.length} 条
                                        {term && !prNumber
                                            ? "，请输入数字或 # 加数字。"
                                            : rows.length > 0 && !matches.length
                                              ? "，清除筛选可查看全部记录。"
                                              : ""}
                                    </span>
                                </div>
                            )}
                            {!report.items.length && !report.error && (
                                <p>本次报告没有 PR 记录。</p>
                            )}
                            {matches.map((row) => (
                                <Entry
                                    key={row.pr}
                                    row={row}
                                    history={
                                        !!invalid ||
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
