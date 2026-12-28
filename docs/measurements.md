# Measured results

Measured on 23 December 2026 on one Mac, with the app in Docker and two other apps running beside it. A server with a real network will differ, so run them again there.

| Target | Result | Met |
|---|---|---|
| P1: 10 people for 30 minutes, 95% under 2 s, none over 5 s | 108 requests: 95% within 0.02 s, slowest 0.04 s, 0 failed | Yes |
| P2: 100 traces both ways, 95% under 5 s, none over 10 s | 95% within 0.02 s, slowest 0.02 s | Yes |
| P3: 15 PDF exports, each under 10 s | Slowest 0.36 s for 100 lines, 0.48 s for 250, 0.74 s for 500 | Yes |
| P4: 70 people for 6 hours, under 1% failures | Only part done: 3 h 25 min, 184,281 requests, 0 failed. Then the computer went to sleep, so the full 6 hours still has to be run | Not yet known |
| P5: every screen under 10 s at 10 Mbps, five runs with an empty browser cache | Slowest: signing in and opening the app, 2.9 s. Every other screen 1.7 s or less | Yes |
| SEC1 and SEC2 with real waiting: unlocks after 15 minutes, signed out at 21 idle minutes | Refused at 0 and 14 minutes, let in at 15.5. Idle session closed at 21 minutes, active one still open | Yes |

The safety, security and accuracy targets (S1 to S6, SEC1 to SEC5, Q1) are part of the normal tests. See [REQUIREMENTS.md](../REQUIREMENTS.md).
