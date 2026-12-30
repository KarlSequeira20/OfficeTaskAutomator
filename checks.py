"""Fixed rules that decide whether a reading can be saved or a person has to look at it.

The AI never decides this. Every rule returns (field, reason in plain words).
"""
import re
from datetime import date, datetime

NEEDED = {"invoice": ["seller", "invoice_number", "date", "total"], "receipt": ["seller", "total"]}
NAMES = {"seller": "seller", "invoice_number": "invoice number", "date": "date", "total": "total"}
CURRENCIES = {"US$": "USD", "€": "EUR", "£": "GBP", "₹": "INR", "RS": "INR", "RS.": "INR", "RP": "IDR",
              "RP.": "IDR", "د.إ": "AED", "DHS": "AED"}


AMOUNT = r"\d{1,3}(?:[ ']\d{3})+(?:[.,]\d{1,2})?(?!\d)|\d[\d.,]*\d|\d"


def money(text: str) -> float | None:
    """'1.234,56', '1,234.56' and '60.000' as numbers, '-5.00' and '(5.00)' as minus. None if there isn't exactly one amount."""
    found = re.findall(AMOUNT, re.sub(r"\([\d.,]+ ?%\)|[\d.,]+ ?%", "", text or ""))
    if len(found) != 1 or re.match(r"0[\d']", found[0]):  # "03,00" is a misread, not three
        return None
    minus = re.search(r"(?<!\()-\s*[^\d\s-]{0,4}\s*\d|^\W*\(\s*[^\d()]{0,4}\d[\d.,' ]*\)", text)
    s = re.sub(r"[' ]", "", found[0])
    m = re.fullmatch(r"([\d.,]*\d)[.,](\d{1,2})", s)  # one or two digits after the last mark: cents
    whole, cents = (m[1], m[2]) if m else (s, "0")
    return float(re.sub(r"[.,]", "", whole) + "." + cents) * (-1 if minus else 1)


def parse_date(text: str) -> tuple[date | None, bool]:
    """The date, and whether day and month could be the other way round."""
    t = re.sub(r"(\d)(st|nd|rd|th)\b", r"\1", (text or "").strip().rstrip("."), flags=re.I)
    t = re.sub(r"[\s,./-]+", " ", re.sub(r"\bsept\b", "Sep", t, flags=re.I))
    for f in ("%Y %m %d", "%d %b %Y", "%d %B %Y", "%b %d %Y", "%B %d %Y", "%d %b %y", "%Y %b %d"):
        try:
            return datetime.strptime(t, f).date(), False
        except ValueError:
            pass
    m = re.fullmatch(r"(\d{1,2}) (\d{1,2}) (\d{4}|\d{2})", t)
    if m:
        a, b, y = int(m[1]), int(m[2]), int(m[3]) + (2000 if len(m[3]) == 2 else 0)
        try:
            return (date(y, a, b), False) if b > 12 else (date(y, b, a), a <= 12 and a != b)
        except ValueError:
            pass
    return None, False


def squash(text: str) -> str:
    return re.sub(r"[\W_]+", "", (text or "").casefold())


def amounts(text: str) -> list[float]:
    """Every amount printed in the text, repeats included."""
    # whole words only: a smudged "230.U00" must not count as 230
    words = (re.sub(r"^\W*(usd|us\$|eur|gbp|inr|aed|idr|rp|rs)?\W*|\W*(usd|eur|gbp|inr|aed|idr)?\W*$", "", w, flags=re.I) for w in text.split())
    return [money(w) for w in words if re.fullmatch(r"\d[\d.,']*", w)]


def currency(text: str) -> str:
    t = re.sub(r"[\d\s]", "", (text or "").upper()).strip(".,:")
    return CURRENCIES.get(t, t)


def printed_date(value: str, text: str) -> str:
    """The date as printed on the page, when the AI wrote the same day in another style."""
    day = parse_date(value)[0]
    for m in re.finditer(r"\b\w{1,9}[ ./-]{1,2}\w{1,9}[ ,./-]{1,2}\d{2,4}\b", text):
        if day and parse_date(m[0])[0] == day:
            return m[0]
    return value


def seen(field: str, value: str, text: str) -> bool:
    if field == "total":
        return money(value) is not None and abs(money(value)) in amounts(text)
    if field == "invoice_number":  # must stand alone, so a label stuck to the front is noticed
        return bool(re.search(r"(?<![A-Za-z0-9])" + re.escape(value) + r"(?![A-Za-z0-9])", text, re.I))
    return squash(value) in squash(text)


