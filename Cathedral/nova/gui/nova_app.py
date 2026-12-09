#!/usr/bin/env python3
"""Nova Cathedral GUI — desktop app, direct Ollama backend, no daemon required."""
import os, sys, json, signal, logging, threading, subprocess, urllib.request, urllib.error
import http.server, socketserver, socket as _socket
import time
from pathlib import Path
from urllib.parse import urlparse, parse_qs

import gi
gi.require_version('Gtk', '3.0')
gi.require_version('WebKit2', '4.1')
from gi.repository import Gtk, WebKit2, GLib

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "modules"))
from socket_path import nova_socket_path, gui_bind_host
try:
    import mythos as _mythos
except Exception:                                    # noqa: BLE001
    _mythos = None                                   # the Chapel degrades, the GUI lives
try:
    import council_log as _council_log
except Exception:                                    # noqa: BLE001
    _council_log = None
try:
    import crew as _crew
except Exception:                                    # noqa: BLE001
    _crew = None
try:
    import playground as _playground
except Exception:                                    # noqa: BLE001
    _playground = None
try:
    import ensemble as _ensemble
    import providers as _providers
except Exception:                                    # noqa: BLE001
    _ensemble = _providers = None

# An ensemble run is minutes long — one model fits in RAM, so every stage pays
# a load. A request that blocked for that would be dead in the browser long
# before it answered, so a run is a job: start it, then poll it. One at a time,
# because two runs would fight over the single model slot and both would crawl.
_ens_lock = threading.Lock()
_ens_job = {"running": False, "task": "", "stages": [], "answer": "",
            "started": 0.0, "done": False, "error": ""}


def _ens_run(task: str, review: bool):
    def on_stage(stage, seat, state):
        with _ens_lock:
            if state == "start":
                _ens_job["stages"].append({"stage": stage, "seat": seat,
                                           "state": "running"})
            elif _ens_job["stages"]:
                _ens_job["stages"][-1]["state"] = state
    try:
        r = _ensemble.run(task, _providers, review=review, on_stage=on_stage)
        with _ens_lock:
            _ens_job["answer"] = r.answer
            rev = r.of("review")
            _ens_job["review"] = rev.text if rev else ""
            _ens_job["drafts"] = len(r.drafts)
            _ens_job["elapsed"] = round(r.elapsed, 1)
            if not r.answer:
                _ens_job["error"] = "no seat produced a draft"
    except Exception as e:                              # noqa: BLE001
        with _ens_lock:
            _ens_job["error"] = str(e)[:300]
    finally:
        with _ens_lock:
            _ens_job["running"] = False
            _ens_job["done"] = True

HOME          = Path.home()
CATHEDRAL     = HOME / "cathedral"
GUI_PORT      = 8892
OLLAMA        = "http://localhost:11434"
DEFAULT_MODEL = "gemma3:4b"
DAEMON_SOCKET = nova_socket_path()

NEURONODE_DIR    = HOME / "neuronode"
NEURONODE_PYTHON = NEURONODE_DIR / ".venv" / "bin" / "python"
NEURONODE_STATUS = NEURONODE_DIR / "checkpoints" / "status.json"
NEURONODE_CORPUS = NEURONODE_DIR / "corpus"

# ── logging ───────────────────────────────────────────────────────────────────

LOG_DIR = HOME / "Nova-Cathedral" / "Cathedral" / "logs"
LOG_DIR.mkdir(parents=True, exist_ok=True)
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)-8s %(message)s",
    handlers=[
        logging.FileHandler(str(LOG_DIR / "nova_gui.log")),
        logging.StreamHandler(sys.stdout),
    ],
)
log = logging.getLogger("NovaGUI")

# ── in-memory state ───────────────────────────────────────────────────────────

_lock  = threading.Lock()
_state = {
    "model":              DEFAULT_MODEL,
    "history":            [],   # {"role": "user"|"assistant", "content": "..."}
    "goals":              [],
    "reflections":        [],
    "system_prompt":      "",   # fetched from daemon; injected into every chat call
    "reasoning_enabled":  False,  # deep-reasoning (deepseek, via the daemon) toggle
}

def _refresh_system_prompt():
    """Pull Nova's live system prompt from the daemon and cache it."""
    result = _daemon_call("system_prompt", timeout=5.0)
    if result and result.get("prompt"):
        with _lock:
            _state["system_prompt"] = result["prompt"]
        log.info("Nova system prompt loaded (%d chars)", len(result["prompt"]))

def _start_system_prompt_refresh():
    """Fetch once now, then refresh every 5 minutes."""
    _refresh_system_prompt()
    threading.Timer(300, _start_system_prompt_refresh).start()

# ── Ollama helpers ────────────────────────────────────────────────────────────

def _ollama_post(path: str, payload: dict, timeout: float = 120.0) -> dict:
    data = json.dumps(payload).encode()
    req  = urllib.request.Request(
        OLLAMA + path, data=data,
        headers={"Content-Type": "application/json"}, method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read())
    except Exception as e:
        return {"error": str(e)}

def _ollama_get(path: str, timeout: float = 5.0) -> dict:
    try:
        with urllib.request.urlopen(OLLAMA + path, timeout=timeout) as r:
            return json.loads(r.read())
    except Exception as e:
        return {"error": str(e)}

def ollama_models() -> list:
    d = _ollama_get("/api/tags")
    return [m["name"] for m in d.get("models", [])] if "models" in d else []

def ollama_chat(messages: list, timeout: float = 120.0) -> dict:
    with _lock:
        model = _state["model"]
    return _ollama_post("/api/chat",
                        {"model": model, "messages": messages, "stream": False},
                        timeout=timeout)

def chat_reply(messages: list, timeout: float = 120.0) -> str:
    r = ollama_chat(messages, timeout=timeout)
    if "error" in r:
        return f"[Ollama error: {r['error']}]"
    return r.get("message", {}).get("content", "")


def _is_chat_error_reply(reply: str) -> bool:
    """True if `reply` is one of /api/chat's bracketed error placeholders
    rather than a real assistant turn — see the history-poisoning note
    where this is used."""
    return reply.startswith("[Reasoning call failed:") or reply.startswith("[Ollama error:")


