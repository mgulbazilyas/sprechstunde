"""What the page relies on, tested over HTTP. Run: python -m unittest discover -s tests"""

import base64
import unittest

import numpy as np

from support import DATA, LLM_URL, FakeKeychain, FakeLLM, FakeWhisper, events, segment

from fastapi.testclient import TestClient

import server
from sprechstunde import llm, providers

PNG = "data:image/png;base64," + base64.b64encode(b"\x89PNG fake").decode()


class AppTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.http = TestClient(server.app, base_url="http://127.0.0.1:3002")

    def setUp(self):
        FakeLLM.reset()
        FakeWhisper.segments, FakeWhisper.calls = [], []

    def new_chat(self, mode="chat", level="A2"):
        r = self.http.post("/api/sessions", json={"mode": mode, "level": level})
        self.assertEqual(r.status_code, 200)
        return r.json()["id"]

    def say(self, sid, text="Hallo", **body):
        return events(self.http.post(f"/api/sessions/{sid}/chat", json={"text": text, **body}))

    def messages(self, sid):
        return self.http.get(f"/api/sessions/{sid}").json()["messages"]

    def sent(self):
        return FakeLLM.requests[-1]["body"]


class Sessions(AppTest):
    def test_config(self):
        c = self.http.get("/api/config").json()
        self.assertEqual(c["levels"], ["A2", "B1"])
        self.assertTrue(c["lessons"] and c["exercises"]["exercises"])
        self.assertFalse(c["dictionary"])

    def test_create_change_delete(self):
        sid = self.new_chat()
        r = self.http.patch(f"/api/sessions/{sid}", json={"mode": "conversation", "level": "B1", "title": "Test"}).json()
        self.assertEqual((r["mode"], r["level"], r["title"], len(r["added"])), ("conversation", "B1", "Test", 2))
        self.assertIn(sid, [s["id"] for s in self.http.get("/api/sessions").json()])
        self.http.delete(f"/api/sessions/{sid}")
        self.assertEqual(self.http.get(f"/api/sessions/{sid}").status_code, 404)

    def test_bad_values(self):
        self.assertEqual(self.http.post("/api/sessions", json={"mode": "x"}).status_code, 400)
        self.assertEqual(self.http.post("/api/sessions", json={"level": "C2"}).status_code, 400)
        sid = self.new_chat()
        self.assertEqual(self.http.patch(f"/api/sessions/{sid}", json={"mode": "x"}).status_code, 400)


