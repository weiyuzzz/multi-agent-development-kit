import { Usage } from "./Usage";
import { AccountAdmin } from "./AccountAdmin";
import { useEffect, useState } from "react";
import { ArrowUpRight, LogOut, ShieldCheck, RefreshCw } from "lucide-react";
import "./login.css";

interface Identity {
    name: string;
    csrf: string;
    expiresIn: number;
}

function post(path: string, csrf?: string) {
    return fetch("/auth/" + path, {
        method: "POST",
        headers: {
            "Content-Type": "application/json",
            ...(csrf ? { "X-MADK-CSRF": csrf } : {}),
        },
        body: "{}",
        redirect: "error",
    });
}

export function WebLogin() {
    const [user, setUser] = useState<Identity | null>(null);
    const [leader, setLeader] = useState(false);
    const [admin, setAdmin] = useState(false);
    const [busy, setBusy] = useState(true);
    const [message, setMessage] = useState("");
    const [retry, setRetry] = useState(0);
    const [offline, setOffline] = useState(false);
    useEffect(() => {
        const controller = new AbortController();
        let timer: number;
        async function load() {
            setBusy(true);
            setOffline(false);
            setUser(null);
            setAdmin(false);
            setLeader(false);
            setMessage("");
            const failed = new URLSearchParams(location.search).has("failed");
            if (failed) history.replaceState(null, "", location.pathname);
            try {
                const response = await fetch("/auth/session", {
                    cache: "no-store",
                    signal: controller.signal,
                    redirect: "error",
                });
                if (response.status === 401) {
                    if (failed)
                        setMessage("登录未完成。请核对账号授权或联系管理员。");
                    return;
                }
                if (!response.ok) throw new Error();
                const identity = await response.json();
                if (
                    !identity.authenticated ||
                    !identity.name ||
                    !identity.csrf ||
                    !Number.isFinite(identity.expiresIn)
                )
                    throw new Error();
                if (controller.signal.aborted) return;
                setUser(identity);
                timer = window.setTimeout(() => {
                    setUser(null);
                    setMessage("会话已到期，请重新登录。");
                }, identity.expiresIn * 1000);
            } catch {
                if (!controller.signal.aborted) {
                    setOffline(true);
                    setMessage("无法确认登录状态，请检查私网连接和身份服务。");
                }
            } finally {
                if (!controller.signal.aborted) setBusy(false);
            }
        }
        void load();
        const restore = (event: PageTransitionEvent) => {
            if (event.persisted) setRetry((n) => n + 1);
        };
        window.addEventListener("pageshow", restore);
        return () => {
            controller.abort();
            clearTimeout(timer);
            window.removeEventListener("pageshow", restore);
        };
    }, [retry]);
    useEffect(() => {
        if (!user) return;
        const controller = new AbortController();
        let granted = false;
        let timer: number;
        const check = async () => {
            try {
                const result = await fetch("/api/access", {
                    cache: "no-store",
                    redirect: "error",
                    signal: controller.signal,
                });
                if (controller.signal.aborted) return;
                if (
                    result.status === 401 ||
                    (granted && result.status === 403)
                ) {
                    setAdmin(false);
                    setLeader(false);
                    setUser(null);
                    setMessage("会话已到期或授权已变化，请重新登录。");
                    return;
                }
                granted ||= result.ok;
                const access = result.ok ? await result.json() : null;
                if (!controller.signal.aborted)
                    setLeader(
                        access?.role === "leader" &&
                            access.usageEnabled === true,
                    );
                if (!controller.signal.aborted)
                    setAdmin(
                        access?.role === "admin" &&
                            access?.accountAdmin === true,
                    );
            } catch {
                if (!controller.signal.aborted) {
                    setAdmin(false);
                    setLeader(false);
                }
            }
            if (!controller.signal.aborted)
                timer = window.setTimeout(check, 30000);
        };
        void check();
        return () => {
            controller.abort();
            clearTimeout(timer);
        };
    }, [user]);
    async function change() {
        if (offline) {
            setRetry((n) => n + 1);
            return;
        }
        setBusy(true);
        setMessage("");
        try {
            const response = await post(user ? "logout" : "login", user?.csrf);
            if (response.status === 429) {
                setMessage("登录请求过多，请稍后再试。");
                return;
            }
            if (!response.ok) throw new Error();
            if (user) {
                location.replace(location.pathname);
                return;
            }
            const target = new URL((await response.json()).location);
            if (target.protocol !== "https:") throw new Error();
            location.assign(target.href);
        } catch {
            setMessage(
                user
                    ? "退出未确认，请检查连接后重试或刷新核对。"
                    : "无法发起登录，请刷新后重试。",
            );
        } finally {
            setBusy(false);
        }
    }
    if (user && leader)
        return (
            <div className="ac-page">
                <div className="ac-wrap">
                    <div className="ac-line">
                        <b>{user.name} · 项目 Leader</b>
                        <button disabled={busy} onClick={change}>
                            退出 MADK
                        </button>
                    </div>
                    {message && <p role="alert">{message}</p>}
                    <Usage />
                </div>
            </div>
        );
    if (user && admin)
        return (
            <AccountAdmin
                name={user.name}
                csrf={user.csrf}
                logout={change}
                leaving={busy}
                error={message}
            />
        );
    return (
        <div className="web-login">
            <section aria-labelledby="login-title">
                <div className="login-brand">
                    <img
                        src={
                            new URL("./mark.svg?no-inline", import.meta.url)
                                .href
                        }
                        width="32"
                        alt=""
                    />
                    MADK
                </div>
                <div className="login-heading">
                    <ShieldCheck />
                    私网身份验证
                </div>
                <h1 id="login-title">
                    {user ? "已登录 MADK" : "登录管理工作台"}
                </h1>
                {user ? (
                    <>
                        <strong>{user.name}</strong>
                        <p>
                            已验证本人身份。当前仅可查看个人登录状态，尚未开放项目和管理权限。
                        </p>
                    </>
                ) : (
                    <p>
                        请通过组织的身份服务登录。设备接入私网或完成本机配对后，仍需单独验证身份。
                    </p>
                )}
                {message && <p role="alert">{message}</p>}
                <button disabled={busy} onClick={change}>
                    {busy ? (
                        "正在核对…"
                    ) : offline ? (
                        <>
                            重新检查 <RefreshCw />
                        </>
                    ) : user ? (
                        <>
                            退出 MADK <LogOut />
                        </>
                    ) : (
                        <>
                            使用组织账号登录 <ArrowUpRight />
                        </>
                    )}
                </button>
                <small>
                    {user
                        ? "退出仅结束当前 MADK 会话，组织账号仍可能保持登录。"
                        : "若无法访问组织账号，请联系管理员通过身份服务恢复。"}
                </small>
            </section>
        </div>
    );
}
