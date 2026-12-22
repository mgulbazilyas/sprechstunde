"""What the page relies on, tested over HTTP. Run: python -m unittest discover -s tests"""

import base64
import unittest

import numpy as np

from support import DATA, FakeLLM, FakeWhisper, events, segment

from fastapi.testclient import TestClient

import server

PNG = "data:image/png;base64," + base64.b64encode(b"\x89PNG fake").decode()


class AppTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.http = TestClient(server.app)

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
        self.assertIn("LLM HTTP 404", self.say(sid)[-1]["error"])
        self.assertEqual(self.messages(sid)[-1]["kind"], "user")

    def test_half_an_answer_is_kept(self):
        FakeLLM.breaks_off = True
        sid = self.new_chat()
        self.assertIn("LLM unreachable", self.say(sid)[-1]["error"])
        self.assertEqual(self.messages(sid)[-1]["content"], "Hallo!")

    def test_empty_message(self):
        sid = self.new_chat()
        self.assertEqual(self.http.post(f"/api/sessions/{sid}/chat", json={"text": " "}).status_code, 400)

    def test_history_is_cut_to_the_budget(self):
        sid = self.new_chat()
        for i in range(5):
            self.say(sid, f"{i}" + "x" * 20000)
        sent = self.sent()["messages"]
        self.assertLessEqual(sum(len(m["content"]) for m in sent[1:]), 60000)
        self.assertEqual(sent[1]["role"], "user")
        self.assertTrue(sent[-1]["content"].startswith("4"))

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


class Page(AppTest):
    def test_files(self):
        for path in ("/", "/static/app.js", "/static/live.js", "/live-capture-worklet.js"):
            self.assertEqual(self.http.get(path).status_code, 200, path)


if __name__ == "__main__":
    unittest.main()
