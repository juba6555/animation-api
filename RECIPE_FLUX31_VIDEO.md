# Recipe: real generative i2v clip for Kemet plates (FLUX 3.1 Video, free credits)

Written 2026-12-14 by the animation-API agent. This is the only route that produced a real generative
clip today at zero cost. Follow it exactly; every clip costs 30 credits.

## Why this route

- Hugging Face ZeroGPU is refused for this account: `You have exceeded your ZeroGPU runs limit`
  (measured 07:10 and 12:12 EET on 2026-12-14). The official `Wan-AI/Wan2.1` Space is `RUNTIME_ERROR`.
- Hosting our own GPU is paid (HF refuses Docker/Gradio Spaces on a free account with 402).
- FLUX Studio on the channel account has free credits: 2,121 left of 2,500 → **~70 clips**.

## The flow (browser, flux.bfl.ai)

1. `https://flux.bfl.ai/studio/create?model=flux-3.1-video` (signed in as the channel account).
2. **Attach** → **Uploads** tab → pick the plate already in the library (plates uploaded by the
   station are there, e.g. `@1-ep15-s04-sitdown-1080x`). A new plate must be uploaded once through
   the same Attach dialog.
3. Settings: **Model = FLUX 3.1 Video**, **Mode = Quality**, **Length = 5s**, **Shape = 9:16**,
   **Size = 720p**, **1 video**.
4. Prompt (see below), then **Create**. Ready in under 45 s. Cost: **30 credits**.
5. **Share link** → *Copy link* → open the share page and take the **signed `raw.mp4` URL** from the
   HTML (it carries `?sv=…&se=…&sig=…`; the unsigned URL returns `PublicAccessNotPermitted`).
   The signature expires in ~15 minutes.
6. Download with curl, then post-process.

## Prompt that worked (clip 1, workers at the temple gate)

```
The seated worker in the foreground slowly lifts his head and looks toward the temple gate, blinks
twice, jaw shifts as if about to speak; the older man behind him blinks and turns his head slightly;
dust drifts through the sunset light; slow subtle camera push in; photorealistic cinematic
```

Result: identity held for the whole clip, head turned from three-quarter to profile, background stable.
**Defect:** between ~2 s and ~3 s the forearm jumped from resting on the knee to folded on the chest.

## Prompt for a face-only clip (clip 2 — this one worked)

```
slow head turn to the right then back to camera, subtle breathing, slight camera push-in,
hands not visible, no arms, no body movement, steady identity, cinematic torchlight
```

Rationale: the defect in clip 1 came from the model animating the arm. The plate for clip 2 has no
hands in frame at all, and naming "hands not visible, no arms, no body movement" is the only lever we
have — Studio has no negative-prompt field.

Result (clip 2, plate `ep22_s11_commander`): head turns to profile and returns to camera, no hands or
arms ever enter frame, identity and background hold, camera pushes in slightly. This is the pattern to
reuse for talking-head shots.

## Rule: a forbidden detail goes first

When a clip has one thing that must not change (an empty eye socket, a missing hand, a scar, a colour),
put it in the **first clause** of the prompt, stated positively and negatively, e.g.
`the left eye socket stays empty for the whole clip, no iris appears, ...`.

Why: it worked first try on the Nefertiti bust (clip 4) after failing to hold a similar constraint when
it sat at the end of a prompt. The model weights the opening of the prompt more heavily.

## Post-processing (do this before it enters an episode)

| Need | Command |
|---|---|
| 704×1280 → 1080×1920 | `ffmpeg -i in.mp4 -vf scale=1080:1920:flags=lanczos -c:v libx264 -crf 18 -preset slow out.mp4` |
| 24 → 30 fps | `ffmpeg -i in.mp4 -r 30 -c:v libx264 -crf 18 out.mp4` (or `minterpolate` if it looks steppy) |
| drop the AAC track | add `-an` to either command |

FLUX 3.1 Video returns an audio track; Kemet clips do not use it.

## Cost log

| Clip | Plate | Credits | Result |
|---|---|---|---|
| 1 | `@1-ep15-s04-sitdown-1080x` | 30 | 5.04 s, 704×1280, 24 fps, 121 frames, 3.41 MB, AAC audio; identity held; arm jump at ~2–3 s |
| 2 | `ep22_s11_commander` (uploaded) | 32.5 | 5.04 s, 704×1280, 24 fps, 121 frames, 4.70 MB, AAC audio; head turn out and back, no hands or arms in frame, identity held |

| 3 | `ep23_s11_scholar` (uploaded) | 30 | 5.04 s, 704×1280, 24 fps, 121 frames, 4.20 MB, AAC audio; head turns left and returns to camera; hands stay on the scroll but the grip is not pixel-stable |

| 4 | `ep24_s02_queen_v3` (Nefertiti bust, uploaded) | 30 | 5.04 s, 704×1280, 121 frames, 3.65 MB, AAC; head turns ~35° toward the light, empty left eye socket stayed empty in every frame, crown/collar/base identical; push-in crops the top of the crown by the last frame |

Balance after clip 4: **2,024 credits** (~67 clips of 5 s).

**Statue pattern (clip 4 prompt, worked first try):**

```
the left eye socket stays empty for the whole clip, no iris appears, slow head turn toward the
light, about 35 degrees, eyes stay still with no blink, no mouth movement, no facial expression
change, rigid carved stone surface, no other movement in the frame, subtle light shift across the
stone, very slight camera push-in, keep the crown, the collar and every carved detail exactly
identical to the reference image, cinematic
```

Two lessons: put the one thing that must not change **first** in the prompt (see the rule above), and if
the top of the head matters, drop the push-in (`camera locked off`) — or trim, which is what the
operator does: only the first 90 frames of a 5 s clip are used, so a late crop never reaches the cut.

**Note on hands:** when the plate has hands in frame, "hands not visible" is the wrong instruction (the
model starts erasing them). Say instead: `hands hold the scroll perfectly still, no finger or arm
movement`. Even then the grip drifts a little between frames — acceptable for a 2–3 s insert, not for a
long hold.
