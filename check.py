#!/usr/bin/env python3
"""Reads the index of blog.cr.yp.to, decides whether a new entry is about the
lattice paper, and writes the static site into dist/.

Standard library only. Exits non-zero without touching dist/ whenever the blog
cannot be read or its index no longer looks the way this script expects, so
that a broken check never changes the published answer.
"""

from __future__ import annotations

import argparse
import datetime as dt
import email.utils
import html
import json
import re
import shutil
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import NamedTuple, Optional

ROOT = Path(__file__).resolve().parent
UTC = dt.timezone.utc
MAX_BYTES = 5_000_000

ROW = re.compile(
    r"<tr><td><a href=\"?([^\s\">]+)\"?[^>]*><b>(\d{4})\.(\d\d)\.(\d\d): (.*?)</b></a>(.*?)</td></tr>",
    re.S,
)
SLUG = re.compile(r"^\d{8}-[a-z0-9-]+\.html$")
TRAILING_TAGS = re.compile(r"(?:\s*#\w+)+\s*$")

# Naming any of these anywhere in a new entry counts as posting about the paper.
NAMES_IT = re.compile(
    r"anthropic|quasi[- ]?polynomial|(?:power[- ]of[- ](?:2|two)|2-power|two-power) cyclotomic",
    re.I,
)
# A new entry whose index line is about lattices counts too.
TOPIC_TAGS = {
    "lattices", "lattice", "kyber", "mlkem", "mldsa", "dilithium", "falcon",
    "ntru", "modules", "cyclotomic", "cyclotomics", "lwe", "anthropic",
}
TOPIC_WORDS = re.compile(r"lattice|kyber|ml-?kem|ml-?dsa|dilithium|falcon|cyclotomic|ntru", re.I)

# Which earlier entries are listed under "Previously": those on how safe
# lattices and Kyber (ML-KEM) are, and those on using post-quantum cryptography
# with or without an elliptic-curve layer ("hybrids").
LATTICE_TAGS = {"lattices", "kyber", "modules"}
LATTICE_WORDS = re.compile(r"lattice|kyber", re.I)
HYBRID_TAGS = {"hybrids"}
HYBRID_WORDS = re.compile(r"hybrid", re.I)


class CheckFailed(Exception):
    pass


class Entry(NamedTuple):
    slug: str
    date: dt.date
    title: str
    subtitle: str
    tags: tuple

    @property
    def line(self) -> str:
        return f"{self.title} {self.subtitle}"


def text_of(fragment: str) -> str:
    fragment = re.sub(r"<(script|style)\b.*?</\1>", " ", fragment, flags=re.S | re.I)
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", fragment))).strip()


def parse_index(page: str) -> list:
    entries = []
    for href, y, m, d, title, rest in ROW.findall(page):
        if not SLUG.match(href):
            continue
        try:
            date = dt.date(int(y), int(m), int(d))
        except ValueError:
            continue
        rest = text_of(rest)
        entries.append(Entry(
            slug=href,
            date=date,
            title=text_of(title),
            subtitle=TRAILING_TAGS.sub("", rest).strip(),
            tags=tuple(t.lower() for t in re.findall(r"#(\w+)", rest)),
        ))
    return entries


def post_text(page: str) -> str:
    """The text of an entry, without the navigation above it (which repeats the
    title of every other entry) and the version line below it."""
    body = page.split("<body>", 1)[-1]
    start = body.find("<h2")
    if start < 0:
        nav_end = body.find("</details>")
        start = nav_end + len("</details>") if nav_end >= 0 else 0
    end = body.rfind("<hr><font")
    if end <= start:
        end = len(body)
    return text_of(body[start:end])


def is_lattice(e: Entry) -> bool:
    return bool(LATTICE_TAGS & set(e.tags)) or bool(LATTICE_WORDS.search(e.line))


def is_hybrid(e: Entry) -> bool:
    return bool(HYBRID_TAGS & set(e.tags)) or bool(HYBRID_WORDS.search(e.line))


def about_the_paper(e: Entry, body: str, overrides: dict) -> bool:
    if e.slug in overrides:
        return bool(overrides[e.slug])
    if NAMES_IT.search(e.line) or NAMES_IT.search(body):
        return True
    return bool(TOPIC_TAGS & set(e.tags)) or bool(TOPIC_WORDS.search(e.line))


