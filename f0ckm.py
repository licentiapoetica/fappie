"""f0ckm uploader for Snappie: POST /api/v2/upload with an API key.

Plugins run on a worker thread and must not touch Qt, so the optional questions before an
upload are asked by a program of their own, _f0ckm_ask.py next to this file (Snappie doesn't
load plugin files starting with "_").  It gets the values as JSON on stdin and prints the
answers; the API key is never passed to it.
"""

import json
import os
import re
import subprocess
import sys
from urllib.parse import urljoin, urlsplit

from snappie import settings
from snappie.uploaders import (Cancelled, Field, Plugin, UploadError, UploadResult, http_error, post_file,
                               request)

ASK = os.path.join(os.path.dirname(os.path.realpath(__file__)), "_f0ckm_ask.py")    # follows install.sh's symlink
API = "/api/v2/upload"

RATINGS = [("sfw", "SFW"), ("nsfw", "NSFW"), ("nsfl", "NSFL"), ("", "None (admins and shitposts only)")]
VISIBILITIES = [("", "Account default"), ("public", "Public"), ("unlisted", "Unlisted"), ("private", "Private")]
EXPIRIES = [("", "Never"), ("30m", "30 minutes"), ("1h", "1 hour"), ("21600", "6 hours"), ("24h", "1 day"),
            ("259200", "3 days"), ("1w", "1 week"), ("1m", "30 days")]

# what each "Ask for" check box lets you change in the dialog
ASKABLE = {
    "ask_title": ("title",),
    "ask_tags": ("tags",),
    "ask_rating": ("rating", "is_oc"),
    "ask_visibility": ("visibility", "expiry", "burn"),
    "ask_comment": ("comment",),
}

SHOT_EXT = {"png", "jpg", "jpeg", "webp"}
REC_EXT = {"mp4", "mkv", "webm", "mov", "gif", "webp"}


# -- what kind of file is it --------------------------------------------------------

def pattern_regex(pattern):
    """A regex for the names a strftime pattern makes."""
    out = []
    for part in re.split(r"(%[-_0^#]?[A-Za-z%])", os.path.basename(pattern)):
        if part == "%%":
            out.append("%")
        elif part.startswith("%") and len(part) > 1:
            out.append(r"\d+" if part[-1] in "dmyYHIMSjfsUWuwVGgCe" else ".+?")
        else:
            out.append(re.escape(part))
    return re.compile("".join(out) + r"(?![A-Za-z0-9])")     # "-2", " (copy)" and so on may follow


def kind_of(path):
    """"shot", "rec" or "other", by Snappie's file name patterns (the current and the default ones).
    The history can't tell: it lists every file that was uploaded once, not only captures."""
    stem, ext = os.path.splitext(os.path.basename(path))
    ext = ext[1:].lower()
    for kind, key, exts in (("shot", "shot.filename", SHOT_EXT), ("rec", "rec.filename", REC_EXT)):
        if ext in exts:
            for pattern in (settings.get(key), settings.DEFAULTS[key]):
                if pattern and pattern_regex(pattern).match(stem):
                    return kind
    return "other"


# -- values ------------------------------------------------------------------------

def site_url(text):
    """The site's address without a trailing slash or API path; https:// when there's no scheme."""
    url = (text or "").strip()
    if url and "://" not in url:
        url = "https://" + url
    url = url.rstrip("/")
    if url.endswith(API):
        url = url[:-len(API)].rstrip("/")
    try:
        u = urlsplit(url)
        ok = u.scheme in ("http", "https") and u.hostname and not (u.query or u.fragment or re.search(r"\s", url))
        u.port      # ValueError for a bad one
    except ValueError:
        ok = False
    if not ok:
        raise UploadError("Site must be an address like https://f0ck.example")
    return url


def api_key(config):
    key = (config.get("api_key") or "").strip()
    if not re.fullmatch(r"[!-~]+", key):       # it goes into a header
        raise UploadError("The API key is missing or has characters that don't belong there")
    return key


def join_tags(*lists):
    """Comma-separated lists as one, without empty or repeated tags."""
    tags = {}
    for tag in ",".join(t or "" for t in lists).split(","):
        tag = " ".join(tag.split())
        if tag:
            tags.setdefault(tag.lower(), tag)
    return ", ".join(tags.values())


def fill(text, path):
    filename = os.path.basename(path)
    values = {"filename": filename, "name": os.path.splitext(filename)[0]}
    return re.sub(r"\{(filename|name)\}", lambda m: values[m.group(1)], text or "").strip()


