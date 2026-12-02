# Omnichannel Sales & Support Agent Example

A runnable FastAPI example connecting **WhatsApp Cloud API**, **Facebook Messenger**, and **Instagram** (both Facebook Login and Instagram Direct Login) to a single tool-calling AI agent using `meta-agent-bridge`.

## Features Demonstrated
- Single `/webhook` route verifying `X-Hub-Signature-256` across Meta channels
- Deterministic `event_id` deduplication + `UnknownEvent` safety for echoes/reactions
- Tool-calling AI agent (`search_products`, `lookup_order`, `create_support_ticket`) returning channel-neutral `AgentResponse` objects
- Automatic rendering of `MARK_READ`, `TYPING_ON`, and interactive `Choice` buttons/quick replies per surface
- Inbound media downloads via `bridge.media`

## Quickstart

1. Install dependencies:
   ```bash
   cd examples/nvidia_sales_agent
   uv sync
   ```

2. Create `.env` from `.env.example` and fill in:
   - `NVIDIA_API_KEY` (or any OpenAI-compatible `NVIDIA_BASE_URL` + `NVIDIA_MODEL`, e.g. Groq, OpenAI, or Gemini)
   - `META_APP_SECRET` (plus `INSTAGRAM_APP_SECRET` if using Instagram Direct Login)
   - Credentials for whichever surface(s) you want to test (`WHATSAPP_*`, `MESSENGER_*`, `IG_FB_*`, or `IG_DIRECT_*`)

3. Start the server:
   ```bash
   uv run uvicorn app:app --host 127.0.0.1 --port 8000
   ```

4. Expose it over HTTPS with `ngrok` (or `cloudflared`):
   ```bash
   ngrok http 8000
   ```

5. In the **Meta App Dashboard**, set your webhook **Callback URL** to `https://<your-tunnel>/webhook` and **Verify Token** to `META_VERIFY_TOKEN`, and subscribe to `messages` (and `messaging_postbacks` for Messenger/Instagram).
   - **WhatsApp tip:** Ensure your WhatsApp Business Account (WABA) is also subscribed to your app via `POST /{waba_id}/subscribed_apps`.
   - **Instagram tip:** Set `INSTAGRAM_USE_DIRECT=true` when using `IG_DIRECT_*` tokens (`graph.instagram.com`), or `false` when using Facebook Login (`IG_FB_*` on `graph.facebook.com`).
