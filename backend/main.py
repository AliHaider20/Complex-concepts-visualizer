"""
Concept Visualizer - FastAPI backend (v2: templated visuals)
The LLM no longer writes full HTML pages. It fills a fixed shell that
pre-loads JSXGraph, p5.js and KaTeX, so it only writes ~15-60 lines of
library code. Failed visuals report their JS error back for a one-shot
auto-repair.
"""

import json
import os
import re

import httpx
from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from youtube_transcript_api import YouTubeTranscriptApi
from youtube_transcript_api._errors import (
    NoTranscriptFound,
    TranscriptsDisabled,
    VideoUnavailable,
)

load_dotenv()

OPENROUTER_API_KEY = os.getenv("OPENROUTER_API_KEY", "")
OPENROUTER_URL = "https://openrouter.ai/api/v1/chat/completions"
MODEL = os.getenv("OPENROUTER_MODEL", "google/gemma-3-27b-it:free")

app = FastAPI(title="Concept Visualizer API")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
    allow_methods=["*"],
    allow_headers=["*"],
)


# ---------- request models ----------

class ExtractRequest(BaseModel):
    url: str


class VisualizeRequest(BaseModel):
    concept: str
    context: str = ""
    # set on auto-repair:
    previous_code: str = ""
    error: str = ""


# ---------- the fixed HTML shell ----------
# Libraries and theme live HERE, under our control. The model only fills
# __PAYLOAD__ (JSON metadata) and __USER_CODE__ (its JSXGraph/p5 code).

VIS_SHELL = """<!DOCTYPE html>
<html>
<head>
<meta charset="utf-8">
<script>
window.onerror = function (msg, src, line) {
  parent.postMessage({ type: "viz-error", message: msg + " (line " + line + ")" }, "*");
  return false;
};
</script>
<link rel="stylesheet" href="https://cdn.jsdelivr.net/npm/jsxgraph@1.11.1/distrib/jsxgraph.css">
<script src="https://cdn.jsdelivr.net/npm/jsxgraph@1.11.1/distrib/jsxgraphcore.js"></script>
<script src="https://cdn.jsdelivr.net/npm/p5@1.11.3/lib/p5.min.js"></script>
<link rel="stylesheet" href="https://cdn.jsdelivr.net/npm/katex@0.16.21/dist/katex.min.css">
<script src="https://cdn.jsdelivr.net/npm/katex@0.16.21/dist/katex.min.js"></script>
<style>
  * { box-sizing: border-box; }
  body {
    background: #0f1117; color: #e5e7eb; margin: 0;
    font-family: 'Segoe UI', system-ui, sans-serif; padding: 1.5rem;
  }
  .wrap { max-width: 760px; margin: 0 auto; }
  h1 { font-size: 1.4rem; font-weight: 600; margin: 0 0 .5rem; }
  #formula { text-align: center; margin: .75rem 0 1rem; font-size: 1.15rem; }
  #board {
    width: 700px; height: 400px; max-width: 100%; margin: 0 auto;
    background: #12141c; border: 1px solid #2d3348; border-radius: 10px;
  }
  #canvas-holder { display: flex; justify-content: center; }
  #canvas-holder canvas { border: 1px solid #2d3348; border-radius: 10px; }
  #explanation { margin-top: 1.25rem; line-height: 1.6; color: #c7cbd4; }
  #analogy { margin-top: .75rem; color: #9ca3af; font-style: italic; }
  .jxgbox { border-radius: 10px !important; }
</style>
</head>
<body>
<div class="wrap">
  <h1 id="title"></h1>
  <div id="formula"></div>
  <div id="board"></div>
  <div id="canvas-holder"></div>
  <div id="explanation"></div>
  <div id="analogy"></div>
</div>
<script>
  var M = __PAYLOAD__;
  document.getElementById("title").textContent = M.title;
  document.getElementById("explanation").textContent = M.explanation;
  document.getElementById("analogy").textContent = M.analogy ? "Analogy: " + M.analogy : "";
  if (M.formula) {
    try {
      katex.render(M.formula, document.getElementById("formula"),
                   { displayMode: true, throwOnError: false });
    } catch (e) {}
  }
  if (M.library !== "jsxgraph") {
    document.getElementById("board").style.display = "none";
  }
  // p5 global mode appends its canvas to <body>; move it into the holder.
  if (M.library === "p5") {
    new MutationObserver(function () {
      var c = document.querySelector("body > canvas");
      if (c) document.getElementById("canvas-holder").appendChild(c);
    }).observe(document.body, { childList: true });
  }
</script>
<script>
__USER_CODE__
</script>
</body>
</html>"""


