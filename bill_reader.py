"""Read a building bill (PDF, photo or e-mail text) and guess its details for a person to check.

Text comes from the PDF itself when it has a text layer (most e-mailed bills), otherwise from free text
recognition (Tesseract) on the page images or photo. Nothing read here is trusted on its own: every bill
lands as "to check" and a person confirms or corrects the guesses before it counts.

Tesseract is a free program installed on the server (scripts/windows/install-text-recognition.bat on the
PC). Without it, PDFs that carry text still read fine; scans and photos get a note asking for the details
to be typed in.
"""
import os
import re
import shutil
import subprocess
import tempfile
from datetime import date, datetime

from money import money_round

MAX_PAGES = 4


# ── finding Tesseract ─────────────────────────────────────────────────────────

def tesseract_cmd():
    """Path of the tesseract program, or None. Server-side only (never a value typed in the app)."""
    candidates = [os.environ.get("TESSERACT_CMD"), shutil.which("tesseract")]
    for base in (os.environ.get("ProgramFiles"), os.environ.get("ProgramFiles(x86)"),
                 os.path.join(os.environ.get("LOCALAPPDATA", ""), "Programs") if os.environ.get("LOCALAPPDATA") else None,
                 r"C:\Program Files", r"C:\Program Files (x86)"):
        if base:
            candidates.append(os.path.join(base, "Tesseract-OCR", "tesseract.exe"))
    for c in candidates:
        if c and os.path.isfile(c):
            return c
    return None


MAX_PIXELS = 30_000_000                          # a page photo is ~12 MP; anything far bigger is refused, not decoded
MAX_PDF_PAGE_INCHES = 40                         # a real bill page is letter/legal size


