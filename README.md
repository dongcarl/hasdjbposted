# Has djb posted about the lattice paper yet?

A one-page site that answers that question by reading the index of
<https://blog.cr.yp.to/> every 10 minutes. Not affiliated with D. J. Bernstein.

## How it decides

`check.py` reads the blog's index and compares it with `known-posts.txt`, the
47 entries that existed when the paper's title got out. Every entry not in that
list is new, whatever date it carries. A new entry makes the answer **Yes** if

- its text names the paper (Anthropic, quasi-polynomial, power-of-two
  cyclotomic), or
- its title, subtitle or tags are about lattices (lattice, Kyber, ML-KEM,
  ML-DSA, Falcon, NTRU, cyclotomic).

Any other new entry leaves the answer at **No** and is listed as "about
something else".

If the blog cannot be read, or its index no longer parses, the script exits
with an error and leaves the published page alone. The page then says the
checker is stuck once the last successful look is 90 minutes old.

To overrule the script for one entry, add it to `overrides` in `site.json`:

```json
"overrides": { "20261202-example.html": true }
```

## Run it

```sh
python3 check.py                      # reads the live blog, writes dist/
python3 -m unittest discover -s tests # tests, no network
```

Python 3.9 or newer, standard library only.

## Settings

`site.json` holds the site's address (`base_url`), an optional link to the
source (`source_url`), and the time the title got out (`leaked_at`), which is
where the clock on the page starts.

## Link preview images

`static/og-no.png` and `static/og-yes.png` are screenshots of `og.html`:

```sh
chrome --headless=new --hide-scrollbars --window-size=1200,630 \
  --screenshot=static/og-no.png "file://$PWD/og.html#no"
chrome --headless=new --hide-scrollbars --window-size=1200,630 \
  --screenshot=static/og-yes.png "file://$PWD/og.html#yes"
```

## Deploying

`.github/workflows/check.yml` runs the check every 10 minutes and publishes
`dist/` to GitHub Pages. GitHub may start scheduled runs late, and it switches
schedules off in a repository that has seen no activity for 60 days.
