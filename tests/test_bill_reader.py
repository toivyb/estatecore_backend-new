"""Guessing a bill's details from its text, and reading PDFs/photos."""
from datetime import date

import pytest

from bill_reader import extract_text, parse_bill, tesseract_cmd

CONED = """
conEdison
Your electric bill
Account number: 12-3456-7890-0001-2      Bill date: December 2, 2026
Service address: 12 MAIN ST, BROOKLYN NY
Billing period: Nov 1, 2026 to Dec 1, 2026 (30 days)
Total electricity use 1,284 kWh
Total current charges $398.21
Previous balance $0.00
Total amount due $398.21
Payment due by: 12/23/2026
"""

WATER = """
CITY OF SPRINGFIELD WATER & SEWER
STATEMENT DATE 01/05/2027     ACCOUNT NO. 004417-22
SERVICE FROM 10/01/2026 TO 12/31/2026
METER READING   PREVIOUS 8812  PRESENT 9046   USAGE 234 HCF
WATER CHARGES      $1,101.40
SEWER CHARGES      $  812.60
AMOUNT DUE         $1,914.00
DUE DATE           02/04/2027
"""

OCR_NOISY = """
NATIONAL GRID
Acct # 55021-88310
Please pay S2 ,145.67 by Jan 20, 2027
Gas used this period 1,450 therms
"""

EBILL_EMAIL = """Your Spectrum Business bill is ready.
Amount due: $189.98
Due date: 1/12/27
Account ending in 4410
"""


def test_coned_style_bill():
    g = parse_bill(CONED)
    assert g["vendor"] == "Con Edison" and g["category"] == "electric"
    assert g["amount"] == 398.21
    assert g["due_date"] == date(2026, 12, 23)
    assert g["bill_date"] == date(2026, 12, 2)
    assert g["account_number"] == "12-3456-7890-0001-2"
    assert (g["period_start"], g["period_end"]) == (date(2026, 11, 1), date(2026, 12, 1))
    assert (g["usage"], g["usage_unit"]) == (1284.0, "kWh")


def test_city_water_bill():
    g = parse_bill(WATER)
    assert g["amount"] == 1914.00
    assert g["due_date"] == date(2027, 2, 4)
    assert g["account_number"] == "004417-22"
    assert g["category"] == "water"
    assert (g["usage"], g["usage_unit"]) == (234.0, "HCF")
    assert (g["period_start"], g["period_end"]) == (date(2026, 10, 1), date(2026, 12, 31))


def test_text_recognition_slips_are_fixed():
    g = parse_bill(OCR_NOISY)
    assert g["vendor"] == "National Grid" and g["category"] == "gas"
    assert g["amount"] == 2145.67
    assert g["due_date"] == date(2027, 1, 20)
    assert g["account_number"] == "55021-88310"
    assert (g["usage"], g["usage_unit"]) == (1450.0, "therms")


def test_email_bill_with_no_attachment():
    g = parse_bill(EBILL_EMAIL, sender='"Spectrum Business" <billing@spectrum.com>', subject="Your bill is ready")
    assert g["vendor"] == "Spectrum" and g["category"] == "internet"
    assert g["amount"] == 189.98
    assert g["due_date"] == date(2027, 1, 12)


def test_nothing_found_is_honest():
    g = parse_bill("hello there")
    assert g["amount"] is None and g["due_date"] is None and g["found"] in ([], ["vendor"])


def _pdf_bytes(text):
    from fpdf import FPDF
    pdf = FPDF()
    pdf.add_page()
    pdf.set_font("Helvetica", size=12)
    for line in text.strip().split("\n"):
        pdf.cell(0, 8, line, new_x="LMARGIN", new_y="NEXT")
    return bytes(pdf.output())


def test_pdf_with_text_layer_reads_without_recognition():
    text, note = extract_text(_pdf_bytes(CONED), ".pdf")
    assert note is None
    assert parse_bill(text)["amount"] == 398.21


@pytest.mark.skipif(not tesseract_cmd(), reason="Tesseract not installed here")
def test_photo_is_read_with_text_recognition():
    from io import BytesIO
    from PIL import Image, ImageDraw, ImageFont
    img = Image.new("RGB", (1700, 900), "white")
    d = ImageDraw.Draw(img)
    try:
        font = ImageFont.truetype("DejaVuSans.ttf", 34)
    except OSError:
        font = ImageFont.load_default()
    y = 40
    for line in WATER.strip().split("\n"):
        d.text((40, y), line, fill="black", font=font)
        y += 50
    buf = BytesIO()
    img.save(buf, "PNG")
    text, note = extract_text(buf.getvalue(), ".png")
    assert note is None
    g = parse_bill(text)
    assert g["amount"] == 1914.00
    assert g["due_date"] == date(2027, 2, 4)


def test_photo_without_recognition_says_so(monkeypatch):
    import bill_reader
    monkeypatch.setattr(bill_reader, "tesseract_cmd", lambda: None)
    from io import BytesIO
    from PIL import Image
    buf = BytesIO()
    Image.new("RGB", (100, 100), "white").save(buf, "PNG")
    text, note = extract_text(buf.getvalue(), ".png")
    assert text == "" and "type the details" in note