class Chat(AppTest):
    def test_reply_is_streamed_and_saved(self):
        FakeLLM.deltas = [{"reasoning": "hm"}, {"content": "Guten "}, {"content": "Tag!"}]
        sid = self.new_chat()
        ev = self.say(sid, "Hallo Lena")
        self.assertEqual([e for e in ev if "delta" in e], [{"delta": "Guten "}, {"delta": "Tag!"}])
        self.assertIn({"reasoning": "hm"}, ev)
        self.assertTrue(ev[-1]["done"])
        last = self.messages(sid)[-1]
        self.assertEqual((last["content"], last["meta"]), ("Guten Tag!", {"thinking": "hm"}))
        self.assertEqual(self.http.get(f"/api/sessions/{sid}").json()["title"], "Hallo Lena")

    def test_request_to_the_model(self):
        sid = self.new_chat()
        self.say(sid, "Eins")
        self.say(sid, "Zwei")
        body = self.sent()
        self.assertEqual(FakeLLM.requests[-1]["path"], "/v1/chat/completions")
        self.assertEqual((body["stream"], body["reasoning_effort"]), (True, "none"))
        self.assertEqual([m["role"] for m in body["messages"]], ["system", "user", "assistant", "user"])
        self.assertTrue(body["messages"][1]["content"].startswith("["))  # mode note folded into the message
        self.assertTrue(body["messages"][1]["content"].endswith("Eins"))
        self.assertEqual(body["messages"][3]["content"], "Zwei")

    def test_model_error(self):
        FakeLLM.status = 404
        sid = self.new_chat()
        self.assertIn("gibt es hier nicht", self.say(sid)[-1]["error"])
        self.assertEqual(self.messages(sid)[-1]["kind"], "user")

    def test_half_an_answer_is_kept(self):
        FakeLLM.breaks_off = True
        sid = self.new_chat()
        self.assertIn("LLM unreachable", self.say(sid)[-1]["error"])
        self.assertEqual(self.messages(sid)[-1]["content"], "Hallo!")

    def test_empty_message(self):
        sid = self.new_chat()
        self.assertEqual(self.http.post(f"/api/sessions/{sid}/chat", json={"text": " "}).status_code, 400)

    def test_only_the_last_messages_are_sent(self):
        sid = self.new_chat()
        self.say(sid, exercise_id=self.http.get("/api/config").json()["exercises"]["exercises"][0]["id"])
        for i in range(6):
            self.say(sid, "x" * 800 + f"Nummer {i}")
        sent = self.sent()["messages"]
        self.assertEqual([m["role"] for m in sent], ["system", "user", "assistant", "user", "assistant", "user"])
        self.assertIn("chat mode", sent[1]["content"])  # the notes from the part left out
        self.assertIn("I started this exercise", sent[1]["content"])
        self.assertTrue(sent[1]["content"].endswith("Nummer 3"))
        self.assertTrue(sent[-1]["content"].endswith("Nummer 5"))
        self.assertEqual(len(self.messages(sid)), 15)  # nothing is deleted from the chat itself

    def test_quick_talk_keeps_more_messages(self):
        sid = self.new_chat("conversation")
        for i in range(9):
            self.say(sid, f"Nummer {i}")
        sent = self.sent()["messages"]
        self.assertEqual(len(sent), 12)  # system, 10 messages, the new one
        self.assertIn("conversation mode", sent[1]["content"])

    def test_mistakes_come_from_the_whole_chat(self):
        sid = self.new_chat()
        FakeLLM.deltas = [{"content": "✏️ Besser: Ich bin gegangen.\nSuper!"}]
        self.say(sid, "Ich habe gegangen")
        FakeLLM.deltas = [{"content": "x" * 3000}]
        for _ in range(5):
            self.say(sid, "Hallo")
        self.say(sid, exercise_id="mistakes")
        self.assertIn("[Corrections you gave me in this chat:\n✏️ Besser: Ich bin gegangen.]",
                      self.sent()["messages"][-1]["content"])

    def test_long_messages_are_shortened(self):
        sid = self.new_chat()
        FakeLLM.deltas = [{"content": "das Wort\n" * 3000}]
        self.say(sid, "Eins")
        self.say(sid, "Zwei")
        self.say(sid, "x" * 12000)
        sent = self.sent()["messages"]
        self.assertEqual(sent[1]["role"], "user")
        self.assertLess(sum(len(m["content"]) for m in sent[1:-1]), 9200)
        self.assertIn("rest left out", sent[-2]["content"])
        self.assertEqual(len(sent[-1]["content"]), 12000)  # the new message is never cut

    def test_pictures(self):
        sid = self.new_chat()
        self.say(sid, "Was ist das?", images=[PNG])
        self.assertEqual(self.sent()["messages"][-1]["content"][1], {"type": "image_url", "image_url": {"url": PNG}})
        name = self.messages(sid)[1]["meta"]["images"][0]
        self.assertEqual(self.http.get(f"/uploads/{name}").content, b"\x89PNG fake")
        self.assertEqual(self.http.get("/uploads/..%2Fchat.db").status_code, 404)
        self.http.delete(f"/api/sessions/{sid}")
        self.assertFalse((DATA / "uploads" / name).exists())
        r = self.http.post(f"/api/sessions/{self.new_chat()}/chat", json={"images": ["data:text/html;base64,AAAA"]})
        self.assertEqual(r.status_code, 400)