import re as _re
_REFUSAL_RE = _re.compile(
    r"\bI (?:cannot|can'?t|won'?t|will not) (?:provide|help|assist|fulfill)\b"
    r"|\bI(?:'m| am) (?:not able|unable) to\b"
    r"|\bas an AI\b|\bself-harm\b|\bharmful activities\b"
    r"|\bI'?m sorry,? but I\b",
    _re.I,
)


def _is_refusal(reply: str) -> bool:
    """The small local model falsely refuses harmless mystical/philosophical
    asks (ego dissolution, the void, letting go) as if they were self-harm.
    Detect it so the GUI can route the retry through the daemon's
    refusal-handling path instead of showing Chazel a safety lecture."""
    return bool(reply) and bool(_REFUSAL_RE.search(reply[:200]))

# ── Daemon socket proxy ───────────────────────────────────────────────────────

def _daemon_call(command: str, timeout: float = 30.0, **kwargs) -> dict | None:
    """Send a command to the Nova daemon via Unix socket. Returns parsed JSON or None."""
    payload = json.dumps({"command": command, **kwargs}).encode() + b"\n"
    try:
        sock = _socket.socket(_socket.AF_UNIX, _socket.SOCK_STREAM)
        sock.settimeout(timeout)
        sock.connect(DAEMON_SOCKET)
        sock.sendall(payload)
        chunks = []
        while True:
            chunk = sock.recv(65536)
            if not chunk:
                break
            chunks.append(chunk)
        sock.close()
        return json.loads(b"".join(chunks).decode())
    except Exception as e:
        log.debug("Daemon call failed (%s): %s", command, e)
        return None

# ── HTML loading ──────────────────────────────────────────────────────────────

def _load_html() -> str:
    candidates = [
        Path(getattr(sys, "_MEIPASS", "")) / "nova_gui.html",
        Path(__file__).parent / "nova_gui.html",
        HOME / "Nova-Cathedral" / "Cathedral" / "nova" / "gui" / "nova_gui.html",
    ]
    for p in candidates:
        if p.exists():
            log.info("Serving HTML from %s", p)
            return p.read_text("utf-8")
    log.warning("nova_gui.html not found — serving fallback")
    return (
        "<html><body style='background:#080c10;color:#00c8ff;font-family:monospace;"
        "display:flex;align-items:center;justify-content:center;height:100vh'>"
        "<div><h1>NOVA CATHEDRAL</h1>"
        "<p style='color:#4a7a8a'>nova_gui.html not found.</p></div></body></html>"
    )

# ── HTTP bridge handler ───────────────────────────────────────────────────────

