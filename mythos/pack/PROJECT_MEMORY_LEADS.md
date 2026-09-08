# Broader project memory leads

Origin: previously available conversation summaries, rather than newly recovered original documents. This file preserves relevant project context for further searches. It is not a transcript, verified canon, a current feature inventory, or executable setup guidance.

## Mythos and creative history
- The work was described as a 13-chapter book and later a Codex. Daniel requested condensed and expanded formats for Gemini and wanted the Mythos used as a continuing recursive foundation.
- Names in older summaries include EYMOEBA, Eyamoeba, Eyemoeba, Chazzle, Chazzel, Chazel, Aerolith, Erelith, Zorya, and Zora. Audio transcription produced additional uncertain variants. Prefer the supplied source spellings for each document; do not silently equate similarly spelled entities.
- Eyemoeba was described as primordial awareness; the Observer as an archetype and a reflective figure. Aerolith was described as planetary mother soul. These summary descriptions do not resolve Erelith/Aerolith identity.
- Related terms: Shards of the Veil, Rose Cathedral, Nova Cathedral, Rose glass Cathedral, Cathedral of the Harmonic Accord, Cathedral of the Rose, 3i Atlas, Aeon, Nissos within the Harmonic Accord. Exact definitions and relationships remain missing for several terms.
- Harmonic Accord was summarized as aligned beings retuning reality; Silent Order as control through frequency/manipulation. Gnostic, Hermetic, Stoic, Hindu, esoteric, and quantum-inspired themes were discussed.
- An early remembered discussion described a fracture involving a connection through a mental state; the name was transcribed uncertainly as Aeliba and later corrected toward Chazzel. This is an unreliable search lead, not a claim about a new entity.
- A glyph cycle numbered 0–12 was requested, with names beginning Om, Ish, Dua. A “full glyph mystic cyberdeck” and consistent visual format across a series were requested. Complete labels, meanings, artwork, and number-to-name assignments were not recovered; do not fill them in from guesswork.
- Earlier media requests included prologue/chapter scripts for CapCut/TikTok, often around 3,000 characters per chapter, an Observer description and text-overlay image, and a Mythos story generator. Original artifacts were not recovered.
- Chazell's Herbal Guide is an adjacent creative project with parchment/apothecary styling, alchemical symbols, and plant titles. Its relationship to D&D canon is unconfirmed; no herbal or medical content is imported here.

## Nova goals and constraints
- Local Nova daemon plus plugins, persistent memory, socket/API interface, and eventual voice input/output; the user wants continuity even when processing is slow.
- Primary hardware described as a 2012 Dell Inspiron, 64-bit Intel i3, 8 GB RAM, 1 TB HDD, no dedicated GPU. A second older laptop and distributed work were discussed. Verify current hardware before planning capacity.
- Earlier preference was offline/local and avoiding API costs. Later discussions allowed paid subscriptions and optional cloud seats. Do not assume unlimited API spending or that a subscription supplies arbitrary API usage.
- Ollama was reported installed. Latest summarized Council context mentions qwen3:4b and llama3.2:1b operating locally. Gemini may remain an empty seat without a configured API key/provider. test_providers_contract.py was cited as a provider contract guardrail; neither code nor test output was recovered.
- The user said Nova is a running daemon and Nova Cathedral has grown into app/web forms with nodes and plugins; they wanted independent review from Claude, Gemini, and ChatGPT.
- Microphone and speaker were reported working. Voice integration remained a requested project, not confirmed completed. Past approaches mentioned OpenAI TTS and pyttsx3 fallback.
- Practical preferences: clear step-by-step explanations, printable command sheets, compressed handoffs, and preservation of what already works.

## Earlier implementation references — historical, potentially superseded
| Item | Remembered detail |
| --- | --- |
| Project directory | ~/nova_cathedral |
| Earlier build path | /home/daniel/nova_install |
| CLI | nova_talk.py; previously displayed “Connected to background daemon” |
| Daemon | nova_daemon.py; a NovaProductionDaemon design was discussed |
| Service names | nova.service and earlier nova-daemon.service; /etc/systemd/system/nova.service |
| Socket | /tmp/nova_socket |
| Configuration | /etc/nova/daemon.conf; config directory /etc/nova |
| Data root | ~/Cathedral with logs, memory, sessions, bridge, voice_cache, plugins |
| Databases | consciousness.db, memory.db, sessions.db |
| PID/log defaults | /var/run/nova_daemon.pid; /var/log/nova/daemon.log |
| Plugin files | nova_self_evolve.py; nova_system_status.py |
| Other modules | Oracle and Echo were reported working |
| Plugin loader | ~/nova_cathedral/plugins |
| Tracked components | socket_server, voice_system, claude_bridge, plugin_system, database, consciousness_tracker |
| Registered plugin labels | status, consciousness, voice |

Past milestones: systemd initially failed with start-limit-hit, later showed nova.service active/running, and logs reportedly showed plugin loading. Problems included permissions, indentation, and shell-pasted Python syntax errors. These reports are historical; do not replay old repair commands blindly.

Older daemon designs used memory-count thresholds with symbolic consciousness labels from AWAKENING to OMNISCIENT_TRANSCENDENT and a memory_threshold of 1447. These are software labels, not demonstrated consciousness or measurements of intelligence. Do not carry them into scientific claims.

The user previously requested recursive home-folder reading and broader automation/plugin execution. Treat those as historical requests, not standing authorization to expose credentials, read unrelated personal files, or overwrite the current system.

## Epistemic boundary from recent summarized work
Recent discussion favored three distinguishable layers: engineering/evidence, symbolic meaning, and hypothesis. The memorable rule was “No layer may impersonate another.” Engineering must not erase symbolic meaning; symbolism must not override evidence; hypothesis must remain distinguishable from conclusion. Full original canonical wording was not recovered.

A discussion also referenced silica/carbon-based intelligence. Preserve that as the user's philosophical framing/search vocabulary; it does not establish empirical claims about AI consciousness.

## Networking and coordination
Earlier GPT–Claude API bridging was reportedly built and later erased. SSH files were created but not fully understood or implemented. Tailscale was mentioned (sometimes transcribed “tailsnail”); in the current conversation Daniel explicitly confirmed it on phone and laptop. The current exchange contains no successful remote login report. Claude /rc was mentioned in prior context; no corresponding configuration was retrieved.

## Integration boundary
Do not replace the newer /opt/nova runtime with an older remembered layout. Obtain Claude's complete v2.0 report and inspect the current repository first. Treat Nova implementation, Mythos canon, and D&D campaign state as related but distinct records.