class Blog:
    def __init__(self, base_url: str, user_agent: str, fixtures: Optional[Path] = None):
        self.base_url = base_url
        self.user_agent = user_agent
        self.fixtures = fixtures

    def get(self, name: str) -> str:
        if self.fixtures is not None:
            try:
                return (self.fixtures / name).read_text(encoding="utf-8", errors="replace")
            except OSError as e:
                raise CheckFailed(f"no fixture for {name}: {e}")
        return fetch(self.base_url + name, self.user_agent)


def fetch(url: str, user_agent: str, tries: int = 3) -> str:
    error = None
    for attempt in range(tries):
        if attempt:
            time.sleep(3 * attempt)
        try:
            request = urllib.request.Request(url, headers={"User-Agent": user_agent})
            with urllib.request.urlopen(request, timeout=20) as response:
                return response.read(MAX_BYTES).decode("utf-8", errors="replace")
        except (urllib.error.URLError, OSError, ValueError) as e:
            error = e
    raise CheckFailed(f"could not fetch {url}: {error}")


def feed_times(feed: str) -> dict:
    """slug -> pubDate from the blog's RSS feed."""
    times = {}
    for item in re.findall(r"<item>(.*?)</item>", feed, re.S):
        link = re.search(r"<link>[^<]*/([^/<]+)</link>", item)
        date = re.search(r"<pubDate>([^<]+)</pubDate>", item)
        if not link or not date:
            continue
        try:
            when = email.utils.parsedate_to_datetime(date.group(1).strip())
        except (TypeError, ValueError):
            continue
        if when.tzinfo is None:
            when = when.replace(tzinfo=UTC)
        times[link.group(1)] = when.astimezone(UTC)
    return times


def parse_time(value) -> Optional[dt.datetime]:
    if not isinstance(value, str):
        return None
    try:
        when = dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return when.astimezone(UTC) if when.tzinfo else when.replace(tzinfo=UTC)


def iso(when: dt.datetime) -> str:
    return when.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def djb_date(date: dt.date) -> str:
    return date.strftime("%Y.%m.%d")


def days(n: int) -> str:
    return f"{n:,} day" + ("" if n == 1 else "s")


def duration(seconds: float) -> str:
    seconds = max(0, int(seconds))
    d, rest = divmod(seconds, 86400)
    h, rest = divmod(rest, 3600)
    m = rest // 60
    parts = []
    if d:
        parts.append(days(d))
    if h or d:
        parts.append(f"{h} hour" + ("" if h == 1 else "s"))
    if not d:
        parts.append(f"{m} minute" + ("" if m == 1 else "s"))
    return ", ".join(parts)


def check(config: dict, blog: Blog, now: dt.datetime, previous: dict) -> dict:
    """Everything the page needs to know, as plain data."""
    known = set((ROOT / "known-posts.txt").read_text().split())
    entries = parse_index(blog.get("index.html"))
    seen = {e.slug for e in entries}
    if len(entries) < 40 or len(known & seen) < 0.9 * len(known):
        raise CheckFailed(
            f"the index does not look right: {len(entries)} entries parsed, "
            f"{len(known & seen)} of {len(known)} known entries present"
        )
    entries.sort(key=lambda e: (e.date, e.slug), reverse=True)
    old = [e for e in entries if e.slug in known]
    new = [e for e in entries if e.slug not in known]

    leaked_at = parse_time(config["leaked_at"])
    first_seen = dict(previous.get("first_seen") or {})
    times = {}
    if new:
        try:
            times = feed_times(blog.get("feed.application=xml"))
        except CheckFailed:
            pass
    posts = []
    for e in new:
        body = post_text(blog.get(e.slug))
        candidates = [now, times.get(e.slug), parse_time(first_seen.get(e.slug))]
        published = min(t for t in candidates if t is not None)
        first_seen[e.slug] = iso(published)
        posts.append({
            "entry": e,
            "about": about_the_paper(e, body, config.get("overrides") or {}),
            "published_at": published,
            "words": len(body.split()),
            "cyclotomic": len(re.findall(r"cyclotomic", body, re.I)),
        })
    matches = sorted((p for p in posts if p["about"]), key=lambda p: p["published_at"])
    state = "yes" if matches else ("else" if posts else "no")

    gaps = [(a.date - b.date).days for a, b in zip(entries, entries[1:])]
    lattice = [e for e in old if is_lattice(e)]
    return {
        "state": state,
        "id": state + ":" + ",".join(sorted(p["entry"].slug for p in posts)),
        "now": now,
        "leaked_at": leaked_at,
        "newest": entries[0],
        "posts": posts,
        "matches": matches,
        "previously": [e for e in old if is_lattice(e) or is_hybrid(e)],
        "last_lattice": lattice[0] if lattice else None,
        "first_lattice": lattice[-1] if lattice else None,
        "longest_gap": max(gaps),
        "entry_count": len(entries),
        "known_count": len(old),
        "first_seen": first_seen,
    }


