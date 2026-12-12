import { useState } from "react";
import { Activity } from "lucide-react";
import { projects } from "./data";

// Fixed minute buckets ending at the demo snapshot, independent of the live log.
const samples = projects.map((_, p) =>
    Array.from({ length: 60 }, (_, i) => {
        const rhythm = [
            3, 7, 11, 8, 4, 17, 21, 12, 15, 7, 5, 3, 6, 12, 14, 19, 12, 9, 6,
            10,
        ][Math.floor(i / 3)];
        return Math.round(
            ((rhythm + ((i * 17 + p * 13) % 11) - 3) * (p + 2)) / 8,
        );
    }),
);
const minute = (i: number) =>
    new Date(Date.UTC(2026, 0, 1, 13, 33 + i)).toISOString().slice(11, 16);
export function ActivityChart({ scope }: { scope: number }) {
    const [range, setRange] = useState(60),
        [cursor, seek] = useState(59);
    const first = 60 - range,
        sources = samples.filter((_, p) => scope < 0 || scope === p);
    const values = samples[0].map((_, i) =>
        sources.reduce((sum, a) => sum + a[i], 0),
    );
    const peak = Math.max(...values.slice(first));
    return (
        <div className="monitor">
            <div className="instrument">
                <Activity />
                执行活动 <span>· 每分钟事件数</span>
                <div>
                    {[15, 60].map((r) => (
                        <button
                            key={r}
                            aria-pressed={range === r}
                            onClick={() => {
                                setRange(r);
                                seek(59);
                            }}
                        >
                            {r} 分钟
                        </button>
                    ))}
                </div>
            </div>
            <div className="reading">
                <b>{values[cursor]}</b> 次 <time>{minute(cursor)}</time>
                <span>峰值 {peak} 次</span>
            </div>
            <div
                className="plot"
                onPointerMove={(e) => {
                    const rect = e.currentTarget.getBoundingClientRect();
                    if (e.pointerType === "mouse")
                        seek(
                            Math.min(
                                59,
                                Math.max(
                                    first,
                                    first +
                                        Math.floor(
                                            (range * (e.clientX - rect.left)) /
                                                rect.width,
                                        ),
                                ),
                            ),
                        );
                }}
            >
                {values.slice(first).map((v, i) => (
                    <span
                        key={i}
                        className={
                            cursor === first + i
                                ? "picked"
                                : v === peak
                                  ? "peak"
                                  : ""
                        }
                        style={{ height: (100 * v) / peak + "%" }}
                    />
                ))}
                <input
                    aria-label="查看每分钟执行事件"
                    type="range"
                    min={first}
                    max={59}
                    value={cursor}
                    aria-valuetext={
                        minute(cursor) + "，" + values[cursor] + " 次"
                    }
                    onChange={(e) => seek(+e.target.value)}
                />
            </div>
            <div className="ticks">
                {[0, 1, 2, 3, 4].map((i) => (
                    <time key={i}>
                        {minute(first + Math.round(((range - 1) * i) / 4))}
                    </time>
                ))}
            </div>
        </div>
    );
}