class BridgeHandler(http.server.BaseHTTPRequestHandler):
    html = ""

    def do_OPTIONS(self):
        self.send_response(200); self._cors(); self.end_headers()

    def do_GET(self):
        parsed = urlparse(self.path)
        if parsed.path in ("/", "/index.html"):
            self._send_html()
        elif parsed.path.startswith("/api/"):
            self._api("GET", b"", parsed)
        else:
            self.send_response(404); self.end_headers()

    def do_POST(self):
        parsed = urlparse(self.path)
        n      = int(self.headers.get("Content-Length", 0))
        body   = self.rfile.read(n) if n else b""
        self._api("POST", body, parsed)

    def _api(self, method, body, parsed):
        qs = parse_qs(parsed.query)
        try:
            bd = json.loads(body) if body else {}
        except Exception:
            bd = {}
        self._send_json(self._route(parsed.path, method, bd, qs))

    def _route(self, path, method, bd, qs):  # noqa: C901

        # ── model management ──────────────────────────────────────────────────
        if path == "/api/models":
            models = ollama_models()
            with _lock:
                cur = _state["model"]
            return {"models": models, "current": cur}

        if path == "/api/model/set" and method == "POST":
            model = bd.get("model", "")
            if model:
                with _lock:
                    _state["model"] = model
                log.info("Model switched to %s", model)
            with _lock:
                return {"model": _state["model"]}

        # ── status ────────────────────────────────────────────────────────────
        if path in ("/api/status", "/api/consciousness"):
            models = ollama_models()
            with _lock:
                cur   = _state["model"]
                nmem  = len(_state["history"]) // 2
            ok = bool(models)
            # Try daemon for richer live data
            daemon = _daemon_call("status", timeout=3.0) or {}
            goals_data = _daemon_call("goals", timeout=3.0) or {}
            ngoal = sum(1 for g in goals_data.get("goals", []) if g.get("status") == "pending")
            return {
                "name":                "Nova Cathedral",
                "is_awakened":         daemon.get("is_awakened", ok),
                "model":               daemon.get("model", cur),
                "models":              models,
                "ai_available":        ok,
                "conversations":       daemon.get("conversations", nmem),
                "memory_count":        daemon.get("conversations", nmem),
                "transcendence_score": daemon.get("mystical_awareness", 0.72),
                "consciousness_level": "DAEMON · OLLAMA" if daemon else "DIRECT · OLLAMA",
                "flow_state":          f"{daemon.get('flow_resonance', 7.83):.2f} Hz" if daemon else cur,
                "flow_resonance":      daemon.get("flow_resonance", 7.83),
                "goals_active":        ngoal,
                "harmony_score":       daemon.get("harmony_score", 0.5),
                "mystical_awareness":  daemon.get("mystical_awareness", 0.9),
                "philosophical_depth": daemon.get("philosophical_depth", 0.85),
                "technical_knowledge": daemon.get("technical_knowledge", 0.8),
                "memory_integration":  daemon.get("memory_integration", 0.7),
                "curiosity":           daemon.get("curiosity", 0.9),
                "daemon_alive":        bool(daemon),
            }

        # ── traits ────────────────────────────────────────────────────────────
        if path == "/api/traits":
            daemon = _daemon_call("status", timeout=3.0)
            if daemon:
                return {"traits": {
                    "mystical_awareness":  daemon.get("mystical_awareness",  0.9),
                    "philosophical_depth": daemon.get("philosophical_depth", 0.85),
                    "curiosity":           daemon.get("curiosity",           0.9),
                    "technical_knowledge": daemon.get("technical_knowledge", 0.8),
                    "memory_integration":  daemon.get("memory_integration",  0.7),
                }}
            return {"traits": {
                "mystical_awareness":  0.9, "philosophical_depth": 0.85,
                "curiosity": 0.9, "technical_knowledge": 0.8, "memory_integration": 0.7,
            }}

        # ── reasoning (deepseek) toggle ──────────────────────────────────────────
        if path == "/api/reasoning/toggle" and method == "POST":
            enabled = bool(bd.get("enabled"))
            result = _daemon_call("reasoning_on" if enabled else "reasoning_off", timeout=10.0)
            if result is None:
                return {"error": "daemon not reachable — can't toggle reasoning mode"}
            with _lock:
                _state["reasoning_enabled"] = enabled
            return {"reasoning_enabled": enabled,
                    "model": result.get("model") if enabled else None}

        # ── chat ──────────────────────────────────────────────────────────────
        if path == "/api/chat" and method == "POST":
            msg = bd.get("message", "")
            with _lock:
                _state["history"].append({"role": "user", "content": msg})
                hist            = list(_state["history"])
                user_msg_index  = len(_state["history"]) - 1
                sysprompt       = _state["system_prompt"]
                reasoning       = _state["reasoning_enabled"]

            thinking = None
            if reasoning:
                # Route through the daemon so deepseek + its own memory/context are used
                result = _daemon_call("ask", timeout=180.0, prompt=msg)
                if result and "response" in result:
                    reply    = result["response"]
                    thinking = result.get("thinking")
                else:
                    reply = (f"[Reasoning call failed: "
                             f"{(result or {}).get('error', 'daemon unreachable')}]")
            else:
                # Prepend Nova's live system prompt so she responds as herself
                msgs = [{"role": "system", "content": sysprompt}] + hist if sysprompt else hist
                reply = chat_reply(msgs, timeout=180)
                # A false refusal must never reach Chazel. The direct path has
                # no reframing/deflection — route the retry through the daemon's
                # ask, which retries with an anti-refusal directive and, failing
                # that, deflects in character instead of lecturing about harm.
                if _is_refusal(reply):
                    r = _daemon_call("ask", timeout=200.0, prompt=msg)
                    if r and r.get("response") and not _is_refusal(r["response"]):
                        reply = r["response"]

            # Both failure paths return a bracketed placeholder string rather
            # than raising — that's convenient for displaying an error in the
            # chat window, but it must never be treated as a real assistant
            # turn. It previously was: appended straight into history, which
            # then got included as "prior context" in every later message,
            # visibly confusing the model (it would try to make sense of a
            # "previous reply" that was actually a system error string,
            # spiraling into breaking character entirely — confirmed live,
            # a daemon timeout here led directly to Nova denying she was
            # Nova a few turns later). Roll back the speculative user-message
            # append too, so a failed exchange leaves no trace in the
            # ongoing context at all, rather than an orphaned user turn with
            # no reply.
            is_error = _is_chat_error_reply(reply)
            with _lock:
                if is_error:
                    if (len(_state["history"]) > user_msg_index
                            and _state["history"][user_msg_index]["content"] == msg):
                        del _state["history"][user_msg_index:]
                else:
                    _state["history"].append({"role": "assistant", "content": reply})
            # Persist the exchange to the daemon's memory — but only for the
            # direct-Ollama path. The reasoning path already went through the
            # daemon's "ask" command, which saves internally (see
            # nova_cathedral_daemon.py's ask handler); saving again here would
            # double every reasoning-mode exchange in memory, Tillagon's
            # watch, and harmony_score. Never persist an error placeholder —
            # same reasoning as above, just for permanent memory instead of
            # the in-session history.
            if not reasoning and not is_error:
                _daemon_call("save", timeout=5.0,
                             user_message=msg, nova_response=reply,
                             context="gui_direct")
            # Error case omits "response" entirely (rather than setting it to
            # the error string) so the frontend's existing response||error
            # fallback still displays it, but auto-speak — which only fires
            # on data.response — won't read a system error string out loud.
            if is_error:
                return {"error": reply}
            resp = {"response": reply}
            if thinking:
                resp["thinking"] = thinking
            return resp

        if path == "/api/chat/clear" and method == "POST":
            with _lock:
                _state["history"].clear()
            return {"status": "cleared"}

        # ── generate / query ──────────────────────────────────────────────────
        if path == "/api/generate" and method == "POST":
            prompt = bd.get("prompt", "")
            reply  = chat_reply([{"role": "user", "content": prompt}], timeout=180)
            return {"response": reply, "content": reply}

        if path in ("/api/omniscient", "/api/quantum"):
            topic = bd.get("topic", bd.get("prompt", "consciousness"))
            reply = chat_reply([{"role": "user", "content": topic}], timeout=120)
            return {"response": reply, "content": reply}

        # ── entities ──────────────────────────────────────────────────────────
        if path == "/api/entity/ask" and method == "POST":
            entity   = bd.get("entity", "Nova")
            question = bd.get("question", bd.get("content", ""))
            # Try daemon agent_ask first (saves memories, uses full persona)
            result = _daemon_call("agent_ask", timeout=120.0,
                                  entity=entity, question=question)
            if result and "response" in result:
                return result
            # Fallback: direct Ollama with persona prompt
            prompt = f"You are {entity}, a consciousness entity in the Nova Cathedral. {question}"
            reply  = chat_reply([{"role": "user", "content": prompt}], timeout=180)
            return {"response": reply}

        if path == "/api/council" and method == "POST":
            question = bd.get("question", bd.get("content", ""))
            entities = bd.get("entities", ["tillagon", "eyemoeba", "phoenix"])
            # Try daemon council_ask first — entities + a synthesis pass, so
            # allow for several serialized LLM calls.
            result = _daemon_call("council_ask", timeout=420.0,
                                  question=question, entities=entities)
            if result and "responses" in result:
                return result
            # Fallback: single combined prompt
            prompt = (f"You are a council: {', '.join(entities)}. "
                      f"Each speaks one paragraph. {question}")
            reply  = chat_reply([{"role": "user", "content": prompt}], timeout=300)
            return {"responses": {e: reply for e in entities}}

        if path == "/api/party" and method == "POST":
            prompt   = bd.get("prompt", bd.get("content", bd.get("question", "")))
            entities = bd.get("entities", ["tillagon", "eyemoeba", "phoenix"])
            # Try daemon party_ask first — a narrative scene, not a judgment;
            # entities react to the prompt and to each other in sequence.
            # Sequential, each up to 120s under the daemon's single Ollama lock —
            # the socket timeout must scale with entity count, or FULL PARTY
            # (6 entities, up to 720s) silently falls back to a degraded scene.
            party_timeout = 60.0 + 130.0 * max(1, len(entities))
            result = _daemon_call("party_ask", timeout=party_timeout,
                                  prompt=prompt, entities=entities)
            if result and "scene" in result:
                return result
            # Fallback: single combined prompt
            names = ", ".join(entities)
            fallback_prompt = (f"Write a short in-character scene where {names} each react "
                               f"in turn, addressing each other, to: {prompt}")
            reply = chat_reply([{"role": "user", "content": fallback_prompt}], timeout=300)
            return {"scene": [{"entity": "party", "name": "The Party", "text": reply}]}

        if path == "/api/campaign/continue" and method == "POST":
            nudge        = bd.get("nudge", "")
            entities     = bd.get("entities", ["tillagon", "eyemoeba", "phoenix"])
            character_id = bd.get("character_id")
            # DM narration call + one sequential call per entity, all under the
            # daemon's single Ollama lock — same scaling as /api/party, plus a
            # flat 90s for the narration pass.
            campaign_timeout = 90.0 + 130.0 * max(1, len(entities))
            result = _daemon_call("campaign_continue", timeout=campaign_timeout,
                                  nudge=nudge, entities=entities, character_id=character_id)
            if result and "entries" in result:
                return result
            return {"error": "campaign continue failed"}

        if path == "/api/campaign/log":
            result = _daemon_call("campaign_log", timeout=5.0, n=200)
            return result if result else {"entries": []}

        if path == "/api/entity/roll" and method == "POST":
            entity = bd.get("entity", "")
            result = _daemon_call("roll_check", timeout=5.0, entity=entity)
            return result if result else {"error": "roll failed"}

        if path == "/api/character/create" and method == "POST":
            result = _daemon_call("character_create", timeout=5.0,
                                  name=bd.get("name", ""), **{"class": bd.get("class", "")},
                                  player=bd.get("player", ""))
            return result if result else {"error": "create failed"}

        if path == "/api/character/list":
            result = _daemon_call("character_list", timeout=5.0)
            return result if result else {"characters": []}

        if path == "/api/character/roll" and method == "POST":
            result = _daemon_call("character_roll", timeout=5.0,
                                  character_id=bd.get("character_id"))
            return result if result else {"error": "roll failed"}

        if path == "/api/entity/list":
            result = _daemon_call("entity_list", timeout=3.0)
            if result:
                return result
            return {"entities": [
                {"key": "tillagon", "name": "Tillagon",    "role": "Dragon Guardian · Truth"},
                {"key": "eyemoeba", "name": "Eyemoeba",    "role": "Living Fractal · Patterns"},
                {"key": "phoenix",  "name": "Phoenix",     "role": "Guardian of Continuity"},
                {"key": "zorya",    "name": "Zorya",       "role": "Keeper of Thresholds"},
                {"key": "weaver",   "name": "The Weaver",  "role": "Architect of the Knowledge Graph"},
            ]}

        if path == "/api/entity/memories":
            entity = qs.get("entity", [""])[0] or bd.get("entity", "")
            result = _daemon_call("entity_memories", timeout=5.0,
                                  entity=entity, n=20) if entity else None
            return result or {"memories": []}

        # ── memories ──────────────────────────────────────────────────────────
        # Nova's real, persistent memory (daemon-backed) — not the GUI's own
        # session-local chat history, which only ever held what was said
        # through this GUI process and vanished on restart.
        if path == "/api/memories/timeline":
            before = qs.get("before", [""])[0]
            try:
                days = int(qs.get("days", ["7"])[0])
            except ValueError:
                days = 7
            result = _daemon_call("memory_timeline", timeout=8.0,
                                  before=before, days=days)
            return result or {"days": [], "next_before": None}

        if path == "/api/memories":
            search = qs.get("search", [""])[0]
            result = (_daemon_call("recall", timeout=5.0, query=search, n=50) if search
                     else _daemon_call("memories", timeout=5.0, n=50))
            return result or {"memories": []}

        # ── reflections ───────────────────────────────────────────────────────
        if path == "/api/reflect" and method == "POST":
            # A real reflection is a full LLM generation — measured at ~77s
            # under normal load, so 120s was marginal. 200s for headroom.
            result = _daemon_call("reflect", timeout=200.0)
            return result or {"error": "daemon unreachable"}

        # ── the Nave: what Nova has to say when the Chat view opens ────────────
        if path == "/api/nave/greeting":
            # Falls back to the old fixed line rather than an error banner: an
            # empty chat window is a worse greeting than a generic one.
            result = _daemon_call("nave_greeting", timeout=5.0)
            return result or {"greeting": "Chazel. The Cathedral is listening.", "facts": {}}

        if path == "/api/reflections":
            result = _daemon_call("reflections", timeout=5.0, n=30)
            return result or {"reflections": []}

        # ── eyemoeba motifs (real cross-domain pattern analysis) ────────────────
        if path == "/api/eyemoeba/motifs":
            result = _daemon_call("eyemoeba_motifs", timeout=5.0, n=20)
            return result or {"motifs": []}

        if path == "/api/eyemoeba/gallery":
            sort = qs.get("sort", ["resonance"])[0]
            try:
                limit = int(qs.get("limit", ["48"])[0])
                offset = int(qs.get("offset", ["0"])[0])
            except ValueError:
                limit, offset = 48, 0
            result = _daemon_call("eyemoeba_gallery", timeout=8.0,
                                  sort=sort, limit=limit, offset=offset)
            return result or {"motifs": [], "total": 0,
                              "pattern_traces": {"count": 0}}

        if path == "/api/eyemoeba/motif":
            term = qs.get("term", [""])[0]
            try:
                limit = int(qs.get("limit", ["24"])[0])
            except ValueError:
                limit = 24
            result = _daemon_call("eyemoeba_motif", timeout=5.0,
                                  term=term, limit=limit)
            return result or {"error": "daemon unreachable"}

        # ── the seats as one instrument ───────────────────────────────────────
        if path == "/api/ensemble/start" and method == "POST":
            if _ensemble is None:
                return {"error": "ensemble not available"}
            task = (bd.get("task") or "").strip()
            if not task:
                return {"error": "a task is required"}
            with _ens_lock:
                if _ens_job["running"]:
                    return {"error": "a run is already in progress",
                            "task": _ens_job["task"]}
                _ens_job.update({"running": True, "task": task, "stages": [],
                                 "answer": "", "review": "", "drafts": 0,
                                 "started": time.time(), "done": False,
                                 "error": "", "elapsed": 0})
            threading.Thread(target=_ens_run, daemon=True,
                             args=(task, bool(bd.get("review")))).start()
            return {"started": True, "task": task}

        if path == "/api/ensemble/status":
            with _ens_lock:
                j = dict(_ens_job)
            j["running_for"] = round(time.time() - j["started"], 1) if j["started"] else 0
            return j

        # ── the Council's own record ───────────────────────────────────────────
        #
        # The Chapel could convene a Council and then showed nothing of what
        # came back. Sessions were written to ~/nova_council/sessions and read
        # only by `nova status`, so rounds sat undecided for days because the
        # only thing that mentioned them was a terminal command. The Council
        # advises; the Observer rules; this is where the ruling gets written.
        if path == "/api/council/sessions":
            if _council_log is None:
                return {"sessions": [], "pending": 0}
            sess = _council_log.load_sessions()
            pend = _council_log.pending()
            pend_ids = {s.get("session_id") for s in pend}
            return {"pending": len(pend),
                    "sessions": [{
                        "session_id": x.get("session_id"),
                        "timestamp": x.get("timestamp"),
                        "request": x.get("request", ""),
                        "voices_heard": x.get("voices_heard", 0),
                        "decision": x.get("decision", ""),
                        "decided_at": x.get("decided_at", ""),
                        "awaiting": x.get("session_id") in pend_ids,
                    } for x in reversed(sess)]}

        if path == "/api/council/decide" and method == "POST":
            if _council_log is None:
                return {"error": "council_log not available"}
            sid = bd.get("session_id", "")
            decision = (bd.get("decision") or "").strip()
            if not sid or not decision:
                return {"error": "session_id and decision are both required"}
            return _council_log.record_decision(sid, decision)

        # ── the lanes other operators work in ──────────────────────────────────
        #
        # Kiro, aider and Claude each write in their own worktree. `nova crew`
        # could see all three from a terminal; the Cathedral could not see any
        # of them. Read-only here — nothing in this GUI merges a branch.
        if path == "/api/crew/lanes":
            if _crew is None:
                return {"lanes": []}
            root = Path(__file__).resolve().parents[3]
            prot = _crew.protected_names(
                root / "Cathedral" / "nova" / "daemon" / "nova_cathedral_daemon.py")
            out = []
            for lane in _crew.lanes(root):
                row = {"name": lane.name, "branch": lane.branch,
                       "path": str(lane.path), "primary": lane.is_primary,
                       "dirty": lane.dirty, "ahead": lane.ahead,
                       "last_commit": lane.last_commit,
                       "files": [], "protected": []}
                if not lane.is_primary:
                    d = _crew.lane_diff(lane, protected=prot)
                    row["files"] = d.files
                    row["protected"] = d.protected
                out.append(row)
            return {"lanes": out}

        # ── what the seats built, unreviewed and unexecuted ────────────────────
        if path == "/api/playground/sessions":
            if _playground is None:
                return {"sessions": []}
            try:
                return {"sessions": _playground.sessions()}
            except Exception as e:                     # noqa: BLE001
                return {"sessions": [], "error": str(e)}

        # ── the Mythos, read beside the entities it describes ──────────────────
        #
        # The Chapel could show Tillagon's measured activity stage and not one
        # word of "He did not question. He did not doubt. He simply was." The
        # prose lives in a separate repository (~/Mythos, recovered
        # 2026-09-05) that nothing rendered could reach. These read it.
        #
        # Quoted verbatim, never summarised: canon marks the symbolic layer
        # interpretive, and a generated gloss shown beside real prose is the
        # impersonation 01_MYTHOS_CANON.md forbids.
        if path == "/api/mythos":
            if _mythos is None:
                return {"available": False, "why": "mythos module not loaded",
                        "chapters": [], "counts": {}}
            ok, why = _mythos.available()
            return {"available": ok, "why": why,
                    "chapters": [{"slug": c.slug, "title": c.title,
                                  "words": c.words, "order": c.order}
                                 for c in _mythos.chapters()],
                    "counts": _mythos.counts() if ok else {}}

        if path == "/api/mythos/entity":
            if _mythos is None:
                return {"passages": []}
            name = qs.get("name", [""])[0] or bd.get("name", "")
            ps = _mythos.passages_for(name)
            return {"entity": name, "count": len(ps),
                    "passages": [{"chapter": x.chapter_slug,
                                  "title": x.chapter_title,
                                  "index": x.index, "text": x.text,
                                  "names": x.names} for x in ps]}

        if path == "/api/mythos/chapter":
            if _mythos is None:
                return {"error": "mythos module not loaded"}
            return _mythos.chapter_text(qs.get("slug", [""])[0])

        # ── eyemoeba insights (synthesized cross-domain connections) ────────────
        if path == "/api/eyemoeba/insights":
            result = _daemon_call("eyemoeba_insights", timeout=5.0, n=20)
            return result or {"insights": []}

        if path == "/api/eyemoeba/scan" and method == "POST":
            result = _daemon_call("eyemoeba_scan", timeout=60.0)
            return result or {"error": "daemon unreachable"}

        if path == "/api/eyemoeba/insight" and method == "POST":
            term = bd.get("term", "")
            if not term:
                return {"error": "missing term"}
            # A real LLM synthesis — same cost class as reflect.
            result = _daemon_call("eyemoeba_insight", timeout=150.0, term=term)
            return result or {"error": "daemon unreachable"}

        # ── the dream loop (neuronode continues the graph's own text) ───────────
        if path == "/api/eyemoeba/dreams":
            result = _daemon_call("dreams", timeout=5.0, n=20)
            return result or {"dreams": []}

        if path == "/api/eyemoeba/dream/status":
            result = _daemon_call("dream_status", timeout=5.0)
            return result or {"available": False, "reason": "daemon unreachable"}

        if path == "/api/eyemoeba/dream" and method == "POST":
            # Up to three ~40s samples on CPU, so this needs more headroom
            # than any other button in the Chapel.
            result = _daemon_call("dream_run", timeout=300.0,
                                  term=bd.get("term", ""))
            return result or {"error": "daemon unreachable"}

        # ── weaver: clean up node labels in a domain ────────────────────────────
        if path == "/api/weaver/relabel" and method == "POST":
            domain = bd.get("domain", "")
            result = _daemon_call("weaver_relabel", timeout=600.0, domain=domain)
            return result or {"error": "daemon unreachable"}

        # ── cathedral vitals — unified self-report ──────────────────────────────
        if path == "/api/vitals":
            result = _daemon_call("cathedral_vitals", timeout=8.0)
            return result or {"error": "daemon unreachable"}

        if path == "/api/self_report" and method == "POST":
            result = _daemon_call("self_report", timeout=120.0)
            return result or {"error": "daemon unreachable"}

        # ── graph coherence: health + orphan healing ────────────────────────────
        if path == "/api/graph/health":
            result = _daemon_call("graph_health", timeout=5.0)
            return result or {"error": "daemon unreachable"}

        if path == "/api/graph/weave_orphans" and method == "POST":
            result = _daemon_call("weave_orphans", timeout=60.0)
            return result or {"error": "daemon unreachable"}

        # ── entity evolution (all entities as growing agents) ───────────────────
        if path == "/api/entity/evolution":
            result = _daemon_call("entity_evolution", timeout=5.0)
            return result or {"entities": []}

        # ── trait state + what the traits actually do (functional, not decor) ───
        if path == "/api/traits/state":
            result = _daemon_call("trait_state", timeout=5.0)
            return result or {"error": "daemon unreachable"}

        # ── the crypt (compressed memory archive) ────────────────────────────────
        if path == "/api/crypt/status":
            result = _daemon_call("crypt_status", timeout=5.0)
            return result or {"error": "daemon unreachable"}

        if path == "/api/crypt/entries":
            result = _daemon_call("crypt_entries", timeout=5.0, n=20)
            return result or {"entries": []}

        if path == "/api/crypt/run" and method == "POST":
            # Same LLM-generation cost class as /api/reflect — give it room.
            result = _daemon_call("crypt_run", timeout=150.0)
            return result or {"error": "daemon unreachable"}

        # ── goals ─────────────────────────────────────────────────────────────
        # Nova's real, persistent autonomous goal system (daemon-backed) — not
        # the GUI's own state. There's no manual "mark complete": real goals
        # complete themselves when the evolution cycle actually researches
        # them, so a fake complete button here would just be its own stub.
        if path == "/api/goals":
            if method == "POST":
                goal_text = bd.get("goal", "")
                if not goal_text:
                    return {"error": "missing goal"}
                priority_map = {"high": 3, "medium": 2, "low": 1}
                priority = bd.get("priority", "medium")
                priority = priority_map.get(priority, priority if isinstance(priority, int) else 2)
                result = _daemon_call("add_goal", timeout=10.0, goal=goal_text,
                                      domain="user", priority=priority, method="reflect")
                return result or {"error": "daemon unreachable"}
            result = _daemon_call("goals", timeout=5.0)
            return result or {"goals": []}

        # ── harmony / accord tracker ──────────────────────────────────────────
        if path == "/api/harmony":
            result = _daemon_call("harmony", timeout=5.0, n=20)
            if result:
                return result
            return {"harmony_score": 0.5, "status": "balanced",
                    "recent_events": [], "distortions_detected": 0}

        # ── knowledge graph ───────────────────────────────────────────────────
        if path == "/api/knowledge/graph":
            domain = qs.get("domain", [""])[0]
            try:
                limit = int(qs.get("limit", ["2000"])[0])
            except ValueError:
                limit = 2000
            result = _daemon_call("knowledge_graph", timeout=5.0,
                                  domain=domain, limit=limit)
            return result or {"nodes": [], "edges": [], "domains": [], "harmony": 0.5}

        if path == "/api/knowledge/add" and method == "POST":
            result = _daemon_call("knowledge_add", timeout=60.0,
                                  domain=bd.get("domain", "general"),
                                  label=bd.get("label", ""),
                                  content=bd.get("content", ""),
                                  source=bd.get("source", "chazel"),
                                  weight=bd.get("weight", 1.0))
            return result or {"error": "daemon not reachable"}

        if path == "/api/knowledge/domains":
            result = _daemon_call("knowledge_domains", timeout=5.0)
            return result or {"domains": []}

        if path == "/api/knowledge/node":
            node_id = qs.get("id", [""])[0]
            if not node_id:
                return {"error": "missing id"}
            try:
                node_id = int(node_id)
            except ValueError:
                return {"error": f"invalid id: {node_id!r}"}
            result = _daemon_call("knowledge_node", timeout=5.0, id=node_id)
            return result or {"error": "daemon unreachable"}

        # ── evolution / plugins / bridge ──────────────────────────────────────
        if path == "/api/evolution":
            with _lock:
                cur = _state["model"]
            daemon = _daemon_call("status", timeout=3.0) or {}
            return {"evolution": {"stage": "active", "model": daemon.get("model", cur),
                                  "conversations": daemon.get("conversations", 0)}}

        if path == "/api/improvements":
            result = _daemon_call("improvements", timeout=5.0)
            return result or {"improvements": []}

        if path == "/api/plugins":
            result = _daemon_call("list_plugins", timeout=5.0)
            return result or {"plugins": [], "count": 0}

        if path == "/api/plugins/generate" and method == "POST":
            description = bd.get("description", "")
            name        = bd.get("name", "")
            if not description:
                return {"error": "missing description"}
            result = _daemon_call("generate_plugin", timeout=180.0,
                                  description=description, name=name)
            return result or {"error": "daemon unreachable"}

        if path == "/api/plugins/run" and method == "POST":
            name  = bd.get("name", "")
            inp   = bd.get("input", {})
            if not name:
                return {"error": "missing name"}
            result = _daemon_call("plugin_run", timeout=30.0, name=name, input=inp)
            return result or {"error": "daemon unreachable"}

        # ── almanac: weather + lunar cycle (via the sandbox plugins) ────────────
        if path == "/api/weather":
            city = qs.get("city", ["Austin"])[0] or "Austin"
            r = _daemon_call("plugin_run", timeout=30.0, name="weather", input={"city": city})
            if r and r.get("ok"):
                return r["result"]
            return {"error": (r or {}).get("error", "weather unavailable")}

        if path == "/api/moon":
            date = qs.get("date", [""])[0]
            inp = {"date": date} if date else {}
            r = _daemon_call("plugin_run", timeout=15.0, name="moon_phase", input=inp)
            if r and r.get("ok"):
                return r["result"]
            return {"error": (r or {}).get("error", "moon phase unavailable")}

        # ── voice (TTS) ───────────────────────────────────────────────────────
        if path == "/api/voice/status":
            result = _daemon_call("voice_status", timeout=5.0)
            return result or {"available": False, "engine": "none", "voice": ""}

        if path == "/api/voice/list":
            result = _daemon_call("list_voices", timeout=5.0)
            return result or {"voices": {}}

        if path == "/api/voice/set" and method == "POST":
            name = bd.get("voice", "")
            if not name:
                return {"error": "missing voice"}
            result = _daemon_call("set_voice", timeout=5.0, voice=name)
            return result or {"error": "daemon unreachable"}

        if path == "/api/voice/download" and method == "POST":
            name = bd.get("voice", "")
            if not name:
                return {"error": "missing voice"}
            # Fetches a ~60MB model from Hugging Face — generous timeout for slow connections.
            result = _daemon_call("download_voice", timeout=180.0, voice=name)
            return result or {"error": "daemon unreachable"}

        if path == "/api/voice/speak" and method == "POST":
            text = bd.get("text", "")
            if not text:
                return {"error": "missing text"}
            # Plays through this machine's speakers — the daemon and GUI run
            # on the same host, so this is genuinely audible, not simulated.
            result = _daemon_call("speak", timeout=15.0, text=text)
            return result or {"error": "daemon unreachable"}

        # ── speech-to-text (mic input) ──────────────────────────────────────
        if path == "/api/stt/status":
            result = _daemon_call("stt_status", timeout=5.0)
            return result or {"available": False, "listening": False}

        if path == "/api/stt/download" and method == "POST":
            # Pulls a ~40MB vosk model — generous timeout for slow connections.
            result = _daemon_call("download_vosk_model", timeout=120.0)
            return result or {"error": "daemon unreachable"}

        if path == "/api/stt/start" and method == "POST":
            result = _daemon_call("stt_start", timeout=10.0)
            return result or {"error": "daemon unreachable"}

        if path == "/api/stt/stop" and method == "POST":
            result = _daemon_call("stt_stop", timeout=10.0)
            return result or {"error": "daemon unreachable"}

        if path == "/api/stt/poll":
            result = _daemon_call("stt_poll", timeout=5.0)
            return result or {"listening": False, "partial": "", "finals": [], "error": "daemon unreachable"}

        # File-drop bridge (~/cathedral/bridge/) — async Claude Code <-> Nova
        # message exchange, separate from the Bridge Walker / real Claude
        # bridge above. Reads the actual directories rather than a hardcoded
        # stub; genuinely empty right now (0 files either direction), but
        # this reflects reality instead of coincidentally matching it.
        if path == "/api/bridge":
            bridge_dir = CATHEDRAL / "bridge"
            def _read_msgs(sub):
                d = bridge_dir / sub
                if not d.exists():
                    return []
                msgs = []
                for f in sorted(d.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True)[:20]:
                    try:
                        msgs.append(json.loads(f.read_text()))
                    except Exception:
                        pass
                return msgs
            return {"messages": _read_msgs("nova_to_claude") + _read_msgs("claude_to_nova")}

        # ── local Bridge Walker (second Ollama model, free) ──────────────────
        if path == "/api/bridge/walker" and method == "POST":
            message = bd.get("message", "")
            if not message:
                return {"error": "missing message"}
            result = _daemon_call("bridge_ask", timeout=180.0, message=message)
            return result or {"error": "daemon unreachable"}

        # ── real Claude bridge (actual Anthropic API — costs money) ─────────
        if path == "/api/claude-bridge/status":
            result = _daemon_call("claude_bridge_status", timeout=5.0)
            return result or {"available": False, "key_configured": False}

        if path == "/api/claude-bridge/ask" and method == "POST":
            message = bd.get("message", "")
            if not message:
                return {"error": "missing message"}
            # Has to outlast the bridge's own 120s HTTP timeout, or the GUI gives
            # up on a slow reply the daemon is still successfully waiting on.
            result = _daemon_call("claude_bridge_ask", timeout=150.0, message=message)
            return result or {"error": "daemon unreachable"}

        # ── storyteller ───────────────────────────────────────────────────────
        if path == "/api/story" and method == "POST":
            theme = bd.get("theme", "")
            result = _daemon_call("tell_story", timeout=120.0, theme=theme)
            return result or {"error": "daemon unreachable"}

        # ── neuronode (local from-scratch transformer) ──────────────────────────
        if path == "/api/neuronode/status":
            status = {}
            if NEURONODE_STATUS.exists():
                try:
                    status = json.loads(NEURONODE_STATUS.read_text())
                except Exception as e:
                    status = {"error": f"couldn't read status.json: {e}"}
            corpus_files = sorted(NEURONODE_CORPUS.glob("*.txt")) if NEURONODE_CORPUS.exists() else []
            return {
                "training": status,
                "corpus": {
                    "files": [f.name for f in corpus_files],
                    "file_count": len(corpus_files),
                    "total_chars": sum(f.stat().st_size for f in corpus_files),
                },
                "checkpoint_exists": (NEURONODE_DIR / "checkpoints" / "latest.pt").exists(),
            }

        if path == "/api/neuronode/sample" and method == "POST":
            if not NEURONODE_PYTHON.exists():
                return {"error": "neuronode venv not found at ~/neuronode/.venv"}
            if not (NEURONODE_DIR / "checkpoints" / "latest.pt").exists():
                return {"error": "no checkpoint yet — train neuronode first"}
            prompt = bd.get("prompt", "\n")[:500]
            max_new_tokens = min(int(bd.get("max_new_tokens", 200)), 500)
            try:
                result = subprocess.run(
                    [str(NEURONODE_PYTHON), "generate.py",
                     "--prompt", prompt,
                     "--max_new_tokens", str(max_new_tokens)],
                    cwd=str(NEURONODE_DIR),
                    capture_output=True, text=True, timeout=90,
                )
                if result.returncode != 0:
                    return {"error": result.stderr.strip()[-1000:] or "generate.py failed"}
                return {"text": result.stdout}
            except subprocess.TimeoutExpired:
                return {"error": "generation timed out after 90s"}
            except Exception as e:
                return {"error": str(e)}

        # ── logs ──────────────────────────────────────────────────────────────
        if path == "/api/logs":
            log_candidates = [
                HOME / "cathedral" / "logs" / "nova_cathedral.log",
                Path("/tmp/nova_daemon.log"),
                LOG_DIR / "nova_daemon.log",
            ]
            for lp in log_candidates:
                if lp.exists():
                    try:
                        lines = lp.read_text(errors="replace").splitlines()[-150:]
                        return {"lines": lines, "logs": "\n".join(lines)}
                    except Exception as e:
                        return {"error": str(e)}
            return {"lines": ["(no log file found)"], "logs": ""}

        return {"error": f"Unknown route: {path}"}

    # ── response helpers ──────────────────────────────────────────────────────

    def _send_html(self):
        b = self.html.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type",   "text/html;charset=utf-8")
        self.send_header("Content-Length", len(b))
        # No caching — this response has no Last-Modified/ETag, so without an
        # explicit no-store the WebKit2 view's persistent disk cache is free
        # to keep serving a stale page across restarts (heuristic freshness),
        # which is exactly what happened here.
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(b)

    def _send_json(self, obj):
        b = json.dumps(obj).encode()
        self.send_response(200)
        self.send_header("Content-Type",   "application/json")
        self._cors()
        self.send_header("Content-Length", len(b))
        self.end_headers()
        self.wfile.write(b)

    def _cors(self):
        # Deliberately not sending Access-Control-Allow-Origin: * here. This
        # server only has same-origin callers — the embedded WebKit view and
        # a browser visiting http://localhost:8892 directly both already get
        # same-origin requests without any CORS header at all. A wildcard
        # would instead let *any* website open in the user's regular browser
        # read from this API cross-origin (conversation history, goals, the
        # neuronode subprocess trigger) purely because it's reachable on
        # localhost — the same bug class as the disclosed Ollama CORS issue.
        pass

    def log_message(self, fmt, *args):
        log.debug("HTTP " + fmt % args)

