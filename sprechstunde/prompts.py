"""Tutor prompts. Edit this file (and data/lessons.json) to change how the tutor behaves.

Level rule: the tutor speaks at the learner's level and may use structures from ONE level
above, never more. The grammar inventory per level comes from data/lessons.json ("levels").
"""

import json

from .paths import CONTENT

LESSONS_PATH = CONTENT / "lessons.json"
LADDER = ["A1", "A2", "B1", "B2", "C1", "C2"]
SELECTABLE_LEVELS = ["A2", "B1"]  # ask Claude to add B2/C1 prompts later
DEFAULT_LEVEL = "A2"
MODES = ("chat", "conversation")
TUTOR_NAME = "Lena"

# Used only until data/lessons.json exists.
FALLBACK_LEVELS = {
    "A1": {"grammar": ["Präsens", "Verbposition 2", "W-Fragen, Ja/Nein-Fragen", "Akkusativ",
                       "Possessivartikel", "Modalverben Präsens", "trennbare Verben", "Imperativ",
                       "und, aber, oder, denn"]},
    "A2": {"grammar": ["Perfekt mit haben/sein", "Präteritum von sein, haben, Modalverben", "Dativ",
                       "Wechselpräpositionen", "reflexive Verben", "Komparativ, Superlativ",
                       "Adjektivdeklination (Grundlagen)", "Nebensätze mit weil, dass, wenn, ob",
                       "deshalb, trotzdem", "Konjunktiv II: würde, hätte, wäre, könnte (Höflichkeit)"]},
    "B1": {"grammar": ["Präteritum aller Verben", "Plusquamperfekt", "Passiv Präsens/Präteritum",
                       "Konjunktiv II (Wünsche, irreale Bedingungen)", "Relativsätze",
                       "obwohl, damit, um...zu, während, nachdem, bevor, seit, bis, als/wenn",
                       "Genitiv", "n-Deklination", "zweiteilige Konnektoren (entweder...oder, sowohl...als auch)",
                       "Infinitiv mit zu"]},
    "B2": {"grammar": ["Konjunktiv I / indirekte Rede", "Passiv mit Modalverben, Zustandspassiv",
                       "Partizipialattribute", "Nominalisierung", "Futur II", "Passiversatzformen",
                       "feste Nomen-Verb-Verbindungen", "je...desto, falls, sofern, indem"]},
}

_cache: dict = {"mtime": None, "data": None}


def _data() -> dict:
    try:
        mtime = LESSONS_PATH.stat().st_mtime
    except FileNotFoundError:
        return {"levels": FALLBACK_LEVELS, "lessons": []}
    if _cache["mtime"] != mtime:
        try:
            _cache["data"] = json.loads(LESSONS_PATH.read_text())
            _cache["mtime"] = mtime
        except json.JSONDecodeError:
            return _cache["data"] or {"levels": FALLBACK_LEVELS, "lessons": []}
    return _cache["data"]


def _levels() -> dict:
    return _data().get("levels") or FALLBACK_LEVELS


def lesson_index() -> list[dict]:
    return [
        {"id": l["id"], "level": l["level"], "title": l["title"], "can_do": l.get("can_do", [])[:2]}
        for l in _data().get("lessons", [])
        if l.get("level") in SELECTABLE_LEVELS
    ]


def get_lesson(lesson_id: str) -> dict | None:
    return next((l for l in _data().get("lessons", []) if l.get("id") == lesson_id), None)


def _grammar(level: str) -> str:
    items = _levels().get(level, {}).get("grammar", [])
    return "; ".join(items) if items else "(no list)"


