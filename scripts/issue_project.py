"""Optional owner-run import into GitHub Projects. No writes without --apply."""

import argparse
import json
import subprocess

OWNER = "weiyuzzz"
REPO = OWNER + "/multi-agent-development-kit"
TITLE = "MADK Development"
VIEWS = {
    "总览": "",
    "V1 发布": 'milestone:"V1.0 — Supervised Release"',
    "Web 工作台": 'label:"area:web"',
    "Worker 运维": 'label:"type:ops"',
    "等待处理": 'label:"needs:device","needs:owner","needs:credentials","needs:review","stage:blocked"',
}


def gh(*args):
    return subprocess.check_output(["gh", *args], encoding="utf-8")


def graphql(query, **variables):
    args = [arg for k, v in variables.items() for arg in ("-f", f"{k}={v}")]
    return json.loads(gh("api", "graphql", "-f", "query=" + query, *args))["data"]


def project():
    result = json.loads(
        gh("project", "list", "--owner", OWNER, "--format", "json", "--limit", "100")
    )
    matches = [p for p in result["projects"] if p["title"] == TITLE]
    if result["totalCount"] > len(result["projects"]) or len(matches) > 1:
        raise SystemExit("无法唯一核对项目，请先检查项目列表。")
    if matches:
        return matches[0]
    return json.loads(
        gh("project", "create", "--owner", OWNER, "--title", TITLE, "--format", "json")
    )


def configure_views(pid):
    result = graphql(
        """query($p:ID!){node(id:$p){...on ProjectV2{
      views(first:100){nodes{name id filter} pageInfo{hasNextPage}}}}}""",
        p=pid,
    )
    views = result["node"]["views"]
    if views["pageInfo"]["hasNextPage"]:
        raise SystemExit("视图过多，请人工核对。")
    existing = {v["name"]: v for v in views["nodes"]}
    for name, suffix in VIEWS.items():
        query = f"repo:{REPO} is:issue is:open {suffix}".strip()
        view = existing.get(name)
        if view and view["filter"]:
            if view["filter"] != query:
                print("保留已有自定义筛选", name)
            continue
        if not view:
            view = graphql(
                """mutation($p:ID!, $n:String!){
              createProjectV2View(input:{projectId:$p,name:$n,layout:BOARD_LAYOUT}){
              projectV2View{id}}}""",
                p=pid,
                n=name,
            )["createProjectV2View"]["projectV2View"]
        graphql(
            """mutation($v:ID!, $q:String!){
          updateProjectV2View(input:{viewId:$v,filter:$q}){clientMutationId}}""",
            v=view["id"],
            q=query,
        )


def gaps(issue):
    """Report classification gaps without assigning priority or changing state."""
    labels = {label["name"] for label in issue["labels"]}
    for prefix in ("type:", "stage:"):
        if sum(label.startswith(prefix) for label in labels) != 1:
            yield f"expected one {prefix} label"
    if not any(label.startswith("area:") for label in labels):
        yield "missing area"
    if not issue["milestone"] and issue["number"] != 51:
        yield "missing milestone"
    if sum(label.startswith("priority:") for label in labels) > 1:
        yield "conflicting priorities"
    if "stage:blocked" in labels and not any(label.startswith("needs:") for label in labels):
        yield "missing blocker category"
    if "stage:done" in labels:
        yield "open issue marked done"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    rows = gh(
        "api",
        "--paginate",
        f"repos/{REPO}/issues?state=open&per_page=100",
        "--jq",
        ".[] | select(.pull_request == null) | {number,labels,milestone,node_id} | @json",
    )
    issues = [json.loads(row) for row in rows.splitlines() if row]
    ids = [issue["node_id"] for issue in issues]
    print(REPO, TITLE, len(ids), "open issues", list(VIEWS))
    findings = [(i["number"], gap) for i in issues for gap in gaps(i)]
    for number, message in findings:
        print(f"#{number} {message}")
    if not args.apply:
        raise SystemExit(int(bool(findings)))
    board = project()
    gh("project", "link", str(board["number"]), "--owner", OWNER, "--repo", REPO)
    configure_views(board["id"])
    for issue in ids:
        graphql(
            """mutation($p:ID!, $i:ID!){
          addProjectV2ItemById(input:{projectId:$p,contentId:$i}){item{id}}}""",
            p=board["id"],
            i=issue,
        )
    print(board["url"])


if __name__ == "__main__":
    main()
