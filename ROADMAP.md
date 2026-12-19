# Roadmap

**North-star goal (set 2026-12-14 by the operator):** the public API must return a real generative clip
from a face plate with no human in the loop. 2.5D is not a substitute for that.

Path options, in order of how likely they are to work for free:

1. **BFL API key (api.bfl.ai).** FLUX 3.1 Video already produces the clip quality we need on the channel
   account's credits. If the API exposes video generation and the account's credit balance covers it, the
   API tier becomes a real HTTP call instead of a browser session. Needs: an API key from the account's
   BFL settings, then one test call to see which credit pool it draws from.
2. **ZeroGPU reset.** `generative_space` already calls Wan on a public Space and works when the account's
   free daily quota is intact; it is spent most days by the production station. Not dependable as the
   only path, but it is free and needs no new account.
3. **Free-credit inference providers** (DeepInfra, Novita, ModelsLab, Segmind — already signed up). Needs
   an API key per provider and an i2v model on their free tier.
4. **Browser automation inside the API** — last resort: needs Chrome on the host (the free instance has
   512 MB), a persisted session, and it breaks whenever the site changes. Documented, not planned.

Ordered by what a caller would notice first.

1. **Keep the deployment alive.** Monitor the public endpoint, document client retries for cold starts, and keep a fallback host documented. No keep-warm polling.
2. **Speed.** Cut per-frame cost (precomputed warp tables, bilinear resampling, single-pass grain) so 720p is usable on a 0.1-vCPU box.
3. **Richer motion for free.** Two-layer parallax from a depth proxy, optional start/end frames with a crossfade, subtitle burn-in from a `caption` field.
4. **Generative tier, without touching the station's quota.** Only if a genuinely free GPU route appears (a donated community GPU grant, or a provider's free tier with an API). The tier stays off until a real quota budget exists, and it must enforce a hard daily cap.
5. **Text-to-video.** Needs an image model as step one; blocked on the same quota question.
6. **Webhooks.** `callback_url` with a signed POST on completion, so agents stop polling.
