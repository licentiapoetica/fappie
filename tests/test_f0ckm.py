"""Run with Snappie importable: PYTHONPATH=../snappie python3 -m pytest"""

import importlib.util
import json
import os
import re
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from snappie import settings, uploaders  # noqa: E402
from snappie.uploaders import Cancelled, UploadError  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
KEY = "k" * 64


@pytest.fixture
def mod(tmp_path, monkeypatch):
    """The plugin, loaded by Snappie through a symlink like install.sh makes."""
    monkeypatch.setattr(settings, "CONFIG_DIR", str(tmp_path / "config"))
    monkeypatch.setattr(settings, "SETTINGS", str(tmp_path / "config" / "settings.json"))
    monkeypatch.setattr(settings, "UPLOADERS_DIR", str(tmp_path / "config" / "uploaders"))
    monkeypatch.setattr(settings, "PLUGINS_DIR", str(tmp_path / "plugins"))
    monkeypatch.setattr(uploaders, "_log", lambda *a: None)
    os.makedirs(settings.PLUGINS_DIR)
    os.symlink(os.path.join(ROOT, "f0ckm.py"), os.path.join(settings.PLUGINS_DIR, "f0ckm.py"))
    assert "f0ckm" in uploaders.plugins(), uploaders.load_errors
    return sys.modules["snappie_plugin_f0ckm"]


class Server(ThreadingHTTPServer):
    def __init__(self):
        super().__init__(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server_port}"
        self.replies = []        # (status, JSON or text, headers) for each POST
        self.status = (404, {"success": False})
        self.posts, self.gets = [], []

    def live(self, **kw):
        return dict({"success": True, "itemid": 7, "url": f"{self.url}/slugslug123",
                     "file_url": f"{self.url}/b/x.png", "status": "live"}, **kw)


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def reply(self, code, body, headers=None):
        raw = (body if isinstance(body, str) else json.dumps(body)).encode()
        self.send_response(code)
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_POST(self):
        body = self.rfile.read(int(self.headers["Content-Length"]))
        fields = {k.decode(): v.decode() for k, v in
                  re.findall(rb'name="(\w+)"\r\n\r\n(.*?)\r\n--', body, re.S)}
        self.server.posts.append((self.path, dict(self.headers), fields, body))
        self.reply(*self.server.replies.pop(0))

    def do_GET(self):
        self.server.gets.append((self.path, dict(self.headers)))
        self.reply(*self.server.status)


@pytest.fixture
def server():
    s = Server()
    threading.Thread(target=s.serve_forever, daemon=True).start()
    yield s
    s.shutdown()
    s.server_close()


@pytest.fixture
def shot(tmp_path):
    p = tmp_path / "screenshot_2026-12-01_10-20-30.png"
    p.write_bytes(os.urandom(100_000))
    return str(p)


def send(server, path, cancel=None, progress=None, source="", **config):
    entry = {"Plugin": "f0ckm", "Name": "f", "Config": dict({"site": server.url, "api_key": KEY}, **config)}
    return uploaders.upload(path, entry, cancel=cancel, progress=progress, source=source)


# -- kinds --

@pytest.mark.parametrize("name, kind", [
    ("screenshot_2026-12-01_10-20-30.png", "shot"),
    ("screenshot_2026-12-01_10-20-30-2.webp", "shot"),
    ("screenshot_2026-12-01_10-20-30 (copy).jpg", "shot"),
    ("snappie_2026-12-01_10-20-30.mp4", "rec"),
    ("snappie_2026-12-01_10-20-30.gif", "rec"),
    ("snappie_2026-12-01_10-20-30.webp", "rec"),
    ("screenshot_2026-12-01_10-20-30.mp4", "other"),
    ("screenshot_of_my_cat.png", "other"),
    ("my screenshot_2026-12-01_10-20-30.png", "other"),
    ("holiday.jpg", "other"),
])
def test_kind(mod, name, kind):
    assert mod.kind_of("/x/" + name) == kind


def test_kind_follows_the_settings(mod):
    settings.save(**{"shot.filename": "Shot (%d %B %Y) 100%%", "rec.filename": "cap-%s"})
    assert mod.kind_of("/x/Shot (01 December 2026) 100%.png") == "shot"
    assert mod.kind_of("/x/cap-1790000000.mkv") == "rec"
    assert mod.kind_of("/x/snappie_2026-12-01_10-20-30.mp4") == "rec"      # from before the change


# -- values --

