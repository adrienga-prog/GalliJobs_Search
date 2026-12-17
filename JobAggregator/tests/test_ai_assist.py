"""Tests de l'assistant IA facultatif et du générateur de mots-clés web.

Lancer : python tests/test_ai_assist.py
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import ai_assist
import config
import webapp


class AiTestCase(unittest.TestCase):
    """Isole les réglages globaux de l'IA dans un dossier temporaire."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.data_dir = Path(self._tmp.name)
        patches = [
            mock.patch.object(config, "DATA_DIR", self.data_dir),
            mock.patch.dict(os.environ, {ai_assist.ENV_API_KEY: ""}),
        ]
        for patcher in patches:
            patcher.start()
            self.addCleanup(patcher.stop)

    def write_settings(self, data: dict) -> None:
        ai_assist.settings_path().write_text(
            json.dumps(data), encoding="utf-8"
        )


class SettingsTests(AiTestCase):
    def test_defaults_without_file(self) -> None:
        settings = ai_assist.load_settings()

        self.assertEqual(settings["base_url"], ai_assist.DEFAULTS["base_url"])
        self.assertEqual(settings["model"], ai_assist.DEFAULTS["model"])
        self.assertEqual(
            settings["timeout_seconds"], ai_assist.DEFAULTS["timeout_seconds"]
        )

    def test_save_settings_strips_trailing_slash(self) -> None:
        state = ai_assist.save_settings(
            base_url="http://127.0.0.1:11434/v1/", model="mistral", timeout_seconds=30
        )

        self.assertTrue(ai_assist.settings_path().exists())
        self.assertEqual(state["base_url"], "http://127.0.0.1:11434/v1")
        self.assertEqual(state["model"], "mistral")
        self.assertEqual(state["timeout_seconds"], 30.0)
        # Serveur local : aucune clé nécessaire.
        self.assertTrue(state["ready"])
        self.assertTrue(state["local"])

    def test_save_settings_rejects_invalid_url(self) -> None:
        with self.assertRaises(ValueError):
            ai_assist.save_settings(base_url="api.openai.com/v1")

    def test_timeout_is_clamped(self) -> None:
        state = ai_assist.save_settings(timeout_seconds=5000)
        self.assertEqual(state["timeout_seconds"], 180.0)
        state = ai_assist.save_settings(timeout_seconds=1)
        self.assertEqual(state["timeout_seconds"], 5.0)

    def test_remote_provider_needs_key(self) -> None:
        ai_assist.save_settings(base_url="https://api.openai.com/v1")
        self.assertFalse(ai_assist.ready())

        state = ai_assist.save_api_key("sk-test")
        self.assertTrue(state["ready"])
        self.assertTrue(state["key_configured"])

        state = ai_assist.save_api_key("")
        self.assertFalse(state["ready"])
        self.assertFalse(state["key_configured"])

    def test_environment_key_has_priority(self) -> None:
        ai_assist.save_api_key("file-key")
        with mock.patch.dict(os.environ, {ai_assist.ENV_API_KEY: "env-key"}):
            self.assertEqual(ai_assist.api_key(), "env-key")
            state = ai_assist.public_state()
            self.assertTrue(state["env_key"])
            self.assertNotIn("env-key", json.dumps(state))

    def test_public_state_never_contains_the_key(self) -> None:
        ai_assist.save_api_key("secret-value")
        state = ai_assist.public_state()

        self.assertTrue(state["key_configured"])
        self.assertNotIn("secret-value", json.dumps(state))
        self.assertEqual(len(state["presets"]), len(ai_assist.PRESETS))


class ParsingTests(unittest.TestCase):
    def test_clean_keywords_normalizes_dedupes_and_caps(self) -> None:
        values = ["Archviz", "ARCHVIZ", "archviz ", "Architectural Visualization",
                  "3D", "", "a", "C++"]
        cleaned = ai_assist._clean_keywords(values)

        self.assertEqual(
            cleaned, ["archviz", "architectural visualization", "3d"]
        )

    def test_clean_keywords_caps_the_list(self) -> None:
        cleaned = ai_assist._clean_keywords([f"mot{i}" for i in range(200)])
        self.assertEqual(len(cleaned), ai_assist.MAX_KEYWORDS)

    def test_clean_keywords_accepts_a_single_string(self) -> None:
        self.assertEqual(ai_assist._clean_keywords("Unreal Engine"), ["unreal engine"])
        self.assertEqual(ai_assist._clean_keywords(None), [])

    def test_extract_json_with_fence_and_text(self) -> None:
        text = "Voici :\n```json\n{\"keywords\": [\"blender\"]}\n```\nBonne journée."
        self.assertEqual(
            ai_assist._extract_json(text), {"keywords": ["blender"]}
        )

    def test_extract_json_without_fence(self) -> None:
        text = 'Réponse {"keywords": [], "reject_keywords": ["vente"]} fin'
        self.assertEqual(
            ai_assist._extract_json(text),
            {"keywords": [], "reject_keywords": ["vente"]},
        )

    def test_extract_json_rejects_invalid_payload(self) -> None:
        with self.assertRaises(ai_assist.AIAssistError):
            ai_assist._extract_json("aucun json ici")
        with self.assertRaises(ai_assist.AIAssistError):
            ai_assist._extract_json('{"keywords": [')

    def test_endpoint(self) -> None:
        self.assertEqual(
            ai_assist._endpoint("https://api.openai.com/v1"),
            "https://api.openai.com/v1/chat/completions",
        )
        self.assertEqual(
            ai_assist._endpoint("http://127.0.0.1:11434/v1/chat/completions"),
            "http://127.0.0.1:11434/v1/chat/completions",
        )