def build_visual_html(meta: dict, code: str) -> str:
    payload = json.dumps({
        "title": meta.get("title", ""),
        "formula": meta.get("formula", ""),
        "explanation": meta.get("explanation", ""),
        "analogy": meta.get("analogy", ""),
        "library": meta.get("library", "jsxgraph"),
    })
    return VIS_SHELL.replace("__PAYLOAD__", payload).replace("__USER_CODE__", code)


# ---------- helpers ----------

def video_id_from_url(url: str) -> str:
    patterns = [
        r"(?:v=|/videos/|embed/|youtu\.be/|/shorts/|/live/)([A-Za-z0-9_-]{11})",
        r"^([A-Za-z0-9_-]{11})$",
    ]
    for p in patterns:
        m = re.search(p, url.strip())
        if m:
            return m.group(1)
    raise HTTPException(400, "Could not parse a YouTube video ID from that URL.")


def fetch_transcript(video_id: str) -> str:
    try:
        api = YouTubeTranscriptApi()
        fetched = api.fetch(video_id, languages=["en", "en-US", "en-GB"])
        return " ".join(snippet.text for snippet in fetched)
    except (TranscriptsDisabled, NoTranscriptFound):
        raise HTTPException(404, "This video has no English transcript/captions available.")
    except VideoUnavailable:
        raise HTTPException(404, "Video unavailable.")
    except Exception as e:
        raise HTTPException(502, f"Transcript fetch failed: {e}")


async def call_llm(system: str, user: str, max_tokens: int = 4000) -> str:
    if not OPENROUTER_API_KEY:
        raise HTTPException(500, "OPENROUTER_API_KEY is not set. Add it to backend/.env")
    async with httpx.AsyncClient(timeout=120) as client:
        resp = await client.post(
            OPENROUTER_URL,
            headers={
                "Authorization": f"Bearer {OPENROUTER_API_KEY}",
                "HTTP-Referer": "http://localhost:5173",
                "X-Title": "Concept Visualizer",
            },
            json={
                "model": MODEL,
                "max_tokens": max_tokens,
                "messages": [
                    {"role": "system", "content": system},
                    {"role": "user", "content": user},
                ],
            },
        )
    if resp.status_code == 429:
        raise HTTPException(429, "OpenRouter rate limit hit (free tier). Try again in a minute.")
    if resp.status_code != 200:
        raise HTTPException(502, f"LLM error {resp.status_code}: {resp.text[:300]}")
    data = resp.json()
    try:
        return data["choices"][0]["message"]["content"]
    except (KeyError, IndexError):
        raise HTTPException(502, f"Unexpected LLM response: {json.dumps(data)[:300]}")


def extract_json_array(text: str) -> list:
    text = re.sub(r"```(?:json)?", "", text).strip("` \n")
    start, end = text.find("["), text.rfind("]")
    if start == -1 or end == -1:
        raise HTTPException(502, "AI did not return valid JSON. Try again.")
    return json.loads(text[start : end + 1])


def parse_section(name: str, text: str) -> str:
    m = re.search(rf"---{name}---\s*(.*?)(?=\n---[A-Z]+---|\Z)", text, re.S)
    return m.group(1).strip() if m else ""


def strip_fences(code: str) -> str:
    m = re.search(r"```(?:js|javascript)?\s*(.*?)```", code, re.S)
    return m.group(1).strip() if m else code.strip()


# ---------- prompts ----------