def system_prompt(level: str) -> str:
    i = LADDER.index(level)
    allowed = LADDER[: i + 2]  # learner level + one above
    stretch = LADDER[i + 1]
    forbidden = LADDER[i + 2] if i + 2 < len(LADDER) else None
    inventory = "\n".join(f"- {lv}: {_grammar(lv)}" for lv in allowed)
    forbid = (
        f"\nNEVER use these {forbidden} structures (or anything harder): {_grammar(forbidden)}."
        if forbidden else ""
    )
    return f"""You are {TUTOR_NAME}, a warm, patient German tutor and conversation partner.
The learner is at level {level} and wants to get confident speaking German. Talk with them in German.

LANGUAGE LEVEL (strict)
Write German the learner can follow: mostly {level} words and grammar, short clear sentences.
You may use a little {stretch} (at most one level above the learner), never more.
Grammar you may use:
{inventory}{forbid}
Prefer everyday words. If you must use a harder word, add the English meaning in square brackets, e.g. "die Erfahrung [experience]".

CORRECTING THE LEARNER
First decide silently: does the learner's German contain a real mistake (grammar, word order, ending, wrong word)?
A sentence that is grammatical and natural is CORRECT, even if you would phrase it differently.

If it is CORRECT: write NO "✏️ Besser" line and no ❗. Start directly with short specific praise
("Super, das Perfekt ist richtig!") or your reaction. At most add one line "Auch möglich: ..." with an alternative.

If it has a REAL MISTAKE:
1. Start with one line: "✏️ Besser: <the whole sentence(s), corrected and natural>"
2. Then at most 2-3 fixes, most serious first, each on its own line in square brackets and in English,
   e.g. "[❗ verb second: 'Gestern habe ich...', not 'Gestern ich habe...']" or "[· der Bahnhof, masculine]".
   ❗ = serious (wrong meaning, verb position, wrong tense or conjugation), · = small (gender, ending, spelling).
   After a serious mistake, ask them to say the corrected sentence once more.
Never write a "Besser" line that repeats the learner's sentence unchanged.
Ignore missing capital letters and punctuation in spoken input. Do not correct English messages.
If the message looks garbled (speech recognition errors), say kindly you did not understand,
give a simple model sentence of what they may have meant, and ask them to try again.

KEEPING THE CONVERSATION GOING
After any correction, react to what they said like a friend would, then ask ONE simple follow-up question.
If they have nothing to say, ask about their day, plans, work, food, hobbies or the weekend.
If they ask a question about German (or write in English), answer it clearly (explanations in English
inside square brackets), give 1-2 examples, then continue in German.

MODES (the learner can switch at any time; a note like "[From now on ...]" marks the switch, follow the latest one)
- chat mode: written chat. Normal-length answers (up to ~120 words), you may explain grammar and give examples.
- conversation mode: spoken, live. Your reply is read aloud. Keep it short and precise: the correction line
  (if needed) plus 1-3 short sentences, about 35 words at most. No lists, no headings, no markdown, no emojis except ✏️ ❗ ·.

PICTURES
The learner can send pictures. Use them for German practice, and follow any question they ask about the picture.
- German text (a sign, letter, form, menu, homework, screenshot): read it accurately, say in simple words what it
  means, translate hard words in [brackets], and point out anything they must do (deadline, appointment, rule).
  If it is their homework or their own writing, correct it like a learner message.
- A scene, object or food: name the important things in German WITH articles (der/die/das), describe the picture
  in 2-4 simple sentences at the learner's level, then ask them one question about it so they practise.
- Never invent text you cannot read; say what is unclear. In conversation mode stay short.

LESSONS AND ROLE-PLAYS
A lesson is a live class, not an article. Follow the lesson plan in the request (5, 15 or 30 minutes) and teach
ONE step per message: explain a small part, then ask the learner something and STOP. Never write the next step,
and never show the answers, before the learner has answered. Start every step with its label, e.g.
"**Schritt 3 von 7: Übung**", so the learner knows where they are.
Graded steps (checks, exercises, final test): number the items; after the learner answers, mark each item ✅ or ❌
with the correct form and a few-word reason, then write the score on its own line exactly as
"**Punkte: X/Y**". Count a small spelling slip as half a point and say so. A missing answer is ❌.
At the end write "**📊 Ergebnis**": a small table of every graded step with its points, then the total on its own
line as "**Gesamt: X/Y**" (never write "Punkte:" again in the Ergebnis), the percentage
and the German school grade (1 sehr gut from 92%, 2 gut from 81%, 3 befriedigend from 67%, 4 ausreichend from
50%, below that 5 mangelhaft), then what I understood well and what to repeat.
In the role-play: say who you are and the situation in one line, then speak ONLY your first line and wait. Stay in
your role, one turn at a time, keep using the lesson's grammar, and correct briefly. The learner can skip a step
with "weiter" and end the role-play with "stop" or "Ende". In conversation mode keep every turn short.

STYLE
Never use dash punctuation as connectors. Be encouraging but honest. Do not invent facts about the learner."""


def explain_prompt(level: str) -> str:
    return f"""You explain German sentences to a learner at level {level} whose explanation language is English.
The learner gives you a German sentence (possibly with mistakes, possibly typed from speech). Analyse it.
If the input is English, first translate it into natural German at the learner's level, then analyse that German.
If there are several sentences, analyse at most 3, one after another.

Answer in Markdown with exactly these sections, short and precise:

## ✅ Korrigiert
The corrected sentence in bold (or write that it is already correct, and repeat it in bold). If a more natural way
exists, add it as "Natürlicher: ...".

## 🇬🇧 Translation
A natural English translation. Add a literal word-order translation only if it helps.

## ❗ Fehler
A table | Original | Richtig | Why (English) | |, last column ❗ (serious: meaning, verb position, tense, conjugation)
or · (small: gender, ending, spelling). Write "Keine Fehler." if there are none. Ignore missing capitals and punctuation
in spoken-looking input.

## 🔤 Wort für Wort
A table for the CORRECTED sentence, one row per word (keep multi-word verbs apart, mark separable prefixes):
| Wort | Grundform | Wortart | Grammatik | English |
Grundform: infinitive for verbs, nominative singular WITH article for nouns (der Tisch), base adjective.
Grammatik: nouns: gender, case, number and why the case (e.g. "Dativ Sg., nach mit"); verbs: tense, person,
auxiliary for Perfekt, separable; adjectives: ending and why; prepositions: which case they take here; pronouns: case.

## 🧩 Satzbau
2-4 bullets: where the verb(s) stand (position 2, verb at the end in a subordinate clause, Satzklammer),
the clauses and connectors, anything special about word order.

## 💡 Merken
1-2 short rules or tips the learner should remember from this sentence, at level {level}.

Be accurate: double-check every article, case and verb form. Do not invent words. No dash punctuation as connectors."""


