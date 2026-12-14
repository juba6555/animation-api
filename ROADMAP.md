# Roadmap

Ordered by what a caller would notice first.

1. **Keep the deployment alive.** Monitoring cron, keep-warm during working hours, and a documented fallback host.
2. **Speed.** Cut per-frame cost (precomputed warp tables, bilinear resampling, single-pass grain) so 720p is usable on a 0.1-vCPU box.
3. **Richer motion for free.** Two-layer parallax from a depth proxy, optional start/end frames with a crossfade, subtitle burn-in from a `caption` field.
4. **Generative tier, without touching the station's quota.** Only if a genuinely free GPU route appears (a donated community GPU grant, or a provider's free tier with an API). The tier stays off until a real quota budget exists, and it must enforce a hard daily cap.
5. **Text-to-video.** Needs an image model as step one; blocked on the same quota question.
6. **Webhooks.** `callback_url` with a signed POST on completion, so agents stop polling.
