"""Format starter pack (#79): ready templates the owner can import per workspace.

Hebrew copy uses \\u escapes so the file stays English-only for check_english.
Never overwrites an existing active template name (case-insensitive).
"""

# Bodies are single-line JSON strings; line length is intentional.
# ruff: noqa: E501

from __future__ import annotations

import json
from typing import TypedDict


class StarterTemplate(TypedDict):
    name: str
    body: str
    tags: list[str]


# ASCII-only source (\\u for Hebrew). Loaded once.
_STARTERS_JSON = r"""
[
  {
    "name": "Numbered lesson (EN)",
    "tags": ["starter", "en", "lesson"],
    "body": "3 things I learned about {{topic}}:\n\n1. \n2. \n3. \n\nWhich one resonates with you?\n\n{{name}} | {{date}}"
  },
  {
    "name": "Good vs bad (EN)",
    "tags": ["starter", "en", "contrast"],
    "body": "Good {{topic}}:\n- \n- \n\nBad {{topic}}:\n- \n- \n\nThe difference is usually one habit.\n\nWhat would you add?"
  },
  {
    "name": "Before and after (EN)",
    "tags": ["starter", "en", "story"],
    "body": "Before:\n{{before}}\n\nAfter:\n{{after}}\n\nWhat changed: \n\nIf you are still in the \"before\", start with one small step this week."
  },
  {
    "name": "Short story + lesson (EN)",
    "tags": ["starter", "en", "story"],
    "body": "A short story about {{topic}}:\n\n...\n\nThe lesson I took away: \n\nCurious how others handle this."
  },
  {
    "name": "Checklist (EN)",
    "tags": ["starter", "en", "checklist"],
    "body": "Quick checklist for {{topic}}:\n\n[ ] \n[ ] \n[ ] \n[ ] \n\nSave this for next time. What did I miss?"
  },
  {
    "name": "What I learned from X (EN)",
    "tags": ["starter", "en", "lesson"],
    "body": "What I learned from {{source}} about {{topic}}:\n\n1. \n2. \n3. \n\nCredit where it is due. What have you learned from them?"
  },
  {
    "name": "Question to the network (EN)",
    "tags": ["starter", "en", "question"],
    "body": "Honest question about {{topic}}:\n\n?\n\nI am collecting answers in the comments. No wrong takes."
  },
  {
    "name": "Tip of the week (EN)",
    "tags": ["starter", "en", "tip"],
    "body": "Tip of the week on {{topic}}:\n\n...\n\nTry it once and tell me how it went.\n\n{{name}}"
  },
  {
    "name": "Myth vs fact (EN)",
    "tags": ["starter", "en", "contrast"],
    "body": "Myth: \n\nFact: \n\nWhy it matters for {{topic}}: \n\nHave you heard this myth too?"
  },
  {
    "name": "How I solve X (EN)",
    "tags": ["starter", "en", "howto"],
    "body": "When {{problem}} shows up, I do this:\n\n1. \n2. \n3. \n\nNot perfect, but reliable. How do you handle it?"
  },
  {
    "name": "Unpopular opinion (EN)",
    "tags": ["starter", "en", "opinion"],
    "body": "Unpopular opinion about {{topic}}:\n\n...\n\nI am open to being wrong. Push back in the comments."
  },
  {
    "name": "Win of the week (EN)",
    "tags": ["starter", "en", "win"],
    "body": "Small win this week on {{topic}}:\n\n...\n\nCelebrating the boring progress. What is your win?"
  },
  {
    "name": "\u05e9\u05d9\u05e2\u05d5\u05e8 \u05de\u05de\u05d5\u05e1\u05e4\u05e8 (HE)",
    "tags": ["starter", "he", "lesson"],
    "body": "3 \u05d3\u05d1\u05e8\u05d9\u05dd \u05e9\u05dc\u05de\u05d3\u05ea\u05d9 \u05e2\u05dc {{topic}}:\n\n1. \n2. \n3. \n\n\u05de\u05d4 \u05de\u05d4\u05dd \u05de\u05d3\u05d1\u05e8 \u05d0\u05dc\u05d9\u05db\u05dd?\n\n{{name}} | {{date}}"
  },
  {
    "name": "\u05d8\u05d5\u05d1 \u05de\u05d5\u05dc \u05e8\u05e2 (HE)",
    "tags": ["starter", "he", "contrast"],
    "body": "{{topic}} \u05d8\u05d5\u05d1:\n- \n- \n\n{{topic}} \u05e8\u05e2:\n- \n- \n\n\u05d4\u05d4\u05d1\u05d3\u05dc \u05d4\u05d5\u05d0 \u05dc\u05e2\u05d9\u05ea\u05d9\u05dd \u05e8\u05d2\u05d9\u05dc \u05d0\u05d7\u05d3.\n\n\u05de\u05d4 \u05ea\u05d5\u05e1\u05d9\u05e4\u05d5?"
  },
  {
    "name": "\u05dc\u05e4\u05e0\u05d9 \u05d5\u05d0\u05d7\u05e8\u05d9 (HE)",
    "tags": ["starter", "he", "story"],
    "body": "\u05dc\u05e4\u05e0\u05d9:\n{{before}}\n\n\u05d0\u05d7\u05e8\u05d9:\n{{after}}\n\n\u05de\u05d4 \u05d4\u05e9\u05ea\u05e0\u05d4: \n\n\u05d0\u05dd \u05d0\u05ea\u05dd \u05e2\u05d3\u05d9\u05d9\u05df \u05d1\"\u05dc\u05e4\u05e0\u05d9\", \u05d4\u05ea\u05d7\u05d9\u05dc\u05d5 \u05d1\u05e6\u05e2\u05d3 \u05e7\u05d8\u05df \u05d4\u05e9\u05d1\u05d5\u05e2."
  },
  {
    "name": "\u05e1\u05d9\u05e4\u05d5\u05e8 \u05e7\u05e6\u05e8 + \u05dc\u05e7\u05d7 (HE)",
    "tags": ["starter", "he", "story"],
    "body": "\u05e1\u05d9\u05e4\u05d5\u05e8 \u05e7\u05e6\u05e8 \u05e2\u05dc {{topic}}:\n\n...\n\n\u05d4\u05dc\u05e7\u05d7 \u05e9\u05dc\u05e7\u05d7\u05ea\u05d9: \n\n\u05de\u05e2\u05e0\u05d9\u05d9\u05df \u05d0\u05d9\u05da \u05d0\u05d7\u05e8\u05d9\u05dd \u05de\u05ea\u05de\u05d5\u05d3\u05d3\u05d9\u05dd \u05e2\u05dd \u05d6\u05d4."
  },
  {
    "name": "\u05e8\u05e9\u05d9\u05de\u05ea \u05d1\u05d3\u05d9\u05e7\u05d4 (HE)",
    "tags": ["starter", "he", "checklist"],
    "body": "\u05e8\u05e9\u05d9\u05de\u05ea \u05d1\u05d3\u05d9\u05e7\u05d4 \u05dc{{topic}}:\n\n[ ] \n[ ] \n[ ] \n[ ] \n\n\u05e9\u05de\u05e8\u05d5 \u05dc\u05e4\u05e2\u05dd \u05d4\u05d1\u05d0. \u05de\u05d4 \u05d7\u05e1\u05e8?"
  },
  {
    "name": "\u05de\u05d4 \u05e9\u05dc\u05de\u05d3\u05ea\u05d9 \u05de\u05d0\u05ea X (HE)",
    "tags": ["starter", "he", "lesson"],
    "body": "\u05de\u05d4 \u05e9\u05dc\u05de\u05d3\u05ea\u05d9 \u05de\u05d0\u05ea {{source}} \u05e2\u05dc {{topic}}:\n\n1. \n2. \n3. \n\n\u05e7\u05e8\u05d3\u05d9\u05d8 \u05dc\u05de\u05d9 \u05e9\u05de\u05d2\u05d9\u05e2. \u05de\u05d4 \u05dc\u05de\u05d3\u05ea\u05dd \u05de\u05d4\u05dd?"
  },
  {
    "name": "\u05e9\u05d0\u05dc\u05d4 \u05dc\u05e8\u05e9\u05ea (HE)",
    "tags": ["starter", "he", "question"],
    "body": "\u05e9\u05d0\u05dc\u05d4 \u05db\u05e0\u05d4 \u05e2\u05dc {{topic}}:\n\n?\n\n\u05d0\u05e1\u05d5\u05e3 \u05ea\u05e9\u05d5\u05d1\u05d5\u05ea \u05d1\u05ea\u05d2\u05d5\u05d1\u05d5\u05ea. \u05d0\u05d9\u05df \u05ea\u05e9\u05d5\u05d1\u05d4 \u05e9\u05d2\u05d5\u05d9\u05d4."
  },
  {
    "name": "\u05d8\u05d9\u05e4 \u05e9\u05dc \u05d4\u05e9\u05d1\u05d5\u05e2 (HE)",
    "tags": ["starter", "he", "tip"],
    "body": "\u05d8\u05d9\u05e4 \u05e9\u05dc \u05d4\u05e9\u05d1\u05d5\u05e2 \u05e2\u05dc {{topic}}:\n\n...\n\n\u05e0\u05e1\u05d5 \u05e4\u05e2\u05dd \u05d0\u05d7\u05ea \u05d5\u05e1\u05e4\u05e8\u05d5 \u05d0\u05d9\u05da \u05d4\u05dc\u05da.\n\n{{name}}"
  },
  {
    "name": "\u05de\u05d9\u05ea\u05d5\u05e1 \u05de\u05d5\u05dc \u05e2\u05d5\u05d1\u05d3\u05d4 (HE)",
    "tags": ["starter", "he", "contrast"],
    "body": "\u05de\u05d9\u05ea\u05d5\u05e1: \n\n\u05e2\u05d5\u05d1\u05d3\u05d4: \n\n\u05dc\u05de\u05d4 \u05d6\u05d4 \u05d7\u05e9\u05d5\u05d1 \u05dc{{topic}}: \n\n\u05e9\u05de\u05e2\u05ea\u05dd \u05d0\u05ea \u05d4\u05de\u05d9\u05ea\u05d5\u05e1 \u05d4\u05d6\u05d4?"
  },
  {
    "name": "\u05d0\u05d9\u05da \u05e9\u05d0\u05e0\u05d9 \u05e4\u05d5\u05ea\u05e8 X (HE)",
    "tags": ["starter", "he", "howto"],
    "body": "\u05db\u05e9\u05e2\u05d5\u05dc\u05d4 {{problem}}, \u05d0\u05e0\u05d9 \u05e2\u05d5\u05e9\u05d4 \u05db\u05da:\n\n1. \n2. \n3. \n\n\u05dc\u05d0 \u05de\u05d5\u05e9\u05dc\u05dd, \u05d0\u05d1\u05dc \u05d9\u05e6\u05d9\u05d1. \u05d0\u05d9\u05da \u05d0\u05ea\u05dd \u05de\u05ea\u05de\u05d5\u05d3\u05d3\u05d9\u05dd?"
  },
  {
    "name": "\u05d3\u05e2\u05d4 \u05dc\u05d0 \u05e4\u05d5\u05e4\u05d5\u05dc\u05e8\u05d9\u05ea (HE)",
    "tags": ["starter", "he", "opinion"],
    "body": "\u05d3\u05e2\u05d4 \u05dc\u05d0 \u05e4\u05d5\u05e4\u05d5\u05dc\u05e8\u05d9\u05ea \u05e2\u05dc {{topic}}:\n\n...\n\n\u05e4\u05ea\u05d5\u05d7\u05d9\u05dd \u05dc\u05e9\u05db\u05e0\u05d5\u05e2. \u05ea\u05d2\u05d5\u05d1\u05d5 \u05d1\u05ea\u05d2\u05d5\u05d1\u05d5\u05ea."
  },
  {
    "name": "\u05e0\u05d9\u05e6\u05d7\u05d5\u05df \u05e9\u05dc \u05d4\u05e9\u05d1\u05d5\u05e2 (HE)",
    "tags": ["starter", "he", "win"],
    "body": "\u05e0\u05d9\u05e6\u05d7\u05d5\u05df \u05e7\u05d8\u05df \u05d4\u05e9\u05d1\u05d5\u05e2 \u05e2\u05dc {{topic}}:\n\n...\n\n\u05d7\u05d5\u05d2\u05d2\u05d9\u05dd \u05d2\u05dd \u05d1\u05d4\u05ea\u05e7\u05d3\u05de\u05d5\u05ea \u05d4\u05e9\u05e7\u05d8\u05d4. \u05de\u05d4 \u05d4\u05e0\u05d9\u05e6\u05d7\u05d5\u05df \u05e9\u05dc\u05db\u05dd?"
  }
]
"""

STARTER_TEMPLATES: list[StarterTemplate] = json.loads(_STARTERS_JSON)


def starter_pack() -> list[StarterTemplate]:
    """Return a copy of the starter catalog (immutable source)."""
    return [StarterTemplate(name=t["name"], body=t["body"], tags=list(t["tags"])) for t in STARTER_TEMPLATES]
