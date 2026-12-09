# FRIDAY AI

[![CI](https://github.com/SanketMaurya0408/friday-ai/actions/workflows/ci.yml/badge.svg)](https://github.com/SanketMaurya0408/friday-ai/actions/workflows/ci.yml)

A voice-first desktop assistant for Windows, built on the Gemini Live API. Talk to it, and it acts: it searches the web, drives the browser, controls apps and system settings, reads your screen, manages files and remembers what matters to you.

> Personal project, actively developed. It can run commands and control your desktop, so run it on a machine you trust.

## Features

| Area | What it can do | Modules |
| --- | --- | --- |
| Voice | Real-time spoken conversation with the Gemini Live API (native audio model) | `main.py` |
| Wake and mute | Double-clap to wake, automatic mute after a period of silence | `wake_manager.py` |
| Agent | Plans multi-step tasks, executes them from a queue and recovers from errors | `agent/planner.py`, `executor.py`, `task_queue.py`, `error_handler.py` |
| Web | Web search, live news, weather, flight search, YouTube playback and transcripts | `actions/web_search.py`, `news_action.py`, `weather_report.py`, `flight_finder.py`, `youtube_video.py` |
| Browser | Automated browsing with Playwright | `actions/browser_control.py` |
| Desktop | Open apps, change system settings, control the mouse and keyboard, run commands | `actions/open_app.py`, `computer_settings.py`, `computer_control.py`, `desktop.py`, `cmd_control.py` |
| Vision | Understands what is on your screen | `actions/screen_processor.py` |
| Files and code | File operations, coding help and a development agent | `actions/file_controller.py`, `code_helper.py`, `dev_agent.py` |
| Productivity | Reminders and messaging | `actions/reminder.py`, `send_message.py` |
| Memory | Saves and recalls long-term facts in a local JSON file | `memory/memory_manager.py` |
| Interface | Custom Tkinter HUD | `ui.py` |

## Architecture

```mermaid
flowchart TB
    subgraph PC["Your Windows PC"]
        MIC(["Microphone"])
        WAKE["wake_manager.py<br/>double-clap wake, auto-mute"]
        MAIN["main.py<br/>voice session + tool dispatch"]
        UI["ui.py<br/>Tkinter HUD"]
        TOOLS["actions/*<br/>19 tools"]
        QUEUE["agent/task_queue.py<br/>one task at a time"]
        EXEC["agent/executor.py<br/>plan, run steps, recover"]
        SAFE{{"core/safety.py<br/>path and command checks"}}
        MEM[("memory/long_term.json")]
    end
    LIVE["Gemini Live API<br/>speech in, speech out, tool calls"]
    TEXT["Gemini text models<br/>planner, error handler, memory extraction"]

    MIC --> MAIN
    WAKE -. "wakes when muted" .-> MAIN
    MAIN <--> LIVE
    MAIN --> UI
    MAIN -- "tool call" --> TOOLS
    MAIN -- "agent_task" --> QUEUE
    QUEUE --> EXEC
    EXEC -- "each plan step" --> TOOLS
    EXEC <--> TEXT
    MAIN -- "extracts facts" --> TEXT
    MAIN -- "save_memory" --> MEM
    MEM -- "loaded at session start" --> MAIN
    TOOLS -- "file, code and command tools" --> SAFE
```

1. **Voice session.** `main.py` streams microphone audio to the Gemini Live API and plays the spoken reply. If the connection drops it reconnects automatically. While muted, `wake_manager.py` owns the microphone and listens only for a double clap; it also mutes Friday after 500 seconds of silence.
2. **Tools.** The model can call 20 declared tools. `save_memory` is handled in `main.py`; the other 19 are functions in `actions/`, run on worker threads so the conversation never blocks.
3. **Agent tasks.** For multi-step requests the model calls `agent_task`. The task goes into a priority queue and the executor asks Gemini for a plan, runs each step with the same tools, and on an error decides whether to retry (up to 3 attempts per step), skip, replan (up to 2 times) or abort. A step with no matching tool falls back to `generated_code` (off by default, see Known limitations).
4. **Memory.** Facts are stored in `memory/long_term.json`, either when the model calls `save_memory` or when a Gemini model extracts them from a finished exchange. The file is loaded into the system prompt each time a session starts.
5. **Safety layer.** `core/safety.py` is where the rules live: file tools and `code_helper` change files only inside your home folder, secrets and credential folders cannot be read, `dev_agent` keeps generated files inside the project folder, and `cmd_control` classifies commands that did not come from its own templates. See Development below for details.

## Requirements

- Windows 10 or 11 (the desktop control relies on `pywinauto`, `comtypes` and `pycaw`)
- Python 3.11 or newer
- A microphone and speakers
- A [Gemini API key](https://aistudio.google.com/apikey)
- Optional: a [NewsData.io](https://newsdata.io) key for the news tool

## Setup

```bash
git clone https://github.com/SanketMaurya0408/friday-ai.git
cd friday-ai
python setup.py        # installs requirements and Playwright browsers
python main.py
```

On first launch the interface asks for your Gemini API key and saves it to `config/api_keys.json`. To configure keys by hand, copy `config/api_keys.example.json` to `config/api_keys.json` and fill it in.

## Configuration and privacy

- `config/api_keys.json` and `memory/long_term.json` are listed in `.gitignore`. Keep it that way so keys and personal memory are never committed.
- Conversation audio is processed by the Gemini API, so this is a cloud-backed assistant, not an offline one.
- Memory is stored locally in `memory/long_term.json`. Facts are extracted with a Gemini model before they are saved.
- `config/settings.json` (optional, git-ignored; start from `config/settings.example.json`) holds non-secret switches. Today that is `allow_generated_code`, which defaults to `false`.

## Project structure

```text
friday-ai/
├── main.py              entry point: audio loop, tool declarations, dispatch
├── ui.py                Tkinter interface
├── wake_manager.py      double-clap wake and auto-mute
├── actions/             one module per tool (browser, desktop, news, weather, ...)
├── agent/               planner, executor, task queue, error handler
├── memory/              long-term memory and config helpers
├── config/              API key configuration (example file only is tracked)
├── core/                system prompt, Gemini text adapter (gemini.py), safety checks (safety.py)
├── tests/               pytest suite and secrets guard
├── requirements.txt
└── setup.py
```

## Development

```bash
pip install -r requirements-dev.txt
ruff check .     # lint
pytest           # unit tests
```

The tests cover the pure-Python parts (task queue, safety rules, repository hygiene), so they run on Linux, macOS and Windows without a microphone or API key. CI runs them on every push and pull request.

- `core/safety.py` holds path validation and command classification (read-only, needs approval, blocked). `actions/file_controller.py` uses it so that creating, writing, deleting, moving, copying into and renaming files only works inside your home folder; `.ssh`, `.gnupg`, `.aws` and `AppData` are off limits, and your home folder and its standard folders (Desktop, Documents, ...) cannot themselves be deleted, moved or renamed. Deletes go to the Recycle Bin and never fall back to a permanent delete. Files that look like secrets (`api_keys.json`, `.env`, private keys and certificates) and the protected folders cannot be read, opened or copied, and the code and project tools (`code_helper`, `dev_agent`) follow the same rules: `code_helper` stays inside your home folder, and `dev_agent` keeps generated files inside the project folder. Listing and searching file names is not restricted.
- `tests/test_cmd_control_blocklist.py` records what today's command blocklist catches and, as strict `xfail` tests, what it misses.
- `tests/test_repo_hygiene.py` fails the build if API keys, `memory/long_term.json` or bytecode get committed.

## Roadmap

The planned approval workflow (approved workspace, plan preview, checkpoints, rollback) and the Build Week checklist are in [BUILD_WEEK_PLAN.md](BUILD_WEEK_PLAN.md).

## Known limitations

- Windows only; some tools have no Linux or macOS equivalent yet.
- Needs an internet connection and a Gemini API key.
- Free-tier Gemini rate limits apply.
- Desktop and command tools act with your user permissions, so review what you ask it to do.
- **Model-written Python is off by default.** If an agent step names a tool that does not exist (or has none), the executor can ask Gemini to write a Python script and run it with your user permissions (120 second timeout), without the file and command checks above. That is disabled unless `config/settings.json` contains `"allow_generated_code": true` (copy `config/settings.example.json`). Turn it on only on a machine and account you trust.
- `desktop_control` also runs code written by the model, behind its own blocklist.

## Author

Built by [Sanket Maurya](https://github.com/SanketMaurya0408) · [Portfolio](https://sanket-verse.vercel.app)

## License

MIT. See [LICENSE](LICENSE).