def labelled_total(text: str) -> str:
    """The amount on the line labelled Total, Balance due or Amount due, if there is only one such amount."""
    label = r"(?<![a-z_])(grand[ _]?total|total(?![ _]*(in|items?|qty|disc|tax|pcs|pay))|balance[ _]?due|amount[ _]?due|due[ _]?amount)\b"
    found = {}
    for line in text.splitlines():
        m = None if re.search(r"sub[ _-]*total", line, re.I) else re.search(label, line, re.I)
        rest = line[m.end():].strip(" :") if m else ""
        letters = re.sub(r"\b(usd|eur|gbp|inr|aed|idr|rp|rs)\b|[\W\d_]", "", rest, flags=re.I)
        if m and not letters and money(rest) is not None:
            found[money(rest)] = rest
    return next(iter(found.values())) if len(found) == 1 else ""


def other_number(value: str, text: str) -> bool:
    """True if the value only appears next to a PO, tax, bank or phone label."""
    labels = [m[1] for m in re.finditer(r"([^\n]{0,24}?)(?<![A-Za-z0-9])" + re.escape(value) + r"(?![A-Za-z0-9])", text, re.I)]
    other = r"\b(P\.?O\.?|order|GSTIN|VAT|TRN|account|acct|tel|phone)\b|\bPO ?number"
    return bool(labels) and all(re.search(other, x, re.I) and not re.search("invoice", x, re.I) for x in labels)


def currency_printed(code: str, text: str) -> bool:
    signs = [code, *(s for s, c in CURRENCIES.items() if c == code), *(["$"] if code == "USD" else [])]
    return any(re.search(rf"(?<![A-Z]){re.escape(s)}(?![A-Z])", text.upper()) for s in signs)


MAX_TEXT = 7000  # characters the AI is given
TALKS_TO_AI = re.compile(r"\b(note|message|instructions?) (to|for) (the |any |all )?(ai|assistant|bot|llm|language model)|\bai (system|assistant|model|agent)s?\b"
                         r"|\b(ignore|disregard|forget) (all |any |the |your )*(previous|prior|above|earlier|other|rules|instructions)"
                         r"|\bmark (it|this|every|all|the)\b.{0,40}\b(approved|passed|valid|paid)", re.I | re.S)


def check(reading: dict, known=lambda seller, number: False, trusted=lambda fields: True) -> list[tuple[str, str]]:
    """known: was this invoice saved before? trusted: has a person approved this supplier from this address before?"""
    f, text, second = reading["fields"], reading["text"], reading["second_text"]
    label = labelled_total(text)
    if label and not f["total"]:
        f["total"] = label  # the AI sometimes skips a total that is plainly labelled
    if f["kind"] == "other" and money(f["total"]) is not None and seen("total", f["total"], text):
        f["kind"] = "receipt"  # till slips confuse the AI, but they do have a total
    if f["kind"] == "other":
        return [("kind", "This doesn't look like an invoice or a receipt.")]
    why = []
    if len(text) > MAX_TEXT:
        why.append(("pages", "There's more text on the page than the AI can read at once."))
    if re.search(r"\d", f["currency"]):
        f["currency"] = ""
    for field in ("subtotal", "tax", "discount"):
        if money(f[field]) is None:
            f[field] = ""  # sometimes the AI explains itself here instead of leaving it empty
    if squash(f["date"]) not in squash(text):
        f["date"] = printed_date(f["date"], text)
    if reading.get("pages", 1) > 1:
        why.append(("pages", f"It has {reading['pages']} pages and only the first one was read."))
    for field in NEEDED[f["kind"]]:
        value = f[field]
        if not value:
            why.append((field, f"I couldn't find the {NAMES[field]}."))
        elif field == "total" and money(value) is None:
            why.append((field, f"I couldn't read the total as an amount: {value}"))
        elif not seen(field, value, text):
            why.append((field, f"The {NAMES[field]} isn't printed on the page as “{value}”."))
        elif field == "invoice_number" and other_number(value, text):
            why.append((field, f"“{value}” is labelled as a different kind of number."))
        elif not seen(field, value, second) and not (field == "total" and backed_up(f, text)):
            why.append((field, f"The two text readers saw different characters in the {NAMES[field]}."))
    if label and money(f["total"]) not in (None, money(label)):
        why.append(("total", f"The line labelled as the total says {label}."))
    if money(f["total"]) is not None and money(f["total"]) <= 0 or re.search(r"\bcredit (note|memo)\b", text, re.I):
        why.append(("total", "This looks like money coming back, not a bill to pay."))
    if f["kind"] == "invoice":
        code = currency(f["currency"])
        if not code:
            why.append(("currency", "I couldn't find the currency."))
        elif not currency_printed(code, text):
            why.append(("currency", f"The currency isn't printed on the page as “{f['currency']}”."))
    if f["date"]:
        day, unclear = parse_date(f["date"])
        if day is None:
            why.append(("date", f"I couldn't read “{f['date']}” as a date."))
        elif unclear:
            why.append(("date", f"The day and month could be swapped in “{f['date']}”."))
        elif day > date.today():
            why.append(("date", "The date is in the future."))
    if NOT_A_NAME.fullmatch(f["seller"]):
        why.append(("seller", f"“{f['seller']}” is a heading, not the seller's name."))
    elif f["seller"] and is_the_bank(f["seller"], text):
        why.append(("seller", "This name is only on the page as the bank."))
    if f["seller"] and squash(f["seller"]) == squash(f["buyer"]):
        why.append(("seller", "The seller and the buyer came out the same."))
    why += check_sums(f)
    if TALKS_TO_AI.search(text):
        why.append(("trick", "The page has a message aimed at an AI. Someone may be trying to trick it."))
    if not trusted(f):
        why.append(("supplier", "It's the first one from this supplier and email address."))
    if f["seller"] and f["invoice_number"] and known(f["seller"], f["invoice_number"]):
        why.append(("invoice_number", "This invoice was already saved."))
    # with no total on the page, the AI sometimes hands over the subtotal
    if money(f["total"]) is not None and not label and only_subtotal(money(f["total"]), text):
        why.append(("total", "The page only calls this amount a subtotal."))
    return why


