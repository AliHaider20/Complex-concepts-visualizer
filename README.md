# 🧠 Concept Visualizer

> ⚠️ **Project Status: Under Active Development**

Paste a YouTube link → AI finds the hard concepts in the video → click a concept button → AI generates an interactive visual explanation (animated SVG / canvas / diagrams).

**Stack:** React (Vite) + FastAPI + OpenRouter (free models)

## How it works

1. `POST /api/extract` — pulls the video transcript (`youtube-transcript-api`), sends it to the LLM, gets back a JSON list of hard concepts with difficulty ratings.
2. Frontend renders each concept as a clickable chip.
3. `POST /api/visualize` — on click, the LLM generates a self-contained interactive HTML page explaining that concept visually. It renders in a sandboxed iframe (`sandbox="allow-scripts"` — no access to your app or cookies).

## Setup

### 1. Get a free API key

Sign up at [https://openrouter.ai](https://openrouter.ai) and create a key at [https://openrouter.ai/keys](https://openrouter.ai/keys) — no credit card needed.

### 2. Backend

```bash
cd backend
python -m venv venv
venv\Scripts\activate        # Windows  (mac/linux: source venv/bin/activate)
pip install -r requirements.txt
copy .env.example .env       # then edit .env and paste your key
uvicorn main:app --reload --port 8000

```

### 3. Frontend (separate terminal)

```bash
cd frontend
npm install
npm run dev

```

Open http://localhost:5173

## Notes & limits

* **Free-tier limits:** OpenRouter free models allow ~50 requests/day (20/min) without balance; $10 balance raises it to 1,000/day. Each video analysis = 1 request; each concept click = 1 request (cached after first click).
* **Change model:** edit `OPENROUTER_MODEL` in `backend/.env`. Swapping to Gemini or Groq later only requires changing the URL + key in `main.py` (both are OpenAI-compatible-ish).
* **Runs locally only:** YouTube blocks transcript requests from cloud-provider IPs. If you deploy later, you'll need a rotating residential proxy (Webshare integrates with `youtube-transcript-api`) or a paid transcript API.
* **English captions required** for v1. Videos without captions will return a 404.

## Future Development & Ideas for v2

### 🛠️ Core Functionality & UX

* **Direct Concept Input:** Allow users to type a standalone concept or topic directly into the search bar, bypassing the need for a YouTube video entirely to generate a visual from scratch.
* **Feedback Loop:** Allow users to rate generated visuals and provide iterative text prompts to refine them.
* **Standalone Export:** Let users download the generated interactive visual as a single, shareable HTML file.

### 🔍 Advanced Agents & Data

* **Research Agent:** Integrate web search capabilities to fetch external context, deep-dive data, and up-to-date documentation to enrich concept extraction.
* **Evaluation Dataset:** Construct a dedicated evaluation dataset to systematically track, test, and benchmark visual generation quality and concept accuracy.
* **SQLite Caching:** Cache transcript analyses locally so re-pasting an identical URL is instantaneous.

### 💸 Optimization & Efficiency

* **Local Model Support:** Reduce API costs to zero by adding support for local inference via Ollama and vLLM.
* **Multi-Language Support:** Expand transcript parsing beyond English captions.
