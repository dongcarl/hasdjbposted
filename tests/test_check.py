"""Run with: python3 -m unittest discover -s tests

The fixtures are a saved copy of the real index and feed. New entries are
invented here and are obviously not his.
"""

import datetime as dt
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import check  # noqa: E402

FIXTURES = Path(__file__).resolve().parent / "fixtures"
NOW = dt.datetime(2026, 12, 3, 9, 0, tzinfo=check.UTC)
CONFIG = json.loads((ROOT / "site.json").read_text(encoding="utf-8"))

POST = """<html><body>
<h1>The cr.yp.to <a href="index.html">blog</a></h1>
<hr>
<div class="nav">
<details><summary>Table of contents</summary>
<table>
<tr><td><a href=20260630-risk.html><b>2026.06.30: Understanding lattice risks:</b></a> Anthropic is not named here, but the navigation must not count anyway.</td></tr>
</table>
</details>
</div>
<hr>
<h2>%s</h2>
<p>%s</p><hr><font size=1><b>Version:</b>
This is version 2026.12.02 of the test web page.
</font></body>
</html>
"""


class Blog:
    """A copy of the fixtures in a temporary directory, with entries added."""

    def __init__(self, case):
        self.dir = Path(tempfile.mkdtemp())
        case.addCleanup(shutil.rmtree, self.dir)
        for f in FIXTURES.iterdir():
            shutil.copy(f, self.dir / f.name)

    def add(self, slug, date, title, rest, body, pub_date=None):
        index = self.dir / "index.html"
        row = f"<tr><td><a href={slug} accesskey=j><b>{date}: {title}</b></a> {rest}</td></tr>\n"
        marker = "<tr><td><a href=20260814-update.html"
        page = index.read_text(encoding="utf-8")
        assert marker in page
        index.write_text(page.replace(marker, row + marker, 1), encoding="utf-8")
        (self.dir / slug).write_text(POST % (title, body), encoding="utf-8")
        if pub_date:
            feed = self.dir / "feed.application=xml"
            item = (f"<item>\n<title>{title}</title>\n<link>http://blog.cr.yp.to/{slug}</link>\n"
                    f"<pubDate>{pub_date}</pubDate>\n</item>\n")
            feed.write_text(feed.read_text(encoding="utf-8").replace("<item>", item + "<item>", 1), encoding="utf-8")
        return self

    def check(self, config=CONFIG, previous=None, now=NOW):
        blog = check.Blog(config["blog_url"], "test", self.dir)
        return check.check(config, blog, now, previous or {})


class ParseTest(unittest.TestCase):
    def test_real_index(self):
        entries = check.parse_index((FIXTURES / "index.html").read_text(encoding="utf-8"))
        self.assertEqual(len(entries), 47)
        newest = entries[0]
        self.assertEqual(newest.slug, "20260814-update.html")
        self.assertEqual(newest.date, dt.date(2026, 8, 14))
        self.assertEqual(newest.title, "NSA and IETF, part 9:")
        self.assertEqual(newest.subtitle, "An update.")
        self.assertEqual(newest.tags, ("pqcrypto", "hybrids", "nsa", "ietf", "procedures"))
        oldest = entries[-1]
        self.assertEqual(oldest.title, "Entropy Attacks!")
        self.assertEqual(oldest.tags, ())

    def test_post_text_leaves_out_navigation_and_version(self):
        text = check.post_text(POST % ("A title", "The body."))
        self.assertEqual(text, "A title The body.")

    def test_feed_times(self):
        times = check.feed_times((FIXTURES / "feed.application=xml").read_text(encoding="utf-8"))
        self.assertEqual(times["20260814-update.html"], dt.datetime(2026, 8, 14, 18, 42, 43, tzinfo=check.UTC))


