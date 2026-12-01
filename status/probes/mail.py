#!/usr/bin/env python
"""Probe: what is new in Gmail since the previous check.

Works over IMAP, reads headers only and marks nothing as read (BODY.PEEK).
Keys live in `~/claude-home/.env.gmail`:
    GMAIL_USER=your-address@gmail.com
    GMAIL_APP_PASSWORD=xxxxxxxxxxxxxxxx   # an app password, not the account password

State (the last seen UID) is `status/state/mail.json`, so "new" means "was not there
at the previous check" rather than "unread".
"""
import email, imaplib, json, os, re, sys
from datetime import datetime, timedelta
from email.header import decode_header, make_header
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from noosconf import atomic_write_text, conf, path

HOME = path("paths.home")
STATE = HOME / "status" / "state" / "mail.json"
ENV = HOME / ".env.gmail"
RULES = HOME / "status" / "mail-rules.json"
LOOKBACK_DAYS = conf("probes.mail.lookback_days", 2)  # window used when no state yet
# The keys config.json actually commits (t1288): the code used to read probes.mail.batch —
# a key that existed nowhere — and hardcode the host and port, so tuning the committed
# max_messages / imap_host / imap_port silently changed nothing.
BATCH = conf("probes.mail.max_messages", 60)          # headers fetched per run
TIMEOUT = conf("probes.mail.timeout", 25)             # seconds, applies to the whole session
HOST = conf("probes.mail.imap_host", "imap.gmail.com")
PORT = conf("probes.mail.imap_port", 993)

DEFAULT_RULES = {
    "шум": ["newsletters-noreply@linkedin.com", "udemymail.com", "aliexpress.com",
            "alibaba.com", "chess.com", "noreply@youtube.com", "facebookmail.com",
            "info@meetup.com", "news@", "newsletter@", "digest@", "promo"],
    "важливе": ["security", "безпека", "рахунок", "invoice", "payment", "платіж",
                "квиток", "ticket", "школа", "school", "банк", "bank", "податк",
                "термін", "deadline", "verification", "код підтвердження"],
}


def env():
    cfg = {}
    if ENV.exists():
        for line in ENV.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                cfg[k.strip()] = v.strip().strip('"').strip("'")
    return cfg


def hdr(raw):
    try:
        return str(make_header(decode_header(raw or "")))
    except Exception:
        return raw or ""


def out(**kw):
    kw.setdefault("id", "mail")
    kw.setdefault("ttl", 600)
    print(json.dumps(kw, ensure_ascii=False))
    sys.exit(0)


def pick_batch(uids, cap=60):
    """Oldest `cap` UIDs plus the last_uid to persist. Fetching the newest ones while
    advancing last_uid past everything silently lost any overflow forever (t1045); taking the
    oldest and persisting only their max leaves the rest above last_uid for the next run."""
    chunk = uids[:cap]
    last = max(int(u) for u in chunk) if chunk else 0
    return chunk, last, len(uids) - len(chunk)


def load_state():
    """State, tolerant of corruption (t1226): a torn or hand-mangled mail.json reads as a
    fresh install — LOOKBACK_DAYS caps the backlog — instead of killing the probe on
    every run with a traceback run.sh discards. Same contract as youtube (t1044) and
    watch (t1046)."""
    try:
        state = json.loads(STATE.read_text()) if STATE.exists() else {}
        return state, int(state.get("last_uid", 0))
    except (ValueError, OSError):
        return {}, 0


