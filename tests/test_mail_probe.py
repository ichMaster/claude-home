"""t1045 — the mail probe must not hang without a timeout and must not skip mail past the
per-run batch cap: the un-fetched remainder has to surface on the next run."""
import importlib
import sys
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "status" / "probes"))

mail = importlib.import_module("mail")


def test_pick_batch_overflow_resurfaces_next_run():
    """TC1: oldest first; last_uid covers only the fetched batch, so `> last_uid` finds the
    remainder next run instead of skipping it forever."""
    uids = [str(u).encode() for u in range(1, 101)]
    batch, last, remaining = mail.pick_batch(uids, cap=60)
    assert batch == uids[:60]
    assert last == 60
    assert remaining == 40
    assert [u for u in uids if int(u) > last] == uids[60:]


def test_pick_batch_small():
    """TC3: under the cap everything is fetched and nothing is left over."""
    uids = [b"7", b"9"]
    batch, last, remaining = mail.pick_batch(uids, cap=60)
    assert batch == uids and last == 9 and remaining == 0


def test_imap_opened_with_timeout(monkeypatch, tmp_path):
    """TC2: a blackholed connection must fail within a deadline, not hang the caller."""
    captured = {}

    class FakeIMAP:
        def __init__(self, host, port, **kw):
            captured.update(kw)
            raise mail.imaplib.IMAP4.error("stop here")

    monkeypatch.setattr(mail.imaplib, "IMAP4_SSL", FakeIMAP)
    monkeypatch.setattr(mail, "env", lambda: {"GMAIL_USER": "u", "GMAIL_APP_PASSWORD": "p"})
    monkeypatch.setattr(mail, "STATE", tmp_path / "mail.json")
    with pytest.raises(SystemExit):
        mail.main()
    assert captured.get("timeout"), "IMAP4_SSL opened without a timeout"


# --- t1226: corrupt state reads as a fresh install, never a dead probe ------------------

def _fresh_install_imap(monkeypatch, tmp_path, state_text):
    """Run main() with a state file holding `state_text`; capture that the probe got as
    far as opening IMAP (i.e. past the state read) instead of dying on it."""
    reached = {}

    class FakeIMAP:
        def __init__(self, host, port, **kw):
            reached["imap"] = True
            raise mail.imaplib.IMAP4.error("stop here")

    state = tmp_path / "mail.json"
    state.write_text(state_text)
    monkeypatch.setattr(mail.imaplib, "IMAP4_SSL", FakeIMAP)
    monkeypatch.setattr(mail, "env", lambda: {"GMAIL_USER": "u", "GMAIL_APP_PASSWORD": "p"})
    monkeypatch.setattr(mail, "STATE", state)
    with pytest.raises(SystemExit):
        mail.main()
    return reached


def test_garbage_state_file_does_not_kill_the_probe(monkeypatch, tmp_path):
    """t1226 TC1: a torn mail.json must read as a fresh install, not JSONDecodeError."""
    reached = _fresh_install_imap(monkeypatch, tmp_path, "{broken")
    assert reached.get("imap"), "the probe died on the state read, before IMAP"


def test_non_int_last_uid_does_not_kill_the_probe(monkeypatch, tmp_path):
    """t1226 TC2: a non-numeric last_uid must read as a fresh install, not ValueError."""
    reached = _fresh_install_imap(monkeypatch, tmp_path, '{"last_uid": "sure"}')
    assert reached.get("imap"), "the probe died on the state read, before IMAP"


def test_valid_state_still_yields_its_uid(monkeypatch, tmp_path):
    """t1226 TC3: a healthy state file keeps working."""
    state = tmp_path / "mail.json"
    state.write_text('{"last_uid": 42}')
    monkeypatch.setattr(mail, "STATE", state)
    st, last = mail.load_state()
    assert last == 42 and st.get("last_uid") == 42


# --- t1269: a UIDVALIDITY change resets the cursor instead of silencing the probe --------

HDR = (b"From: Someone <someone@example.com>\r\n"
       b"Subject: after the reset\r\nDate: Thu, 26 Nov 2026 05:00:00 +0200\r\n\r\n")


