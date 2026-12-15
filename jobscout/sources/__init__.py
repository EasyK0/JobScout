"""Job sources. Each module has NAME, scan(ctx, full) and check(ctx, job_id) -> bool | None.

scan yields lists of job dicts (key, title, company, place, lat, lon, url, posted, end_date,
description, workload, permanent, german_level_required). It sets ctx.complete = True when the
listing covered everything, so a job missing from it may be closed.
check returns True (open), False (closed) or None (unknown).
"""
from . import adzuna, careerjet, indeed, jobroom, jobsch, jobup, jooble, swissdevjobs, websearch

ALL = {m.NAME: m for m in (jobroom, jobsch, jobup, swissdevjobs, indeed, jooble, adzuna, careerjet, websearch)}