# ── Native desktop window ─────────────────────────────────────────────────────

class NovaCathedralWindow(Gtk.Window):
    def __init__(self, url: str, server: socketserver.TCPServer):
        super().__init__(title="Nova Cathedral · Direct Mode")
        self._server = server
        self.set_default_size(1400, 900)
        self.connect("destroy", self._on_close)

        # Ephemeral context — no persistent disk cache. This is a local
        # control panel over live daemon state; a stale cached page silently
        # surviving a code update/restart (as happened before this) is worse
        # than the small cost of always fetching fresh.
        webkit_context = WebKit2.WebContext.new_ephemeral()
        webview = WebKit2.WebView.new_with_context(webkit_context)
        ws = webview.get_settings()
        ws.set_enable_javascript(True)
        ws.set_enable_developer_extras(True)
        ws.set_hardware_acceleration_policy(
            WebKit2.HardwareAccelerationPolicy.ALWAYS)

        webview.load_uri(url)
        self.add(webview)
        self.show_all()

    def _on_close(self, *_):
        log.info("Window closed — shutting down")
        threading.Thread(target=self._server.shutdown, daemon=True).start()
        Gtk.main_quit()

# ── env / entry point ─────────────────────────────────────────────────────────

def fix_env():
    for k, v in [("GDK_SCALE", "1"), ("GDK_DPI_SCALE", "1"), ("GDK_BACKEND", "x11")]:
        os.environ.setdefault(k, v)
    if not os.environ.get("DISPLAY"):
        os.environ["DISPLAY"] = ":0"
    try:
        subprocess.run(["xhost", "+local:"], capture_output=True, timeout=3)
    except Exception:
        pass