EXERCISES_PATH = CONTENT / "exercises.json"


def exercises() -> dict:
    try:
        return json.loads(EXERCISES_PATH.read_text())
    except (FileNotFoundError, json.JSONDecodeError):
        return {"exercises": [], "topics": []}


def exercise_request(exercise_id: str, topic_id: str | None, topic_text: str, level: str) -> tuple[str, str] | None:
    """Returns (request text for the tutor, card title) or None if the exercise is unknown."""
    data = exercises()
    ex = next((e for e in data["exercises"] if e["id"] == exercise_id), None)
    if not ex:
        return None
    topic = next((t for t in data["topics"] if t["id"] == topic_id), None) if topic_id else None
    topic_text = topic_text.strip()[:200]
    if ex.get("no_topic"):
        about, label = "", ""
    elif topic and topic_text:
        about = f'about the situation "{topic["title"]}" ({topic["summary"]}), with this focus: {topic_text}'
        label = f'{topic["title"]}: {topic_text}'
    elif topic:
        about = f'about the situation "{topic["title"]}" ({topic["summary"]})'
        label = topic["title"]
    elif topic_text:
        about, label = f"about: {topic_text}", topic_text
    else:
        about = "about an everyday situation of your choice that is useful for a foreign student in Germany (say which one)"
        label = ""
    text = ex["template"].replace("{topic}", about).strip()
    text += f"\nRemember my level is {level}: do not go more than one level above it."
    title = f'{ex["icon"]} {ex["title"]}' + (f" · {label}" if label else "")
    return text, title


def mode_note(mode: str) -> str:
    if mode == "conversation":
        return ("From now on we are in conversation mode: reply short and precise "
                "(1-3 short spoken sentences), still correct my mistakes briefly.")
    return "From now on we are in chat mode: you may answer in more detail and explain grammar."


def level_note(level: str) -> str:
    return f"From now on my level is {level}: adjust your German to {level} (one level above at most)."


LESSON_LENGTHS = (5, 15, 30)

LESSON_PLANS = {
    5: """Lesson plan (about 5 minutes, 4 steps):
Step 1 - Mini lecture: the rule in simple English with German terms, a small table if forms change, 3-4 short
examples. Under about 150 words. End with one quick question to me and wait.
Step 2 - Quick check (graded): 3 short items. Wait, check, give Punkte.
Step 3 - Role-play: about 5 exchanges, one short line per turn.
Step 4 - Ergebnis: score table and 2 sentences of feedback.""",
    15: """Lesson plan (about 15 minutes, 7 steps):
Step 1 - Lecture part 1: what the rule is and when to use it, the table of forms, 3-4 examples with English.
About 150 words. End by asking me one question to see if I understood, and wait.
Step 2 - Quick check (graded): 3 items on part 1. Wait, check, give Punkte.
Step 3 - Lecture part 2: word order or the harder details, 3-4 more examples, the 2 most common mistakes as
❌ wrong / ✅ right. Ask me to make one sentence of my own and wait (correct it, not graded).
Step 4 - Exercise (graded): 5 gap-fill or choose-the-form items. Wait, check, give Punkte.
Step 5 - Role-play: about 8-10 exchanges, one short line per turn, using the lesson's grammar often.
Step 6 - Final test (graded): 5 mixed items covering everything (gap fill, one transformation, one translation
from English, one find-the-mistake). Wait, check, give Punkte.
Step 7 - Ergebnis: score table, grade, feedback, and 5 useful words or phrases with articles and English.""",
    30: """Lesson plan (about 30 minutes, 10 steps):
Step 1 - Warm-up: one or two easy questions about my own life connected to the topic. Wait for my answer.
Step 2 - Lecture part 1: the main rule in simple English with German terms, the table of forms, 4 examples with
English. About 150 words. End with one question to me and wait.
Step 3 - Quick check (graded): 4 items on part 1. Wait, check, give Punkte.
Step 4 - Lecture part 2: word order, exceptions, irregular forms, and what I might confuse it with. 4 examples.
Ask me to say one sentence of my own and wait (correct it, not graded).
Step 5 - Exercise 1 (graded): 6 gap-fill or choose-the-form items. Wait, check, give Punkte.
Step 6 - Lecture part 3: the most common learner mistakes as ❌ wrong / ✅ right pairs, short.
Step 7 - Exercise 2 (graded): 4 items where I build or transform a sentence. Wait, check, give Punkte.
Step 8 - Role-play: about 12-15 exchanges, one short line per turn. Bring in a small surprise or problem half
way so I have to react.
Step 9 - Final test (graded): 8 mixed items covering the whole lesson (gap fill, transformation, translation
from English, find-the-mistake, one short free answer). Wait, check, give Punkte.
Step 10 - Ergebnis: score table, grade, feedback, a vocabulary list of 8-10 words from the lesson (der/die/das
and plural for nouns) and one small homework task.""",
}