# ---------------------------------------------------------------- rendering

def esc(value) -> str:
    return html.escape(str(value), quote=True)


def entry_html(config: dict, e: Entry) -> str:
    tags = " ".join("#" + t for t in e.tags)
    parts = [f'<a href="{esc(config["blog_url"] + e.slug)}"><b>{djb_date(e.date)}: {esc(e.title)}</b></a>']
    if e.subtitle:
        parts.append(esc(e.subtitle))
    if tags:
        parts.append(f'<span class="tags">{esc(tags)}</span>')
    return " ".join(parts)


def entry_table(config: dict, entries: list) -> str:
    rows = "\n".join(f"<tr><td>{entry_html(config, e)}</td></tr>" for e in entries)
    return f'<table class="entries" cellspacing="0" cellpadding="0">\n{rows}\n</table>'


def render(config: dict, result: dict) -> dict:
    """The strings that go into template.html."""
    state, now, today = result["state"], result["now"], result["now"].date()
    leaked_at, newest = result["leaked_at"], result["newest"]
    blog_host = re.sub(r"^https?://|/$", "", config["blog_url"])
    blog_link = f'<a href="{esc(config["blog_url"])}">{esc(blog_host)}</a>'

    if state == "yes":
        answer, verdict = "djb has posted.", "djb has posted about the lattice paper."
        first = result["matches"][0]
        took = duration((first["published_at"] - leaked_at).total_seconds())
        facts = [f"It took {took} from the moment the paper's title got out.", f"{first['words']:,} words."]
        if first["cyclotomic"]:
            times = "once" if first["cyclotomic"] == 1 else f"{first['cyclotomic']:,} times"
            facts.append(f"“Cyclotomic” appears {times}.")
        detail = (
            entry_table(config, [p["entry"] for p in result["matches"]])
            + f'\n<p>{" ".join(esc(f) for f in facts)}</p>'
        )
    elif state == "else":
        answer = "djb has posted about something else."
        verdict = "djb has not posted about the lattice paper yet."
        others = [p["entry"] for p in result["posts"]]
        noun = "entry" if len(others) == 1 else "entries"
        detail = (
            f"<p>Not about the lattice paper yet. The new {noun} on {blog_link} "
            f"since the paper's title got out:</p>\n"
            + entry_table(config, others)
        )
    else:
        answer, verdict = "djb has not posted yet.", "djb has not posted about the lattice paper yet."
        ago = (today - newest.date).days
        detail = (
            f"<p>The newest entry on {blog_link} is still the one from {days(ago)} ago:</p>\n"
            + entry_table(config, [newest])
        )

    waits = ""
    if state != "yes":
        rows = [(
            f'<span data-since="{iso(leaked_at)}">{esc(duration((now - leaked_at).total_seconds()))}</span>',
            "since the paper's title got out.",
        )]
        rows.append((
            days((today - newest.date).days),
            f"since his last entry of any kind. The longest gap on record is {days(result['longest_gap'])}.",
        ))
        last, first = result["last_lattice"], result["first_lattice"]
        notes = config.get("notes") or {}

        def with_note(e: Entry) -> str:
            note = notes.get(e.slug, "")
            return entry_html(config, e) + (f" {esc(note)}" if note else "")

        if last:
            rows.append((days((today - last.date).days), f"since his last entry on lattices: {with_note(last)}"))
        if first and first != last:
            rows.append((days((today - first.date).days), f"since his first: {with_note(first)}"))
        body = "\n".join(f'<tr><td class="num">{num}</td><td>{label}</td></tr>' for num, label in rows)
        waits = f'<h2>Still waiting</h2>\n<table class="waits" cellspacing="0" cellpadding="0">\n{body}\n</table>\n<hr>'

    data = status(config, result)
    source = ""
    if config.get("source_url"):
        source = f' <a href="{esc(config["source_url"])}">Source</a>.'
    return {
        "state": state,
        "answer": answer,
        "verdict": esc(verdict),
        "detail": detail,
        "waits": waits,
        "blog_link": blog_link,
        "previously_count": str(len(result["previously"])),
        "previously": entry_table(config, result["previously"]),
        "known_count": str(result["known_count"]),
        "leaked_text": leaked_at.strftime("%Y.%m.%d at %H:%M UTC"),
        "blog_url": esc(config["blog_url"]),
        "og_image": f"og-{state}.png",
        "site_host": esc(re.sub(r"^https?://|/$", "", config["base_url"])),
        "paper_title": esc(config["paper_title"]),
        "paper_title_sha256": esc(config["paper_title_sha256"]),
        "check_minutes": esc(config["check_minutes"]),
        "checked_iso": iso(now),
        "checked_text": now.strftime("%Y.%m.%d %H:%M UTC"),
        "base_url": esc(config["base_url"].rstrip("/")),
        "source": source,
        "icon_color": "%230a7a2f" if state == "yes" else "%23111",
        "icon_letter": "Y" if state == "yes" else "N",
        "data_json": json.dumps(data).replace("<", "\\u003c"),
    }