class StateTest(unittest.TestCase):
    def test_nothing_new_is_no(self):
        result = Blog(self).check()
        self.assertEqual(result["state"], "no")
        self.assertEqual(result["posts"], [])
        self.assertEqual(result["newest"].slug, "20260814-update.html")
        self.assertEqual(result["longest_gap"], 541)
        self.assertEqual(result["last_lattice"].slug, "20260630-risk.html")
        self.assertEqual(result["first_lattice"].slug, "20140213-ideal.html")
        listed = [e.slug for e in result["previously"]]
        self.assertEqual(len(listed), 17)
        for slug in ("20260630-risk.html", "20231003-countcorrectly.html", "20251004-weakened.html",
                     "20240102-hybrid.html", "20140213-ideal.html"):
            self.assertIn(slug, listed)
        for slug in ("20260619-euroqci.html", "20250423-mceliece.html", "20220129-plagiarism.html",
                     "20171017-collisions.html"):
            self.assertNotIn(slug, listed)

    def test_new_entry_about_something_else(self):
        blog = Blog(self).add("20261201-test.html", "2026.12.01", "A test entry about compilers:",
                              "Nothing to see. #compilers", "Compilers are fine.")
        result = blog.check()
        self.assertEqual(result["state"], "else")
        self.assertEqual(len(result["posts"]), 1)
        self.assertEqual(result["matches"], [])

    def test_lattice_title_is_yes(self):
        blog = Blog(self).add("20261202-test.html", "2026.12.02", "A test entry about lattices:",
                              "Rings. #testing", "Short body.")
        self.assertEqual(blog.check()["state"], "yes")

    def test_lattice_tag_is_yes(self):
        blog = Blog(self).add("20261202-test.html", "2026.12.02", "A test entry:",
                              "Rings. #cyclotomics", "Short body.")
        self.assertEqual(blog.check()["state"], "yes")

    def test_naming_the_paper_in_the_body_is_yes(self):
        for body in ("As Anthropic wrote.", "A quasi-polynomial algorithm.", "Power-of-2 cyclotomic rings."):
            blog = Blog(self).add("20261202-test.html", "2026.12.02", "NSA and IETF, test part:",
                                  "More. #pqcrypto #hybrids", body)
            self.assertEqual(blog.check()["state"], "yes", body)

    def test_pqcrypto_alone_is_not_enough(self):
        blog = Blog(self).add("20261202-test.html", "2026.12.02", "NSA and IETF, test part:",
                              "More. #pqcrypto #hybrids", "Voting procedures.")
        self.assertEqual(blog.check()["state"], "else")

    def test_backdated_entry_still_counts_as_new(self):
        blog = Blog(self).add("20261101-test.html", "2026.11.01", "A test entry about Kyber:",
                              "Old date. #testing", "Short body.")
        self.assertEqual(blog.check()["state"], "yes")

    def test_overrides_win_both_ways(self):
        blog = Blog(self).add("20261202-test.html", "2026.12.02", "A test entry about lattices:",
                              "Rings. #lattices", "Anthropic.")
        config = dict(CONFIG, overrides={"20261202-test.html": False})
        self.assertEqual(blog.check(config)["state"], "else")
        blog = Blog(self).add("20261202-test.html", "2026.12.02", "A test entry about compilers:",
                              "Nothing. #compilers", "Nothing.")
        config = dict(CONFIG, overrides={"20261202-test.html": True})
        self.assertEqual(blog.check(config)["state"], "yes")

    def test_published_time_prefers_the_earliest_known(self):
        blog = Blog(self).add("20261202-test.html", "2026.12.02", "A test entry about lattices:", "Rings.",
                              "Body.", pub_date="02 Dec 2026 18:00:00 -0000")
        post = blog.check()["posts"][0]
        self.assertEqual(post["published_at"], dt.datetime(2026, 12, 2, 18, 0, tzinfo=check.UTC))
        earlier = {"first_seen": {"20261202-test.html": "2026-12-02T17:50:00Z"}}
        result = blog.check(previous=earlier)
        self.assertEqual(result["posts"][0]["published_at"], dt.datetime(2026, 12, 2, 17, 50, tzinfo=check.UTC))
        self.assertEqual(result["first_seen"]["20261202-test.html"], "2026-12-02T17:50:00Z")

    def test_without_feed_or_memory_first_seen_is_now(self):
        blog = Blog(self).add("20261202-test.html", "2026.12.02", "A test entry about lattices:", "Rings.", "Body.")
        (blog.dir / "feed.application=xml").unlink()
        self.assertEqual(blog.check()["posts"][0]["published_at"], NOW)


