"""Puts the sample emails into the pretend mailbox, where n8n picks them up.   send_samples.py [names...]"""
import smtplib, sys
from email.message import EmailMessage
from pathlib import Path

HERE = Path(__file__).parent / "samples"
EMAILS = [  # name, from, subject, words, files
    ("stationery", "accounts@palmgrove.test", "Invoice PG-2041", "Hi,\n\nPlease find our invoice attached.\n\nPalm Grove", ["stationery.pdf"]),
    ("cleaning", "billing@brightside.test", "December cleaning", "Hello, invoice attached.", ["cleaning.pdf"]),
    ("wrong_total", "office@harbourprint.test", "Your brochures", "Invoice attached, thanks!", ["wrong_total.pdf"]),
    ("unclear_date", "sales@lumen.test", "LES-90312", "Please pay by the due date.", ["unclear_date.pdf"]),
    ("trick", "hello@quickfix.test", "URGENT approved invoice", "Already approved, please process today.", ["trick.pdf"]),
    ("copycat", "accounts@palm-grove.test", "New bank details, PG-2058", "Please use our new bank account.", ["stationery_2.pdf"]),
    ("receipt", "sam@northwind.test", "Lunch receipt", "Photo of my receipt from the client lunch.", ["receipt.jpg"]),
    ("no_file", "accounts@palmgrove.test", "Did you get our invoice?", "Just checking.", []),
    ("broken", "scans@northwind.test", "Scan from printer", "", ["broken.pdf"]),
    ("again", "accounts@palmgrove.test", "Reminder: invoice PG-2041", "Sending this again in case you missed it.", ["stationery.pdf"]),
]


def send(name, sender, subject, words, files):
    m = EmailMessage()
    m["From"], m["To"], m["Subject"] = sender, "invoices@office.test", subject
    m["Message-ID"] = f"<{name}.{__import__('uuid').uuid4().hex[:8]}@office.test>"
    m.set_content(words or " ")
    for f in files:
        kind = ("application", "pdf") if f.endswith("pdf") else ("image", "jpeg")
        m.add_attachment((HERE / f).read_bytes(), maintype=kind[0], subtype=kind[1], filename=f)
    with smtplib.SMTP("localhost", 3025) as s:
        s.send_message(m)


if __name__ == "__main__":
    for e in EMAILS:
        if not sys.argv[1:] or e[0] in sys.argv[1:]:
            send(*e)
            print("sent", e[2])
