export type PublicSnapshot = {
    schema_version?: string;
    repo: string;
    observed: number;
    pulls: { ref: string; title: string; labels: string[] }[];
};

export function GitHubSource({ source }: { source: PublicSnapshot }) {
    const label =
        source.schema_version === "github-app/1.0"
            ? "GitHub App 只读快照"
            : "GitHub 公开快照";
    const time = new Date(source.observed * 1000);
    return (
        <section className="github-source" aria-label={label}>
            <b>
                {label} · {source.repo}
            </b>
            <small>
                读取于{" "}
                <time dateTime={time.toISOString()}>
                    {time.toLocaleString("zh-CN")}
                </time>{" "}
                · 仅本地导入，不回写仓库
            </small>
            <details>
                <summary>开放 PR（{source.pulls.length}）</summary>
                {source.pulls.map((p) => (
                    <div key={p.ref}>
                        <a
                            href={
                                "https://github.com/" +
                                source.repo +
                                "/pull/" +
                                p.ref.split("#")[1]
                            }
                            target="_blank"
                            rel="noreferrer"
                        >
                            #{p.ref.split("#")[1]} · {p.title}
                        </a>
                        {p.labels.length > 0 && (
                            <small>{p.labels.join(" · ")}</small>
                        )}
                    </div>
                ))}
            </details>
        </section>
    );
}
