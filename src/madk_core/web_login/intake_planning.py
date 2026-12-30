"""Read-only triage hints for the authorized Web issue list."""

import re

_AREAS = {"web", "protocol", "registry", "security", "leader", "worker"}
_TYPES = {"fix": "bug", "feat": "feature", "docs": "docs", "test": "test"}
_ALIASES = {"bug": "bug", "enhancement": "feature", "documentation": "docs"}
_TITLE = re.compile(
    r"^(?:\[(?P<tag>[a-z]+)\]\s*)?"
    r"(?:(?P<kind>fix|feat|docs|test)(?:\((?P<scope>[a-z]+)\))?!?[:：])?"
)


def _estimate(labels, kinds, areas, title):
    if len(kinds) != 1 or any(label.startswith(("points:", "estimate:")) for label in labels):
        return None, "review"
    kind = next(iter(kinds))
    if kind == "epic":
        return None, "split"
    if kind not in ("docs", "feature", "test", "bug") or not areas <= _AREAS:
        return None, "review"
    if any(
        term in title
        for term in (
            "双机",
            "两机",
            "多机",
            "跨设备",
            "跨平台",
            "多环境",
            "cross-platform",
            "cross-device",
        )
    ):
        return 8, "environments"
    if "needs:device" in labels:
        return None, "review"
    if len(areas) > 1:
        return 5, "integration"
    if not areas:
        return None, "review"
    if kind == "docs":
        return 1, "docs"
    return 3, "module"


def _planning(issue):
    labels = {label.casefold() for label in issue["labels"]}
    if labels & {"deferred", "superseded"}:
        return {"labels": [], "points": None, "basis": "inactive"}

    # Explicit categories are authoritative. Only suggest an unambiguous missing one.
    kinds = {label[5:] for label in labels if label.startswith("type:")}
    areas = {label[5:] for label in labels if label.startswith("area:")}
    title = issue["title"].casefold()
    tag, kind, scope = _TITLE.match(title).groups()
    proposed = []
    if not kinds:
        kinds = {_ALIASES[label] for label in labels & _ALIASES.keys()}
        if kind:
            kinds.add(_TYPES[kind])
        if len(kinds) == 1:
            proposed.append("type:" + next(iter(kinds)))
    if not areas:
        candidates = {tag, scope} & _AREAS
        if len(candidates) == 1:
            areas = candidates
            proposed.append("area:" + next(iter(areas)))

    if issue["points"] is not None:
        return {"labels": proposed, "points": None, "basis": "provided"}
    points, basis = _estimate(labels, kinds, areas, title)
    return {"labels": proposed, "points": points, "basis": basis}


def display_issues(issues):
    """Enrich copies after digest and receipt checks. Never persist these hints."""
    return [{**issue, "planning": _planning(issue)} for issue in issues]