class _ResetIMAP:
    """A mailbox after a UID renumbering: UIDVALIDITY 222, three messages with low UIDs.
    Per RFC 3501, 'UID 48214:*' still matches the highest-UID message."""
    def __init__(self, host, port, **kw):
        self.searches = []

    def login(self, u, p): return "OK", [b""]
    def select(self, box, readonly=False): return "OK", [b"3"]
    def response(self, key):
        return (key, [b"222"]) if key == "UIDVALIDITY" else (key, [None])
    def logout(self): return "BYE", [b""]

    def uid(self, cmd, *args):
        if cmd == "search":
            query = args[-1]
            self.searches.append(query)
            if query.startswith("UID "):
                return "OK", [b"950"]            # only the mailbox max matches
            return "OK", [b"948 949 950"]        # the SINCE path sees the real mail
        if cmd == "fetch":
            return "OK", [(b"948 (BODY[HEADER]", HDR)]
        return "OK", [b""]


def _run(monkeypatch, tmp_path, state_text, capsys):
    state = tmp_path / "mail.json"
    state.write_text(state_text)
    fakes = []

    def make(host, port, **kw):
        fakes.append(_ResetIMAP(host, port, **kw))
        return fakes[-1]

    monkeypatch.setattr(mail.imaplib, "IMAP4_SSL", make)
    monkeypatch.setattr(mail, "env", lambda: {"GMAIL_USER": "u", "GMAIL_APP_PASSWORD": "p"})
    monkeypatch.setattr(mail, "STATE", state)
    monkeypatch.setattr(mail, "RULES", tmp_path / "rules.json")
    with pytest.raises(SystemExit):
        mail.main()
    return fakes[0], state, json.loads(capsys.readouterr().out)


def test_uidvalidity_change_resets_the_cursor(monkeypatch, tmp_path, capsys):
    """t1269 TC1 — a renumbered mailbox is a fresh epoch, not eternal silence."""
    fake, state, said = _run(monkeypatch, tmp_path,
                             '{"last_uid": 48213, "uidvalidity": 111}', capsys)
    assert "нічого нового" not in said.get("text", ""), "the probe went silent forever"
    saved = json.loads(state.read_text())
    assert saved.get("uidvalidity") == 222
    assert saved.get("last_uid") == 950


def test_matching_uidvalidity_keeps_the_incremental_search(monkeypatch, tmp_path, capsys):
    """t1269 TC2 — same epoch: the UID n:* path is untouched."""
    fake, state, said = _run(monkeypatch, tmp_path,
                             '{"last_uid": 900, "uidvalidity": 222}', capsys)
    assert fake.searches and fake.searches[0] == "UID 901:*"


def test_missing_stored_uidvalidity_does_not_reset(monkeypatch, tmp_path, capsys):
    """t1269 TC3 — a pre-upgrade state must not dump the lookback backlog on deploy."""
    fake, state, said = _run(monkeypatch, tmp_path, '{"last_uid": 48213}', capsys)
    assert fake.searches and fake.searches[0].startswith("UID 48214"), \
        "the cursor was reset without evidence of a new epoch"


# --- t1295: a failed UID FETCH must not advance the cursor past unseen mail ------------------

class _FlakyIMAP:
    """Three new messages (UIDs 10-12); the fetch of `bad` UIDs answers a tagged NO —
    imaplib surfaces a transient server refusal that way, without raising."""
    bad = {b"11"}
    expunge = set()

    def __init__(self, host, port, **kw): pass
    def login(self, u, p): return "OK", [b""]
    def select(self, box, readonly=False): return "OK", [b"3"]

    def response(self, key):
        return (key, [b"222"]) if key == "UIDVALIDITY" else (key, [None])

    def logout(self): return "BYE", [b""]

    def uid(self, cmd, *args):
        if cmd == "search":
            return "OK", [b"10 11 12"]
        if cmd == "fetch":
            uid = args[0]
            if uid in self.bad:
                return "NO", [b"[UNAVAILABLE] Temporary failure"]
            if uid in self.expunge:
                return "OK", [b")"]              # expunged since the search
            return "OK", [(uid + b" (BODY[HEADER]", HDR)]
        return "OK", [b""]


