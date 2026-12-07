"""SureOS MongoDB connector — read-only by construction, with a persistent context cache.

* The URI comes only from the environment (OWE_SUREOS_MONGO_URI). Never commit it.
* Only `find` and allow-listed `aggregate` stages are exposed. Writes are impossible through
  this module even if the database user has write rights. Use a read-only user anyway.
* `explore()` builds context once — collections, approximate counts, field shapes (key paths and
  BSON types only, never values) and status vocabularies — and caches it in
  .owe/context/sureos.json so agents reuse it without touching the database again.

    python3 -m owe.connectors.sureos_mongo explore      # on a VPN-connected machine
"""
from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

CACHE = Path(os.environ.get('OWE_CONTEXT_DIR', '.owe/context')) / 'sureos.json'
SAFE_STAGES = {'$match', '$project', '$group', '$sort', '$limit', '$count', '$sample', '$unwind', '$addFields', '$facet', '$bucket'}
STATUS_HINTS = ('status', 'state', 'stage', 'step', 'event', 'type', 'lob', 'channel')
PII_HINTS = ('name', 'phone', 'mobile', 'email', 'address', 'pan', 'aadhaar', 'dob', 'account', 'ifsc', 'vpa', 'token')
MAX_TIME_MS = 15000
TTL_HOURS = 24


class ReadOnlyViolation(PermissionError):
    pass


def _client():
    uri = os.environ.get('OWE_SUREOS_MONGO_URI')
    if not uri:
        raise RuntimeError('Set OWE_SUREOS_MONGO_URI in your local .env (read-only user recommended).')
    try:
        from pymongo import MongoClient, ReadPreference
    except ImportError as exc:
        raise RuntimeError('pip install pymongo to enable the SureOS connector') from exc
    client = MongoClient(uri, serverSelectionTimeoutMS=8000, appname='owe-readonly')
    db = client.get_default_database().with_options(read_preference=ReadPreference.SECONDARY_PREFERRED)
    return client, db


def check_pipeline(pipeline):
    for stage in pipeline:
        (op,) = stage.keys()
        if op not in SAFE_STAGES:
            raise ReadOnlyViolation(f'Stage {op} is not allowed (read-only connector)')
    return pipeline


def aggregate(collection, pipeline, limit=1000):
    _, db = _client()
    pipeline = check_pipeline(list(pipeline)) + [{'$limit': limit}]
    return list(db[collection].aggregate(pipeline, maxTimeMS=MAX_TIME_MS, allowDiskUse=False))


def find(collection, filter, projection, limit=100):
    if not projection:
        raise ReadOnlyViolation('A projection is required: never fetch whole documents')
    _, db = _client()
    return list(db[collection].find(filter, projection).limit(min(limit, 500)).max_time_ms(MAX_TIME_MS))


def _shape(doc, prefix='', out=None, depth=0):
    out = {} if out is None else out
    for k, v in doc.items():
        path = f'{prefix}{k}'
        out.setdefault(path, set()).add(type(v).__name__)
        if isinstance(v, dict) and depth < 3:
            _shape(v, path + '.', out, depth + 1)
    return out


def load_cache():
    return json.loads(CACHE.read_text()) if CACHE.exists() else None


def explore(sample=200, force=False):
    """Build or refresh the cached context. Reads key names/types and low-cardinality enums only."""
    cached = load_cache()
    if cached and not force and time.time() - cached['built_at'] < TTL_HOURS * 3600:
        return cached
    _, db = _client()
    ctx = dict(built_at=time.time(), database=db.name, collections={})
    for name in sorted(db.list_collection_names()):
        coll = db[name]
        shapes = {}
        for doc in coll.aggregate([{'$sample': {'size': sample}}], maxTimeMS=MAX_TIME_MS):
            for k, types in _shape(doc).items():
                shapes.setdefault(k, set()).update(types)
        enums = {}
        for field in [k for k in shapes if any(h in k.lower().split('.')[-1] for h in STATUS_HINTS)
                      and not any(p in k.lower() for p in PII_HINTS)][:12]:
            vals = list(coll.aggregate([{'$sample': {'size': 2000}}, {'$group': {'_id': f'${field}', 'n': {'$sum': 1}}},
                                        {'$sort': {'n': -1}}, {'$limit': 25}], maxTimeMS=MAX_TIME_MS))
            if 0 < len(vals) <= 25 and all(isinstance(v['_id'], (str, int, bool, type(None))) for v in vals):
                enums[field] = [dict(value=v['_id'], sample_share=v['n']) for v in vals]
        ctx['collections'][name] = dict(
            approx_count=coll.estimated_document_count(),
            fields={k: sorted(v) for k, v in sorted(shapes.items()) if not any(p in k.lower() for p in PII_HINTS)},
            pii_fields_hidden=sorted(k for k in shapes if any(p in k.lower() for p in PII_HINTS)),
            enums=enums,
            time_fields=[k for k, v in shapes.items() if 'datetime' in v],
        )
    CACHE.parent.mkdir(parents=True, exist_ok=True)
    CACHE.write_text(json.dumps(ctx, indent=1, default=str))
    return ctx


if __name__ == '__main__':
    if sys.argv[1:] == ['explore']:
        c = explore(force=True)
        print(f'Cached {len(c["collections"])} collections to {CACHE}')
    else:
        print(__doc__)
