---
title: FieldScout
emoji: 📘
colorFrom: blue
colorTo: green
sdk: docker
app_port: 7860
pinned: false
short_description: Help for web form fields from official documentation
---

# FieldScout backend

Server for the FieldScout browser extension.

- `GET /health`: health check
- `POST /help`: help for a form field (used by the extension)
- `/admin`: admin interface (password protected)
- `/demo/`: saved forms with the content script loaded

Set these as Space **secrets**: `DATABASE_URL`, `ILLINOIS_CHAT_API_KEY`, `ILLINOIS_CHAT_COURSE`,
`ADMIN_PASSWORD`, and `SESSION_SECRET`. See the project README for details.