VIS_RULES = """You write code for a FIXED page that already loads JSXGraph 1.11, p5.js 1.11 and KaTeX. Dark theme (#0f1117 bg). You output ONLY these sections, exactly in this format:

---LIBRARY---
jsxgraph OR p5
---TITLE---
Short title
---FORMULA---
The key formula in LaTeX (e.g. x = x_0 + v_0 t + \\frac{1}{2} a t^2), or NONE
---CODE---
```js
(your code)
```
---EXPLANATION---
2-4 plain sentences building intuition. No LaTeX, no HTML.
---ANALOGY---
One everyday analogy sentence.

Library choice:
- jsxgraph: function graphs, geometry, vectors, anything driven by adjustable parameters. A <div id="board"> (700x400) exists. Start with JXG.JSXGraph.initBoard('board', {boundingbox: [...], axis: true, showCopyright: false}). Use board.create('slider', ...) for parameters (2-3 max). Colors: strokeColor '#8b5cf6' for the main object, '#e5e7eb' for secondary, fillColor '#8b5cf6'.
- p5: motion, simulations, particle/step-by-step animations. Global mode: function setup() { createCanvas(700, 400); } and function draw(). First line of draw: background('#0f1117'). Stroke/fill in light colors, accent '#8b5cf6'. Animation must start automatically.

Hard rules for CODE:
1. The visual MUST be fully drawn immediately on load with sensible defaults - never blank until interaction.
2. Plain text only inside labels/text() - never $...$ LaTeX.
3. No fetch, alert, localStorage, document.write, external resources, setTimeout loops (use slider callbacks or draw()).
4. Under 100 lines. Simple and correct beats fancy and broken.
5. Do not touch #title, #formula, #explanation - the page fills those from your other sections."""


# ---------- endpoints ----------

@app.post("/api/extract")
async def extract(req: ExtractRequest):
    vid = video_id_from_url(req.url)
    transcript = fetch_transcript(vid)
    trimmed = transcript[:60000]

    system = (
        "You are an expert educator. You identify concepts in lecture/video "
        "transcripts that a typical learner would find hard to understand."
    )
    user = f"""Analyze this video transcript. Identify the 4-8 HARDEST concepts -
ones needing background knowledge, abstraction, or visual intuition.

Return ONLY a JSON array, no other text:
[{{"concept": "short name (2-5 words)",
   "difficulty": "medium|hard|very hard",
   "why_hard": "one sentence",
   "context": "1-2 sentence excerpt or paraphrase from the transcript where it appears"}}]

TRANSCRIPT:
{trimmed}"""

    raw = await call_llm(system, user)
    concepts = extract_json_array(raw)
    return {"video_id": vid, "transcript_chars": len(transcript), "concepts": concepts}


@app.post("/api/visualize")
async def visualize(req: VisualizeRequest):
    system = (
        "You are a master of visual teaching, like 3Blue1Brown. "
        "You write small, correct JSXGraph or p5.js programs.\n\n" + VIS_RULES
    )

    if req.error and req.previous_code:
        user = f"""Your previous code for the concept "{req.concept}" crashed.

ERROR: {req.error}

PREVIOUS CODE:
{req.previous_code}

Fix the bug (or simplify the approach if needed) and return ALL sections again in the required format."""
    else:
        user = f"""Create a visual explanation for the concept: "{req.concept}"

Context from the video: {req.context or "none"}

Return all sections in the required format."""

    raw = await call_llm(system, user, max_tokens=6000)

    library = parse_section("LIBRARY", raw).lower()
    library = "p5" if "p5" in library else "jsxgraph"
    code = strip_fences(parse_section("CODE", raw))
    if not code:
        raise HTTPException(502, "AI returned no code section. Click the concept again.")
    formula = parse_section("FORMULA", raw)
    if formula.upper() == "NONE":
        formula = ""

    meta = {
        "title": parse_section("TITLE", raw) or req.concept,
        "formula": formula,
        "explanation": parse_section("EXPLANATION", raw),
        "analogy": parse_section("ANALOGY", raw),
        "library": library,
    }
    return {"html": build_visual_html(meta, code), "code": code, "library": library}


@app.get("/api/health")
async def health():
    return {"ok": True, "model": MODEL, "key_set": bool(OPENROUTER_API_KEY)}
