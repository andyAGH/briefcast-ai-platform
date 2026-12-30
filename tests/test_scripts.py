import unittest

from tools.extract import extract, get
from tools.scripts import call, validate


class EvidenceTests(unittest.TestCase):
    def setUp(self):
        self.body = (
            '<p>Outside</p><div class="articleBody"><p>One <b>word</b></p>'
            "<p>Two</p><li>Three</li><p>Four</p><script>untrusted</script>"
            '<div class="article-callout"><p>Ad</p></div></div>'
        )

    def test_scope(self):
        self.assertEqual(extract(self.body, "articleBody"), ["One word", "Two", "Three", "Four"])

    def test_paywall(self):
        with self.assertRaises(ValueError):
            extract("Subscribe to continue reading" + self.body, "articleBody")

    def test_wrong_container(self):
        with self.assertRaises(ValueError):
            extract(self.body, "article-body")

    def test_block_unreviewed(self):
        with self.assertRaises(ValueError):
            get("https://example.invalid/")

    def test_budget(self):
        with self.assertRaises(ValueError):
            call(None, "X" * 5000)

    def test_missing_analysis(self):
        with self.assertRaises(ValueError):
            validate(dict(opening="welcome", title="topic", first="one", second="two"))

    def test_reject_url(self):
        with self.assertRaises(ValueError):
            validate(
                dict(
                    opening="hello",
                    title="topic",
                    first="one",
                    second="two",
                    analysis="https://example.invalid",
                )
            )