def status(config: dict, result: dict) -> dict:
    """What goes into status.json; the open page polls it."""
    def post(p):
        e = p["entry"]
        return {
            "url": config["blog_url"] + e.slug,
            "date": e.date.isoformat(),
            "title": e.title,
            "subtitle": e.subtitle,
            "tags": list(e.tags),
            "about_the_paper": p["about"],
            "first_seen": iso(p["published_at"]),
            "words": p["words"],
        }
    return {
        "state": result["state"],
        "id": result["id"],
        "checked_at": iso(result["now"]),
        "leaked_at": iso(result["leaked_at"]),
        "check_minutes": config["check_minutes"],
        "new_entries": [post(p) for p in result["posts"]],
        "first_seen": result["first_seen"],
    }


def build(config: dict, result: dict, out: Path) -> None:
    values = render(config, result)
    page = (ROOT / "template.html").read_text(encoding="utf-8")
    page = re.sub(r"\{\{(\w+)\}\}", lambda m: values[m.group(1)], page)
    staging = out.with_name(out.name + ".tmp")
    if staging.exists():
        shutil.rmtree(staging)
    shutil.copytree(ROOT / "static", staging)
    (staging / "index.html").write_text(page, encoding="utf-8")
    (staging / "status.json").write_text(json.dumps(status(config, result), indent=1) + "\n", encoding="utf-8")
    if out.exists():
        shutil.rmtree(out)
    staging.rename(out)


def load_previous(source: str, user_agent: str) -> dict:
    """The last published status.json, which remembers when each new entry was
    first seen. Missing or unreadable is fine."""
    if not source:
        return {}
    try:
        if re.match(r"https?://", source):
            raw = fetch(source, user_agent, tries=1)
        else:
            raw = Path(source).read_text(encoding="utf-8")
        data = json.loads(raw)
        return data if isinstance(data, dict) else {}
    except (CheckFailed, OSError, ValueError):
        return {}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--out", type=Path, default=ROOT / "dist")
    parser.add_argument("--fixtures", type=Path, help="read the blog from this directory instead of the network")
    parser.add_argument("--previous", default="", help="URL or path of the last published status.json")
    parser.add_argument("--now", help="pretend it is this time (ISO 8601), for testing")
    args = parser.parse_args(argv)

    config = json.loads((ROOT / "site.json").read_text(encoding="utf-8"))
    user_agent = f"has-djb-posted-checker (+{config['base_url']})"
    now = parse_time(args.now) if args.now else dt.datetime.now(UTC)
    if now is None:
        parser.error("--now is not an ISO 8601 time")
    try:
        result = check(
            config,
            Blog(config["blog_url"], user_agent, args.fixtures),
            now.replace(microsecond=0),
            load_previous(args.previous, user_agent),
        )
    except CheckFailed as e:
        print(f"check failed, leaving {args.out} alone: {e}", file=sys.stderr)
        return 1
    build(config, result, args.out)
    print(f"{result['state']}: {result['entry_count']} entries, {len(result['posts'])} new, "
          f"{len(result['matches'])} about the paper")
    return 0


if __name__ == "__main__":
    sys.exit(main())