class FakeResponse:
    """Fausse réponse HTTP, suffisante pour _post_chat."""

    def __init__(
        self, status_code: int = 200, payload: dict | None = None, text: str = ""
    ) -> None:
        self.status_code = status_code
        self._payload = payload
        self.text = text

    def json(self) -> dict:
        if self._payload is None:
            raise ValueError("pas de JSON")
        return self._payload


def chat_payload(content: str) -> dict:
    return {"choices": [{"message": {"content": content}}]}


class ChatTests(AiTestCase):
    def test_success_returns_content(self) -> None:
        response = FakeResponse(payload=chat_payload("  OK  "))
        with mock.patch.object(
            ai_assist.requests, "post", return_value=response
        ) as post:
            self.assertEqual(
                ai_assist._post_chat([{"role": "user", "content": "x"}]),
                "  OK  ",
            )

        url = post.call_args.args[0]
        self.assertEqual(url, "https://api.openai.com/v1/chat/completions")
        self.assertNotIn("Authorization", post.call_args.kwargs["headers"])

    def test_key_is_sent_in_authorization_header(self) -> None:
        ai_assist.save_api_key("sk-secret")
        response = FakeResponse(payload=chat_payload("OK"))
        with mock.patch.object(
            ai_assist.requests, "post", return_value=response
        ) as post:
            ai_assist._post_chat([{"role": "user", "content": "x"}])

        self.assertEqual(
            post.call_args.kwargs["headers"]["Authorization"], "Bearer sk-secret"
        )

    def test_401_is_reported_clearly(self) -> None:
        with mock.patch.object(
            ai_assist.requests, "post", return_value=FakeResponse(401, text="no")
        ):
            with self.assertRaises(ai_assist.AIAssistError) as raised:
                ai_assist._post_chat([{"role": "user", "content": "x"}])
        self.assertIn("401", str(raised.exception))

    def test_400_retries_without_json_mode(self) -> None:
        with mock.patch.object(
            ai_assist.requests,
            "post",
            side_effect=[
                FakeResponse(400, text="response_format unsupported"),
                FakeResponse(payload=chat_payload("OK")),
            ],
        ) as post:
            self.assertEqual(
                ai_assist._post_chat([{"role": "user", "content": "x"}]), "OK"
            )

        first, second = post.call_args_list
        self.assertIn("response_format", first.kwargs["json"])
        self.assertNotIn("response_format", second.kwargs["json"])

    def test_network_error_is_wrapped(self) -> None:
        with mock.patch.object(
            ai_assist.requests,
            "post",
            side_effect=ai_assist.requests.RequestException("boom"),
        ):
            with self.assertRaises(ai_assist.AIAssistError) as raised:
                ai_assist._post_chat([{"role": "user", "content": "x"}])
        self.assertIn("Connexion à l'IA impossible", str(raised.exception))

    def test_content_blocks_are_joined(self) -> None:
        payload = {
            "choices": [{"message": {"content": [{"text": "a"}, {"text": "b"}]}}]
        }
        with mock.patch.object(
            ai_assist.requests, "post", return_value=FakeResponse(payload=payload)
        ):
            self.assertEqual(
                ai_assist._post_chat([{"role": "user", "content": "x"}]), "ab"
            )


