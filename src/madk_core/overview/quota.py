DEFAULT_QUOTA_PAUSE_THRESHOLD = 15


def quota_pause_hint(quota, threshold=DEFAULT_QUOTA_PAUSE_THRESHOLD):
    """Return a pause hint when a known quota is at or below the threshold."""
    if quota == "unknown" or quota is None:
        return "额度未知 · 请人工核实"
    if isinstance(quota, (int, float)) and quota <= threshold:
        return f"额度不足（≤{threshold}%）· 建议暂停派单"
    return None