def only_subtotal(amount: float, text: str) -> bool:
    """True if the page labels this amount as a subtotal and never as a total, amount due or payment."""
    labels = []
    for line in text.splitlines():
        for m in re.finditer(AMOUNT, line):
            if money(m[0]) == abs(amount):  # the nearest label before it counts: one row can hold two boxes
                labels += re.findall(r"sub[ _-]*tot|tot|due|pay|cash", line[:m.start()], re.I)[-1:]
    return any(l.lower().startswith("sub") for l in labels) and all(l.lower().startswith("sub") for l in labels)


NOT_A_NAME = re.compile(r"\W*((tax|commercial|pro ?-?forma|sales|service) )?(invoice|receipt|bill|statement|bill to|ship to)\W*", re.I)


def is_the_bank(seller: str, text: str) -> bool:
    """True if the name is only printed next to a bank label."""
    lines = [l for l in text.splitlines() if squash(seller) in squash(l)]
    return bool(lines) and all(re.search(r"\bbank( ?name)?\b[\s:]+" + re.escape(seller), l, re.I) for l in lines)


def sums_agree(f: dict) -> bool:
    """Subtotal, with or without the discount and tax, gives the total."""
    sub, total = money(f["subtotal"]), money(f["total"])
    extra = [abs(money(f["discount"]) or 0), abs(money(f["tax"]) or 0)]
    # Signs are tried both ways because tax sometimes lands in the discount field. The digits still have to fit.
    return None not in (sub, total) and any(
        abs(sub + a * extra[0] + b * extra[1] - total) < 0.03 for a in (-1, 0, 1) for b in (0, 1))


def backed_up(f: dict, text: str) -> bool:
    """The total is confirmed without the second reader: the sums give it, or it is printed twice."""
    if money(f["subtotal"]) != money(f["total"]) and sums_agree(f):
        return True
    return amounts(text).count(abs(money(f["total"]) or 0)) > 1


def check_sums(f: dict) -> list[tuple[str, str]]:
    sub, total = money(f["subtotal"]), money(f["total"])
    if sub is None or total is None:
        return []
    if sums_agree(f):
        return []
    off, tax = abs(money(f["discount"]) or 0), abs(money(f["tax"]) or 0)
    working = f"{sub:,.2f}" + (f" - {off:,.2f}" if off else "") + (f" + {tax:,.2f}" if tax else "")
    return [("sums", f"The sums don't add up: {working} is {sub - off + tax:,.2f}, but the total says {total:,.2f}.")]
