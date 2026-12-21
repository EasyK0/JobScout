"""Short English summary of a job ad (often German) with a word list, no translation service.

Finds known task, requirement and condition words in the ad and lists them in English, so the
gist is clear without reading German. The full ad can still be opened translated (web.py link).
"""
from __future__ import annotations

import re

# (pattern in the ad, English). Patterns are lower-case regex; German and English ads both match.
TASKS = [
    (r"kommissionier|picking", "order picking"), (r"wareneingang|goods receipt|goods-in", "goods receiving"),
    (r"warenausgang|versand|shipping|dispatch", "shipping"), (r"verpack|packing", "packing"),
    (r"inventur|stocktak|inventory", "stocktaking"), (r"lagerbewirtschaftung|lagerverwaltung|lager\w*arbeit|warehouse", "warehouse work"),
    (r"stapler|gabelstapler|forklift", "forklift driving"), (r"disposition|disponent|dispatcher", "planning / dispatching"),
    (r"tourenplan|routenplan", "route planning"), (r"spedition|\bzoll|customs|freight", "freight / customs papers"),
    (r"auftragsabwicklung|auftragsbearbeitung|order processing", "order processing"),
    (r"bestellung|beschaffung|einkauf|purchas|procure", "ordering / purchasing"),
    (r"offerte|angebot\w* erstell|quotation", "writing quotes"), (r"fakturierung|(?<!ab)rechnung|invoic|billing", "invoicing"),
    (r"datenerfassung|daten erfassen|data entry|stammdaten|master data", "data entry"),
    (r"kundenberatung|kundendienst|kundenbetreuung|customer service|customer support", "customer service"),
    (r"telefon|phone|hotline", "phone calls"), (r"korrespondenz|correspondence", "letters / e-mails"),
    (r"ticket", "tickets"), (r"1st level|first level|1\. level|2nd level|second level|2\. level", "1st/2nd level support"),
    (r"installation|install|einrichten|setup|rollout", "installing / setting up"),
    (r"hardware|drucker|printer|laptop|notebook", "PCs, printers, hardware"),
    (r"windows|microsoft 365|m365|office 365|intune|active directory", "Windows / Microsoft 365"),
    (r"netzwerk|network", "networks"), (r"server|cloud|azure", "servers / cloud"),
    (r"programmier|softwareentwickl|software develop|\bcoding\b|\bpython\b|\bjava\b|\bc#|javascript", "programming"),
    (r"reparatur|repair|wartung|maintenance|unterhalt|service-?techniker", "repairs / maintenance"),
    (r"montage|assembly|monteur", "assembly"), (r"aussendienst|field service|beim kunden vor ort|on-site", "visiting customers on site"),
    (r"verkauf|sales|vertrieb", "sales"), (r"\bkasse\b|kassier|cashier", "till / cashier"), (r"reinigung|cleaning", "cleaning"),
    (r"produktion|production|maschinen|machine", "production / machines"), (r"administration|administrativ|büro|office work|backoffice|back office", "office admin"),
    (r"\bsap\b", "SAP"), (r"excel", "Excel"), (r"erp\b|abacus|navision|dynamics", "ERP software"),
]
NEEDS = [
    (r"führerschein|fahrausweis|driving licen[cs]e|kat\.? b\b", "driving licence"),
    (r"staplerausweis|staplerprüfung|forklift licen[cs]e|forklift certificate", "forklift licence"),
    (r"\befz\b|lehre\b|lehrabschluss|abgeschlossene (berufs)?(ausbildung|lehre)|apprenticeship|vocational", "finished apprenticeship (EFZ) or similar"),
    (r"\beba\b", "2-year apprenticeship (EBA)"), (r"studium|bachelor|master'?s degree|university degree|hochschul", "university degree"),
    (r"englisch|english", "English"), (r"französisch|french|français", "French"), (r"italienisch|italian", "Italian"),
    (r"arbeitsbewilligung|bewilligung [bc]\b|work permit|aufenthaltsbewilligung|eu/efta", "Swiss work permit"),
    (r"schweizer bürger|swiss citizen|schweizer nationalität", "Swiss citizen"),
    (r"körperlich|\bheben\b|physically|lifting", "physical work / lifting"),
    (r"itil", "ITIL"), (r"ccna|cisco", "Cisco / CCNA"), (r"mcsa|microsoft certified|azure fundamentals|az-\d+", "Microsoft certificate"),
]
WORK = [
    (r"schicht|shift", "shift work"), (r"nachtarbeit|nachtschicht|night", "night work"),
    (r"wochenende|samstag|weekend|saturday", "weekends"), (r"pikett|on-?call|bereitschaft", "on-call duty"),
    (r"temporär|temporary|befristet|fixed-term", "temporary"), (r"festanstellung|unbefristet|permanent", "permanent"),
    (r"teilzeit|part-?time", "part-time"), (r"homeoffice|home office|remote|hybrid", "home office possible"),
    (r"sofort|ab sofort|immediately|asap", "start right away"),
]
YEARS = re.compile(r"(\d{1,2})\s*\+?\s*(?:-\s*\d{1,2}\s*)?(?:jahre?n?|years?)\b[^.\n]{0,40}?(?:erfahrung|berufserfahrung|experience)")
COMPANY_AGE = re.compile(r"(seit|fast|über|mehr als|rund|since|over|almost|nearly|for)\s*$")   # "mit fast 80 Jahren Erfahrung"
CEFR = re.compile(r"\b(?:deutsch|german)\w*[^.\n]{0,40}?\b([abc][12])\b|\b([abc][12])\b[^.\n]{0,20}(?:deutsch|german)")


def _found(text: str, table) -> list[str]:
    out: list[str] = []
    for pat, label in table:
        if label not in out and re.search(pat, text):
            out.append(label)
    return out


def summarize(title: str, description: str, german_required: bool = False) -> dict[str, list[str]]:
    """{"Tasks": [...], "Must have": [...], "Work": [...]} in English; empty lists are left out."""
    text = f"{title or ''}\n{description or ''}".lower()
    needs = _found(text, NEEDS)
    if m := next((m for m in YEARS.finditer(text) if not COMPANY_AGE.search(text[max(0, m.start() - 15):m.start()])), None):
        needs.insert(0, f"{m.group(1)}+ years experience")
    if m := CEFR.search(text):
        needs.insert(0, f"German {(m.group(1) or m.group(2)).upper()}")
    elif german_required:
        needs.insert(0, "good German")
    work = _found(text, WORK)
    if "temporary" in work and "permanent" in work:
        work.remove("temporary")              # "Festanstellung nach Einsatz" and similar
    out = {"Tasks": _found(text, TASKS)[:8], "Must have": needs[:8], "Work": work}
    return {k: v for k, v in out.items() if v}
