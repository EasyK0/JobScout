"""CV group matching and the German check, the same rules as cvbot_free.py (INFO/kariera/cv-zurych).

groups.json comes from cvbot: each group has title_keywords and desc_keywords.
A title keyword is worth 10 points, a description keyword 2, as in cvbot's classify().
"""
from __future__ import annotations

import json
import os
import re

FULL_SCORE = 30          # points that count as a 100% match (3 title keywords, or 1 + 10 description ones)
MISSING_SHOWN = 5


def load_groups(cv_dir: str) -> dict:
    path = os.path.join(cv_dir, "groups.json")
    if not os.path.exists(path):
        return {}
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    out = {}
    for g in data.get("groups", data if isinstance(data, list) else []):
        out[g["id"]] = {
            "id": g["id"],
            # English name: the CV headline up to the first "|" (name_pl is Polish).
            "name": (g.get("headline") or "").split("|")[0].strip() or g.get("name_pl") or g["id"],
            "title_keywords": [k.lower() for k in g.get("title_keywords", [])],
            "desc_keywords": [k.lower() for k in g.get("desc_keywords", [])],
            "pdf": _find_pdf(cv_dir, g["id"]),
        }
    return out


def _find_pdf(cv_dir: str, gid: str) -> str | None:
    for name in sorted(os.listdir(cv_dir)):
        if name.lower().endswith(f"_{gid}.pdf"):
            return name
    return None


def _has(keyword: str, text: str) -> bool:
    """Long keywords may sit inside German compounds (Lagerlogistik); short ones (zoll, erp, sap, crm)
    must be a whole word, so "Zollner" or "Schülerpraktikant" no longer count."""
    if len(keyword.strip()) > 5:
        return keyword in text
    return re.search(r"(?<![a-zäöüß])" + re.escape(keyword.strip()) + r"(?![a-zäöüß])", text) is not None


def score_groups(title: str, desc: str, groups: dict) -> dict:
    """{group_id: [percent, hits, missing]} for every group, cvbot's points turned into a percent."""
    t = f" {(title or '').lower()} "
    d = f" {(desc or '').lower()} "
    out = {}
    for gid, g in groups.items():
        th = [k for k in g["title_keywords"] if _has(k, t)]
        dh = [k.strip() for k in g["desc_keywords"] if _has(k, d)]
        pts = 10 * len(th) + 2 * len(dh)
        missing = [k.strip() for k in g["desc_keywords"] if not _has(k, d)][:MISSING_SHOWN]
        out[gid] = [min(100, round(pts * 100 / FULL_SCORE)), list(dict.fromkeys(th + dh)), missing]
    return out


def best(scores: dict) -> tuple[str | None, int]:
    if not scores:
        return None, 0
    gid = max(scores, key=lambda g: scores[g][0])
    return (gid, scores[gid][0]) if scores[gid][0] > 0 else (None, 0)


DE = r"(?:deutsch(?!land|schweiz|e post|e bahn)|german(?![- ]speaking (?:switzerland|part|region|team))(?!y))"
GERMAN_REQ = [
    r"(fliessend|fließend|sehr gut\w*|gut\w*|verhandlungssicher|stilsicher|ausgezeichnet\w*|perfekt\w*)[^.\n\r]{0,40}" + DE,
    DE + r"\w*[^.\n\r]{0,40}(c1|c2|b2|fliessend|fließend|muttersprache|verhandlungssicher|in wort und schrift|zwingend|voraussetzung)",
    DE + r"[^.\n\r]{0,40}(fluent|fluency|c1|c2|b2|native|required|mandatory|must|essential)",
    r"(fluent|fluency in|excellent|strong|very good|good|business|proficient|full professional|native)[^.\n\r]{0,30}" + DE,
    r"(swiss[- ]german|schweizerdeutsch|german[- ]speaking(?! (?:switzerland|part|region|team)))",
]
OPTIONAL = r"(plus|advantage|asset|nice to have|beneficial|desirable|preferred|ideally|von vorteil|wünschenswert|ein plus|erwünscht|idealerweise)"
# "no German required", "German is not a must", "keine Deutschkenntnisse"
NOT_ASKED = re.compile(r"\b(?:no|kein\w*)\s+(?:\w+\s+){0,2}" + DE + "|" + DE
                       + r"(?:(?!\b(?:and|but|und|aber)\b).){0,40}(?:\bnot|n['’]t|\bnicht)\s+(?:\w+\s+){0,2}"
                         r"(?:required|mandatory|necessary|needed|essential|must|zwingend|erforderlich|notwendig|nötig|voraussetzung)")
CLAUSE_END = re.compile(r"[.;,\n\r•*+]")
LANG_WORD = re.compile(DE + r"|swiss[- ]german|schweizerdeutsch")


def _clause(text: str, pos: int) -> str:
    """The bit of the sentence around pos, cut at . ; , line breaks and list bullets."""
    starts = [m.end() for m in CLAUSE_END.finditer(text, 0, pos)]
    end = CLAUSE_END.search(text, pos)
    return text[starts[-1] if starts else 0:end.start() if end else None].strip()


def german_check(desc: str) -> tuple[bool, str]:
    """True when the ad asks for good German. The "plus / von Vorteil" test looks only at the clause
    that names German, so "German C1, French is a plus" still counts and "German is a plus" does not."""
    text = (desc or "").lower()
    de = len(re.findall(r"\b(und|die|der|wir|sie|mit|für|ist|unsere?)\b", text))
    en = len(re.findall(r"\b(and|the|we|you|with|for|is|our)\b", text))
    for pat in GERMAN_REQ:
        for m in re.finditer(pat, text):
            word = LANG_WORD.search(text, m.start(), m.end())
            clause = _clause(text, word.start() if word else m.start())
            if not re.search(OPTIONAL, clause) and not NOT_ASKED.search(clause):
                return True, clause[:140]
    if de > en * 1.5 and de > 15:
        return True, "job ad written in German"
    return False, ""


ALWAYS_EXCLUDED = re.compile(r"praktik(?!er)|werkstudent|\bintern(ship)?\b|\b(ceo|cfo|cto|coo|chief)\b")


def title_passes(title: str, cfg: dict) -> bool:
    t = f" {(title or '').lower()} "
    if ALWAYS_EXCLUDED.search(t) or any(x.lower() in t for x in cfg.get("title_exclude_any", [])):
        return False
    must = cfg.get("title_must_match_any", [])
    return not must or any(x.lower() in t for x in must)


def evaluate(job: dict, groups: dict, german_level_required: bool = False) -> dict:
    """Fill best_group, best_score, scores and the German fields on a job dict."""
    scores = score_groups(job["title"], job.get("description", ""), groups)
    gid, pct = best(scores)
    req, note = german_check(job.get("description", ""))
    if german_level_required and not req:
        req, note = True, "German level asked in the ad's language requirements"
    job.update(best_group=gid, best_score=pct, scores=json.dumps(scores, ensure_ascii=False),
               german_required=int(req), german_note=note)
    return job