@pytest.mark.parametrize("text, url", [
    ("f0ck.example", "https://f0ck.example"),
    (" https://f0ck.example/ ", "https://f0ck.example"),
    ("https://f0ck.example/api/v2/upload", "https://f0ck.example"),
    ("http://localhost:1337", "http://localhost:1337"),
])
def test_site_url(mod, text, url):
    assert mod.site_url(text) == url


@pytest.mark.parametrize("text", ["", "ftp://x", "https://", "https://a b", "https://x/?a=1", "https://x:port"])
def test_bad_site_url(mod, text):
    with pytest.raises(UploadError, match="address"):
        mod.site_url(text)


def test_validate(mod):
    p = uploaders.plugin("f0ckm")
    p.validate({"site": "f0ck.example", "api_key": KEY + "\n"})
    for key in ("", "a\nb", "schlüssel"):
        with pytest.raises(UploadError, match="API key"):
            p.validate({"site": "f0ck.example", "api_key": key})


def test_join_tags(mod):
    assert mod.join_tags("a,  b c ,", "", None, "A, d") == "a, b c, d"


def test_summary(mod):
    p = uploaders.plugin("f0ckm")
    assert p.summary(dict(p.defaults(), site="f0ck.example")) == "f0ck.example · SFW"
    assert "Asks" in p.summary(dict(p.defaults(), ask_tags=True))


# -- uploading --

def test_defaults(mod, server, shot):
    server.replies = [(200, server.live())]
    seen = []
    res = send(server, shot, progress=lambda sent, total: seen.append((sent, total)))
    assert res.url == f"{server.url}/b/x.png"
    path, headers, fields, body = server.posts[0]
    assert path == "/api/v2/upload" and headers["X-Api-Key"] == KEY
    assert fields == {"rating": "sfw", "tags": "screenshot"}
    assert open(shot, "rb").read() in body and b'name="file"; filename="screenshot_' in body
    assert seen[-1][0] == seen[-1][1] > 100_000


def test_every_option(mod, server, tmp_path):
    rec = tmp_path / "snappie_2026-12-01_10-20-30.mp4"
    rec.write_bytes(b"x")
    server.replies = [(200, server.live())]
    res = send(server, str(rec), link="post", tags="linux, kde", title="{name}", comment="from {filename}",
               rating="nsfw", visibility="unlisted", expiry="24h", burn=True, is_oc=True, shitpost=True)
    assert res.url == f"{server.url}/slugslug123"
    assert server.posts[0][2] == {
        "title": rec.stem, "comment": f"from {rec.name}", "tags": "linux, kde, screenrecording",
        "rating": "nsfw", "visibility": "unlisted", "expiry": "24h", "burn_after_read": "1", "is_oc": "1",
        "is_shitpost": "1"}


def test_other_files_get_only_the_general_tags(mod, server, tmp_path):
    f = tmp_path / "cat.png"
    f.write_bytes(b"x")
    server.replies = [(200, server.live())] * 2
    send(server, str(f), tags="animals")
    send(server, str(f), rating="")
    assert server.posts[0][2] == {"rating": "sfw", "tags": "animals"}
    assert server.posts[1][2] == {}


def test_files_from_outside_get_no_capture_tags(mod, server, shot, tmp_path):
    rec = tmp_path / "snappie_2026-12-01_10-20-30.mp4"
    rec.write_bytes(b"x")
    server.replies = [(200, server.live())] * 4
    send(server, shot, source="files")
    send(server, str(rec), source="files", tags="linux")
    send(server, shot, source="snappie")
    send(server, str(rec), source="snappie", tags="linux")
    assert [p[2].get("tags") for p in server.posts] == [None, "linux", "screenshot", "linux, screenrecording"]


def test_a_failed_capture_upload_doesnt_bring_its_tags_to_dolphin(mod, server, shot, monkeypatch, tmp_path):
    fake_dialog(mod, monkeypatch, tmp_path, 'print(json.dumps(data["values"]))')
    server.replies = [(500, {"msg": "Upload failed"}), (200, server.live())]
    with pytest.raises(UploadError):
        send(server, shot, source="snappie", ask_tags=True)
    send(server, shot, source="files", ask_tags=True)
    assert [p[2].get("tags") for p in server.posts] == ["screenshot", None]


def test_pending_gives_the_pending_link(mod, server, shot):
    server.replies = [(200, server.live(status="pending", file_url=None, url=f"{server.url}/pending#i7"))]
    assert send(server, shot).url == f"{server.url}/pending#i7"