class FailureTest(unittest.TestCase):
    def test_unrecognisable_index_fails(self):
        blog = Blog(self)
        (blog.dir / "index.html").write_text("<html><body>Maintenance.</body></html>", encoding="utf-8")
        with self.assertRaises(check.CheckFailed):
            blog.check()

    def test_unreadable_new_entry_fails(self):
        blog = Blog(self).add("20261202-test.html", "2026.12.02", "A test entry:", "Rings.", "Body.")
        (blog.dir / "20261202-test.html").unlink()
        with self.assertRaises(check.CheckFailed):
            blog.check()

    def test_failed_check_leaves_the_built_site_alone(self):
        out = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, out)
        dist = out / "dist"
        self.assertEqual(check.main(["--fixtures", str(FIXTURES), "--out", str(dist), "--now", "2026-12-03T09:00:00Z"]), 0)
        before = (dist / "index.html").read_text(encoding="utf-8")
        empty = out / "empty"
        empty.mkdir()
        self.assertEqual(check.main(["--fixtures", str(empty), "--out", str(dist)]), 1)
        self.assertEqual((dist / "index.html").read_text(encoding="utf-8"), before)


class RenderTest(unittest.TestCase):
    def build(self, blog):
        out = blog.dir / "dist"
        check.build(CONFIG, blog.check(), out)
        return (out / "index.html").read_text(encoding="utf-8"), json.loads((out / "status.json").read_text())

    def test_no(self):
        page, status = self.build(Blog(self))
        self.assertIn('<h1 class="answer">djb has not posted yet.</h1>', page)
        self.assertIn("<title>djb has not posted yet.</title>", page)
        self.assertIn("og-no.png", page)
        self.assertIn("Still waiting", page)
        self.assertIn('<a href="https://blog.cr.yp.to/20251004-weakened.html">raising the alarm</a>', page)
        self.assertIn('href="https://blog.cr.yp.to/20260630-risk.html">riskier than advertised</a>', page)
        self.assertIn("rank &gt;=2 module structure", page)
        self.assertIn("It ends by proposing NTRU Prime", page)
        self.assertNotIn("{{", page)
        self.assertEqual(status["state"], "no")

    def test_yes(self):
        blog = Blog(self).add("20261202-test.html", "2026.12.02", "A test entry about lattices:", "Rings. #lattices",
                              "cyclotomic " * 3, pub_date="02 Dec 2026 15:10:00 -0000")
        page, status = self.build(blog)
        self.assertIn('<h1 class="answer">djb has posted.</h1>', page)
        self.assertIn("It took 2 days, 3 hours from the moment", page)
        self.assertIn("“Cyclotomic” appears 3 times.", page)
        self.assertIn("og-yes.png", page)
        self.assertNotIn("Still waiting", page)
        self.assertEqual(status["id"], "yes:20261202-test.html")
        self.assertTrue(status["new_entries"][0]["about_the_paper"])

    def test_else(self):
        blog = Blog(self).add("20261201-test.html", "2026.12.01", "A test entry about compilers:", "Nothing.", "Body.")
        page, status = self.build(blog)
        self.assertIn('<h1 class="answer">djb has posted about something else.</h1>', page)
        self.assertIn("Not about the lattice paper yet.", page)
        self.assertIn("og-else.png", page)
        self.assertEqual(status["state"], "else")

    def test_blog_text_is_escaped(self):
        blog = Blog(self).add("20261201-test.html", "2026.12.01", "A &lt;script&gt;alert(1)&lt;/script&gt; entry:",
                              "&quot;Quoted&quot; #x", "Body.")
        page, _ = self.build(blog)
        self.assertNotIn("<script>alert(1)", page)
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", page)


if __name__ == "__main__":
    unittest.main()
