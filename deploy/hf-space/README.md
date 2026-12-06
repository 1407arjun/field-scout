---
title: FieldScout
emoji: 📘
colorFrom: blue
colorTo: green
sdk: docker
app_port: 7860
pinned: false
short_description: Documentation-grounded help for web form fields
---

# FieldScout backend

Shared backend for the FieldScout browser extension (CS410 project).

- `GET /health`: health check
- `POST /help`: help for a form field (used by the extension)
- `/admin`: admin interface (password protected)
- `/demo/`: sample forms with the help popup injected

Configuration is set with Space **secrets**: `DATABASE_URL`, `ILLINOIS_CHAT_API_KEY`, `ILLINOIS_CHAT_COURSE`,
`ADMIN_PASSWORD`, and `SESSION_SECRET`. See the main project README for setup steps.
