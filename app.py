"""The service n8n calls, and the page where a person checks what the rules weren't sure about."""
import csv, hashlib, io, os, threading, time
from pathlib import Path
from urllib.parse import quote

from fastapi import FastAPI, File, Form, HTTPException, Request, Response, UploadFile
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.trustedhost import TrustedHostMiddleware
from pydantic import BaseModel

import checks, reader
from store import Store

HERE = Path(__file__).parent
MAX_FILE = 15 * 1024 * 1024
store = Store(os.environ.get("DB", HERE / "data/office.db"))
if (HERE / "suppliers.csv").exists():
    store.load_suppliers(HERE / "suppliers.csv")
reading_now = ""  # what the page shows while a document is being read
one_at_a_time = threading.Lock()  # a laptop runs one AI reading at a time; the rest queue
app = FastAPI(title="Office task automator", docs_url=None, redoc_url=None, openapi_url=None)
# a web page can't reach this by pointing its own address at this computer
app.add_middleware(TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1", "host.docker.internal"])
app.mount("/static", StaticFiles(directory=HERE / "static"))


@app.middleware("http")
async def own_page_only(request: Request, call_next):
    """Another website open in the same browser must not be able to approve invoices here."""
    origin = request.headers.get("origin")
    if origin and origin.split("://")[-1] != request.headers.get("host"):
        return Response("Not allowed from another site.", 403)
    return await call_next(request)


def found(doc):
    d = store.get(doc)
    if not d:
        raise HTTPException(404, "There's no document with that number.")
    return d


@app.post("/read")
def read(file: UploadFile = File(), sender: str = Form(""), subject: str = Form(""), message_key: str = Form("")):
    """Reads one file and says "ready" or "waiting". Nothing is saved to the books here."""
    data = file.file.read(MAX_FILE + 1)
    if len(data) > MAX_FILE:
        raise HTTPException(413, "That file is over 15 MB.")
    if message_key:  # the file counts too: a sender can reuse a message ID
        message_key = f"{message_key[:500]}/{hashlib.sha256(data).hexdigest()}"
    base = dict(sender=sender[:300], subject=subject[:300], filename=Path(file.filename or "file").name[:200], file=data,
                mime=kind_of(data), message_key=message_key or None)
    with one_at_a_time:
        if message_key and (old := store.by_message(message_key)):
            return old  # n8n tried again: same email, same answer
        global reading_now
        reading_now = base["subject"] or base["filename"]
        try:
            return read_new(data, sender, base)
        finally:
            reading_now = ""


def read_new(data, sender, base):
    try:
        start = time.time()
        got = reader.read(data)
        took = time.time() - start
    except reader.BadFile as e:
        n = store.add("waiting", **base, reasons=[("file", str(e))])
        store.log(n, "Rules", "Sent to a person: the file couldn't be opened")
        return store.get(n)
    except reader.ReadError as e:
        raise HTTPException(503, str(e))  # a tool is down: n8n waits and tries again
    why = checks.check(got, store.known, lambda f: not sender or store.trusted(f, sender))
    if not sender:
        why.append(("supplier", "It was added by hand, not by email."))
    if not any("already saved" in w[1] for w in why) and (again := store.repeat(None, data, got["fields"])):
        why.append(("copy", again))
    for f in ("total", "subtotal", "tax", "discount", "currency"):
        got["fields"][f] = got["fields"][f].upper()  # the AI sometimes writes "aed"
    words = got.get("words", [])
    where = reader.marks(got["fields"], words)
    if any(w[0] == "trick" for w in why):
        where["trick"] = reader.mark_lines(checks.TALKS_TO_AI, words)
    n = store.add("waiting" if why else "ready", **base, fields=got["fields"], reasons=why, text=got["text"],
                  seconds=round(took, 1), marks=where)
    store.log(n, "AI", f"Read the document in {took:.0f} seconds")
    store.log(n, "Rules", f"Sent to a person: {len(why)} thing{'s' * (len(why) != 1)} to check" if why else "Every check passed")
    return store.get(n)


def kind_of(data: bytes) -> str:
    """Decided from the file itself, never from what the sender called it."""
    for start, mime in ((b"%PDF-", "application/pdf"), (b"\x89PNG", "image/png"), (b"\xff\xd8", "image/jpeg")):
        if data.startswith(start):
            return mime
    return "image/webp" if data[:4] == b"RIFF" and data[8:12] == b"WEBP" else "application/octet-stream"


class Note(BaseModel):
    sender: str = ""
    subject: str = ""
    message_key: str = ""
    reason: str = "The email has no file attached."


@app.post("/ask")
def ask(note: Note):
    """n8n sends emails here that it couldn't process, so nothing gets lost."""
    if note.message_key and (old := store.by_message(note.message_key)):
        return old
    n = store.add("waiting", sender=note.sender[:300], subject=note.subject[:300], message_key=note.message_key or None,
                  reasons=[("file", note.reason[:300])])
    store.log(n, "Rules", "Sent to a person: " + note.reason[:200])
    return store.get(n)


@app.post("/documents/{doc}/save")
def auto_save(doc: int):
    """Only for documents that passed every check. n8n can't push through one that needs a person."""
    with one_at_a_time:
        d = found(doc)
        if d["status"] == "ready":
            # two copies can arrive together, and the other one may have been saved since this was read
            if again := store.repeat(doc, store.file(doc)["file"], d["fields"]):
                store.hold(doc, ["copy", again])
            elif not store.save(doc, "Rules", d["fields"], "Saved without asking"):
                store.hold(doc, ["invoice_number", "This invoice was already saved."])
    return store.get(doc)


class Decision(BaseModel):
    fields: dict[str, str] = {}
    reason: str = ""


@app.post("/documents/{doc}/approve")
def approve(doc: int, decision: Decision):
    d = found(doc)
    if d["status"] not in ("waiting", "ready"):
        raise HTTPException(409, "This one was already decided.")
    new = {**dict.fromkeys(["kind", *reader.FIELDS], ""), **d["fields"]}
    changed = []
    for k, v in decision.fields.items():
        if k in reader.FIELDS and v.strip() != new[k]:
            changed.append(f"{k.replace('_', ' ')} from “{new[k] or 'empty'}” to “{v.strip()[:200] or 'empty'}”")
            new[k] = v.strip()[:200]
    if not new["seller"] or checks.money(new["total"]) is None:
        raise HTTPException(422, "Fill in the seller and the total before saving.")
    if new["date"] and checks.parse_date(new["date"])[0] is None:
        raise HTTPException(422, "I can't read that date. Try it like 28 Dec 2026.")
    if store.known(new["seller"], new["invoice_number"]) and new["invoice_number"]:
        raise HTTPException(409, "This invoice number is already saved for this seller.")
    if not store.save(doc, "Person", new, "Approved" + (", changed " + ", ".join(changed) if changed else " with no changes")):
        raise HTTPException(409, "This one was already decided.")
    return store.get(doc)


@app.post("/documents/{doc}/reject")
def reject(doc: int, decision: Decision):
    found(doc)
    if not store.reject(doc, "Person", decision.reason[:300]):
        raise HTTPException(409, "This one was already decided.")
    return store.get(doc)


@app.post("/documents/{doc}/reopen")
def reopen(doc: int):
    found(doc)
    if not store.reopen(doc):
        raise HTTPException(409, "This one is already waiting for a check.")
    return store.get(doc)


@app.get("/now")
def now():
    return {"reading": reading_now}


@app.get("/documents")
def documents():
    return store.all()


@app.get("/documents/{doc}")
def document(doc: int):
    return found(doc)


@app.get("/documents/{doc}/file")
def original(doc: int):
    r = store.file(doc)
    if not r or not r["file"]:
        raise HTTPException(404, "There's no file.")
    # always a download: a stranger's file is never opened as part of this site
    return Response(r["file"], media_type="application/octet-stream", headers={
        "Content-Disposition": f"attachment; filename*=UTF-8''{quote(r['filename'])}", "X-Content-Type-Options": "nosniff"})


@app.get("/documents/{doc}/page.jpg")
def picture(doc: int):
    r = store.file(doc)
    try:
        image, _ = reader.open_page(r["file"] if r else b"")
    except reader.ReadError as e:
        raise HTTPException(404, str(e))
    image.thumbnail((1800, 1800))
    out = io.BytesIO()
    image.save(out, "JPEG", quality=88)
    return Response(out.getvalue(), media_type="image/jpeg", headers={"Cache-Control": "private, max-age=3600"})


@app.get("/export.csv")
def export():
    """The saved ones as a sheet. Amounts and dates are cleaned up so they sort and add."""
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(["Seller", "Invoice number", "Date", "Currency", "Total", "Saved by", "From", "File"])
    for d in store.all():
        if d["status"] == "saved":
            f = d["fields"]
            day = checks.parse_date(f["date"])[0]
            w.writerow([plain(x) for x in (f["seller"], f["invoice_number"], day or f["date"], checks.currency(f["currency"]))]
                       + [checks.money(f["total"]), d["saved_by"], plain(d["sender"]), plain(d["filename"])])
    return StreamingResponse(iter(["\ufeff" + out.getvalue()]), media_type="text/csv",
                             headers={"Content-Disposition": "attachment; filename=invoices.csv"})


def plain(x) -> str:
    """Stops a spreadsheet running text from a stranger's invoice as a formula."""
    s = str(x)
    return "'" + s if s[:1] in "=+-@\t\r" else s


@app.get("/")
def page():
    return FileResponse(HERE / "static/index.html")


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="127.0.0.1", port=4860)
