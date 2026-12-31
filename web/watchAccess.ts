import type { Access } from "./Workspace";

const interval = 5000;
const deadline = 5000;

// Bind checks to the page's login, even when another tab replaces the cookie.
export function watchAccess(
    csrf: string,
    update: (access?: Access) => void,
    suspend: (pending: boolean) => void,
    expired: () => void,
) {
    let granted = false;
    let timer: number;
    let current: AbortController | undefined;

    function stop() {
        clearTimeout(timer);
        current?.abort();
        current = undefined;
    }

    async function check() {
        if (document.hidden || current) return;
        const request = new AbortController();
        current = request;
        const timeout = window.setTimeout(() => request.abort(), deadline);
        try {
            const result = await fetch("/api/access", {
                headers: { "X-MADK-CSRF": csrf },
                cache: "no-store",
                redirect: "error",
                signal: request.signal,
            });
            if (current !== request) return;
            if (result.status === 401 || (granted && result.status === 403)) {
                stop();
                expired();
                return;
            }
            const access = result.ok ? await result.json() : null;
            if (current !== request) return;
            const allowed =
                (access?.role === "admin" && access.accountAdmin === true) ||
                (access?.role === "leader" && access.usageEnabled === true) ||
                (access?.role === "worker" && access.workspaceEnabled === true);
            granted ||= allowed;
            update(
                allowed
                    ? { role: access.role, projects: access.projects ?? [] }
                    : undefined,
            );
        } catch {
            if (current === request) update(undefined);
        } finally {
            clearTimeout(timeout);
            if (current === request) {
                current = undefined;
                suspend(false);
                timer = window.setTimeout(check, interval);
            }
        }
    }

    function visibility() {
        stop();
        // Keep the current editor mounted but hidden until the new check completes.
        suspend(true);
        if (!document.hidden) void check();
    }
    document.addEventListener("visibilitychange", visibility);
    if (document.hidden) suspend(true);
    else void check();
    return () => {
        document.removeEventListener("visibilitychange", visibility);
        stop();
    };
}
