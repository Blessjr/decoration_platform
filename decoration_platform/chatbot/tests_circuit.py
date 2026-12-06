"""AI provider circuit breaker and retry behaviour."""
from unittest import mock
from urllib.error import HTTPError, URLError

from django.core.cache import cache
from django.test import TestCase, override_settings

from . import engine


@override_settings(
    ANTHROPIC_API_KEY="test-key",
    OPENAI_API_KEY="",
    CHATBOT_AI_FAILURE_THRESHOLD=2,
    CHATBOT_AI_COOLDOWN_SECONDS=60,
)
class AICircuitBreakerTests(TestCase):
    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)

    def test_provider_failure_falls_back_then_opens_the_circuit(self):
        with mock.patch.object(engine, "_post_json", side_effect=URLError("down")) as post:
            first = engine.answer("hello")
            second = engine.answer("hello")
            self.assertNotEqual(first["source"], "ai")
            self.assertNotEqual(second["source"], "ai")
            self.assertTrue(engine.ai_circuit_open())

            calls = post.call_count
            third = engine.answer("hello")

        self.assertEqual(third["source"], "intent")
        self.assertEqual(post.call_count, calls)  # no provider call while open

    def test_success_clears_the_failure_counter(self):
        payload = {"content": [{"type": "text", "text": "Hello from AI"}], "stop_reason": "end_turn"}
        with mock.patch.object(engine, "_post_json", return_value=payload) as post:
            result = engine.answer("hello")
        self.assertEqual(result["source"], "ai")
        self.assertEqual(result["reply"], "Hello from AI")
        self.assertEqual(post.call_count, 1)  # no retry needed
        self.assertFalse(engine.ai_circuit_open())

    def test_server_error_is_retried_once(self):
        error = HTTPError("https://api.anthropic.com", 503, "unavailable", {}, None)
        with mock.patch("urllib.request.urlopen", side_effect=error) as urlopen:
            with self.assertRaises(HTTPError):
                engine._post_json("https://api.anthropic.com/v1/messages", {}, {})
        self.assertEqual(urlopen.call_count, 2)

    def test_client_error_is_not_retried(self):
        error = HTTPError("https://api.anthropic.com", 401, "unauthorised", {}, None)
        with mock.patch("urllib.request.urlopen", side_effect=error) as urlopen:
            with self.assertRaises(HTTPError):
                engine._post_json("https://api.anthropic.com/v1/messages", {}, {})
        self.assertEqual(urlopen.call_count, 1)