@pytest.mark.parametrize("code, body, message", [
    (400, {"success": False, "msg": "At least 3 tags required"}, "^At least 3 tags required$"),
    (200, {"success": False, "msg": "Nope"}, "^Nope$"),
    (401, {"success": False, "msg": "Unauthorized"}, "API key"),
    (502, "<h1>Bad gateway</h1>", "HTTP 502.*Bad gateway"),
    (200, "<html>Are you a bot?</html>", "not an answer from f0ckm"),
    (200, {"success": True}, "no link"),
])
def test_errors(mod, server, shot, code, body, message):
    server.replies = [(code, body)]
    with pytest.raises(UploadError, match=message) as e:
        send(server, shot)
    assert e.value.response.status_code == code       # for Show Response…


@pytest.mark.parametrize("code", [301, 302, 307, 308])
def test_the_key_never_follows_a_redirect(mod, server, shot, code):
    other = Server()
    threading.Thread(target=other.serve_forever, daemon=True).start()
    try:
        server.replies = [(code, "", {"Location": other.url + "/api/v2/upload"})]
        with pytest.raises(UploadError, match="redirects to " + re.escape(other.url)):
            send(server, shot)
        assert not other.posts and not other.gets
    finally:
        other.shutdown()
        other.server_close()


# -- duplicates --

EXACT = (409, {"success": False, "msg": "This file already exists", "repost": 42})
VISUAL = (409, {"success": False, "msg": "This file is a visual duplicate", "repost": 42})


def owned(server, status, **kw):
    server.status = (200, dict({"success": True, "status": status, "url": f"{server.url}/sluggyslug1"}, **kw))


@pytest.mark.parametrize("reply, mode", [(EXACT, "exact"), (EXACT, "similar"), (VISUAL, "similar")])
def test_duplicate_uses_the_status_link_and_never_opens_the_post(mod, server, shot, reply, mode):
    server.replies = [reply]
    owned(server, "live")
    assert send(server, shot, duplicates=mode).url == f"{server.url}/sluggyslug1"
    assert [g[0] for g in server.gets] == ["/api/v2/uploads/42/status"]
    assert server.gets[0][1]["X-Api-Key"] == KEY


@pytest.mark.parametrize("reply, mode", [(VISUAL, "exact"), (EXACT, "fail"), (VISUAL, "fail")])
def test_duplicate_errors_name_the_post(mod, server, shot, reply, mode):
    server.replies = [reply]
    owned(server, "live")
    with pytest.raises(UploadError, match="/42$"):
        send(server, shot, duplicates=mode)
    assert not server.gets


def test_duplicate_that_was_removed_or_is_someone_elses(mod, server, shot):
    server.replies = [EXACT] * 3
    owned(server, "removed", reason="spam")
    with pytest.raises(UploadError, match=r"was removed \(spam\)"):
        send(server, shot)
    server.status = (404, {"success": False, "msg": "Upload not found"})
    with pytest.raises(UploadError, match="not as a post of yours"):
        send(server, shot)
    assert len(server.gets) == 2 and all(g[0].endswith("/status") for g in server.gets)


# -- asking --

@pytest.mark.parametrize("ask_for, kinds", [
    ("all", {"shot", "rec", "other"}), ("captures", {"shot", "rec"}), ("shot", {"shot"}), ("rec", {"rec"})])
def test_who_gets_asked(mod, ask_for, kinds):
    config = dict(uploaders.plugin("f0ckm").defaults(), ask_for=ask_for)
    assert not any(mod.asked(config, k) for k in ("shot", "rec", "other"))     # opt-in
    config.update(ask_title=True, ask_rating=True)
    assert {k for k in ("shot", "rec", "other") if mod.asked(config, k)} == kinds
    assert mod.asked(config, min(kinds)) == ["title", "rating", "is_oc"]


def fake_dialog(mod, monkeypatch, tmp_path, code):
    script = tmp_path / "dialog.py"
    script.write_text("import json, sys, time\ndata = json.load(sys.stdin)\n" + code)
    monkeypatch.setattr(mod, "ASK", str(script))


def test_answers_are_uploaded_and_the_key_stays_here(mod, server, shot, monkeypatch, tmp_path):
    seen = tmp_path / "seen.json"
    fake_dialog(mod, monkeypatch, tmp_path, f"""
open({str(seen)!r}, "w").write(json.dumps(data))
print(json.dumps({{"title": "Grüße 🐦", "tags": "a, b", "rating": "nsfl"}}))""")
    server.replies = [(200, server.live())]
    send(server, shot, ask_title=True, ask_tags=True)
    assert server.posts[0][2] == {"title": "Grüße 🐦", "tags": "a, b", "rating": "sfw"}    # rating wasn't asked
    data = json.loads(seen.read_text())
    assert data["values"] == {"title": "", "tags": "screenshot"} and data["ask"] == ["title", "tags"]
    assert KEY not in seen.read_text()


