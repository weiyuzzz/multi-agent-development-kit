from madk_core.overview.quota import quota_pause_hint


def test_quota_pause_hint():
    assert "建议暂停派单" in quota_pause_hint(15)
    assert "建议暂停派单" in quota_pause_hint(0)
    assert quota_pause_hint(16) is None
    assert "人工核实" in quota_pause_hint("unknown")
