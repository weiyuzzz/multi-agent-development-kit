"""Deterministic offline walkthrough."""

from . import Broker, Denied, Installation, MockIssuer


def main():
    now = 0
    grant = Installation(
        7, 10, frozenset({20, 30}), frozenset({"metadata:read", "contents:write", "issues:write"})
    )
    issuer = MockIssuer(grant)
    broker = Broker(issuer, clock=lambda: now)
    print(broker.project.call("put_contents", 10))
    print(broker.business.call("post_comment", 20))
    now = 3600
    print(broker.business.call("get_branch", 30))
    for label, client, operation, repo in [
        ("mixed client", broker.project, "post_comment", 10),
        ("wrong repository", broker.business, "get_issue", 10),
        ("revoked", broker.project, "get_contents", 10),
    ]:
        if label == "revoked":
            issuer.revoke()
        try:
            client.call(operation, repo)
        except Denied:
            print(label, "denied")
        else:
            raise RuntimeError("unexpected authorization")


if __name__ == "__main__":
    main()
