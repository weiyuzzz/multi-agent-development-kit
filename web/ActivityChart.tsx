import { useState } from "react";
import { Activity } from "lucide-react";

export function ActivityChart({
    values,
    end,
}: {
    values: number[];
    end: string;
}) {
    const minute = (i: number) =>
        new Date(Date.parse(end) - (59 - i) * 60000)
            .toISOString()
            .slice(11, 16);
    const [range, setRange] = useState(60),
        [cursor, seek] = useState(59);
    const first = 60 - range;
    const peak = Math.max(...values.slice(first));
    return (
        <div className="monitor">
            <div className="instrument">
                <Activity />
                项目活动 <span>· 每分钟事件数 · UTC</span>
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
                                : peak > 0 && v === peak
                                  ? "peak"
                                  : ""
                        }
                        style={{ height: (100 * v) / Math.max(peak, 1) + "%" }}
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
