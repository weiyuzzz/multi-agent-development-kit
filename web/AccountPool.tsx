import { useEffect, useRef, useState } from "react";

type Location = "local" | "cloud";
type Binding = { location: Location; device: string };
type Remaining = { five_hour: number | null; weekly: number | null };
export type Profile = {
    binding?: Binding;
    quota?: Remaining & {
        time: string;
        freshness: "fresh" | "future" | "stale";
    };
    roles?: { agent: string; role: string; project: string }[];
};
export type Change =
    | ({ action: "bind" } & Binding)
    | { action: "unbind" }
    | ({ action: "quota" } & Remaining);
export type Pool = {
    version: number;
    profiles: Record<string, Profile>;
    audit: (Change & {
        account_id: string;
        version: number;
        id: string;
        time: string;
        actor: string;
    })[];
};
const locations = { local: "本地", cloud: "云端" };
const amount = (n: number | null) => (n === null ? "未知" : n + "%");
export const poolActions = {
    bind: "绑定设备",
    unbind: "解除绑定",
    quota: "登记额度",
};
export function describe(c: Change) {
    if (c.action === "unbind") return "解除设备绑定";
    if (c.action === "bind") return locations[c.location] + " · " + c.device;
    return "5 小时 " + amount(c.five_hour) + " · 每周 " + amount(c.weekly);
}
export function ProfileInfo({ profile: p }: { profile?: Profile }) {
    const quota = p?.quota;
    return (
        <div className="pool-info">
            <div>
                <b>
                    {p?.binding
                        ? describe({ action: "bind", ...p.binding })
                        : "未绑定设备"}
                </b>
                {p?.roles?.length ? (
                    p.roles.map((r) => (
                        <small key={r.project + "/" + r.agent}>
                            {r.project} · {r.role} · {r.agent}
                        </small>
                    ))
                ) : (
                    <small>未加入项目</small>
                )}
            </div>
            <div>
                {quota ? describe({ action: "quota", ...quota }) : "额度未知"}
                {quota && (
                    <small>
                        手工记录 ·{" "}
                        {new Date(quota.time).toLocaleString("zh-CN")}
                        {quota.freshness === "future"
                            ? " · 时间异常"
                            : quota.freshness === "stale" ||
                                Date.now() - Date.parse(quota.time) > 900000
                              ? " · 已过期"
                              : ""}
                    </small>
                )}
            </div>
        </div>
    );
}

export function PoolEditor({
    id,
    profile,
    active,
    close,
    submit,
}: {
    id: string;
    profile?: Profile;
    active: boolean;
    close: () => void;
    submit: (change: Change) => void;
}) {
    const ref = useRef<HTMLDialogElement>(null);
    const [draft, setDraft] = useState<Change>();
    const binding = profile?.binding;
    useEffect(() => {
        ref.current?.showModal();
    }, []);
    return (
        <dialog
            className="pool-dialog"
            ref={ref}
            aria-labelledby="pool-title"
            onCancel={close}
        >
            <h2 id="pool-title">
                {draft ? "确认" + poolActions[draft.action] : "设备与额度"} ·{" "}
                {id}
            </h2>
            <p>只更新隔离台账，不连接设备或改变任务。</p>
            <ProfileInfo profile={profile} />
            {draft && (
                <>
                    <p>变更后</p>
                    <b>{describe(draft)}</b>
                    <div className="ac-tools">
                        <button onClick={() => setDraft(undefined)}>
                            返回编辑
                        </button>
                        <button onClick={close}>取消</button>
                        <button
                            className="ac-primary"
                            onClick={() => submit(draft)}
                        >
                            确认{poolActions[draft.action]}
                        </button>
                    </div>
                </>
            )}
            <div hidden={!!draft}>
                {active && (
                    <form
                        onSubmit={(e) => {
                            e.preventDefault();
                            const f = new FormData(e.currentTarget);
                            setDraft({
                                action: "bind",
                                device: String(f.get("device")),
                                location: f.get("location") as Location,
                            });
                        }}
                    >
                        <label>
                            部署位置
                            <select
                                name="location"
                                required
                                defaultValue={binding?.location ?? ""}
                            >
                                <option disabled value="">
                                    请选择
                                </option>
                                <option value="local">本地</option>
                                <option value="cloud">云端</option>
                            </select>
                        </label>
                        <label>
                            设备 ID
                            <input
                                name="device"
                                required
                                autoComplete="off"
                                maxLength={64}
                                pattern="[A-Za-z0-9][A-Za-z0-9_.\-]{0,63}"
                                defaultValue={binding?.device}
                                placeholder="如 pc-01 或 cloud-01"
                            />
                        </label>
                        <small>
                            同一设备可登记多个账号。使用代号，不填密码或令牌。
                        </small>
                        <div className="ac-tools">
                            <button type="submit">
                                {binding ? "更换设备" : "绑定设备"}
                            </button>
                        </div>
                    </form>
                )}
                {binding && (
                    <button
                        type="button"
                        onClick={() => setDraft({ action: "unbind" })}
                    >
                        解除绑定
                    </button>
                )}
                <form
                    onSubmit={(e) => {
                        e.preventDefault();
                        const f = new FormData(e.currentTarget);
                        const value = (k: string) =>
                            f.get(k) === "" ? null : Number(f.get(k));
                        setDraft({
                            action: "quota",
                            five_hour: value("five_hour"),
                            weekly: value("weekly"),
                        });
                    }}
                >
                    <b>手工登记剩余额度</b>
                    <small>
                        两个窗口一起更新，留空表示未知。记录超过 15
                        分钟标为过期。
                    </small>
                    <div className="pool-fields">
                        {(["five_hour", "weekly"] as const).map((k) => (
                            <label key={k}>
                                {k === "weekly" ? "每周" : "5 小时"}剩余 (%)
                                <input
                                    name={k}
                                    type="number"
                                    min={0}
                                    max={100}
                                    step={1}
                                    placeholder="未知"
                                />
                            </label>
                        ))}
                    </div>
                    <div className="ac-tools">
                        <button type="button" onClick={close}>
                            取消
                        </button>
                        <button type="submit">核对额度</button>
                    </div>
                </form>
            </div>
        </dialog>
    );
}