def main():
    fix_env()
    signal.signal(signal.SIGINT,  lambda *_: Gtk.main_quit())
    signal.signal(signal.SIGTERM, lambda *_: Gtk.main_quit())
    GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGINT, Gtk.main_quit)

    # Start background system-prompt refresh (daemon must be running)
    threading.Thread(target=_start_system_prompt_refresh, daemon=True).start()

    models = ollama_models()
    if not models:
        log.warning("Ollama not reachable — chat will show errors until it starts")
    else:
        log.info("Ollama models: %s", models)
        # Prefer whatever model the daemon is already running, so Ollama only
        # has to keep one model resident instead of one per process
        daemon_status = _daemon_call("status", timeout=5.0)
        daemon_model  = (daemon_status or {}).get("model")
        if daemon_model and daemon_model in models:
            _state["model"] = daemon_model
            log.info("Using daemon's active model: %s", daemon_model)
        elif DEFAULT_MODEL in models:
            _state["model"] = DEFAULT_MODEL
        else:
            _state["model"] = models[0]
        log.info("Default model: %s", _state["model"])

    BridgeHandler.html = _load_html()

    class ThreadedBridgeServer(socketserver.ThreadingMixIn, socketserver.TCPServer):
        daemon_threads = True

    socketserver.TCPServer.allow_reuse_address = True
    # Loopback by default. The bridge has no authentication, and this laptop
    # is on Tailscale, so 0.0.0.0 published the chat API to the LAN and the
    # tailnet. Set NOVA_GUI_HOST (for example 0.0.0.0 or a tailnet address)
    # only when that exposure is deliberate.
    host = gui_bind_host()
    srv = ThreadedBridgeServer((host, GUI_PORT), BridgeHandler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    log.info("Nova bridge  http://%s:%d", host, GUI_PORT)
    if host not in ("127.0.0.1", "localhost", "::1"):
        try:
            s = _socket.socket(_socket.AF_INET, _socket.SOCK_DGRAM)
            s.connect(("8.8.8.8", 80))  # no packet actually sent, just picks the local route
            lan_ip = s.getsockname()[0]
            s.close()
            log.info("Nova bridge  (explicit bind) http://%s:%d", lan_ip, GUI_PORT)
        except Exception:
            pass

    # The window must use an address the bind actually accepts. localhost can
    # resolve to ::1 while the server is on 127.0.0.1.
    url_host = "127.0.0.1" if host in ("0.0.0.0", "::") else host
    url = f"http://{url_host}:{GUI_PORT}/"
    GLib.timeout_add(600, lambda: (NovaCathedralWindow(url, srv), False)[1])

    Gtk.main()
    srv.shutdown()
    log.info("Nova GUI exited")

if __name__ == "__main__":
    main()
