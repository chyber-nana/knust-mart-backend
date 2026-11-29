# knust-mart-backend


## Notifications and product spotlights

- Admins can send an announcement from **Admin → Notifications**. It is saved in each eligible user's in-app notification centre; users with a registered Web Push subscription also receive it on their device.
- Automated product spotlights run once per day and use an active product's name and seller description. Each user receives at most one automated product promotion every 14 days (the backend enforces a minimum 14-day cooldown).
- To enable AI-written promotional copy, configure `AI_API_KEY` (or `OPENAI_API_KEY`), `AI_BASE_URL`, and `AI_MODEL` in the backend environment. The default endpoint/model are OpenAI-compatible. Without a key, or if the AI provider is unavailable, the system sends a short factual fallback based on the seller's description.
- Web Push also requires the existing `VAPID_PUBLIC_KEY`, `VAPID_PRIVATE_KEY`, and optional `VAPID_SUBJECT` settings. In-app notifications continue to work even when Web Push is not configured.
