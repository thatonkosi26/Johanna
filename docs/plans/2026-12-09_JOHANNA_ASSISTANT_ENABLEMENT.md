# Johanna Assistant (Gemini): how to switch it on

Date: 2026-12-09. Status: **built and tested with mocked responses. It is not enabled, and no live Gemini call has been made.**
Nothing here has been independently reviewed.

## 1. What is built

- **Chat:**
  - a page per user (Ask Johanna);
  - conversation history;
  - a "New" button to start a conversation, and deletion of conversations;
  - starter questions;
  - a "Thinking…" state;
  - explicit error messages with a "Try again" button that keeps your question;
  - copying an answer.
- **Read-only.** The assistant cannot place, change or close trades, or change settings, risk preferences, users or the operating mode. A test checks that asking it to do so changes nothing.
- **Context, filtered by role on the server.** It can see:
  - operating mode;
  - account summary;
  - recent decisions;
  - calendar and event risk;
  - source-backed headlines (once News sources are authorised);
  - journal performance;
  - glossary and lessons.

  Every Johanna-specific statement must cite a context item. Anything not in the context is reported as unavailable, never invented. Traders never receive administrator-only context.
- **Personality.** The system prompt (`assistant-prompt-2026.12.2`) makes it calm, professional and precise. It uses plain language, is honest about uncertainty, never promises profits and gives no personalised buy or sell advice.
- **Separate from Trading Intelligence.** The two are different services with separate switches. Trading Intelligence annotations are labelled AI advisory output. Neither can approve a trade or override the Risk Engine.
- **Administrator controls (AI settings):**
  - a master switch, plus separate switches for the Assistant and Trading Intelligence;
  - model;
  - timeout and retries;
  - per-minute, per-day and per-user-per-hour limits;
  - usage counts;
  - optional token prices for cost estimates (no price is assumed);
  - conversation retention.

  Every change is audited.
- **Key security.** The key is read from the environment variable `JOHANNA_GEMINI_API_KEY` at the moment of each call. It is never stored, logged, returned by any API, sent to the browser or written into records. A test checks this.

## 2. Steps for you

Do not paste the key into chat or into any file in the repository.

1. **Set the key in your own Windows environment.** Open *System Properties → Environment Variables → User variables → New*. Set the name to `JOHANNA_GEMINI_API_KEY` and the value to your key from Google AI Studio. Alternatively, run this in a PowerShell window you open yourself: `[Environment]::SetEnvironmentVariable("JOHANNA_GEMINI_API_KEY", "<your key>", "User")`. Open a new terminal afterwards so Johanna inherits the variable.
2. **Deployment gate.** In `johanna.toml`, set `gemini_enabled = true` under `[integrations]`. This is a configuration change, so it is yours to approve and make. I have not edited the file.
3. **Restart Johanna** with `--config johanna.toml`. You perform the restart.
4. **Switch it on.** Sign in as an administrator, open *Configuration → AI settings*, and turn on the master switch and *Johanna Assistant*. Leave Trading Intelligence off unless you want annotations.
5. **Optional: enter prices.** Enter input and output prices per million tokens from Google's current price list to get cost estimates. Until you do, usage is shown as counts and tokens only.

## 3. Cost bounds with the shipped defaults

| Limit | Default |
|---|---|
| Requests per minute (whole installation) | 10 |
| Requests per day (whole installation) | 200 |
| Assistant requests per user per hour | 30 |
| Retries per request | 1 (the model is never switched) |
| Timeout | 20 s |

A request beyond any limit is refused before it reaches Google. So the worst case is 200 requests per day, plus at most one retry each. Each request carries the system prompt, up to 6 previous turns and a compact context; typically a few thousand input tokens and a few hundred output tokens. Check Google's current price list and your free-tier allowance for `gemini-2.5-flash` before you start. I have not assumed a price.

## 4. First live check (not yet authorised)

**Proposed scope:**
- one administrator question ("What can you help me with?");
- one trader question about a concept.

That is 2 requests, well inside the daily limit. Before running it, I need your go-ahead for paid usage.
