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
export function demoActivity(scope: number) {
    return samples[0].map((_, i) =>
        samples.reduce(
            (sum, a, index) => sum + (scope < 0 || scope === index ? a[i] : 0),
            0,
        ),
    );
}