def main():
    cfg = env()
    user, pw = cfg.get("GMAIL_USER"), cfg.get("GMAIL_APP_PASSWORD")
    if not user or not pw:
        out(ok=False, severity="warn", ttl=3600,
            text="Пошта: немає ключів. Поклади GMAIL_USER і GMAIL_APP_PASSWORD "
                 "у ~/claude-home/.env.gmail (пароль застосунку Google)")

    rules = DEFAULT_RULES
    if RULES.exists():
        try:
            rules = {**DEFAULT_RULES, **json.loads(RULES.read_text(encoding="utf-8"))}
        except Exception:
            pass

    state, last_uid = load_state()

    try:
        M = imaplib.IMAP4_SSL(HOST, PORT, timeout=TIMEOUT)
        M.login(user, pw)
        M.select("INBOX", readonly=True)

        # A UID only means anything within one UIDVALIDITY epoch (RFC 3501). After a
        # Gmail re-index the UIDs restart low, "UID {n}:*" matches only the mailbox max,
        # the > last_uid filter drops it, and the probe said «нічого нового» forever
        # (t1269). A changed epoch resets the cursor; LOOKBACK_DAYS caps the backlog.
        try:
            v = M.response("UIDVALIDITY")[1]
            validity = int(v[0]) if v and v[0] is not None else None
        except (TypeError, ValueError, IndexError):
            validity = None
        try:
            stored_validity = int(state.get("uidvalidity") or 0)
        except (TypeError, ValueError):
            stored_validity = 0
        if validity and stored_validity and validity != stored_validity:
            last_uid = 0

        if last_uid:
            typ, data = M.uid("search", None, f"UID {last_uid + 1}:*")
        else:
            since = (datetime.now() - timedelta(days=LOOKBACK_DAYS)).strftime("%d-%b-%Y")
            typ, data = M.uid("search", None, f"(SINCE {since})")
        uids = [u for u in (data[0].split() if data and data[0] else [])
                if int(u) > last_uid]

        batch, new_last, remaining = pick_batch(uids, BATCH)
        items = []
        failed = []
        for uid in batch:
            typ, d = M.uid("fetch", uid,
                           "(BODY.PEEK[HEADER.FIELDS (FROM SUBJECT DATE)])")
            if typ != "OK":
                # a tagged NO is the server declining this fetch, not the mail vanishing:
                # advancing the cursor past it loses the message forever (t1295)
                failed.append(int(uid))
                continue
            if not d or not isinstance(d[0], tuple):
                continue    # expunged since the search — gone for good, safe to pass over
            msg = email.message_from_bytes(d[0][1])
            frm, subj = hdr(msg.get("From")), hdr(msg.get("Subject"))
            addr = (re.search(r"[\w.+-]+@[\w.-]+", frm) or [""])[0] if "@" in frm else ""
            blob = f"{frm} {subj}".lower()
            noise = any(s.lower() in blob for s in rules["шум"])
            important = any(s.lower() in blob for s in rules["важливе"])
            items.append({"uid": int(uid), "from": frm[:80], "addr": addr,
                          "subject": subj[:120],
                          "kind": "важливе" if important else ("шум" if noise else "звичайне")})
        M.logout()

        if failed:
            # everything above the first failure resurfaces next run; a message read twice
            # beats one never reported (t1295). The search already filtered to > last_uid,
            # so the cap never moves the cursor backwards.
            new_last = max(last_uid, min(failed) - 1)

        if batch:
            STATE.parent.mkdir(parents=True, exist_ok=True)
            atomic_write_text(STATE, json.dumps(
                {"last_uid": new_last,
                 "uidvalidity": validity or stored_validity or None,
                 "checked": datetime.now().isoformat(timespec="seconds")},
                ensure_ascii=False, indent=1))

        imp = [i for i in items if i["kind"] == "важливе"]
        ord_ = [i for i in items if i["kind"] == "звичайне"]
        noise_n = len(items) - len(imp) - len(ord_)

        if not items:
            if failed:
                out(ok=False, severity="warn",
                    text=f"Пошта: сервер не віддав {len(failed)} нових листів — "
                         f"спробую наступного разу")
            out(ok=True, severity="quiet", value={"total": 0},
                text="Пошта: нічого нового")

        lines = [f"Пошта: {len(items)} нових — важливих {len(imp)}, "
                 f"звичайних {len(ord_)}, шуму {noise_n}"
                 + (f" (і ще {remaining} — наступного разу)" if remaining else "")]
        for i in (imp + ord_)[:6]:
            who = i["addr"] or i["from"]
            lines.append(f"  • {who}: {i['subject']}")
        if len(imp) + len(ord_) > 6:
            lines.append(f"  … і ще {len(imp) + len(ord_) - 6}")

        out(ok=True, severity="warn" if imp else "info",
            value={"total": len(items), "important": len(imp),
                   "ordinary": len(ord_), "noise": noise_n, "items": items[:20]},
            text="\n".join(lines))

    except imaplib.IMAP4.error as e:
        out(ok=False, severity="warn", ttl=1800,
            text=f"Пошта: IMAP відмовив ({e}). Перевір пароль застосунку й що IMAP увімкнений")
    except Exception as e:
        out(ok=False, severity="warn", text=f"Пошта недоступна: {e}")


if __name__ == "__main__":
    main()
