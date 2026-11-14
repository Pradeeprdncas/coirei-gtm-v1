"""Projects the GTM crawler's Business Intelligence Profile for our API.

The crawler already owns the canonical schema: every field in its
``/business-profile`` response carries its own ``key``, ``label``, ``status``,
``confidence``, ``access``, ``origin`` and ``sources`` (see
gtm_crawler/business_profile.py, which stamps ``status`` via
``onboarding.field_status``). So this module declares no field list and no
status vocabulary of its own — it walks whatever the payload contains and
passes it through.

That is deliberate: the previous approach guessed at key names in the main
app, which silently dropped any field the crawler named differently, and had
to be edited every time the crawler's schema grew. Reading the schema off the
payload means a new crawler field shows up here with no change on this side.
"""
from __future__ import annotations

from typing import Any

# The crawler's own section ordering is meaningful (identity first, then
# commercial, then evidence); keep whatever order it sends.
FIELD_PASSTHROUGH = ('key', 'label', 'value', 'status', 'evidence_state', 'confidence',
                     'access', 'origin', 'extracted_at', 'verified_by', 'answer_status',
                     'item_key', 'reasoning', 'details', 'evidence_value')


def _sources(raw: Any) -> list[dict]:
    """Citations trimmed to what a UI needs to render a source link."""
    out = []
    for source in raw or []:
        if not isinstance(source, dict):
            continue
        url = source.get('url')
        if not isinstance(url, str) or not url:
            continue
        out.append({'url': url[:2048], 'quote': (source.get('quote') or '')[:2000],
                    'origin': source.get('origin') or '', 'retrieved_at': source.get('retrieved_at')})
    return out


def _field(raw: dict) -> dict:
    """One field, keeping every attribute the crawler attached to it."""
    out = {name: raw[name] for name in FIELD_PASSTHROUGH if name in raw}
    out['sources'] = _sources(raw.get('sources'))
    out['source_count'] = len(out['sources'])
    return out


def profile_sections(report: dict | None) -> list[dict]:
    """Every section of the profile, each with its fields or items.

    Mirrors the crawler's own structure so the UI can render the full profile
    (the same content its PDF export shows) rather than the handful of fields
    the main app happens to store."""
    sections = []
    for raw in (report or {}).get('sections') or []:
        if not isinstance(raw, dict):
            continue
        section = {'key': raw.get('key') or '', 'title': raw.get('title') or '',
                   'fields': [], 'items': []}
        for field in raw.get('fields') or []:
            if isinstance(field, dict) and field.get('key'):
                section['fields'].append(_field(field))
        for item in raw.get('items') or []:
            if isinstance(item, dict):
                section['items'].append(_field(item) if item.get('key') else item)
        sections.append(section)
    return sections


def field_index(report: dict | None) -> dict[str, dict]:
    """``{crawler field key: field}`` across every section, for direct lookup.

    Product-catalogue entries repeat the same ``key`` per item, so those are
    addressed as ``key:item_key`` to stay unique."""
    index: dict[str, dict] = {}
    for section in profile_sections(report):
        for field in section['fields']:
            index.setdefault(field['key'], field)
        for item in section['items']:
            if not isinstance(item, dict) or not item.get('key'):
                continue
            item_key = item.get('item_key')
            index.setdefault(f"{item['key']}:{item_key}" if item_key else item['key'], item)
    return index


def value_of(index: dict[str, dict], *keys: str):
    """First non-empty value among the given crawler field keys."""
    for key in keys:
        field = index.get(key)
        if field and field.get('value') not in (None, '', [], {}):
            return field['value']
    return None


def profile_summary(report: dict | None) -> dict:
    """Counts per status, the way the crawler's own export headlines them
    ("Inferred 27  Extracted 22  Ask company 16 ...")."""
    counts: dict[str, int] = {}
    total = 0
    for section in profile_sections(report):
        for field in section['fields'] + [i for i in section['items'] if isinstance(i, dict)]:
            status = field.get('status')
            if not status:
                continue
            counts[status] = counts.get(status, 0) + 1
            total += 1
    return {'total_fields': total, 'by_status': counts,
            'generated_at': (report or {}).get('generated_at'),
            'domain': (report or {}).get('domain')}