class Wishes(AppTest):
    WISH = "Please put the vocabulary above the sentences"

    def test_wish_is_repeated_and_collected_once(self):
        sid = self.new_chat()
        self.say(sid, self.WISH)
        self.assertEqual(len(FakeLLM.requests), 1)  # the wish itself needs no extra request
        FakeLLM.deltas = [{"content": "Here:\n- Vocabulary above the sentences"}]
        self.say(sid, "Mehr bitte")
        self.assertEqual(len(FakeLLM.requests), 3)
        self.assertIn(self.WISH, FakeLLM.requests[1]["body"]["messages"][1]["content"])
        last = self.sent()["messages"][-1]["content"]
        self.assertTrue(last.startswith("Mehr bitte"))
        self.assertIn("\n- Vocabulary above the sentences]", last)
        self.say(sid, "Noch mehr")
        self.assertEqual(len(FakeLLM.requests), 4)  # saved, not collected again
        self.assertIn("- Vocabulary above the sentences", self.sent()["messages"][-1]["content"])
        self.assertEqual([m["content"] for m in self.messages(sid) if m["kind"] == "user"],
                         [self.WISH, "Mehr bitte", "Noch mehr"])

    def test_no_wishes(self):
        sid = self.new_chat()
        self.say(sid, "What does this word mean?")
        FakeLLM.deltas = [{"content": "NONE"}]
        self.say(sid, "Danke")
        self.assertEqual(self.sent()["messages"][-1]["content"], "Danke")
        self.say(sid, "Gut")
        self.assertEqual(len(FakeLLM.requests), 4)

    def test_normal_talk_and_long_answers_cost_nothing(self):
        sid = self.new_chat()
        for text in ("Ich gehe heute einkaufen", "Das ist ein Satz. " * 30, "Gut"):
            self.say(sid, text)
        self.assertEqual(len(FakeLLM.requests), 3)

    def test_error_while_collecting_does_not_stop_the_chat(self):
        sid = self.new_chat()
        self.say(sid, self.WISH)
        FakeLLM.status = 500
        self.say(sid, "Mehr bitte")
        FakeLLM.status, FakeLLM.deltas = 200, [{"content": "- Vocabulary first"}]
        self.say(sid, "Mehr bitte")
        self.assertIn("- Vocabulary first", self.sent()["messages"][-1]["content"])


class LessonsAndExercises(AppTest):
    def test_lesson_keeps_running_until_the_result(self):
        lesson = self.http.get("/api/config").json()["lessons"][0]
        sid = self.new_chat()
        self.say(sid, "", lesson_id=lesson["id"], minutes=5, thinking="low")
        self.assertEqual(self.sent()["reasoning_effort"], "low")
        self.assertEqual(self.messages(sid)[1]["meta"]["minutes"], 5)
        FakeLLM.deltas = [{"content": "**📊 Ergebnis** Gesamt: 8/10"}]
        self.say(sid, "Meine Antwort")
        self.assertEqual(self.sent()["reasoning_effort"], "low")
        self.assertGreater(len(self.sent()["messages"][-1]["content"]), len("Meine Antwort"))  # hidden reminder
        self.assertEqual(self.messages(sid)[-2]["content"], "Meine Antwort")  # ... which is not saved
        self.say(sid, "Danke")
        self.assertEqual((self.sent()["reasoning_effort"], self.sent()["messages"][-1]["content"]), ("none", "Danke"))

    def test_long_lesson_keeps_its_plan_and_scores(self):
        sid = self.new_chat()
        lesson = self.http.get("/api/config").json()["lessons"][0]
        self.say(sid, lesson_id=lesson["id"], minutes=15)
        FakeLLM.deltas = [{"content": "**Punkte: 2,5/3**\n**Schritt 3 von 7: Erklärung**"}]
        self.say(sid, "a, b, c")
        FakeLLM.deltas = [{"content": "Gut!"}]
        for i in range(9):
            self.say(sid, f"Antwort {i}")
        sent = self.sent()["messages"]
        self.assertEqual(len(sent), 13)  # system, plan, 10 messages, the new one
        self.assertIn("Lesson plan", sent[1]["content"])
        self.assertIn("last step started: Schritt 3 von 7: Erklärung", sent[-1]["content"])
        self.assertIn("2,5/3", sent[-1]["content"])

    def test_own_topic(self):
        sid = self.new_chat()
        self.say(sid, "", lesson_topic="Beim Arzt", minutes=15)
        self.assertIn("Beim Arzt", self.sent()["messages"][-1]["content"])
        self.assertEqual(self.http.get(f"/api/sessions/{sid}").json()["title"], "Lektion: Beim Arzt")

    def test_exercise(self):
        ex = self.http.get("/api/config").json()["exercises"]
        sid = self.new_chat()
        self.say(sid, "", exercise_id=ex["exercises"][0]["id"], topic_text="Kochen")
        self.assertIn("Kochen", self.sent()["messages"][-1]["content"])
        self.assertEqual(self.messages(sid)[1]["kind"], "task")

    def test_unknown(self):
        sid = self.new_chat()
        for body in ({"lesson_id": "nope"}, {"exercise_id": "nope"}):
            self.assertEqual(self.http.post(f"/api/sessions/{sid}/chat", json=body).status_code, 404)


