"""JSON hooks shared by adapters."""


def unique_keys(pairs):
    """Reject duplicate decoded keys at every depth via json.loads(object_pairs_hook=...)."""
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("duplicate key")
    return result