def initial_values(path, config, kind, source=""):
    """What gets uploaded with the file unless the dialog changes it."""
    extra = {"shot": config["shot_tags"], "rec": config["rec_tags"]}.get(kind, "")
    if source == "files":      # picked in Dolphin and the like: not a capture being uploaded
        extra = ""
    return {"title": fill(config["title"], path), "tags": join_tags(config["tags"], extra),
            "rating": config["rating"], "is_oc": bool(config["is_oc"]), "visibility": config["visibility"],
            "expiry": config["expiry"], "burn": bool(config["burn"]), "comment": fill(config["comment"], path)}


def form_fields(values, shitpost=False):
    """The upload's form fields. Left-out ones get the site's or the account's default."""
    fields = {k: values[k] for k in ("title", "rating", "visibility", "expiry", "comment") if values[k]}
    tags = join_tags(values["tags"])
    if tags:
        fields["tags"] = tags
    # the server takes only "true" or "1" for is_oc and is_shitpost
    for key, on in (("is_oc", values["is_oc"]), ("burn_after_read", values["burn"]), ("is_shitpost", shitpost)):
        if on:
            fields[key] = "1"
    return fields


def asked(config, kind):
    """The values to ask for before uploading a file of this kind."""
    if config["ask_for"] == "captures" and kind == "other":
        return []
    if config["ask_for"] in ("shot", "rec") and config["ask_for"] != kind:
        return []
    return [v for key, names in ASKABLE.items() if config[key] for v in names]


# -- the dialog ----------------------------------------------------------------------

def ask(path, site, names, values, cancel, error=""):
    """Show the dialog; returns `values` with the answers. Raises Cancelled when it's closed."""
    data = json.dumps({"path": path, "site": urlsplit(site).netloc, "ask": names, "error": error,
                       "values": {n: values[n] for n in names},
                       "choices": {"rating": RATINGS, "visibility": VISIBILITIES, "expiry": EXPIRIES}})
    try:
        proc = subprocess.Popen([sys.executable or "python3", ASK], stdin=subprocess.PIPE,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8",
                                errors="replace")
    except OSError as e:
        raise UploadError(f"Can't open the upload dialog: {e.strerror or e}") from None
    while True:
        try:
            out, err = proc.communicate(data, timeout=0.2)
            break
        except subprocess.TimeoutExpired:
            data = None             # communicate() keeps what's left of the input
            if cancel.is_set():     # "Cancel upload" in the tray
                proc.kill()
                proc.communicate()
                raise Cancelled() from None
    try:
        answers = json.loads(out) if proc.returncode == 0 else False
    except ValueError:
        answers = False
    if answers is None or cancel.is_set():
        raise Cancelled()
    if not isinstance(answers, dict):
        why = (err.strip().splitlines() or [f"exit code {proc.returncode}"])[-1]
        raise UploadError(f"The upload dialog failed: {why[:200]}")
    return dict(values, **{n: answers[n] for n in names if n in answers})


# -- server answers -------------------------------------------------------------------

def answer(resp):
    """The JSON object in a response, or {}."""
    try:
        data = resp.json()
    except ValueError:
        return {}
    return data if isinstance(data, dict) else {}


def failed(resp, message):
    """An UploadError that Test Upload → Show Response… can look into."""
    err = UploadError(message)
    err.response = resp
    return err


def link(site, value):
    url = urljoin(site + "/", value) if isinstance(value, str) and value else ""
    return url if url.startswith(("https://", "http://")) else ""


