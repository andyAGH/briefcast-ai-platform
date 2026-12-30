"""Offline checks for public inputs and private feed responses."""

import hashlib
import os
import unittest
from unittest.mock import patch

from briefcast.delivery import private_feed
from briefcast.sources import daily, rights


class SecurityTests(unittest.TestCase):
    def test_transport_policy_before_dns(self):
        with patch.object(daily.socket, "getaddrinfo") as lookup:
            for url in (
                "http://news.invalid",
                "https://user@news.invalid",
                "https://news.invalid:81",
            ):
                with self.assertRaises(ValueError):
                    daily.require_public_https(url)
            lookup.assert_not_called()

    def test_all_addresses_must_be_public(self):
        public = (None, None, None, None, ("1.1.1.1", 443))
        private = (None, None, None, None, ("::1", 443))
        with patch.object(daily.socket, "getaddrinfo") as lookup:
            for addresses in ([], [public, private]):
                lookup.return_value = addresses
                with self.assertRaises(ValueError):
                    daily.require_public_https("https://news.invalid")
            lookup.return_value = [public]
            daily.require_public_https("https://news.invalid")

    def test_feed_policy_is_shared(self):
        for encoding in ("utf-8", "utf-16"):
            body = "<!DOCTYPE rss><rss><channel /></rss>".encode(encoding)
            with self.assertRaises(ValueError):
                daily.parse("test", body)
            with self.assertRaises(ValueError):
                list(rights.licensed_items(body))

    def test_invalid_destination_cannot_use_cached_evidence(self):
        notes = {"sample": {"url": "http://news.invalid"}}
        with patch.object(rights.http, "build_opener") as opener:
            rights.refresh(notes, ["sample"])
            opener.assert_not_called()
        self.assertFalse(notes)

    def test_feed_and_media_credentials_are_separate(self):
        env = {
            "FEED_HASH": hashlib.sha256(b"example").hexdigest(),
            "MEDIA_HASH": hashlib.sha256(b"sample").hexdigest(),
        }
        with patch.dict(os.environ, env):
            for path in ("example/show.html", "sample/feed.xml", "/feed.xml", "sample/"):
                event = dict(
                    requestContext={"http": {"method": "GET"}}, rawPath="/technology/" + path
                )
                response = private_feed.serve(event)
                self.assertEqual(response["statusCode"], 404)
                self.assertEqual(response["headers"]["referrer-policy"], "no-referrer")
                self.assertEqual(response["headers"]["cache-control"], "private, no-store")
