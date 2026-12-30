"""One SQLite file: the documents, and a log of everything that happened to them."""
import csv, json, re, sqlite3, time
from pathlib import Path

import checks

SCHEMA = """
create table if not exists documents (
  id integer primary key, created real, status text, sender text, subject text, filename text, file blob, mime text,
  fields text, reasons text, text text, message_key text unique, seconds real, key text, marks text default '{}');
create unique index if not exists saved_once on documents(key) where status = 'saved' and key is not null;
create table if not exists suppliers (seller text, sender text, listed integer default 0, primary key (seller, sender));
create table if not exists log (id integer primary key, at real, document integer, who text, what text);
"""


class Store:
    def __init__(self, path):
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.path = str(path)
        with self.db() as db:
            db.executescript(SCHEMA)

    def load_suppliers(self, path):
        """A list of suppliers a person already trusts: seller,email. An empty seller means staff who send receipts."""
        with open(path, newline="") as f, self.db() as db:
            db.executemany("insert or replace into suppliers values(?,?,1)",
                           [(checks.squash(r["seller"]), address(r["email"])) for r in csv.DictReader(f)])

    def trusted(self, fields, sender) -> bool:
        seller = checks.squash(fields["seller"]) if fields["kind"] == "invoice" else ""
        with self.db() as db:
            return bool(db.execute("select 1 from suppliers where seller=? and sender=?", (seller, address(sender))).fetchone())

    def db(self):
        db = sqlite3.connect(self.path, timeout=10)
        db.row_factory = sqlite3.Row
        return db

    def add(self, status, *, sender="", subject="", filename="", file=b"", mime="", fields=None, reasons=(), text="",
            message_key=None, seconds=0.0, marks=None) -> int:
        with self.db() as db:
            n = db.execute("insert into documents(created,status,sender,subject,filename,file,mime,fields,reasons,text,"
                           "message_key,seconds,marks) values(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                           (time.time(), status, sender, subject, filename, file, mime, json.dumps(fields or {}),
                            json.dumps(list(reasons)), text, message_key, seconds, json.dumps(marks or {}))).lastrowid
            self._log(db, n, "System", "Email received" if sender else "File received")
            return n

    @staticmethod
    def _log(db, doc, who, what):
        db.execute("insert into log(at,document,who,what) values(?,?,?,?)", (time.time(), doc, who, what))

    def log(self, doc, who, what):
        with self.db() as db:
            self._log(db, doc, who, what)

    def by_message(self, key):
        with self.db() as db:
            r = db.execute("select id from documents where message_key=?", (key,)).fetchone()
        return self.get(r["id"]) if r else None

    def get(self, doc):
        with self.db() as db:
            r = db.execute("select * from documents where id=?", (doc,)).fetchone()
            if not r:
                return None
            log = db.execute("select at,who,what from log where document=? order by id", (doc,)).fetchall()
        return self._out(r) | {"text": r["text"], "marks": json.loads(r["marks"]), "log": [dict(x) for x in log]}

    @staticmethod
    def _out(r):
        f = json.loads(r["fields"])
        day = checks.parse_date(f.get("date", ""))[0]
        return {k: r[k] for k in ("id", "created", "status", "sender", "subject", "filename", "mime", "seconds")} | {
            "fields": f, "reasons": json.loads(r["reasons"]), "summary": summary(f), "amount": checks.money(f.get("total", "")),
            "currency": checks.currency(f.get("currency", "")), "day": day and day.isoformat()}

    def file(self, doc):
        with self.db() as db:
            return db.execute("select file,mime,filename from documents where id=?", (doc,)).fetchone()

    def all(self):
        with self.db() as db:
            return [self._out(r) | {"saved_by": r["saved_by"]} for r in db.execute("select id,created,status,sender,subject,filename,mime,seconds,fields,reasons,"
                "(select who from log where document=documents.id and (what like 'Approved%' or what like 'Saved%') order by log.id desc limit 1) saved_by "
                "from documents order by documents.id desc")]

    def known(self, seller, number):
        with self.db() as db:
            return bool(db.execute("select 1 from documents where status='saved' and key=?", (key(seller, number),)).fetchone())

    def repeat(self, doc, data, fields) -> str:
        """Why this looks like something already saved, for documents whose number can't tell."""
        with self.db() as db:
            if data and db.execute("select 1 from documents where status='saved' and id is not ? and file=?", (doc, data)).fetchone():
                return "This exact file was already saved."
        if fields.get("invoice_number") or not fields.get("date"):
            return ""
        same = lambda f: (checks.squash(f.get("seller")), checks.money(f.get("total", "")), checks.parse_date(f.get("date", ""))[0])
        return next(("One with the same seller, date and total was already saved." for d in self.all()
                     if d["status"] == "saved" and d["id"] != doc and same(d["fields"]) == same(fields)), "")

    def save(self, doc, who, fields, note) -> bool:
        """Moves a waiting document to saved. False if it was already decided or is a duplicate."""
        k = key(fields.get("seller"), fields.get("invoice_number"))
        try:
            with self.db() as db:
                n = db.execute("update documents set status='saved',fields=?,key=? where id=? and status in ('ready','waiting')",
                               (json.dumps(fields), k, doc)).rowcount
                if n:
                    self._log(db, doc, who, note)
                    if who == "Person":  # from now on this supplier is known
                        sender = db.execute("select sender from documents where id=?", (doc,)).fetchone()["sender"]
                        seller = "" if fields.get("kind") == "receipt" else checks.squash(fields["seller"])
                        if sender:
                            db.execute("insert or ignore into suppliers values(?,?,0)", (seller, address(sender)))
                return bool(n)
        except sqlite3.IntegrityError:
            return False

    def hold(self, doc, reason):
        with self.db() as db:
            if db.execute("update documents set status='waiting',reasons=? where id=? and status='ready'",
                          (json.dumps([reason]), doc)).rowcount:
                self._log(db, doc, "Rules", "Sent to a person: " + reason[1])

    def reopen(self, doc) -> bool:
        """Undo. The supplier stops being trusted too, unless another approved document vouches for them."""
        with self.db() as db:
            r = db.execute("select * from documents where id=? and status in ('saved','rejected')", (doc,)).fetchone()
            if not r:
                return False
            fields = json.loads(r["fields"])
            db.execute("update documents set status='waiting',key=null where id=?", (doc,))
            self._log(db, doc, "Person", "Moved back to check")
            approved = "select d.sender,d.fields from documents d where d.status='saved' and exists " \
                       "(select 1 from log l where l.document=d.id and l.who='Person' and l.what like 'Approved%')"
            who = lambda sender, f: ("" if f.get("kind") == "receipt" else checks.squash(f.get("seller")), address(sender))
            mine = who(r["sender"], fields)
            if r["status"] == "saved" and mine not in [who(x["sender"], json.loads(x["fields"])) for x in db.execute(approved)]:
                db.execute("delete from suppliers where seller=? and sender=? and listed=0", mine)
            return True

    def reject(self, doc, who, reason) -> bool:
        with self.db() as db:
            n = db.execute("update documents set status='rejected' where id=? and status in ('ready','waiting')", (doc,)).rowcount
            if n:
                self._log(db, doc, who, "Rejected" + (f": {reason}" if reason else ""))
            return bool(n)


def address(sender: str) -> str:
    """'Sam <sam@x.test>' and 'sam@x.test' are the same sender."""
    m = re.search(r"<([^<>]+)>\s*$", sender or "")
    return (m[1] if m else sender or "").strip().lower()


def summary(fields: dict) -> str:
    total = checks.money(fields.get("total", ""))
    parts = [fields.get("kind") or "document", fields.get("invoice_number"), "from " + fields["seller"] if fields.get("seller") else ""]
    if total is not None:
        parts.append(f"for {checks.currency(fields.get('currency', ''))} {total:,.2f}".replace("  ", " "))
    return " ".join(p for p in parts if p)


def key(seller, number):
    return f"{checks.squash(seller)}|{checks.squash(number)}" if seller and number else None
