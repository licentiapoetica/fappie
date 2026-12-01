# Fappie

A f0ckm uploader plugin that posts screenshots, recordings and other files from
[Snappie](https://github.com/licentiapoetica/snappie) to a f0ckm site.

## Install

```sh
git clone https://github.com/licentiapoetica/fappie.git
cd fappie
./install.sh
```

This links `f0ckm.py` into `~/.local/share/snappie/plugins/`, so keep this folder
where it is. To update, run `git pull`; Snappie loads changes by itself. To uninstall, delete the link. If you
copy the plugin instead, copy `_f0ckm_ask.py` too.

Then open Snappie's **Settings → Uploads → Add → f0ckm…** and enter the site and
your API key (from the site's settings). Add as many uploaders as you like, such
as one that posts unlisted for a day. `snappie upload -u "NAME" FILE` picks one.

**Test Upload makes a real post.** Set the visibility and **Delete after** first.

## Options

- **Copy**: the link to the file or to the post. A post waiting for approval has
  no file link yet, so you get its pending link, which isn't for sharing.
- **Already posted**: what happens when the site already has the file. Your own
  post's link can be used, also when it only looks the same (similar screenshots
  can match by mistake). Its old title, tags, visibility and expiry stay. You
  get the link to the post, even if **Copy** is set to the file. Removed posts and
  other people's posts give an error. Admins and moderators can look up everyone's
  posts, so for them other people's links are used too, including unlisted and
  private ones.
- **Tags** go on every upload. **Screenshot tags** and **Recording tags** are added
  to captures uploaded from Snappie itself: right after capturing, or from its
  windows and notifications. Files uploaded with Dolphin's right-click menu, the
  Share menu or `snappie upload` never get them. This needs a Snappie version with
  `wants_source` for plugins; older ones add them there too.
- **Title** and **Comment** can use `{name}` and `{filename}`.
- **Rating, Visibility, Delete after, Burn after read, Original content,
  Shitpost**: as on the site. The site can override or refuse some of them.
  Burn after read makes a public post unlisted.

Snappie doesn't tell plugins where a file came from. Screenshots and recordings
are recognized by the file name patterns in Snappie's settings (and the default
ones) plus the file type. Renamed files, and files saved under your own name,
only get **Tags**.

## Asking before an upload

Nothing is asked unless you check it: title, tags, rating and OC, visibility
(with expiry and burn after read), comment. **Ask before** limits it to
screenshots, recordings or both. The dialog starts with the uploader's values,
including the default tags, and your changes are for that upload only.

- Enter uploads (Ctrl+Enter in the comment). Esc cancels that file.
- If the site rejects the upload (HTTP 400, such as too few tags), the dialog opens
  again with the reason. The file is sent again when you retry.
- After other errors, trying the same file again brings back what you entered,
  until Snappie restarts or the plugin changes.
- Snappie uploads one file at a time, so others wait while the dialog is open.
  Each file gets its own dialog. **Cancel upload** in the tray closes it.

## Limits

No albums and no deletion links: Snappie sends files one by one, and f0ckm has no
way to delete a post with an API key.

The API key is only sent to the site you enter. Redirects aren't followed. Use
https, except for a site on your own computer.

## Tests

They use a fake site on localhost and need pytest and a Snappie checkout:

```sh
PYTHONPATH=../snappie python3 -m pytest
```

## License

MIT
