# Bolkar Khata

A voice-first bookkeeping app for kirana shopkeepers.

## How to run

```
docker compose up --build
```

Then open http://localhost:3000

No API key is needed. Optional settings go in a .env file copied from .env.example.

Voice understanding uses a free cloud AI (Pollinations) with no key, so docker compose up works on any laptop (internet needed). Optional for 16 GB+ laptops: docker compose --profile local-ai up for a fully offline AI. Free AI without a key allows 1 reply per 45 seconds; a free Pollinations key (no payment) removes the limit.
