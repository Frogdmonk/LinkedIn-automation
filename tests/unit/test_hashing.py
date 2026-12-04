import pytest

from app.core.hashing import (
    canonicalize_url,
    content_hash,
    normalize_text,
    normalized_text_hash,
)

pytestmark = pytest.mark.unit


class TestContentHash:
    def test_is_deterministic_sha256_hex(self) -> None:
        digest = content_hash("Agentic AI reliability")
        assert digest == content_hash("Agentic AI reliability")
        assert len(digest) == 64
        assert all(c in "0123456789abcdef" for c in digest)

    def test_any_edit_changes_hash(self) -> None:
        assert content_hash("Approved text") != content_hash("Approved text ")


class TestNormalizeText:
    def test_folds_case_whitespace_and_unicode(self) -> None:
        # NFKC turns the "fi" ligature (U+FB01) and full-width "RAG" into plain ASCII.
        ligature_fi = chr(0xFB01)
        fullwidth_rag = "".join(chr(ord(c) + 0xFEE0) for c in "RAG")
        tab, newline = chr(9), chr(10)
        raw = f"  {ligature_fi}ne{tab}{fullwidth_rag}{newline}{newline}Pipelines  "
        assert normalize_text(raw) == "fine rag pipelines"

    def test_strips_urls(self) -> None:
        assert normalize_text("Read https://example.com/a?b=1 now") == "read now"

    def test_reposted_copy_with_cosmetic_changes_hashes_equal(self) -> None:
        original = "LLM agents need guardrails.\n\nHere is why: https://t.co/x"
        repost = "llm agents   need guardrails. here is why:"
        assert normalized_text_hash(original) == normalized_text_hash(repost)

    def test_different_content_hashes_differ(self) -> None:
        assert normalized_text_hash("RAG is useful") != normalized_text_hash("RAG is overrated")


class TestCanonicalizeUrl:
    @pytest.mark.parametrize(
        ("raw", "expected"),
        [
            (
                "https://WWW.LinkedIn.com/posts/x_activity-1/?utm_source=share&utm_medium=web",
                "https://linkedin.com/posts/x_activity-1",
            ),
            ("https://example.com", "https://example.com/"),
            ("https://example.com:443/a/#section", "https://example.com/a"),
            ("http://example.com:8080/a", "http://example.com:8080/a"),
            ("https://example.com/a?b=2&a=1&fbclid=xyz", "https://example.com/a?a=1&b=2"),
            ("https://github.com/o/r?ref=main", "https://github.com/o/r?ref=main"),
            ("https://[2001:db8::1]:8443/x", "https://[2001:db8::1]:8443/x"),
        ],
    )
    def test_canonical_form(self, raw: str, expected: str) -> None:
        assert canonicalize_url(raw) == expected

    def test_equivalent_urls_share_canonical_form(self) -> None:
        a = "https://www.example.com/post/?trk=feed&id=7"
        b = "https://example.com/post?id=7#comments"
        assert canonicalize_url(a) == canonicalize_url(b)

    @pytest.mark.parametrize(
        "bad", ["example.com/a", "ftp://example.com/a", "https://", "https://example.com:99999/"]
    )
    def test_rejects_non_http_urls(self, bad: str) -> None:
        with pytest.raises(ValueError, match="URL"):
            canonicalize_url(bad)
