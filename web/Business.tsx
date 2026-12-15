import { linkedPull, type Evidence } from "./evidence";
import { useState } from "react";

export const ciNames = {
    pending: "进行中",
    success: "通过",
    failure: "失败",
    unknown: "未知",
};
type Issue = { number: number; title: string; updated_at: string };
type Pull = Issue & { ci: keyof typeof ciNames; head_sha: string };
type Batch<T> = { rows: T[]; limited: boolean } | null;
export type Business = {
    repository: string;
    issues: Batch<Issue>;
    pulls: Batch<Pull>;
};
export function validBusiness(b: Business) {
    const row = (r: Issue) =>
        Number.isSafeInteger(r.number) &&
        r.number > 0 &&
        typeof r.title === "string" &&
        Number.isFinite(Date.parse(r.updated_at));
    return (
        typeof b.repository === "string" &&
        /^[\w-]+\/[\w-][\w.-]*$/.test(b.repository) &&
        (b.issues === null ||
            (typeof b.issues.limited === "boolean" &&
                Array.isArray(b.issues.rows) &&
                b.issues.rows.every(row))) &&
        (b.pulls === null ||
            (typeof b.pulls.limited === "boolean" &&
                Array.isArray(b.pulls.rows) &&
                b.pulls.rows.every(
                    (r) =>
                        row(r) &&
                        Object.hasOwn(ciNames, r.ci) &&
                        /^[a-f0-9]{40}$/.test(r.head_sha),
                )))
    );
}
export function BusinessView({
    business: b,
    inspectTask,
    tasks,
}: {
    business?: Business | null;
    inspectTask: (id: string) => void;
    tasks: {
        assignment_id: string;
        issue_ref: string;
        agent_id: string;
        status: string;
        evidence?: Evidence;
    }[];
}) {
    const [query, setQuery] = useState("");
    const [filter, setFilter] = useState("");
    if (!b)
        return (
            <section>
                <h2>连接业务仓库</h2>
                <p>
                    请在启动器中使用 --business-repository
                    指定项目已登记的仓库，核对仓库名后重新配对。
                </p>
            </section>
        );
    const match = (r: Issue) =>
        ("#" + r.number + " " + r.title)
            .toLowerCase()
            .includes(query.toLowerCase().trim());
    const base = "https://github.com/" + b.repository;
    const issues = b.issues?.rows.filter(match);
    const pulls = b.pulls?.rows.filter(
        (r) => match(r) && (!filter || r.ci === filter),
    );
    return (
        <>
            <div className="tools">
                <input
                    aria-label="搜索 Issue 和 PR"
                    placeholder="搜索标题或编号"
                    value={query}
                    onChange={(e) => setQuery(e.target.value)}
                />
                <select
                    aria-label="CI 状态"
                    value={filter}
                    onChange={(e) => setFilter(e.target.value)}
                >
                    <option value="">全部 CI 状态</option>
                    {Object.entries(ciNames).map(([key, value]) => (
                        <option key={key} value={key}>
                            {value}
                        </option>
                    ))}
                </select>
            </div>
            <p>{b.repository} · 仅查看开放记录，CI 对应每个 PR 的 HEAD。</p>
            <div className="wbColumns">
                <section>
                    <h2>开放 PR · {pulls?.length ?? "未知"}</h2>
                    {b.pulls?.limited && <p>仅列出最近更新的 10 个 PR。</p>}
                    {!pulls ? (
                        <p role="alert">无法读取 PR</p>
                    ) : !pulls.length ? (
                        <p>没有匹配的 PR</p>
                    ) : (
                        pulls.map((r) => (
                            <details key={r.number}>
                                <summary>
                                    <span>
                                        #{r.number} <bdi>{r.title}</bdi>
                                    </span>
                                    <span
                                        className={
                                            "tag " +
                                            (r.ci === "success"
                                                ? "green"
                                                : r.ci === "failure"
                                                  ? "red"
                                                  : "orange")
                                        }
                                    >
                                        CI {ciNames[r.ci]}
                                    </span>
                                </summary>
                                <p>
                                    HEAD <code>{r.head_sha}</code>
                                </p>
                                {tasks
                                    .filter(
                                        (t) => linkedPull(t.evidence, b) === r,
                                    )
                                    .map((t) => (
                                        <button
                                            key={t.assignment_id}
                                            className="wbRelated"
                                            onClick={() =>
                                                inspectTask(t.assignment_id)
                                            }
                                        >
                                            <span>
                                                {t.issue_ref} · {t.agent_id}
                                                <small>
                                                    {t.assignment_id} ·{" "}
                                                    {t.evidence?.checkpoint ===
                                                    r.head_sha
                                                        ? "交付版本与 HEAD 一致"
                                                        : "HEAD 已变化，CI 不适用于交付版本"}
                                                </small>
                                            </span>
                                            <span>任务详情</span>
                                        </button>
                                    ))}
                                <p>
                                    更新于{" "}
                                    {new Date(r.updated_at).toLocaleString()}
                                </p>
                                <a
                                    href={
                                        base + "/pull/" + r.number + "/checks"
                                    }
                                    target="_blank"
                                    rel="noopener noreferrer"
                                >
                                    查看检查记录 ↗
                                </a>
                            </details>
                        ))
                    )}
                </section>
                <section>
                    <h2>开放 Issue · {issues?.length ?? "未知"}</h2>
                    {b.issues?.limited && (
                        <p>只扫描最近 100 条记录，可能有遗漏。</p>
                    )}
                    {!issues ? (
                        <p role="alert">无法读取 Issue</p>
                    ) : !issues.length ? (
                        <p>没有匹配的 Issue</p>
                    ) : (
                        issues.map((r) => {
                            const related = tasks.filter(
                                (t) =>
                                    t.issue_ref.toLowerCase() ===
                                    (
                                        b.repository +
                                        "#" +
                                        r.number
                                    ).toLowerCase(),
                            );
                            return (
                                <details key={r.number}>
                                    <summary>
                                        <span>
                                            #{r.number} <bdi>{r.title}</bdi>
                                        </span>
                                        <small>{related.length} 条派单</small>
                                    </summary>
                                    {related.map((t) => (
                                        <button
                                            key={t.assignment_id}
                                            className="wbRelated"
                                            onClick={() =>
                                                inspectTask(t.assignment_id)
                                            }
                                        >
                                            <span>
                                                {t.agent_id} · {t.status}
                                                <small>{t.assignment_id}</small>
                                            </span>
                                            <span>任务详情</span>
                                        </button>
                                    ))}
                                    <a
                                        href={base + "/issues/" + r.number}
                                        target="_blank"
                                        rel="noopener noreferrer"
                                    >
                                        查看 Issue ↗
                                    </a>
                                </details>
                            );
                        })
                    )}
                </section>
            </div>
        </>
    );
}
