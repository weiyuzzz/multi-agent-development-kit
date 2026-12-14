import { once } from "node:events";
import { createServer } from "vite";

// Pairing requires the literal loopback address. Vite's listen(0) falls
// back to its default port, so bind the HTTP listener to an OS-assigned port.
export async function startLoopback() {
    const vite = await createServer({
        server: { host: "127.0.0.1", hmr: false },
        logLevel: "error",
    });
    try {
        const http = vite.httpServer!;
        const listening = once(http, "listening");
        http.listen(0, "127.0.0.1");
        await listening;
        const address = http.address();
        if (!address || typeof address === "string")
            throw new Error("Missing loopback port");
        return {
            origin: "http://127.0.0.1:" + address.port,
            close: () => vite.close(),
        };
    } catch (error) {
        await vite.close();
        throw error;
    }
}