def _run_flaky(monkeypatch, tmp_path, capsys, imap_cls):
    state = tmp_path / "mail.json"
    state.write_text('{"last_uid": 9, "uidvalidity": 222}')
    monkeypatch.setattr(mail.imaplib, "IMAP4_SSL", lambda h, p, **kw: imap_cls(h, p, **kw))
    monkeypatch.setattr(mail, "env", lambda: {"GMAIL_USER": "u", "GMAIL_APP_PASSWORD": "p"})
    monkeypatch.setattr(mail, "STATE", state)
    monkeypatch.setattr(mail, "RULES", tmp_path / "rules.json")
    with pytest.raises(SystemExit):
        mail.main()
    return json.loads(state.read_text()), json.loads(capsys.readouterr().out)


def test_a_failed_fetch_keeps_the_cursor_below_it(monkeypatch, tmp_path, capsys):
    """TC1: the NO on UID 11 must leave last_uid at 10, so 11 resurfaces next run
    instead of falling below the `> last_uid` filter forever."""
    saved, said = _run_flaky(monkeypatch, tmp_path, capsys, _FlakyIMAP)
    assert saved["last_uid"] == 10, "the cursor advanced past a mail that was never read"
    assert said["value"]["total"] == 2            # the two read messages still reported


def test_a_fully_failed_batch_is_a_warning_not_nothing_new(monkeypatch, tmp_path, capsys):
    """TC2: every fetch failing must not advance the cursor and must not read as a
    quiet «нічого нового»."""
    class AllBad(_FlakyIMAP):
        bad = {b"10", b"11", b"12"}

    saved, said = _run_flaky(monkeypatch, tmp_path, capsys, AllBad)
    assert saved["last_uid"] == 9
    assert said["severity"] == "warn"
    assert "нічого нового" not in said.get("text", "")


def test_an_expunged_message_still_advances_the_cursor(monkeypatch, tmp_path, capsys):
    """TC3: OK with non-tuple data is a message gone for good — passing over it is right."""
    class AllGone(_FlakyIMAP):
        bad = set()
        expunge = {b"10", b"11", b"12"}

    saved, said = _run_flaky(monkeypatch, tmp_path, capsys, AllGone)
    assert saved["last_uid"] == 12
    assert "нічого нового" in said.get("text", "")


# --- t1288: the probe must read the keys the committed config defines ------------------------

def _reload_with_conf(monkeypatch, overrides):
    """Reload mail.py with probes.mail.* answered from `overrides` (absent → the code
    default) and everything else — paths.home above all — from the real config."""
    import noosconf
    real = noosconf.conf

    def fake(key, default=None):
        if key.startswith("probes.mail."):
            return overrides.get(key, default)
        return real(key, default)

    monkeypatch.setattr(noosconf, "conf", fake)
    return importlib.reload(mail)


def test_batch_cap_comes_from_max_messages(monkeypatch):
    """TC1 (t1288): config.json commits probes.mail.max_messages; the code read
    probes.mail.batch — a key that exists nowhere — so tuning the cap changed nothing."""
    try:
        m = _reload_with_conf(monkeypatch, {"probes.mail.max_messages": 5})
        assert m.BATCH == 5
    finally:
        monkeypatch.undo()
        importlib.reload(mail)


def test_imap_host_and_port_come_from_config(monkeypatch, tmp_path):
    """TC2 (t1288): imap_host/imap_port from the config must reach the connection."""
    captured = {}

    class FakeIMAP:
        def __init__(self, host, port, **kw):
            captured.update(host=host, port=port)
            raise mail.imaplib.IMAP4.error("stop here")

    try:
        m = _reload_with_conf(monkeypatch, {"probes.mail.imap_host": "imap.example.org",
                                            "probes.mail.imap_port": 1993})
        monkeypatch.setattr(m.imaplib, "IMAP4_SSL", FakeIMAP)
        monkeypatch.setattr(m, "env", lambda: {"GMAIL_USER": "u", "GMAIL_APP_PASSWORD": "p"})
        monkeypatch.setattr(m, "STATE", tmp_path / "mail.json")
        with pytest.raises(SystemExit):
            m.main()
        assert captured == {"host": "imap.example.org", "port": 1993}
    finally:
        monkeypatch.undo()
        importlib.reload(mail)


def test_defaults_without_config(monkeypatch):
    """TC3 (t1288): nothing configured → 60 / imap.gmail.com / 993 / 25 s."""
    try:
        m = _reload_with_conf(monkeypatch, {})
        assert (m.BATCH, m.TIMEOUT, m.HOST, m.PORT) == (60, 25, "imap.gmail.com", 993)
    finally:
        monkeypatch.undo()
        importlib.reload(mail)
