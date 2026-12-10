"""Current callback queue state derived from immutable events and later connected calls."""
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

BUSINESS_TIMEZONE = ZoneInfo('Asia/Kolkata')
CALLBACK_GRACE_MS = 24 * 60 * 60 * 1000


def epoch_ms(value):
    try:
        stamp = datetime.fromisoformat(str(value).replace('Z', '+00:00'))
        return int(stamp.replace(tzinfo=stamp.tzinfo or timezone.utc).timestamp() * 1000)
    except (ValueError, TypeError, OverflowError):
        return None


def business_day(ms):
    return datetime.fromtimestamp(ms / 1000, BUSINESS_TIMEZONE).date()


def active_callbacks(records, sessions, store, now_ms):
    latest, today_counts = {}, {}
    for record in records:
        if record.get('record_type') != 'CALLBACK_TASK':
            continue
        rid, created = record.get('retailer_id'), epoch_ms(record.get('timestamp'))
        if not rid or created is None or created > now_ms:
            continue
        if business_day(created) == business_day(now_ms):
            today_counts[rid] = today_counts.get(rid, 0) + 1
        if created >= (epoch_ms(latest.get(rid, {}).get('timestamp')) or 0):
            latest[rid] = record
    result = {}
    for rid, record in latest.items():
        created = epoch_ms(record['timestamp'])
        due = record.get('next_call_at_epoch_ms')
        if type(due) not in (int, float) or due <= 0 or store.is_do_not_call(rid):
            continue
        expires = record.get('expires_at_epoch_ms')
        if type(expires) not in (int, float) or expires <= due:
            expires = due + CALLBACK_GRACE_MS
        if now_ms >= expires or record.get('status', 'SCHEDULED') not in {'SCHEDULED', 'MAX_ATTEMPTS_ESCALATE_TSM'}:
            continue
        connected_later = any(s.retailer_id == rid and s.session_id != record.get('session_id')
            and (epoch_ms(s.created_at) or 0) >= created
            and (s.identity_verified or s.state in {'ORDER_CONFIRMED', 'CLOSED_NO_ORDER', 'ESCALATED'})
            for s in sessions)
        resolved_later = any(r.get('retailer_id') == rid and (epoch_ms(r.get('timestamp')) or 0) > created
            and r.get('record_type') in {'OMS_SALES_ORDER', 'DNC_PREFERENCE_UPDATE', 'CRM_ESCALATION_TICKET'} for r in records)
        if connected_later or resolved_later:
            continue
        result[rid] = {**record, 'created_at_epoch_ms': created, 'expires_at_epoch_ms': expires,
            'scheduled_for_iso': datetime.fromtimestamp(due / 1000, BUSINESS_TIMEZONE).isoformat(),
            'status': 'DUE' if now_ms >= due else 'SCHEDULED',
            'attempt_number': today_counts.get(rid, 0), 'attempt_day': str(business_day(now_ms)),
            'max_attempts_reached': today_counts.get(rid, 0) >= record.get('max_attempts', 3)}
    return result


def align_callback_clock(schedule, now_ms, simulated_hour):
    """Simulation controls calling-window policy; saved clock times use the real IST calendar."""
    import re
    from datetime import timedelta
    clock = re.search(r'(\d{2}):(\d{2})', schedule['scheduled_at_display'])
    result = dict(schedule)
    if clock:
        day_offset = (simulated_hour * 60 + schedule['delay_minutes']) // (24 * 60)
        now = datetime.fromtimestamp(now_ms / 1000, BUSINESS_TIMEZONE)
        target = (now + timedelta(days=day_offset)).replace(hour=int(clock[1]), minute=int(clock[2]), second=0, microsecond=0)
        if target <= now:
            target += timedelta(days=1)
        result['next_call_at_epoch_ms'] = int(target.timestamp() * 1000)
        result['delay_minutes'] = max(1, round((target.timestamp() * 1000 - now_ms) / 60000))
        result['scheduled_at_display'] = target.strftime('%d %b %Y, %H:%M IST')
    result['scheduled_for_iso'] = datetime.fromtimestamp(result['next_call_at_epoch_ms'] / 1000, BUSINESS_TIMEZONE).isoformat()
    return result
