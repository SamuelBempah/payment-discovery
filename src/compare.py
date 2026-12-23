"""What changed since TillScout last checked the same site: methods and providers gained or lost, channel, shop platform, policies."""


def _names(result, key, field):
    return {row[field] for row in result.get(key) or []}


def changes(previous, current):
    """previous and current are results of engine.investigate. Returns {"since", "items": [{"kind","text"}]} or None when there is nothing to compare."""
    if not previous:
        return None
    items = []
    for label, key, field in (("Payment method", "methods", "term"), ("Provider", "providers", "provider")):
        before, after = _names(previous, key, field), _names(current, key, field)
        items += [{"kind": "new", "text": f"{label} now found: {name}"} for name in sorted(after - before)]
        items += [{"kind": "gone", "text": f"{label} no longer found: {name}"} for name in sorted(before - after)]
    if previous.get("channel") != current.get("channel"):
        items.append({"kind": "changed", "text": f"Payment mode changed from {previous.get('channel')} to {current.get('channel')}"})
    old, new = (previous.get("commerce") or {}), (current.get("commerce") or {})
    if old.get("platform") != new.get("platform") and (old.get("platform") or new.get("platform")):
        items.append({"kind": "changed", "text": f"Shop platform changed from {old.get('platform') or 'none'} to {new.get('platform') or 'none'}"})
    old_more, new_more = old.get("more") or {}, new.get("more") or {}
    for label, key in (("Policy", "policies"), ("Trust badge", "badges"), ("App", "apps")):
        before, after = set(old_more.get(key) or []), set(new_more.get(key) or [])
        items += [{"kind": "new", "text": f"{label} now present: {x}"} for x in sorted(after - before)]
        items += [{"kind": "gone", "text": f"{label} no longer present: {x}"} for x in sorted(before - after)]
    if previous.get("status") != current.get("status"):
        items.append({"kind": "changed", "text": f"Site access changed from {previous.get('status')} to {current.get('status')}"})
    return {"since": previous.get("created", ""), "items": items}


def previous_run(domain, runs, get_run):
    """The most recent saved run for this domain (runs: storage.list_runs() newest first)."""
    for row in runs:
        if domain and domain in (row.get("website") or "").lower():
            return get_run(row["id"])
    return None
