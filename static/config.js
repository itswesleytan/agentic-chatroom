// Backend location for the chatroom frontend.
//
// - Local development (frontend + backend both served by `uvicorn` on :8000):
//     leave this empty — the page calls the same origin it was served from.
//
// - Frontend on Vercel, backend hosted elsewhere (Render / Cloud Run / etc.):
//     set this to your backend's public URL, e.g.
//     window.API_BASE = "https://agentic-chatroom.onrender.com";
//
// Tip: you can also override per-visit without editing this file by adding
// ?api=https://your-backend to the page URL.
window.API_BASE = "";
