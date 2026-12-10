"""jobup.ch: same company and same JSON search as jobs.ch (mostly French-speaking Switzerland).

Read the same slow way as jobs.ch (Dawid's decision 2026-12-10). A job on both sites is shown once.
"""
from . import jobsch

NAME = "jobup"
BASE = "https://www.jobup.ch/api/v1/public"


def scan(ctx, full: bool):
    return jobsch.scan(ctx, full, NAME, BASE)


def check(ctx, job_id: str) -> bool | None:
    return jobsch.check(ctx, job_id, BASE)