class F0ckm(Plugin):
    id = "f0ckm"
    name = "f0ckm"
    description = "Posts to a f0ckm site. Create the API key in the site's settings."
    icon = "cloud-upload"
    wants_source = True      # Snappie versions without it never pass a source
    # no help on "choice" fields: Snappie's form makes it as narrow as the list and cuts it off
    fields = [
        Field("site", "Site", required=True, placeholder="https://f0ck.example"),
        Field("api_key", "API key", "password", required=True),
        Field("link", "Copy", "choice", choices=[("file", "Link to the file"), ("post", "Link to the post")]),
        Field("duplicates", "Already posted", "choice",
              choices=[("exact", "Use my post if it's the same file"),
                       ("similar", "Use my post, also if it only looks the same"),
                       ("fail", "Show an error")]),

        Field("tags", "Tags", placeholder="tag, another tag", help="For every upload, separated by commas."),
        Field("shot_tags", "Screenshot tags", default="screenshot"),
        Field("rec_tags", "Recording tags", default="screenrecording"),
        Field("title", "Title", placeholder="{name}", help="Title and comment can use {name} and {filename}."),
        Field("comment", "Comment"),
        Field("rating", "Rating", "choice", choices=RATINGS),
        Field("visibility", "Visibility", "choice", choices=VISIBILITIES),
        Field("expiry", "Delete after", "choice", choices=EXPIRIES),
        Field("burn", "Burn after read (never public)", "bool"),
        Field("is_oc", "Original content", "bool"),
        Field("shitpost", "Shitpost", "bool"),

        Field("ask_title", "Ask for the title", "bool"),
        Field("ask_tags", "Ask for tags", "bool"),
        Field("ask_rating", "Ask for the rating and OC", "bool"),
        Field("ask_visibility", "Ask for visibility, expiry and burn after read", "bool"),
        Field("ask_comment", "Ask for a comment", "bool"),
        Field("ask_for", "Ask before", "choice",
              choices=[("all", "Every upload"), ("captures", "Screenshots and recordings"),
                       ("shot", "Screenshots"), ("rec", "Recordings")]),
    ]

    def __init__(self):
        # (site, path, source) -> answers of an upload that failed, so a retry doesn't start from scratch
        self._drafts = {}

    def validate(self, config):
        super().validate(config)
        site_url(config.get("site"))
        api_key(config)

    def summary(self, config):
        line = " · ".join(t for t in (
            config["site"], dict(RATINGS).get(config["rating"], "") if config["rating"] else "No rating",
            dict(VISIBILITIES).get(config["visibility"], "") if config["visibility"] else "") if t)
        return line + ("\nAsks before uploading" if any(config[k] for k in ASKABLE) else "")

    def upload(self, path, config, progress, cancel, source=""):
        site, key = site_url(config["site"]), api_key(config)
        kind = kind_of(path)
        names = asked(config, kind)
        values = initial_values(path, config, kind, source)
        draft = (site, path, source)
        if names:
            values.update({n: v for n, v in self._drafts.pop(draft, {}).items() if n in names})
            error = ""
            while True:
                values = ask(path, site, names, values, cancel, error)
                self._drafts[draft] = {n: values[n] for n in names}
                try:
                    res = self._send(site, key, path, values, config, progress, cancel)
                except UploadError as e:
                    if getattr(e.response, "status_code", 0) != 400:
                        raise
                    error = str(e)     # e.g. too few tags: show it in the dialog and let the user fix it
                    continue
                self._drafts.pop(draft, None)
                return res
        return self._send(site, key, path, values, config, progress, cancel)

    def _send(self, site, key, path, values, config, progress, cancel):
        headers = {"X-Api-Key": key, "Accept": "application/json"}
        try:
            # no redirects: requests would send X-Api-Key along, even to another host
            resp = post_file(site + API, path, fields=form_fields(values, config["shitpost"]), headers=headers,
                             progress=progress, cancel=cancel, allow_redirects=False)
        except UploadError as e:
            resp = e.response
            if resp is None:
                raise
            data = answer(resp)
            if resp.status_code == 409 and data.get("repost"):
                return self._duplicate(site, headers, resp, data, config)
            if resp.status_code == 401:
                raise failed(resp, "The site didn't accept the API key") from None
            if isinstance(data.get("msg"), str) and data["msg"]:
                raise failed(resp, data["msg"]) from None
            raise
        if 300 <= resp.status_code < 400:
            raise failed(resp, f"The site redirects to {resp.headers.get('Location', 'another address')[:200]}. "
                               "If that's the right one, use it as the site.")
        data = answer(resp)
        if not data:
            raise http_error(resp, "not an answer from f0ckm (wrong address, or a login or bot check page)")
        if data.get("success") is not True:
            raise failed(resp, str(data.get("msg") or "The site refused the upload"))
        post, file = link(site, data.get("url")), link(site, data.get("file_url"))
        url = (file or post) if config["link"] == "file" else (post or file)      # pending: no file link
        if not url:
            raise failed(resp, "Uploaded, but the site gave no link")
        return UploadResult(url, response=resp.text, http=resp)

    def _duplicate(self, site, headers, resp, data, config):
        """The site already has the file: the link of that post, if it's ours and still there.

        Only the status API is used.  It knows the slug (ids don't open unlisted posts) and
        whether the post was removed (the duplicate check also finds those).  Opening the post
        itself could use up someone's burn-after-read upload."""
        msg = str(data.get("msg") or "Already posted")
        match = re.fullmatch(r"\d+", str(data["repost"]))
        if not match:
            raise failed(resp, msg)
        post = f"{site}/{match.group()}"
        # the server has no code for it, only these two messages
        exact = "visual" not in msg.lower()
        if config["duplicates"] == "fail" or (config["duplicates"] == "exact" and not exact):
            raise failed(resp, f"{msg}: {post}")
        check = request("GET", f"{site}/api/v2/uploads/{match.group()}/status", headers=headers,
                        allow_redirects=False)
        info = answer(check) if check.status_code == 200 else {}
        status, url = info.get("status"), link(site, info.get("url"))
        if status in ("live", "pending") and url:
            return UploadResult(url, response=resp.text, http=resp)
        if status in ("denied", "removed"):
            reason = f" ({info['reason']})" if info.get("reason") else ""
            raise failed(resp, f"{msg}, but that post was {status}{reason}")
        raise failed(resp, f"{msg}, but not as a post of yours: {post}")