class GenerateTests(AiTestCase):
    def test_requires_a_ready_assistant(self) -> None:
        ai_assist.save_settings(base_url="https://api.openai.com/v1")
        self.assertFalse(ai_assist.ready())
        with self.assertRaises(ai_assist.AIAssistError):
            ai_assist.generate_keywords(["3D Artist"])

    def test_prompt_contains_terms_context_and_no_key(self) -> None:
        ai_assist.save_settings(base_url="https://api.openai.com/v1")
        ai_assist.save_api_key("sk-secret")

        with mock.patch.object(
            ai_assist,
            "_post_chat",
            return_value='{"keywords": ["Blender", "blender", "ArchViz"],'
            ' "reject_keywords": ["Vente"]}',
        ) as chat:
            result = ai_assist.generate_keywords(
                ["3D Artist", "Archviz"], context="Studio archviz"
            )

        self.assertEqual(result["keywords"], ["blender", "archviz"])
        self.assertEqual(result["reject_keywords"], ["vente"])

        messages = chat.call_args.args[0]
        prompt = "\n".join(message["content"] for message in messages)
        self.assertIn("3D Artist", prompt)
        self.assertIn("Studio archviz", prompt)
        self.assertNotIn("sk-secret", prompt)
        self.assertEqual(messages[0]["role"], "system")

    def test_playable_failure_is_reported(self) -> None:
        ai_assist.save_settings(base_url="http://127.0.0.1:11434/v1")
        with mock.patch.object(
            ai_assist, "_post_chat", return_value="pas de json"
        ):
            with self.assertRaises(ai_assist.AIAssistError):
                ai_assist.generate_keywords(["3D"])

    def test_test_connection(self) -> None:
        ai_assist.save_settings(base_url="http://127.0.0.1:11434/v1")
        with mock.patch.object(ai_assist, "_post_chat", return_value="OK"):
            self.assertEqual(ai_assist.test_connection(), "OK")

    def test_test_connection_requires_configuration(self) -> None:
        ai_assist.save_settings(base_url="https://api.openai.com/v1")
        with self.assertRaises(ai_assist.AIAssistError):
            ai_assist.test_connection()


class WebGeneratorTests(AiTestCase):
    def test_merge_keywords_deduplicates_and_normalizes(self) -> None:
        merged = webapp.merge_keywords(
            ["Archviz", "3d"], ["archviz", "Blender"], None
        )
        self.assertEqual(merged, ["archviz", "3d", "blender"])

    def test_local_provider_keeps_existing_keywords(self) -> None:
        result = webapp.generate_keywords(
            ["3D Artist"], provider="local", existing=["Blender"]
        )

        self.assertEqual(result["source"], "local")
        self.assertIn("3d", result["keywords"])
        self.assertIn("blender", result["keywords"])
        self.assertEqual(result["reject_keywords"], [])
        self.assertEqual(result["warnings"], [])

    def test_local_provider_without_anything_raises(self) -> None:
        with self.assertRaises(ValueError):
            webapp.generate_keywords(["de la"], provider="local")

    def test_ai_provider_merges_local_and_ai(self) -> None:
        with mock.patch.object(
            webapp.ai_assist,
            "generate_keywords",
            return_value={
                "keywords": ["blender", "maya", "archviz"],
                "reject_keywords": ["vente", "commercial"],
            },
        ) as generator:
            result = webapp.generate_keywords(
                ["Archviz"], provider="ai", context="Studio"
            )

        self.assertEqual(result["source"], "ai")
        self.assertEqual(result["model"], ai_assist.load_settings()["model"])
        self.assertEqual(
            result["keywords"],
            ["archviz", "blender", "maya"],
        )
        self.assertEqual(result["reject_keywords"], ["vente", "commercial"])
        self.assertEqual(result["warnings"], [])
        generator.assert_called_once()
        self.assertEqual(generator.call_args.kwargs["context"], "Studio")

    def test_ai_failure_falls_back_to_local_with_a_warning(self) -> None:
        with mock.patch.object(
            webapp.ai_assist,
            "generate_keywords",
            side_effect=ai_assist.AIAssistError("panne réseau"),
        ):
            result = webapp.generate_keywords(["Archviz"], provider="ai")

        self.assertEqual(result["source"], "local")
        self.assertIn("archviz", result["keywords"])
        self.assertEqual(len(result["warnings"]), 1)
        self.assertIn("panne réseau", result["warnings"][0])

    def test_ai_failure_without_local_keywords_raises(self) -> None:
        with mock.patch.object(
            webapp.ai_assist,
            "generate_keywords",
            side_effect=ai_assist.AIAssistError("panne réseau"),
        ):
            with self.assertRaises(ValueError) as raised:
                webapp.generate_keywords(["de la"], provider="ai")
        self.assertIn("panne réseau", str(raised.exception))

    def test_reject_keywords_are_normalized_before_the_call(self) -> None:
        with mock.patch.object(
            webapp.ai_assist,
            "generate_keywords",
            return_value={"keywords": [], "reject_keywords": []},
        ) as generator:
            webapp.generate_keywords(
                ["Archviz"], provider="ai", reject=["Vente", "vente", "Commercial"]
            )

        self.assertEqual(
            generator.call_args.kwargs["reject"], ["vente", "commercial"]
        )


if __name__ == "__main__":
    unittest.main()
