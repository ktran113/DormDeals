# Time from posting a listing to its match alert

**A local measurement with a fake mailer.** The time ends when the worker calls the send function, which only prints. **Real delivery has not been measured or tried**: no email provider is chosen. API, worker and Postgres were on one machine. The worker was idle with the model loaded; a sleeping or scheduled worker would add its interval and start-up.

- Date: 2026-12-23; macOS-13.3-arm64-arm-64bit-Mach-O, 8 CPUs
- Worker poll interval: 1.0 s (waiting for the next poll is included)
- 30 listings from one account, one at a time, after one warm-up; each led to exactly one call to the send function, for a second account. Nothing was delivered
- The saved searches use the posted photos, so every listing matches. This times the path and says nothing about match quality ([alert_threshold.md](alert_threshold.md); Amazon photos may not represent student photos)

| from sending the post | median | min | max |
|---|---|---|---|
| until the send function is called | 0.67 s | 0.30 s | 1.21 s |

Raw times: [alert_delay.json](alert_delay.json). Produced by `backend/src/scripts/measure_alert.py`.
