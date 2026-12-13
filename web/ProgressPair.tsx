import { useEffect, useRef, useState } from "react";

const options: RequestInit = {
    method: "POST",
    mode: "same-origin",
    credentials: "omit",
    cache: "no-store",
    referrerPolicy: "no-referrer",
    redirect: "error",
};

export function usePair() {
    const handle = useRef("");
    const pending = useRef<AbortController | null>(null);
    const [code, setCode] = useState("");
    const [notice, setNotice] = useState("");
    const [working, setWorking] = useState(false);
    function forget() {
        const key = handle.current;
        handle.current = "";
        setCode("");
        return key;
    }
    async function logout() {
        pending.current?.abort();
        const key = forget();
        if (!key) return;
        setWorking(true);
        setNotice("");
        try {
            const response = await fetch(location.origin + "/pair/logout", {
                ...options,
                headers: { "X-MADK-Session": key },
                keepalive: true,
                signal: AbortSignal.timeout(8000),
            });
            if (!response.ok || (await response.json()).ok !== true)
                throw Error();
            setNotice("已退出配对。");
        } catch {
            setNotice("已清除本页配对，请在终端输入 revoke 确认撤销。");
        } finally {
            setWorking(false);
        }
    }
    useEffect(() => {
        const leave = () => {
            void logout();
        };
        window.addEventListener("pagehide", leave);
        return () => {
            window.removeEventListener("pagehide", leave);
            leave();
        };
    }, []);
    async function request() {
        if (working || pending.current || handle.current) return;
        const cancel = new AbortController();
        pending.current = cancel;
        const timer = setTimeout(() => cancel.abort(), 8000);
        setWorking(true);
        setNotice("");
        try {
            const response = await fetch(location.origin + "/pair/request", {
                ...options,
                signal: cancel.signal,
            });
            if (response.status === 405 || response.status === 404) {
                setNotice("服务未启用配对，请使用 --browser-session 启动。");
                return;
            }
            if (!response.ok) throw Error();
            const data = await response.json();
            if (
                typeof data.handle !== "string" ||
                !/^[A-Za-z0-9_-]{43}$/.test(data.handle) ||
                typeof data.code !== "string" ||
                !/^\d{8}$/.test(data.code)
            )
                throw Error();
            if (cancel.signal.aborted) return;
            handle.current = data.handle;
            setCode(data.code);
        } catch {
            setNotice("配对申请被拒绝或服务不可用，请在终端重新输入 pair。");
        } finally {
            clearTimeout(timer);
            pending.current = null;
            setWorking(false);
        }
    }
    function rejected() {
        forget();
        setNotice("请在终端重新输入 pair。");
    }
    return {
        code,
        notice,
        working,
        request,
        logout,
        rejected,
        confirmed: () => setCode("active"),
        key: () => handle.current,
    };
}

export function ProgressPair({
    pair,
    busy,
    refresh,
}: {
    pair: ReturnType<typeof usePair>;
    busy: boolean;
    refresh: () => void;
}) {
    return (
        <div className="gpPair">
            <div>
                <strong>终端配对</strong>
                {!pair.code ? (
                    <p>
                        先在本机终端输入
                        pair，再申请配对。手工授权请用上方「从本机刷新」。
                    </p>
                ) : pair.code === "active" ? (
                    <p>
                        已配对。终端确认后 60 秒内可多次手动刷新，不自动续期。
                    </p>
                ) : (
                    <p>
                        核对码 <b>{pair.code}</b>。请在发起后 60 秒内在终端输入
                        confirm，核对并输入此码，再点击配对刷新。
                    </p>
                )}
                {pair.notice && <p aria-live="polite">{pair.notice}</p>}
            </div>
            <div className="gpActions">
                {!pair.code ? (
                    <button
                        disabled={busy || pair.working}
                        onClick={pair.request}
                    >
                        申请配对
                    </button>
                ) : (
                    <>
                        <button disabled={busy} onClick={refresh}>
                            配对刷新
                        </button>
                        <button disabled={busy} onClick={pair.logout}>
                            退出配对
                        </button>
                    </>
                )}
            </div>
        </div>
    );
}