def _ocr_image(img):
    """Text from a PIL image with Tesseract, or None when Tesseract isn't installed."""
    cmd = tesseract_cmd()
    if not cmd:
        return None
    from PIL import Image, ImageOps
    if img.width * img.height > MAX_PIXELS:
        return ""
    img = ImageOps.exif_transpose(img).convert("L")
    if img.width < 1600 and img.height < 6000:   # phone photos of a page read better a bit larger
        scale = 1600 / img.width
        img = img.resize((int(img.width * scale), int(img.height * scale)), Image.LANCZOS)
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, "page.png")
        img.save(path)
        try:
            r = subprocess.run([cmd, path, "stdout", "-l", "eng", "--psm", "3"], capture_output=True, timeout=90,
                               creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except (subprocess.TimeoutExpired, OSError):
            return ""
        return r.stdout.decode("utf-8", "replace")


def extract_text(data, ext):
    """(text, note). note explains anything a person should know (e.g. text recognition missing)."""
    if ext == ".pdf":
        try:
            import pypdfium2 as pdfium
        except ImportError:
            return "", "The server can't open PDFs yet (run the update so pypdfium2 is installed)."
        try:
            pdf = pdfium.PdfDocument(data)
        except Exception:
            return "", "That PDF couldn't be opened (it may be damaged or password protected)."
        if len(pdf) > 50:
            return "", "That PDF has too many pages for a bill. Send just the bill."
        pages = [pdf[i] for i in range(min(len(pdf), MAX_PAGES))]
        text = "\n".join(p.get_textpage().get_text_range() for p in pages)
        if len(re.findall(r"[A-Za-z0-9]", text)) >= 60:
            return text, None
        if not tesseract_cmd():
            return text, "This PDF is a scan and text recognition isn't installed on the server, so please type the details in."
        parts = []
        for p in pages:
            w, h = p.get_size()                                      # points (1/72 inch)
            if w <= 0 or h <= 0 or max(w, h) > MAX_PDF_PAGE_INCHES * 72:
                parts.append("")                                     # not a bill-sized page: not rendered
                continue
            scale = min(300 / 72, (MAX_PIXELS / (w * h)) ** 0.5)
            parts.append(_ocr_image(p.render(scale=scale).to_pil()) or "")
        return "\n".join(parts), None
    # a photo or image
    from io import BytesIO
    from PIL import Image
    try:
        img = Image.open(BytesIO(data))
        if img.width * img.height > MAX_PIXELS:                    # checked from the header, before decoding
            return "", "That picture is too large to read. Send a normal photo or a PDF."
        img.load()
    except Exception:
        return "", "That picture couldn't be opened."
    text = _ocr_image(img)
    if text is None:
        return "", "Text recognition isn't installed on the server, so please type the details in."
    return text, None


# ── guessing the details ──────────────────────────────────────────────────────

VENDORS = [
    # name shown, words that identify it, category
    ("Con Edison", r"con\s*edison|consolidated edison", "electric"),
    ("PSEG", r"\bpse&?g\b|public service electric", "electric"),
    ("National Grid", r"national\s*grid", "gas"),
    ("Orange & Rockland", r"orange\s*(&|and)\s*rockland", "electric"),
    ("JCP&L", r"jcp&l|jersey central power", "electric"),
    ("PECO", r"\bpeco\b", "electric"),
    ("PPL Electric", r"\bppl\s+electric", "electric"),
    ("Duke Energy", r"duke\s*energy", "electric"),
    ("Dominion Energy", r"dominion\s*energy", "electric"),
    ("Georgia Power", r"georgia\s*power", "electric"),
    ("Florida Power & Light", r"florida\s*power\s*(&|and)\s*light|\bfpl\b", "electric"),
    ("ComEd", r"\bcomed\b|commonwealth\s*edison", "electric"),
    ("PG&E", r"pg&e|pacific\s*gas", "electric"),
    ("SCE", r"southern\s*california\s*edison", "electric"),
    ("SDG&E", r"sdg&e|san\s*diego\s*gas", "electric"),
    ("Xcel Energy", r"xcel\s*energy", "electric"),
    ("Eversource", r"eversource", "electric"),
    ("DTE Energy", r"\bdte\b", "electric"),
    ("Consumers Energy", r"consumers\s*energy", "gas"),
    ("Ameren", r"\bameren\b", "electric"),
    ("Entergy", r"\bentergy\b", "electric"),
    ("AEP", r"american\s*electric\s*power|\baep\b", "electric"),
    ("FirstEnergy", r"first\s*energy", "electric"),
    ("Spire", r"\bspire\b", "gas"),
    ("Piedmont Natural Gas", r"piedmont\s*natural\s*gas", "gas"),
    ("Washington Gas", r"washington\s*gas", "gas"),
    ("Atmos Energy", r"atmos\s*energy", "gas"),
    ("NJ Natural Gas", r"new\s*jersey\s*natural\s*gas|\bnjng\b", "gas"),
    ("Elizabethtown Gas", r"elizabethtown\s*gas", "gas"),
    ("American Water", r"american\s*water", "water"),
    ("NYC Water Board", r"nyc\s*water|new\s*york\s*city\s*water|water\s*board", "water"),
    ("Suez / Veolia Water", r"\bsuez\b|veolia", "water"),
    ("Aqua", r"\baqua\s*(america|pennsylvania|new jersey|ohio)?\b", "water"),
    ("Waste Management", r"waste\s*management|\bwm\.com\b", "trash"),
    ("Republic Services", r"republic\s*services", "trash"),
    ("Spectrum", r"\bspectrum\b|charter\s*communications", "internet"),
    ("Optimum", r"\boptimum\b|altice", "internet"),
    ("Xfinity", r"xfinity|comcast", "internet"),
    ("Verizon", r"\bverizon\b|\bfios\b", "internet"),
    ("AT&T", r"\bat&t\b", "internet"),
]
CATEGORIES = ["electric", "gas", "water", "sewer", "trash", "internet", "oil", "other"]

_MONTHS = {m: i for i, m in enumerate(["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1)}
_MON = r"(?:jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*\.?"
DATE_RE = (r"(?:\d{1,2}[/\-.]\d{1,2}[/\-.]\d{2,4}"            # 01/15/2027, 1-15-27
           r"|\d{4}-\d{2}-\d{2}"                              # 2027-01-15
           rf"|{_MON}\s+\d{{1,2}}(?:st|nd|rd|th)?,?\s+\d{{4}}"  # January 15, 2027
           rf"|\d{{1,2}}\s+{_MON},?\s+\d{{4}})")              # 15 January 2027
AMOUNT_RE = r"\(?-?\$?\s*\d{1,3}(?:[,\s]\d{3})*(?:\.\d{2})\)?|\(?-?\$\s*\d+\)?"


def parse_date(s):
    s = (s or "").strip().lower().replace(",", " ")
    s = re.sub(r"(\d)(st|nd|rd|th)\b", r"\1", s)
    m = re.fullmatch(r"(\d{4})-(\d{2})-(\d{2})", s)
    if m:
        y, mo, d = map(int, m.groups())
    else:
        m = re.fullmatch(r"(\d{1,2})[/\-.](\d{1,2})[/\-.](\d{2,4})", s)
        if m:
            mo, d, y = map(int, m.groups())
            if y < 100:
                y += 2000
        else:
            parts = s.replace(".", " ").split()
            try:
                if parts[0][:3] in _MONTHS:
                    mo, d, y = _MONTHS[parts[0][:3]], int(parts[1]), int(parts[2])
                else:
                    d, mo, y = int(parts[0]), _MONTHS[parts[1][:3]], int(parts[2])
            except (IndexError, KeyError, ValueError):
                return None
    try:
        out = date(y, mo, d)
    except ValueError:
        return None
    return out if 2000 <= out.year <= 2100 else None


def parse_amount(s):
    s = (s or "").strip()
    neg = s.startswith("(") or s.startswith("-")
    digits = re.sub(r"[^\d.]", "", s)
    if not digits or digits.count(".") > 1:
        return None
    try:
        v = money_round(digits)
    except ValueError:
        return None
    return -v if neg else v


def _clean(text):
    text = text.replace("\r", "\n").replace("\u00a0", " ").replace("\u2013", "-").replace("\u2014", "-")
    text = re.sub(r"[ \t]+", " ", text)
    # common OCR slips inside money: "S123.45" for "$123.45", "$1 ,234.56"
    text = re.sub(r"(?<![A-Za-z])S(?=\s?\d{1,3}(?:,\d{3})*\.\d{2}\b)", "$", text)
    text = re.sub(r"(\d) ,(\d{3})", r"\1,\2", text)
    return text


def _after(label_re, value_re, text, span=90):
    """First value matching value_re within `span` characters after a label (same line first, then the next)."""
    for m in re.finditer(label_re, text, re.I):
        tail = text[m.end():m.end() + span]
        v = re.search(value_re, tail, re.I)
        if v:
            return v.group(0), m.start()
    return None, None


AMOUNT_LABELS = [  # strongest first
    r"total\s+amount\s+due", r"amount\s+due\s+(?:by|on|before)?", r"total\s+due", r"please\s+pay(?:\s+this\s+amount)?",
    r"amount\s+to\s+pay", r"pay\s+this\s+amount", r"balance\s+due", r"amount\s+due", r"total\s+balance",
    r"new\s+balance", r"total\s+current\s+charges", r"current\s+charges", r"total\s+charges",
]
DUE_LABELS = [r"payment\s+due\s+date", r"due\s+date", r"payment\s+due", r"pay\s+by", r"due\s+by", r"due\s+on",
              r"amount\s+due\s+by", r"please\s+pay\s+by", r"\bpay\b[^\n]{0,30}?\bby\b", r"due"]
ACCOUNT_LABELS = [r"account\s+(?:number|no\.?|#)", r"acct\.?\s*(?:number|no\.?|#)", r"customer\s+(?:number|no\.?|#)",
                  r"account\s+id", r"service\s+account", r"account:"]


def _account(text):
    for lab in ACCOUNT_LABELS:
        for m in re.finditer(lab, text, re.I):
            tail = text[m.end():m.end() + 60]
            v = re.search(r"[:#]?\s*([A-Z0-9][A-Z0-9\- ]{3,28}[A-Z0-9])", tail, re.I)
            if v:
                cand = re.split(r"\s{2,}|\n", v.group(1))[0].strip()
                cand = re.sub(r"\s+(?:date|bill|page|service|due|amount|statement|for|name|period).*$", "", cand, flags=re.I)
                if sum(ch.isdigit() for ch in cand) >= 4:
                    return cand.upper()
    return None


def _usage(text):
    unit_re = r"(kwh|therms?|ccf|hcf|gallons?|gals?|cubic\s+feet|cu\.?\s*ft|mcf)"
    best = None
    for m in re.finditer(rf"(\d{{1,3}}(?:,\d{{3}})+|\d+(?:\.\d+)?)\s*{unit_re}\b", text, re.I):
        try:
            n = float(m.group(1).replace(",", ""))
        except ValueError:
            continue
        unit = m.group(2).lower()
        unit = {"therm": "therms", "gallon": "gal", "gallons": "gal", "gals": "gal", "cubic feet": "cu ft",
                "kwh": "kWh", "ccf": "CCF", "hcf": "HCF", "mcf": "MCF"}.get(unit, unit)
        unit = "cu ft" if unit.startswith("cu") else unit
        # prefer a figure next to "total", "usage" or "used"
        near = text[max(0, m.start() - 40):m.start()].lower()
        score = (2 if re.search(r"total|usage|used|consum", near) else 0) + (1 if n > 0 else 0)
        if not best or score > best[0] or (score == best[0] and n > best[1]):
            best = (score, n, unit)
    return (best[1], best[2]) if best else (None, None)


def parse_bill(text, sender=None, subject=None):
    """Guess vendor, account, amount, due date, period, usage and category from the bill's text."""
    raw = text or ""
    t = _clean(raw)
    low = t.lower()
    out = {"vendor": None, "account_number": None, "amount": None, "due_date": None, "bill_date": None,
           "period_start": None, "period_end": None, "usage": None, "usage_unit": None, "category": None}

    # vendor: a known utility in the text, the sender's name, else the first line that looks like a name
    head = (subject or "") + "\n" + (sender or "") + "\n" + t[:1500]
    for name, pattern, cat in VENDORS:
        if re.search(pattern, head, re.I):
            out["vendor"], out["category"] = name, cat
            break
    if not out["vendor"] and sender:
        disp = re.sub(r"<.*?>", "", sender).strip().strip('"')
        if disp and "@" not in disp:
            out["vendor"] = disp[:120]
        elif "@" in sender:
            dom = sender.split("@")[-1].strip(">").split(".")
            if len(dom) >= 2:
                out["vendor"] = dom[-2].capitalize()
    if not out["vendor"]:
        for line in t.split("\n")[:8]:
            line = line.strip()
            if 3 <= len(line) <= 60 and re.search(r"[A-Za-z]{3}", line) and not re.search(r"\d{3}", line):
                out["vendor"] = line[:120]
                break

    # amount due
    for lab in AMOUNT_LABELS:
        v, _ = _after(lab, AMOUNT_RE, t, span=70)
        if v:
            amt = parse_amount(v)
            if amt is not None and 0 <= amt < 1_000_000:
                out["amount"] = amt
                break
    if out["amount"] is None:                    # no label found: the largest dollar figure on the bill
        vals = [parse_amount(x) for x in re.findall(r"\$\s?\d{1,3}(?:,\d{3})*\.\d{2}", t)]
        vals = [x for x in vals if x is not None]
        if vals:
            out["amount"] = max(vals)

    # due date
    for lab in DUE_LABELS:
        v, _ = _after(lab, DATE_RE, t, span=60)
        if v and parse_date(v):
            out["due_date"] = parse_date(v)
            break

    # bill / statement date
    v, _ = _after(r"(?:bill|statement|invoice)\s+date|date\s+(?:of\s+)?(?:bill|statement|issued)|issue\s+date", DATE_RE, t, span=50)
    out["bill_date"] = parse_date(v) if v else None

    # service period: "Service period: 11/12/2026 - 12/11/2026", "from Nov 12, 2026 to Dec 11, 2026"
    m = re.search(rf"(?:service|billing|meter\s+reading|read)\s*(?:period|dates?|from)?[^\n$]{{0,25}}?({DATE_RE})\s*(?:-|to|through|thru)\s*({DATE_RE})", t, re.I)
    if not m:
        m = re.search(rf"({DATE_RE})\s*(?:-|to|through|thru)\s*({DATE_RE})", t, re.I)
    if m:
        a, b = parse_date(m.group(1)), parse_date(m.group(2))
        if a and b and a < b and (b - a).days <= 400:
            out["period_start"], out["period_end"] = a, b

    out["account_number"] = _account(t)
    out["usage"], out["usage_unit"] = _usage(t)

    if not out["category"]:
        unit = out["usage_unit"] or ""
        if unit == "kWh" or re.search(r"\belectric", low):
            out["category"] = "electric"
        elif unit in ("therms", "MCF") or re.search(r"\bnatural gas\b|\bgas service\b", low):
            out["category"] = "gas"
        elif unit in ("gal", "HCF", "cu ft") or re.search(r"\bwater\b", low):
            out["category"] = "water"
        elif re.search(r"\bsewer\b", low):
            out["category"] = "sewer"
        elif re.search(r"\b(trash|refuse|garbage|waste|sanitation|recycling)\b", low):
            out["category"] = "trash"
        elif re.search(r"\b(internet|broadband|cable|wifi|phone service)\b", low):
            out["category"] = "internet"
        elif re.search(r"\b(heating oil|fuel oil|oil delivery)\b", low):
            out["category"] = "oil"
    if out["usage_unit"] == "CCF" and out["category"] not in ("gas", "water"):
        out["category"] = out["category"] or "gas"

    out["found"] = [k for k in ("vendor", "account_number", "amount", "due_date") if out.get(k) is not None]
    return out


def jsonable(guess):
    return {k: (v.isoformat() if isinstance(v, (date, datetime)) else v) for k, v in guess.items()}