class Explain(AppTest):
    def test_explain(self):
        ev = events(self.http.post("/api/explain", json={"text": "Ich habe Hunger.", "level": "A2", "thorough": True}))
        self.assertEqual(ev, [{"delta": "Hallo!"}, {"done": True}])
        self.assertEqual((self.sent()["reasoning_effort"], self.sent()["temperature"]), ("low", 0.2))
        self.assertEqual(self.http.post("/api/explain", json={"text": ""}).status_code, 400)

    def test_dictionary_not_built(self):
        self.assertEqual(self.http.get("/api/dict?q=Haus").status_code, 503)


class Speech(AppTest):
    noise = np.random.default_rng(0).normal(0, 0.001, 16000).astype("<f4")

    def stt(self, *segments, audio=None):
        FakeWhisper.segments = list(segments)
        r = self.http.post("/api/stt", content=(self.noise if audio is None else audio).tobytes())
        self.assertEqual(r.status_code, 200)
        return r.json()["text"]

    def speech(self):
        audio = self.noise.copy()
        audio[4000:12000] += 0.2 * np.sin(np.arange(8000) / 10, dtype="<f4")
        return audio

    def test_german_is_fixed(self):
        self.assertEqual(self.stt(segment(" Guten Tag."), audio=self.speech()), "Guten Tag.")
        self.assertEqual(FakeWhisper.calls[-1]["language"], "de")

    def test_invented_text_is_dropped(self):
        self.assertEqual(self.stt(segment(" Und jetzt kommt die Karte.", avg_logprob=-1.7)), "")
        self.assertEqual(self.stt(segment(" was ich nicht mehr als ein," * 20, compression_ratio=9)), "")
        self.assertEqual(self.stt(segment(" Vielen Dank.")), "")

    def test_real_thanks_is_kept(self):
        self.assertEqual(self.stt(segment(" Vielen Dank."), audio=self.speech()), "Vielen Dank.")

    def test_bad_audio(self):
        self.assertEqual(self.http.post("/api/stt", content=b"abc").status_code, 400)

    def test_voice(self):
        r = self.http.post("/api/tts", json={"text": "Hallo"})
        self.assertEqual((r.content, r.headers["content-type"]), (b"RIFFfake", "audio/wav"))
        self.assertEqual(FakeLLM.requests[-1]["body"]["model"], "phonon:de")
        FakeLLM.status = 500
        self.assertEqual(self.http.post("/api/tts", json={"text": "Hallo"}).status_code, 502)