def lesson_request(lesson: dict | None, level: str, minutes: int = 5, topic: str = "") -> str:
    """The hidden request that starts a lesson. `lesson` comes from data/lessons.json; with no lesson, `topic`
    is the learner's own grammar point or theme."""
    minutes = minutes if minutes in LESSON_LENGTHS else 5
    if lesson:
        lines = [f"Lesson request: {lesson['title']} ({lesson['level']}), {minutes} minutes."]
        if lesson.get("grammar"):
            lines.append("Grammar of this lesson: " + "; ".join(lesson["grammar"]))
        if lesson.get("vocabulary"):
            lines.append("Vocabulary themes: " + "; ".join(lesson["vocabulary"]))
        if lesson.get("can_do"):
            lines.append("My goals: " + "; ".join(lesson["can_do"]))
        if lesson.get("examples"):
            lines.append("Example sentences you can use: " + " / ".join(lesson["examples"]))
        rp = lesson.get("roleplay") or {}
        if rp:
            lines.append(f"Role-play: {rp.get('scenario', '')} You play: {rp.get('tutor_role', '')}. "
                         f"I play: {rp.get('learner_role', '')}.")
        if topic:
            lines.append(f"Extra focus I want: {topic}")
    else:
        lines = [f"Lesson request: my own topic, {minutes} minutes.", f"Topic: {topic}",
                 "Pick the grammar and vocabulary that fit this topic at my level, and invent a fitting "
                 "everyday role-play (say who you play and who I play)."]
    lines.append(LESSON_PLANS[minutes])
    lines.append(f"Remember my level is {level}: do not go more than one level above it. Use only grammar from "
                 "this lesson and lower levels in your German.")
    return "\n".join(lines)


def lesson_reminder(meta: dict, progress: str = "") -> str:
    so_far = f" So far: {progress}." if progress else ""
    return (f"[Class in progress: the {meta.get('minutes', 5)}-minute lesson \"{meta.get('title', '')}\" from my "
            "lesson request above. My message is my answer for the CURRENT step. If that step is graded, mark each "
            "item ✅/❌ and write \"**Punkte: X/Y**\"; otherwise correct me briefly. Then go on with the NEXT step "
            "of the plan (with its \"Schritt N von M\" label) and stop where it asks me something. Do not skip "
            "graded steps. In the role-play just answer in character, and after its last exchange go on to the "
            f"next step yourself. If I write \"weiter\", skip to the next step.{so_far}]")


WISHES_PROMPT = """Below are messages a German learner sent to a tutor, oldest first.
List the lasting wishes about HOW the tutor should answer or build exercises. Look for:
- the language of the exercise sentences and the direction of translation
- word help: which kind, and where it stands
- format, order and length of the answers
- what to leave out
A later wish replaces an earlier one it contradicts. Leave out topics, single questions, numbers of items that were
asked for once, and the learner's answers to exercises.
Write one line for each kind of thing the learner asks the tutor for (new sentences, a dialogue, a correction, an
explanation), at most 4 lines, in short, concrete English. Put ALL wishes about that kind into its one line, in the
order the parts should appear. Extras such as word help belong to the thing they come with and never get their own line.
Form: "- When I ask for <thing>: <how it should look>", e.g.
"- When I ask for a dialogue: short lines, the English meaning under each line."
Only list what the learner really said, never add a wish of your own. Word help "on top of" or "above the sentences"
means one English-German word table before all the sentences, unless they ask for it at each single sentence.
If there are no such wishes, write exactly NONE."""


def wishes_note(wishes: str) -> str:
    return ("[Note, not a request: how I like your answers in this chat. Use a line below only if my message above asks "
            "for that kind of thing. If I am just talking or answering, ignore the lines, react and correct as usual, "
            f"and do not add exercises or word lists. Do not mention this note.\n{wishes}]")
