from datetime import UTC, datetime

import pytest

from app.core.exceptions import FetchError
from app.research.feeds import parse_feed, plain_text

pytestmark = pytest.mark.unit

RSS = b"""<?xml version="1.0"?>
<rss version="2.0"><channel><title>Lab</title>
<item><title>Agents &amp; tools</title><link>https://lab.example/a</link>
<description>&lt;p&gt;We release an &lt;b&gt;agent&lt;/b&gt; SDK.&lt;/p&gt;</description>
<pubDate>Wed, 03 Dec 2026 10:00:00 GMT</pubDate></item>
<item><title>No link</title><description>skipped</description></item>
<item><title>Bad date</title><link>https://lab.example/b</link><pubDate>someday</pubDate></item>
</channel></rss>"""

ATOM = b"""<?xml version="1.0"?>
<feed xmlns="http://www.w3.org/2005/Atom">
<entry><title>Paper</title><id>http://arxiv.org/abs/2612.00001v2</id>
<link rel="alternate" href="http://arxiv.org/abs/2612.00001v2"/>
<link rel="related" href="http://arxiv.org/pdf/2612.00001v2"/>
<summary>  Long   abstract text. </summary><published>2026-12-03T08:00:00Z</published></entry>
<entry><title>Id only</title><id>https://example.org/x</id><updated>2026-12-02T00:00:00</updated></entry>
</feed>"""


def test_parses_rss_items() -> None:
    first, bad_date = parse_feed(RSS)
    assert first.title == "Agents & tools"
    assert first.link == "https://lab.example/a"
    assert first.summary == "We release an agent SDK."
    assert first.published == datetime(2026, 12, 3, 10, tzinfo=UTC)
    assert bad_date.published is None


def test_parses_atom_entries_preferring_alternate_link() -> None:
    paper, id_only = parse_feed(ATOM)
    assert paper.link == "http://arxiv.org/abs/2612.00001v2"
    assert paper.summary == "Long abstract text."
    assert paper.published == datetime(2026, 12, 3, 8, tzinfo=UTC)
    assert id_only.link == "https://example.org/x"
    assert id_only.published == datetime(2026, 12, 2, tzinfo=UTC)  # naive treated as UTC


def test_entity_expansion_attack_is_rejected() -> None:
    bomb = b"""<?xml version="1.0"?><!DOCTYPE lolz [<!ENTITY lol "lol">
    <!ENTITY lol2 "&lol;&lol;&lol;&lol;&lol;">]><rss><channel><item>
    <title>&lol2;</title><link>https://x.example</link></item></channel></rss>"""
    with pytest.raises(FetchError, match="safe XML parser"):
        parse_feed(bomb)


def test_external_entity_is_rejected() -> None:
    xxe = b"""<?xml version="1.0"?><!DOCTYPE r [<!ENTITY x SYSTEM "file:///etc/passwd">]>
    <rss><channel><item><title>&x;</title><link>https://x.example</link></item></channel></rss>"""
    with pytest.raises(FetchError):
        parse_feed(xxe)


def test_malformed_xml_raises_fetch_error() -> None:
    with pytest.raises(FetchError, match="not well-formed"):
        parse_feed(b"<rss><channel>")


def test_plain_text_truncates_and_handles_empty() -> None:
    assert plain_text(None) == ""
    assert plain_text("<p>a</p>" * 10, limit=5) == "a a a"


def test_atom_entry_without_any_link_is_skipped_and_empty_date_is_none() -> None:
    feed = b"""<?xml version="1.0"?><feed xmlns="http://www.w3.org/2005/Atom">
    <entry><title>orphan</title><published></published></entry>
    <entry><title>kept</title><id>https://example.org/k</id>
    <published> </published></entry></feed>"""
    (entry,) = parse_feed(feed)
    assert entry.title == "kept"
    assert entry.published is None


def test_rss_item_without_date_has_none() -> None:
    feed = b"<rss><channel><item><title>t</title><link>https://x.example/a</link></item></channel></rss>"
    assert parse_feed(feed)[0].published is None