class Settings(AppTest):
    KEY = "sk-very-secret"

    def tearDown(self):
        (DATA / "settings.json").unlink(missing_ok=True)
        FakeKeychain.saved.clear()

    def custom(self, **change):
        return {"provider": "custom", "url": f"{LLM_URL}/v1/", "model": "my-model", "key": self.KEY, **change}

    def test_default_is_ollama(self):
        r = self.http.get("/api/settings").json()
        self.assertEqual((r["provider"], r["ollama"]["url"], r["ollama_fixed"]), ("ollama", LLM_URL, ["url"]))
        self.say(self.new_chat())
        self.assertIsNone(FakeLLM.requests[-1]["key"])

    def test_own_address_is_used_and_the_key_stays_secret(self):
        r = self.http.put("/api/settings", json=self.custom())
        self.assertEqual(r.status_code, 200)
        self.say(self.new_chat())
        self.assertEqual((self.sent()["model"], FakeLLM.requests[-1]["key"]), ("my-model", f"Bearer {self.KEY}"))
        seen = self.http.get("/api/settings")
        self.assertTrue(seen.json()["custom"]["has_key"])
        self.assertNotIn(self.KEY, seen.text + r.text + (DATA / "settings.json").read_text())

    def test_key_is_not_sent_to_another_address(self):
        self.http.put("/api/settings", json=self.custom())
        self.http.put("/api/settings", json=self.custom(url=LLM_URL.replace("127.0.0.1", "localhost") + "/v1", key=""))
        self.say(self.new_chat())
        self.assertIsNone(FakeLLM.requests[-1]["key"])

    def test_forget_key(self):
        self.http.put("/api/settings", json=self.custom())
        self.http.post("/api/settings/forget-key", json=self.custom(key=""))
        self.assertFalse(self.http.get("/api/settings").json()["custom"]["has_key"])

    def test_only_on_this_computer(self):
        for headers in ({"Host": "x.trycloudflare.com"}, {"Cf-Connecting-Ip": "1.2.3.4"}, {"Origin": "https://evil.example"}):
            for method, path in (("PUT", ""), ("POST", "/test"), ("POST", "/models"), ("POST", "/forget-key")):
                r = self.http.request(method, f"/api/settings{path}", json=self.custom(), headers=headers)
                self.assertEqual(r.status_code, 403, (headers, path))
            seen = self.http.get("/api/settings", headers=headers).json()
            self.assertEqual(set(seen), {"local", "port", "provider", "model"})
        self.assertEqual(self.http.put("/api/settings", content="{}").status_code, 415)
        self.assertEqual(FakeLLM.requests, [])

    def test_bad_values(self):
        for change in ({"url": "http://api.example.com/v1"}, {"url": "ftp://x"}, {"url": "nonsense"}, {"model": " "},
                       {"url": "https://user:pw@x.com"}, {"provider": "x"}, {"key": "with space"},
                       {"provider": "groq", "key": ""}):
            self.assertEqual(self.http.put("/api/settings", json=self.custom(**change)).status_code, 400, change)

    def test_models_and_connection(self):
        self.assertEqual(self.http.post("/api/settings/models", json=self.custom()).json(), {"models": ["a", "z"]})
        self.assertEqual(self.http.post("/api/settings/models", json={"provider": "ollama"}).json(), {"models": ["b"]})
        self.assertEqual(self.http.post("/api/settings/test", json=self.custom()).json(), {"ok": True})
        FakeLLM.status = 401
        r = self.http.post("/api/settings/test", json=self.custom())
        self.assertEqual(r.status_code, 502)
        self.assertIn("API-Schlüssel", r.json()["detail"])
        r = self.http.post("/api/settings/test", json=self.custom(url="http://127.0.0.1:1/v1"))
        self.assertIn("Keine Verbindung", r.json()["detail"])

    def test_limit_reached(self):
        FakeLLM.status = 429
        self.assertIn("in etwa 2 Minuten", self.say(self.new_chat())[-1]["error"])

    def test_server_without_thinking_setting(self):
        FakeLLM.no_thinking = True
        self.assertTrue(self.say(self.new_chat())[-1]["done"])
        self.assertNotIn("reasoning_effort", self.sent())

    def test_groq_thinking(self):
        def fields(model, effort):
            return providers.Provider("groq", providers.GROQ_URL, model).thinking(effort)
        self.assertEqual(fields("qwen/qwen3.8-27b", "none"), {"reasoning_effort": "none"})
        self.assertEqual(fields("qwen/qwen3.8-27b", "high"), {"reasoning_effort": "high", "reasoning_format": "parsed"})
        self.assertEqual(fields("openai/gpt-oss-120b", "none"), {"reasoning_effort": "low"})
        self.assertEqual(fields("llama-x", "low"), {})

    def test_key_is_removed_from_error_texts(self):
        p = providers.Provider("custom", "https://x/v1", "m", self.KEY)
        self.assertNotIn(self.KEY, llm.error_text(p, 500, f"bad {self.KEY}", None))


class Page(AppTest):
    def test_files(self):
        for path in ("/", "/static/app.js", "/static/live.js", "/live-capture-worklet.js"):
            self.assertEqual(self.http.get(path).status_code, 200, path)


if __name__ == "__main__":
    unittest.main()
