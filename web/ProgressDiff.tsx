import { useRef, useState } from "react";
import type { Snapshot } from "./ProgressView";

type Change = {
    label: string;
    entries: { id: string; before?: string; after?: string }[];
};
type Result = { message: string; changes?: Change[] };

function compare(previous: Snapshot, current: Snapshot): Change[] {
    const added: Change = { label: "新增", entries: [] };
    const removed: Change = { label: "退出开放列表", entries: [] };
    const renamed: Change = { label: "标题变更", entries: [] };
    const heads: Change = { label: "PR HEAD 更新", entries: [] };
    for (const key of ["issues", "pull_requests"] as const) {
        const prefix = key === "issues" ? "Issue #" : "PR #";
        const old = new Map(previous[key]!.map((item) => [item.number, item]));
        for (const item of current[key]!) {
            const id = prefix + item.number;
            const prior = old.get(item.number);
            if (!prior) added.entries.push({ id, after: item.title });
            else {
                if (prior.title !== item.title)
                    renamed.entries.push({
                        id,
                        before: prior.title,
                        after: item.title,
                    });
                if (prior.head_sha !== item.head_sha)
                    heads.entries.push({
                        id,
                        before: prior.head_sha,
                        after: item.head_sha,
                    });
                old.delete(item.number);
            }
        }
        for (const item of old.values())
            removed.entries.push({
                id: prefix + item.number,
                before: item.title,
            });
    }
    return [added, removed, renamed, heads];
}

// #81 records UTC microseconds. Date.parse alone collapses observations in one millisecond.
function instant(value: string) {
    const fraction = value.match(/\.(\d+)Z$/)?.[1] ?? "";
    return [Date.parse(value), fraction.padEnd(6, "0").slice(3, 6)] as const;
}
export function useProgressDiff() {
    const baselines = useRef(new Map<string, Snapshot>());
    const [result, setResult] = useState<Result>();
    function record(data: Snapshot, local: boolean, expired: boolean) {
        if (
            data.status !== "fresh" ||
            !data.complete ||
            expired ||
            !data.observed_at
        ) {
            setResult({ message: "本次快照不可比较，未更新基准。" });
            return;
        }
        const key = (local ? "本机缓存" : "本地文件") + data.repository;
        const previous = baselines.current.get(key);
        if (previous) {
            const [ms, tail] = instant(data.observed_at);
            const [prior, part] = instant(previous.observed_at!);
            const delta = ms - prior || Number(tail) - Number(part);
            if (delta <= 0) {
                setResult({
                    message:
                        delta === 0
                            ? "观测时间相同，未重复比较。"
                            : "观测时间倒退，已保留较新的基准。",
                });
                return;
            }
            setResult({
                message: "与 " + previous.observed_at + " 的同来源快照比较",
                changes: compare(previous, data),
            });
        } else
            setResult({
                message: "首次读取此来源的有效快照，已建立比较基准。",
            });
        baselines.current.set(key, data);
    }
    return { record, result };
}
export function ProgressDiff({
    result,
    expired,
}: {
    result?: Result;
    expired: boolean;
}) {
    if (!result) return null;
    const changes = expired ? undefined : result.changes;
    return (
        <div className="gpDiff">
            <strong>进度变化</strong>
            <p aria-live="polite">
                {expired ? "当前快照已过期，暂停比较。" : result.message}
                {changes?.every((group) => !group.entries.length) &&
                    " · 未发现变化"}
            </p>
            {changes && (
                <>
                    <div className="gpTotals">
                        {changes.map((group) => (
                            <span key={group.label}>
                                {group.label} <b>{group.entries.length}</b>
                            </span>
                        ))}
                    </div>
                    {changes.some((group) => group.entries.length > 0) && (
                        <details>
                            <summary>查看变化明细</summary>
                            {changes.map((group) =>
                                group.entries.map((row) => (
                                    <div
                                        className="gpEntry"
                                        key={group.label + row.id}
                                    >
                                        <b>
                                            {group.label} · {row.id}
                                        </b>
                                        {row.before && (
                                            <div>
                                                <span>此前</span>
                                                <bdi>{row.before}</bdi>
                                            </div>
                                        )}
                                        {row.after && (
                                            <div>
                                                <span>现在</span>
                                                <bdi>{row.after}</bdi>
                                            </div>
                                        )}
                                    </div>
                                )),
                            )}
                        </details>
                    )}
                </>
            )}
        </div>
    );
}
