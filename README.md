# jumana-vercel

جومانا (Telegram bot) hosted on Vercel as a Python serverless function.

The WSGI app from the montage-bot repo is mounted at `api/index.py`; every
request is rewritten to it. Bot state lives in the private montage-bot repo
(`tg-state` branch) and montage rendering runs in GitHub Actions, so the
function only handles webhook traffic.

No secrets in this repo: set them as Vercel environment variables
(`GITHUB_TOKEN`, `TG_BOT_TOKEN`, `TG_WEBHOOK_SECRET`, `TG_PUBLIC_URL`,
`TG_STATE_REF`, `GITHUB_REPO`, `TG_OWNER_ID`, `CALLBACK_URL`, `CALLBACK_SECRET`).