def test_cancelled_dialog_uploads_nothing(mod, server, shot, monkeypatch, tmp_path):
    fake_dialog(mod, monkeypatch, tmp_path, "print('null')")
    with pytest.raises(Cancelled):
        send(server, shot, ask_title=True)
    assert not server.posts


def test_crashed_dialog_uploads_nothing(mod, server, shot, monkeypatch, tmp_path):
    fake_dialog(mod, monkeypatch, tmp_path, "raise SystemExit('no display')")
    with pytest.raises(UploadError, match="dialog failed: no display"):
        send(server, shot, ask_title=True)
    assert not server.posts


def test_cancel_from_the_tray_closes_the_dialog(mod, server, shot, monkeypatch, tmp_path):
    fake_dialog(mod, monkeypatch, tmp_path, "time.sleep(60)")
    cancel = threading.Event()
    threading.Timer(0.5, cancel.set).start()
    start = time.monotonic()
    with pytest.raises(Cancelled):
        send(server, shot, cancel=cancel, ask_title=True)
    assert time.monotonic() - start < 10 and not server.posts


def test_refused_values_are_asked_again_with_the_reason(mod, server, shot, monkeypatch, tmp_path):
    fake_dialog(mod, monkeypatch, tmp_path, """
v = data["values"]
print(json.dumps({"tags": v["tags"] + ", more" if data["error"] == "At least 2 tags required" else "one"}))""")
    server.replies = [(400, {"success": False, "msg": "At least 2 tags required"}), (200, server.live())]
    send(server, shot, ask_tags=True)
    assert [p[2]["tags"] for p in server.posts] == ["one", "one, more"]


def test_answers_survive_a_failed_upload(mod, server, shot, monkeypatch, tmp_path):
    fake_dialog(mod, monkeypatch, tmp_path, """
print(json.dumps({"title": data["values"]["title"] + "x"}))""")
    server.replies = [(500, {"msg": "Upload failed"}), (200, server.live()), (200, server.live())]
    with pytest.raises(UploadError, match="Upload failed"):
        send(server, shot, ask_title=True)
    send(server, shot, ask_title=True)
    send(server, shot, ask_title=True)
    assert [p[2]["title"] for p in server.posts] == ["x", "xx", "x"]     # forgotten once it worked


# -- the real dialog --

@pytest.fixture
def dialog():
    from PyQt6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    spec = importlib.util.spec_from_file_location("f0ckm_ask", os.path.join(ROOT, "_f0ckm_ask.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module.app = app
    return module


def test_dialog_returns_every_value_unchanged(mod, dialog, shot):
    names = [n for group in mod.ASKABLE.values() for n in group]
    values = {"title": "T", "tags": "a, b", "rating": "nsfw", "is_oc": True, "visibility": "private",
              "expiry": "259200", "burn": False, "comment": "two\nlines"}
    d = dialog.Ask({"path": shot, "site": "x", "ask": names, "values": values, "error": "<b>no</b>",
                    "choices": json.loads(json.dumps({"rating": mod.RATINGS, "visibility": mod.VISIBILITIES,
                                                      "expiry": mod.EXPIRIES}))})
    assert d.answers() == values
    d.widgets["title"].setText(" new ")
    assert d.answers()["title"] == "new"


def test_dialog_program_is_found_through_the_symlink_and_starts(mod):
    assert mod.ASK == os.path.join(ROOT, "_f0ckm_ask.py")
    code = ("import runpy, sys; from PyQt6.QtWidgets import QDialog; "
            "QDialog.exec = lambda self: QDialog.DialogCode.Accepted; "
            f"runpy.run_path({mod.ASK!r}, run_name='__main__')")
    data = {"path": "/nope.mp4", "site": "x", "ask": ["title"], "values": {"title": "ü"}, "choices": {}}
    out = subprocess.run([sys.executable, "-c", code], input=json.dumps(data), capture_output=True, text=True,
                         timeout=30)
    assert out.returncode == 0, out.stderr
    assert json.loads(out.stdout) == {"title": "ü"}


def test_form_opens(mod, dialog):
    from snappie.uploader_editor import UploaderEditor
    p = uploaders.plugin("f0ckm")
    assert UploaderEditor(p).config() == p.defaults()
