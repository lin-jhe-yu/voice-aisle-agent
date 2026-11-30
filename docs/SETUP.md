# Set up a real-catalog demo

Use a GitHub account with access to this repository and a terminal with Git, Make and Python 3.11 or 3.12. The package declares Python 3.11 or newer. The clean installation was verified on Linux with Python 3.12 and CPU-only PyTorch. Python 3.13 has not been verified with the pinned voice dependencies.

## 1. Install from main

```bash
git clone https://github.com/lin-jhe-yu/voice-aisle-agent.git
cd voice-aisle-agent
git switch main
git pull --ff-only origin main
python3.11 -m venv .venv       # python3.12 also works
. .venv/bin/activate
python -m pip install -e ".[dev,gemini]"
python -m pip check
cp .env.example .env            # fresh clone only
```

Activate `.venv` again when opening a new terminal. `make setup` installs the development and voice dependencies. The editable install above also installs the Google Gen AI SDK. If you previously ran only `make setup`, run the editable install in the same environment. You can check the SDK with `python -c "from google import genai"` before supplying a key.
The project pins `av==18.1.1` for audio decoding. If your installed environment still uses the yanked `18.1.0` release, rerun the installation command above from the updated checkout.

## 2. Download the catalog and models

Keep Hugging Face online for the initial downloads. Run from the repository root with the virtual environment active.

| Command | What to expect |
| --- | --- |
| `make data` | Reads the Kaggle handle `promptcloud/amazon-product-dataset-2020` from [config/slice.yaml](../config/slice.yaml). KaggleHub downloads the public dataset, copies the CSV to `data/raw/`, and the builder writes `data/processed/products.parquet`. An empty-cache run with no Kaggle account credentials produced **3,765 products**. |
| `make index` | Downloads `BAAI/bge-small-en-v1.5` from Hugging Face (about 130 MB of weights), embeds the catalog and runs five sample queries. Allow time for the first build. [#104](https://github.com/lin-jhe-yu/voice-aisle-agent/issues/104) estimates about 90 seconds. Our Linux CPU run took 5 min 19 s including the download and five queries. Look for `products.faiss`, `doc_ids.json` and `manifest.json` in `index/`. |
| `./scripts/download_voice_models.sh` | Downloads Piper's `en_US-lessac-medium` voice to `~/.cache/voice-aisle-agent/piper/` and Whisper's `base.en` to the Hugging Face cache. The two models total about 210 MB. The script uses `piper-tts` and `faster-whisper` from the package install. Skip this step for a typed-only demo with speech output off. |

If Kaggle is unreachable but you have the dataset, put its extracted CSV under `data/raw/` and rerun `make data`. To check both voice models on the demo machine after downloading, run:

```bash
HF_HUB_OFFLINE=1 VOICE_LIVE=1 python -m pytest -q tests/unit/test_voice.py -k live_round_trip
```

This synthesizes speech with Piper and transcribes it with Whisper. It does not require a microphone or API key.

## 3. Choose what is live

The example defaults to `MCP_BACKEND=fixtures`. Change that line in your local `.env` and uncomment the other two settings at the end of the file **after** downloading the models. Keep key values in your local `.env` or your shell. The launcher sources `.env` on startup, so remove an empty assignment from that file if you supply that variable through the shell.

```dotenv
MCP_BACKEND=real
HF_HUB_OFFLINE=1
OMP_NUM_THREADS=1
```

- **Catalog only.** Leave `LLM_PROVIDER` and search credentials empty. The empty provider selects the fake model setting, so the UI uses rule-based routing and a template answer. Retrieval still uses the real index.
- **Gemini routing.** Set `LLM_PROVIDER=gemini`, `LLM_MODEL=gemini-3.5-flash-lite` and your agent's `GEMINI_API_KEY`. The model badge identifies the configured provider. To verify a live request, inspect the router step for a successful model call in that turn's trace.
- **Live web search.** Set `SEARCH_API_PROVIDER=serper` and supply `SEARCH_API_KEY`. A catalog question can be verified without contacting Serper.
- **ProofAgent Nano guard (optional, off by default).** Set `GUARD_PROVIDER=proofagent` and `PROOFAGENT_NANO_API_KEY` in your local `.env` (the key stays there). The local guard still runs; the request and the answer are also checked by ProofAgent Nano over MCP, and the step log shows both verdicts. It makes up to five calls per turn (three for an ordinary turn) and adds roughly half a second to each (up to 2.5 s: 5 calls × 0.5 s), and your text leaves the machine, so turn it on only for a demo where that is acceptable. If the key is missing, the page shows a warning and uses the local guard. `PROOFAGENT_NANO_URL` (must start with `https://`), `GUARD_TIMEOUT_S` (default 3 seconds, applied per socket operation, not to the whole call) and `GUARD_ON_ERROR` (`local` default, or `closed`) are optional; `tests/live/test_external_guard_live.py` is an opt-in check with `GUARD_LIVE=on`.

`HF_HUB_OFFLINE=1` lets the demo use cached Hugging Face weights immediately. The team observed online metadata checks taking about 60 seconds, long enough for the UI to fall back to fixtures. The one-thread setting in `scripts/build_index.sh` applies to the build process. The stdio server has its own one-thread default. Setting `OMP_NUM_THREADS=1` in `.env` also overrides a higher shell setting, which helps avoid OpenMP crashes on macOS.

## Demo-day checklist

1. Start from an up-to-date `main` (`git switch main`, then `git pull --ff-only origin main` in a clean checkout). Confirm the models and index were prepared on this machine.
2. Activate `.venv`, then run `make demo`. Open the local URL Streamlit prints and choose **Live**. The UI starts its own stdio MCP server. Use `make mcp` only for standalone server diagnostics.
3. Check the tools badge for **MCP server (stdio), backend: real**. Either amber fixtures label means invented products are in use. Check the model badge separately. **No LLM: rule-based nodes** is expected for the catalog-only check.
4. Turn off **Read typed answers aloud** for a text check. Try **“Find me a science kit under $30.”** Open the steps and sources. Look for a successful `rag.search` and a cited catalog `doc_id`.
5. To verify where those products came from, match the tool call's `request_id` in `logs/traces/<trace_id>.json` to `response.request_id` in `logs/mcp_tool_calls.jsonl`. The matching record should have `source` equal to `faiss-index`, `status` equal to `ok`, and the cited ID among `response.results[].doc_id`. This check works with a template answer.
6. For a voice demo, record the same question using the microphone, check the transcript and play the spoken answer. If the tools badge shows fixtures, stop Streamlit, verify `MCP_BACKEND`, the three index files and the model cache, then restart `make demo`. Restart after changing `.env` too.

On 2026-11-27, the science-kit check on the 3,765-product index returned ten candidates. All three catalog IDs cited on screen appeared in the matching FAISS response and the local product table. This check used the rule-based router with Gemini and web search disabled.
