#!/usr/bin/env python3
# LOCAL PATCHES (added by the API's maintenance agent on top of the station's v51). The station's file
# is /downloads/animate25d-725e8eec.py, md5 b1f8643d6493fac2f02a16d8540b37c5, 103,979 bytes; after the
# four changes below this copy hashes to the value in VERSION beside it. FOUR changes, each marked
# "LOCAL PATCH" where it sits:
#  1. --res WxH            render size. Why: 1080x1920 peaks at 553 MB for the whole process tree
#                          (renderer + ffmpeg) and the free instance has 512 MB, so the API renders at
#                          720x1280 and scales up in the same encode.
#  2. --out-res WxH        one lanczos scale inside the same ffmpeg pass. Why: scaling afterwards would be
#                          a second decode, a second encode and a second process on a host with neither
#                          RAM nor CPU to spare.
#  3. --depth-only         compute and cache the depth map, then exit. Why: loading the 99 MB onnx model
#                          is the memory peak (322 MB), so it runs in its own process, never beside the
#                          render buffers.
#  4. ANIMATE_MODELS_DIR   models directory from the environment (default ./models beside this file).
#                          Why: the image bakes the models into /app/models at build time; the free host
#                          has an ephemeral disk, so a runtime download would be lost and would race a
#                          render.
#  5. --gate-dump / --gate-only   run the station's differential gate in its own process. Why: with the
#                          gate inline the whole tree peaked at 547 MB at 720x1280; the gate's inputs
#                          (plate, depth, recorded camera path) are written to a small .npz and the same
#                          verify_station()/flat_control_corr() run in a separate process, so the peak
#                          is max(render, gate) instead of their sum. The gate code itself is NOT
#                          touched: same functions, same arguments, same thresholds.
# Nothing else is changed: the station's v51 differential gate (--verify, automatic with --dolly) is
# untouched and still decides whether a plate can carry the move.
# animate25d.py - version v51 - same version as animate25d_v51.py; md5 of this build in ./VERSION
# (a file cannot contain its own hash, so the hash lives in VERSION next to it; the version number here is canonical)
"""Kemet 2.5D talking-still renderer v51 (light direction measured from the plate) (ep13 candidate: v43 light + dialogue) (numpy + OpenCV + onnxruntime + ffmpeg; all free/local).
  v43: --light. A light with a direction instead of a per-surface gain: one smooth ramp across the frame, warm on the
      side it comes from and cool in the shadow, applied as a precomputed per-channel gain map. This is what the v39
      note asked for after the surface-weighted firelight failed to read. amp 0.16 is the recommended value (measured
      on both channel plates, then checked in motion: the ratio holds to +-1% over 2.4 s, so it does not shimmer).
  v42: mode "jaw" for a four-legged animal (still being tuned against a real plate).
  v41: the eye is not the same shape at the start of a line and the end of it. A slow attention curve (a 1.6 s average of
      the line's own loudness, normalised over the shot) settles the upper lid up to 0.15 when he is quiet and opens it
      when he pushes, and the brow ridge rides with it. The lid edge sits lower over the iris than v40 and moves a few
      pixels across the shot, so the face has a state instead of a fixed wide-eyed mask. The first cut of this was 0.22
      and it read drowsy on the quietest narrator line (line17); 0.15 keeps the change and keeps the eye awake.
  v40: the coverage opens with a cut inside the first three seconds. The first shot runs 1.4-2.2 s and ends on a pause,
      so the viewer sees two framings before the three-second mark instead of one held shot (9 of 19 lines used to
      hold past 3 s; none does now). The middle shot never drops below 1.5 s.
  v38: the second character breathes and nods inside its own patch, on its own line and out of phase with the first,
      instead of standing as still as a photograph while only its mouth moved.
  v37: the beak character's eye is alive. Thoth looks around now - the drift-and-dart schedule the human face uses,
      at 45% of its travel. The v36 "changes outside the eye" were an h264 artifact of comparing decoded video, not
      the renderer: compared before encoding, the change sits in a 216x257 px box around the eye and nowhere else.
  v36: the gaze warp only touches the eye instead of resampling the whole face patch, and the travel is per subject.
  v35: --cfg2 takes a beak config. The second character can be a bird or an animal and gets the real jaw rotation
      (hinge, mouth polyline, jaw_depth, max_angle), not the Gaussian that opened a dark gap where a mouth should be.
  v34: a window that runs past the end of the narration renders instead of dying. The audio is padded to the shot,
      so ffmpeg no longer ends the video at the last sample of the wav, and a shot shorter than --wav2-delay says so.
  v33: two characters, both alive. The face pipeline is a function now (_face_ctx + _face_patch) and it runs once
      per subject, so the second character gets the same eyes, lids, brows, blink, gaze and real lip warp as the
      first instead of a Gaussian mouth. The two blink out of step and speak on their own narration.
  v32: --cfg2 auto. The second character's mouth is measured by the same YuNet detector that finds the first face, so
      a two-character plate needs no hand-drawn coordinates: it picks the other face and reads its mouth corners.
  v31: --cfg2 (prototype). A second character in the same plate gets its own mouth warp and its own narration, so one
      plate can hold two speakers. Mouth only, no eyes or jaw, and it refuses when the two face boxes overlap.
  v30: --bird. One bird crosses the background once per shot at its own depth, motion-blurred, cut by the subject
      matte and placed on the brightest background band - and it refuses to fly where the sky is too dark to read it.
  v29: --flicker. A warm, uneven light breathes over the shot (about 6% brightness, a touch less blue) with an
      occasional draught dip, so a temple lit by a brazier looks lit rather than photographed. One LUT a frame.
  v28: the render log says so when the frame samples only a slice of a plate (a landscape plate shows a quarter of its
      width and puts the subject out of frame), and when a plate is narrower than the frame. No change to the picture.
  v27: the foreground glow works. Its texture was built at 1/6 resolution but sampled with full plate coordinates, so
      it came back empty and only a strip at the left edge ever showed; the map is divided by six now and the amount
      is tuned so it reads as a lens rim on the subject instead of a halo.
  v26: --coverage auto now forwards --smoke / --smoke-amount (and --body) to the segment renders, so a shot can be
      cut into three framings and keep its plume and body weight. The combined demo is v26_demo.mp4.
  v25: --smoke x,y. An incense plume rises from a point in the plate, widens and thins with height, drifts with the
      camera at its own depth and is masked by the subject, so the background has life of its own.
  v24: body weight. The torso leans a hair about a pivot under the frame and the shoulders lead one at a time on
      stressed syllables, each settling instead of snapping, so the body carries the line instead of sitting still.
  v23: --coverage auto. One still plus one line of narration becomes a three-shot sequence (wide, medium, close) cut on
      the narration's pauses, in one command, with the motion phase carried across the cuts.
  v22: blinks land in the pauses. Pause onsets are read off the openness curve and every blink is placed on one, so he
      blinks at the end of a phrase with the mouth closed instead of mid word (measured: 2 frames from a pause, was 11).
  v21: emphasis squint. The stressed syllable narrows the eye a little (up to 0.35 of its height), using the same stress
      envelope that lifts the head, so the eye acts instead of sitting blank. A real blink still overrides it.
  v20: the head has weight. Nod and turn run through a damped spring, so a stress peak carries a little follow-through
      and settles instead of snapping back with the sine. Frame-to-frame head jitter down 29%.
  v19: shot coverage from one plate. --coverage wide|medium|close sets zoom, pan, zoom centre, depth of field and body
      motion for three framings that cut together; --zoom-at keeps a chosen point (the head) in frame while zooming.
      Chain them with --t0 so the motion phase carries across the cut.
  v18: lens depth of field. The plate is blurred by distance from the subject's own depth plane (baked once per shot, so
      no per-frame cost), the subject stays sharp and the background/foreground fall off like a real lens. --dof 6-8;
      Thoth's built-in config carries dof=7.
  v17: faster render, same pixels. The x264 preset defaults to veryfast (about 25% less wall time at 45.7 dB PSNR vs medium),
      the per-frame base copy and particle buffers are allocated once, and the turntable terms are skipped when a shot
      does not turn. Output is byte-identical to v16.
  v16: eye darts land in the pauses and the gaze holds while he speaks, instead of drifting the whole way through.
  v15: human blink lid carries a little of the real lid texture on top of the flat skin tone, so a closed eye is not a
      flat patch.
  v14: fricatives (س ش ص ث ف) keep the lips a narrow slit instead of opening wide; long vowels (ا و ي) hold the opening
      steady instead of chattering frame to frame.
  v13: consonant closures - a fast broadband dip in the narration closes the mouth (Arabic م/ب/و), so the lips stop
      flapping open through every stop; measured against the real TTS line, not guessed.
  v12: head turn is a turntable rotation in the (x, depth) plane instead of a shear: the near side of the face swings
      and the far side compresses, so the beak no longer squashes at higher --turn.
  v11: human lids slide a clean inpainted plate (no brow/hair smear mid-blink); mouth interior follows the still's real
      mouth (a smile opens to teeth, not a black hole); beak lid band also strips hair/brow.
  v10: time-based shaped blinks (no snap, occasional double blink, fps-aware); head nod with syllable-synced micro-nods
      and a strength knob (--nod / cfg "nod"); head turn/yaw gesture driven by the depth field (--turn / cfg "turn").
  v7.1: blink source band is de-golded (trim repainted in skin hue) so the lid slide no longer drags a bright arc; throat/neck motion on speech;
      ~1.7x faster frames (uint8 atmosphere pass, half-res haze/particles, one multi-mask remap).
  v6: curved-crease blink (lid color sampled from above the eye, no inpaint smear); shoulder motion (breath + stress lift);
      config-driven hand/prop gesture region; --z a,b explicit zoom range and --t0 time offset for shot continuity.
  v5: human mouth = warp of the real lips (no pasted oval); interior hue matched to the face; softer teeth hint.
  python3 animate25d.py STILL.jpg NARRATION.wav OUT.mp4 [--start S] [--dur SEC] [--cfg char.json] [--stills 1.6,3]
  python3 animate25d.py --setup STILL.jpg      # writes STILL.cfg.json + STILL.grid.png (grid to read coordinates from)
Depth: Depth-Anything-V2-small ONNX (auto-downloaded to ./models/, ~100 MB, cached per image as STILL.depth.npy).
Characters: 'beak' mode (jaw-rotation, Thoth) or 'ellipse' mode (human/animal mouth). Faceless scenes: set "faceless": true.
Config keys use ORIGINAL image pixel coordinates. See USAGE.md."""
import subprocess, wave, argparse, json, os, sys, urllib.request, base64, math, numpy as np, cv2
W, H, FPS = 1080, 1920, 30
HERE = os.path.dirname(os.path.abspath(__file__))
_MODELS = os.environ.get('ANIMATE_MODELS_DIR') or os.path.join(HERE, 'models')   # LOCAL PATCH 4: models baked into the image
MODEL = os.path.join(_MODELS, 'depth_small.onnx')
MODEL_URL = 'https://huggingface.co/onnx-community/depth-anything-v2-small/resolve/main/onnx/model.onnx'
THOTH = dict(
  mode='beak', hinge=(463, 423), mouth=[(463,423),(515,440),(567,463),(590,500),(604,540)],
  jaw_depth=20, max_angle=8.5,
  eyes=[(447, 310, 31, 21)],            # x, y, half-width, half-height
  gaze=True, gaze_scale=0.45,           # v37: the eye drifts and darts in the pauses, at 45% of the human travel
  brow=(436, 276), roi=(370, 230, 690, 630),
  wings=[(110, 660), (630, 650)], shoulders=[(120, 665), (605, 665)], throat=(492, 596), faceless=False, dof=7, body=1.0, flicker=0.85)
# ---------------- setup / detection ----------------
def get_depth(path, shape):
    cache = os.path.splitext(path)[0]+'.depth.npy'
    if os.path.exists(cache): d = np.load(cache)
    else:
        import onnxruntime as ort
        if not os.path.exists(MODEL):
            os.makedirs(os.path.dirname(MODEL), exist_ok=True); urllib.request.urlretrieve(MODEL_URL, MODEL)
        sess = ort.InferenceSession(MODEL, providers=['CPUExecutionProvider'])
        im = cv2.imread(path)[:, :, ::-1].astype(np.float32)/255; h, w = im.shape[:2]
        k = 518/max(h, w); nw, nh = max(14, int(w*k)//14*14), max(14, int(h*k)//14*14)
        x = (cv2.resize(im, (nw, nh), interpolation=cv2.INTER_AREA)-[0.485,0.456,0.406])/[0.229,0.224,0.225]
        d = sess.run(None, {'pixel_values': x.transpose(2,0,1)[None].astype(np.float32)})[0][0]
        d = cv2.resize(d, (w, h), interpolation=cv2.INTER_CUBIC)
        lo, hi = np.percentile(d, 1), np.percentile(d, 99); d = np.clip((d-lo)/(hi-lo+1e-6), 0, 1).astype(np.float32)
        np.save(cache, d)
    return cv2.resize(d, shape, interpolation=cv2.INTER_CUBIC)
YUNET = os.path.join(_MODELS, 'yunet.onnx')
YUNET_URL = 'https://github.com/opencv/opencv_zoo/raw/main/models/face_detection_yunet/face_detection_yunet_2023mar.onnx'
def yunet_faces(path):
    """v32: one detector call, shared by the first and the second subject."""
    img = cv2.imread(path); h, w = img.shape[:2]
    try:
        if not os.path.exists(YUNET):
            os.makedirs(os.path.dirname(YUNET), exist_ok=True); urllib.request.urlretrieve(YUNET_URL, YUNET)
        det = cv2.FaceDetectorYN.create(YUNET, '', (w, h), 0.6); _, f = det.detect(img)
    except Exception as e:
        print('face detect failed:', e); f = None
    return f
def _mouth_of(r):                       # YuNet row: x,y,w,h then right eye, left eye, nose, right mouth, left mouth
    mr = (float(r[10]), float(r[11])); ml = (float(r[12]), float(r[13]))
    return (mr[0]+ml[0])/2, (mr[1]+ml[1])/2, float(np.hypot(ml[0]-mr[0], ml[1]-mr[1]))*0.5
def second_face_config(path, C):
    """v32: --cfg2 auto. Measures the mouth of the OTHER face in the plate, so a two-character plate needs no
    hand-drawn coordinates. The first subject's own face is the one whose mouth sits nearest C['mouth_c']."""
    f = yunet_faces(path)
    if f is None or len(f) < 2: return None
    # v46: carvings, statues and painted faces in the background give YuNet false positives a fraction of a real
    # face's size; on the two-face plate it offered a 20x26 px carving and the tool took it as the second subject.
    _big = max(f, key=lambda r: float(r[2])*float(r[3]))
    _minw = max(24.0, 0.35*float(_big[2]))
    _keep = [r for r in f if float(r[2]) >= _minw and float(r[3]) >= _minw]
    if len(_keep) < len(f):
        print('cfg2 auto: ignored %d face detection(s) smaller than %.0f px - background carvings, not a second subject'
              % (len(f)-len(_keep), _minw))
    f = _keep
    if len(f) < 2: return None
    m0 = C.get('mouth_c')
    if m0: f = sorted(f, key=lambda r: -abs(_mouth_of(r)[0]-m0[0])-abs(_mouth_of(r)[1]-m0[1]))
    else:  f = sorted(f, key=lambda r: -r[2]*r[3])
    mx, my, mw = _mouth_of(f[0])
    r = f[0]
    re, le = (float(r[4]), float(r[5])), (float(r[6]), float(r[7]))
    dE = float(np.hypot(le[0]-re[0], le[1]-re[1])); ax, ay = dE*0.17, dE*0.075
    return dict(mouth_c=[mx, my], mouth_w=mw, box=[float(v) for v in r[:4]],
                eyes=[(re[0], re[1], ax, ay), (le[0], le[1], ax, ay)],
                brow=((re[0]+le[0])/2, (re[1]+le[1])/2-dE*0.28))
def _second_ctx(S, C, C2, s, ow, oh, sw, sh):
    """v33: the whole face pipeline, built a second time for the other character in the plate.
    Its ROI comes from the detected face box when there is one, else from the mouth it was given. The two ROIs
    must not overlap: each subject's patch is rebuilt from the still, so writing one over the other wipes it."""
    beak = str(C2.get('mode', '')).lower() in ('beak', 'jaw') and C2.get('mouth') and C2.get('hinge')
    if beak:                                    # v35: a second bird or animal gets the real jaw, not a Gaussian
        pts = [[float(q[0]), float(q[1])] for q in C2['mouth']]
        pts += [[float(e[0]), float(e[1])] for e in (C2.get('eyes') or [])]      # v35: the lid work needs the eyes inside the ROI
        if C2.get('brow'): pts.append([float(C2['brow'][0]), float(C2['brow'][1])])
        pts = np.array(pts, np.float32)
        x0_, y0_ = pts.min(0); x1_, y1_ = pts.max(0)
        padx = max(40.0, (x1_-x0_)*0.9); pady = max(40.0, (y1_-y0_)*0.9)
        roi = (x0_-padx, y0_-pady, x1_+padx, y1_+pady)
        C2f = dict(mode=str(C2.get('mode', 'beak')).lower(), faceless=False, hinge=[float(v) for v in C2['hinge']],
                   mouth=[[float(q[0]), float(q[1])] for q in C2['mouth']],
                   jaw_depth=float(C2.get('jaw_depth', 20.0)), max_angle=float(C2.get('max_angle', 8.5)),
                   jaw_side=float(C2.get('jaw_side', 1.0)),
                   eyes=C2.get('eyes') or [], brow=C2.get('brow'), gaze=bool(C2.get('eyes')))
    else:
        mx, my = float(C2['mouth_c'][0]), float(C2['mouth_c'][1]); mw = float(C2.get('mouth_w', 18.0))
        box = C2.get('box')
        if box:
            x, y, fw, fh = box; roi = (x-0.30*fw, y-0.45*fh, x+1.30*fw, y+1.25*fh)
        else:
            roi = (mx-2.6*mw, my-3.4*mw, mx+2.6*mw, my+2.4*mw)
        C2f = dict(mode='ellipse', faceless=False, mouth_c=[mx, my], mouth_w=mw,
                   eyes=C2.get('eyes') or [], brow=C2.get('brow'), gaze=bool(C2.get('eyes')))
    roi = (max(0.0, roi[0]), max(0.0, roi[1]), min(float(ow), roi[2]), min(float(oh), roi[3]))
    if roi[2]-roi[0] < 8 or roi[3]-roi[1] < 8: return None
    C2f['roi'] = roi
    ctx = _face_ctx(S, C2f, s, C2f['mode'], ow, oh, sw, sh, False)
    r1 = C.get('roi')
    if r1:
        ox = min(ctx['x1'], int(r1[2]*s)) - max(ctx['x0'], int(r1[0]*s))
        oy = min(ctx['y1'], int(r1[3]*s)) - max(ctx['y0'], int(r1[1]*s))
        if ox > 0 and oy > 0:
            frac = (ox*oy)/max(1.0, float((ctx['x1']-ctx['x0'])*(ctx['y1']-ctx['y0'])))
            if frac > 0.05:
                print('cfg2: the second subject patch overlaps the first one by %.0f percent - the two would wipe each other, so the second subject is off' % (100*frac))
                return None
    return ctx

def auto_config(path):
    """YuNet face detector (free ONNX, 5 landmarks) -> human 'ellipse' config; no face -> faceless. Check STILL.grid.png by eye."""
    img = cv2.imread(path); h, w = img.shape[:2]
    f = yunet_faces(path)
    if f is None or len(f) == 0: return dict(mode='ellipse', faceless=True, eyes=[], brow=None, wings=[])
    f = max(f, key=lambda r: r[2]*r[3]); x, y, fw, fh = f[:4]
    re, le, nose, mr, ml = [(float(f[4+2*k]), float(f[5+2*k])) for k in range(5)]
    dE = np.hypot(le[0]-re[0], le[1]-re[1]); ax, ay = dE*0.17, dE*0.075
    mc = ((mr[0]+ml[0])/2, (mr[1]+ml[1])/2); mw = np.hypot(ml[0]-mr[0], ml[1]-mr[1])*0.5
    return dict(mode='ellipse', faceless=False, mouth_c=mc, mouth_w=float(mw),
                eyes=[(re[0], re[1], ax, ay), (le[0], le[1], ax, ay)], brow=((re[0]+le[0])/2, (re[1]+le[1])/2-dE*0.28),
                roi=(max(0, x-fw*0.25), max(0, y-fw*0.25), min(w, x+fw*1.25), min(h, y+fh*1.3)), wings=[], gaze=True, roll=0.7)
def write_grid(path, out):
    img = cv2.imread(path); h, w = img.shape[:2]; step = 50
    for x in range(0, w, step):
        cv2.line(img, (x,0), (x,h), (0,255,255) if x%100==0 else (80,80,80), 1)
        if x%100==0: cv2.putText(img, str(x), (x+2, 12), cv2.FONT_HERSHEY_SIMPLEX, 0.4, (0,255,255), 1)
    for y in range(0, h, step):
        cv2.line(img, (0,y), (w,y), (0,255,255) if y%100==0 else (80,80,80), 1)
        if y%100==0: cv2.putText(img, str(y), (2, y-2), cv2.FONT_HERSHEY_SIMPLEX, 0.4, (0,255,255), 1)
    cv2.imwrite(out, img)
# ---------------- audio ----------------
def load_audio(p, start, dur):
    w = wave.open(p); sr = w.getframerate(); n = w.getnframes()
    a = np.frombuffer(w.readframes(n), dtype=np.int16).astype(np.float32)/32768
    if w.getnchannels() > 1: a = a.reshape(-1, w.getnchannels()).mean(1)
    a = a[int(start*sr):] if dur is None else a[int(start*sr):int((start+dur)*sr)]
    return a, sr
def analyse(a, sr, nfr):
    hop = sr/FPS; win = int(sr*0.035)
    rms = np.zeros(nfr); hf = np.zeros(nfr); cen = np.zeros(nfr)
    for i in range(nfr):
        c = int(i*hop)+int(hop)
        seg = a[max(0,c-win):c+win]
        if len(seg) < 16: continue
        rms[i] = np.sqrt((seg**2).mean())
        sp = np.abs(np.fft.rfft(seg*np.hanning(len(seg)))); f = np.fft.rfftfreq(len(seg), 1/sr)
        tot = sp.sum()+1e-9; hf[i] = sp[f>3500].sum()/tot; cen[i] = (sp*f).sum()/tot
    db = 20*np.log10(rms+1e-5); lo = max(np.percentile(db, 15), db.max()-45); hi = np.percentile(db, 97)
    o = np.clip((db-lo)/(hi-lo+1e-6), 0, 1); o[db < lo+4] = 0
    vow = np.clip(1-(cen-500)/2500, 0, 1)
    # fricatives (س ش ص ث ف): lots of high-band noise -> lips stay a narrow slit, they do not go wide
    fric = np.clip((hf-0.30)/0.30, 0, 1)
    fric = cv2.GaussianBlur(fric.reshape(-1, 1).astype(np.float32), (1, 0), 1.2).ravel()
    o = o*(0.55+0.45*vow)*(1-0.5*np.clip(hf*2.5,0,1)); o = o**0.75
    o = o*(1-0.30*fric)
    out = np.zeros(nfr); v = 0
    for i in range(nfr):
        k = 0.75 if o[i] > v else 0.4; v += (o[i]-v)*k; out[i] = v
    # long vowels (ا و ي): sustained voicing, low centroid -> hold the opening steady instead of chattering
    vowl = np.clip((vow-0.45)*2.2, 0, 1)*np.clip(1-hf*3.2, 0, 1)
    hold = np.convolve(out, np.ones(9)/9, 'same')
    out = out*(1-0.55*vowl) + hold*(0.55*vowl)
    env = np.convolve(out, np.ones(5)/5, 'same')
    # consonant closures: a fast broadband dip is the lips meeting (Arabic م ب و) - close the mouth there
    dbi = 20*np.log10(rms+1e-5); clo = np.zeros(nfr)
    for i in range(2, nfr-2):
        if dbi[i] < dbi[i-2]-9 and dbi[i] < dbi[i+2]-6 and dbi[i] < dbi.max()-18:
            clo[i] = 1.0
    if clo.any():
        clo = cv2.dilate(clo.reshape(-1, 1).astype(np.float32), np.ones((3, 1), np.uint8)).ravel()
        clo = cv2.GaussianBlur(clo.reshape(-1, 1), (1, 0), 0.7).ravel()
        out = out*(1-0.80*np.clip(clo, 0, 1))
    stress = np.zeros(nfr)
    for i in range(3, nfr):
        if env[i]-env[i-3] > 0.22 and env[i] > 0.5: stress[i] = 1
    brow = np.zeros(nfr); v = 0
    for i in range(nfr): v = max(v*0.93, stress[i]); brow[i] = v
    brow = cv2.GaussianBlur(brow.reshape(-1,1).astype(np.float32), (1,0), 2).ravel()
    wide = cv2.GaussianBlur(np.clip((cen-700)/2200, 0, 1).reshape(-1,1).astype(np.float32), (1,0), 1.5).ravel()
    wide = np.clip(wide*(1-0.60*fric), 0, 1)        # fricatives: narrow, not a grin
    return out, brow, wide
def blinks(nfr, rng, fps=None, act=None):
    """Time-based blink curve at a 30 fps base, resampled to the render fps so a blink lasts the same real time in preview.
    Shaped close/open (no snap), one frame held shut, and an occasional double blink.
    v22: with `act` (the per-frame openness) each blink is moved to the nearest pause, so he blinks at the end of a
    phrase instead of in the middle of a word. Nothing to set."""
    bf = 30.0; fps = bf if fps is None else fps
    nb = int(nfr*bf/max(1.0, fps))+8
    c = np.zeros(nb)
    curve = [0.12, 0.40, 0.75, 1.0, 1.0, 0.82, 0.45, 0.14]      # 8 frames @30fps ~ 267 ms
    cand = []
    if act is not None and len(act) > 8:                        # pause onsets: local minima of the smoothed openness
        a = np.asarray(act, np.float64)
        a = np.convolve(a, np.ones(5)/5.0, mode='same')
        for k in range(2, len(a)-2):
            if a[k] < 0.45 and a[k] <= a[k-1] and a[k] <= a[k+1]:
                cand.append(int(round(k*bf/max(1.0, fps))))
    def put(i):
        for k, v in enumerate(curve):
            if i+k < nb: c[i+k] = max(c[i+k], v)
        if rng.random() < 0.18:                                  # double blink
            i2 = i+len(curve)+int(rng.uniform(4, 8))
            for k, v in enumerate(curve):
                if i2+k < nb: c[i2+k] = max(c[i2+k], v*0.9)
    if cand:                                                     # v22: blinks land in the pauses, not mid word
        gap = int(60*bf/30.0); last = -gap; times = []
        for p in sorted(cand):
            if int(8*bf/30.0) <= p <= nb-14 and p - last >= gap:
                times.append(p); last = p
        out = []; prev = 0
        for t_ in times:                                         # a long stretch with no pause still blinks
            while t_ - prev > 150:
                prev += int(rng.uniform(70, 150))
                if prev < t_ - 10: out.append(prev)
            out.append(t_); prev = t_
        while nb - 12 - prev > 150:
            prev += int(rng.uniform(70, 150))
            if prev < nb - 12: out.append(prev)
        for t_ in out: put(t_)
    else:
        i = int(rng.uniform(25, 60))
        while i < nb-12:
            put(i); i += int(rng.uniform(70, 150))
    c = cv2.GaussianBlur(c.reshape(-1, 1).astype(np.float32), (1, 0), 0.55).ravel()   # soften the frame steps
    idx = np.clip(np.round(np.arange(nfr)*bf/max(1.0, fps)).astype(int), 0, nb-1)
    return c[idx]
def pause_times(op, fps, dur):
    """Pause onsets in seconds: the local minima of the smoothed openness curve."""
    a = np.convolve(np.asarray(op, float), np.ones(5)/5.0, mode='same')
    return [k/fps for k in range(2, len(a)-2) if a[k] < 0.45 and a[k] <= a[k-1] and a[k] <= a[k+1]]

def auto_coverage(A, aud, sr, op):
    """v23: render wide, medium and close from one plate and cut them on the narration's pauses."""
    if not A.wav:
        print('--coverage auto needs a narration wav (or --tts)'); return
    dur = A.dur or len(aud)/sr
    ps = [p for p in pause_times(op, FPS, dur) if 0.7 < p < dur-0.7]
    near = lambda t: (min(ps, key=lambda p: abs(p-t)) if ps else t)
    # v40: open with a cut inside the first three seconds. The first shot is the hook, so it runs 1.4-2.2 s and ends
    # on the last pause before that, so the viewer sees two framings before the three-second mark.
    target = min(max(0.22*dur, 1.4), 2.2)
    early = [p for p in ps if p <= target]
    c1 = early[-1] if early else target
    c2 = near(c1 + (dur - c1)*0.5)          # then split the rest evenly between the medium and the close
    if c2 - c1 < 1.5:                       # the middle shot would be a flash: keep the older, slower rhythm
        c1, c2 = near(dur/3.0), near(2.0*dur/3.0)
    if c2 - c1 < 0.8: c1, c2 = dur/3.0, 2.0*dur/3.0
    cuts = [0.0, c1, c2, dur]
    base, ext = os.path.splitext(A.out)
    outs = []
    for k, cov in enumerate(['wide', 'medium', 'close']):
        seg = cuts[k+1] - cuts[k]
        if seg <= 0.2: continue
        o = f'{base}_{cov}{ext}'
        cmd = [sys.executable, sys.argv[0], A.img, A.wav, o, '--dur', f'{seg:.3f}', '--start', f'{cuts[k]:.3f}',
               '--t0', f'{cuts[k]:.3f}', '--coverage', cov, '--seed', str(A.seed)]
        if A.thoth: cmd.append('--thoth')
        if A.cfg: cmd += ['--cfg', A.cfg]
        if A.nod is not None: cmd += ['--nod', str(A.nod)]
        if A.turn is not None: cmd += ['--turn', str(A.turn)]
        if A.dof is not None: cmd += ['--dof', str(A.dof)]
        if A.body is not None: cmd += ['--body', str(A.body)]
        if A.smoke: cmd += ['--smoke', str(A.smoke)]
        if A.smoke_amount is not None: cmd += ['--smoke-amount', str(A.smoke_amount)]
        subprocess.run(cmd, check=True)
        outs.append(o)
    lst = base + '_coverage.txt'
    with open(lst, 'w') as f:
        for o in outs: f.write("file '%s'\n" % os.path.abspath(o))
    subprocess.run(['ffmpeg', '-y', '-loglevel', 'error', '-f', 'concat', '-safe', '0', '-i', lst, '-c', 'copy', A.out], check=True)
    print('coverage auto -> %s  cuts at %.2f / %.2f s of %.2f' % (A.out, c1, c2, dur))

def gauss(h, w, c, sx, sy):
    y, x = np.mgrid[0:h, 0:w].astype(np.float32)
    return np.exp(-(((x-c[0])/sx)**2+((y-c[1])/sy)**2)/2)
# ---------------- main ----------------
def gemini_tts(text, out_wav, voice='Kore', style=None, model='gemini-3.8-flash-tts'):
    """Free-tier Gemini TTS -> WAV. Key from GEMINI_API_KEY or gemini_key.txt next to this script. Never printed."""
    key = os.environ.get('GEMINI_API_KEY', '').strip()
    if not key:
        for p in (os.path.join(os.path.dirname(os.path.abspath(__file__)), 'gemini_key.txt'),
                  os.path.expanduser('~/.config/kemet/gemini_key.txt')):
            if os.path.exists(p):
                key = open(p).read().strip(); break
    if not key:
        raise SystemExit('TTS needs a free Gemini API key: set GEMINI_API_KEY, or put the key in gemini_key.txt next to animate25d.py')
    item = {'type': 'text', 'text': text}
    if style: item['annotations'] = [{'type': 'speech_metadata', 'style': style}]
    body = {'model': model, 'input': [{'type': 'user_input', 'content': [item]}],
            'response_format': {'type': 'audio'}, 'generation_config': {'speech_config': [{'voice': voice}]}}
    req = urllib.request.Request('https://generativelanguage.googleapis.com/v1beta/interactions',
                                 data=json.dumps(body).encode(),
                                 headers={'x-goog-api-key': key, 'Content-Type': 'application/json'})
    try:
        with urllib.request.urlopen(req, timeout=300) as r:
            j = json.loads(r.read().decode())
    except urllib.error.HTTPError as e:
        raise SystemExit('TTS request failed: HTTP %s %s' % (e.code, e.read().decode()[:300]))
    data = None
    for step in j.get('steps', []):
        if step.get('type') == 'model_output':
            for c in step.get('content', []):
                if c.get('type') == 'audio': data = c.get('data')
    if not data:
        raise SystemExit('TTS returned no audio: ' + json.dumps(j)[:300])
    open(out_wav, 'wb').write(base64.b64decode(data))
    return out_wav

def _face_ctx(S, C, s, mode, ow, oh, sw, sh, faceless=False):
    """v33: every array one subject's face pipeline needs, built once, in that subject's own ROI."""
    mmode = mode                              # v42: the mouth mechanism and the eye treatment are two questions now
    emode = 'ellipse' if mode in ('ellipse', 'jaw') else 'beak'
    eyes = C.get('eyes') or []
    rx = C.get('roi') or (0, 0, ow, oh)
    x0, y0, x1, y1 = [int(v*s) for v in rx]; x1 = min(x1, sw); y1 = min(y1, sh); rh, rw = y1-y0, x1-x0
    yy, xx = np.mgrid[0:rh, 0:rw].astype(np.float32)
    # beak jaw, or a mammal's jaw (v42: same hinge/polyline machinery, the band hangs below the lip line)
    if mmode in ('beak', 'jaw') and not faceless:
        hinge = (C['hinge'][0]*s-x0, C['hinge'][1]*s-y0)
        poly = np.array([(p[0]*s-x0, p[1]*s-y0) for p in C['mouth']], np.float32)
        d_ = np.gradient(poly, axis=0); d_ /= np.linalg.norm(d_, axis=1, keepdims=True)
        nrm = np.stack([d_[:,1], -d_[:,0]], 1)
        side = float(C.get('jaw_side', 1.0))     # v42: +1 is the beak's inside-the-mandible band, -1 flips it to the chin side
        inner = poly + nrm*C['jaw_depth']*s*side
        band = np.zeros((rh, rw), np.uint8)
        cv2.fillPoly(band, [np.concatenate([poly, inner[::-1]]).astype(np.int32)], 255)
        jawf = cv2.GaussianBlur(band, (0,0), 2.0).astype(np.float32)/255
        tt = np.clip((xx-hinge[0])/(poly[-1][0]-hinge[0]+1), 0, 1)[..., None]
        if mmode == 'jaw':
            # v42: the drop is largest at the middle of the mouth and zero at the corners, so the lip line parts like a jaw
            # instead of sliding down whole and tearing at the corners
            _cx = float(poly[:, 0].mean()); _hw = max(1.0, float(poly[:, 0].max()-poly[:, 0].min())*0.5)
            jaww = np.clip(1.0-((xx-_cx)/_hw)**2, 0, 1).astype(np.float32)
            jaww = cv2.GaussianBlur(jaww, (0, 0), max(1.0, 6*s))
            # v42: a mammal's mouth is not a blue-black void - take the colour from what is actually just inside the lip
            smask = np.zeros((rh, rw), np.uint8)
            cv2.fillPoly(smask, [np.concatenate([poly, (poly + nrm*C['jaw_depth']*s*side*0.60)[::-1]]).astype(np.int32)], 255)
            px_ = S[y0:y1, x0:x1][smask > 0]
            # the inside of a mouth is the darkest thing at the lip, not the median of it: a lion's chin fur is near-white
            base = (np.percentile(px_, 15, axis=0).astype(np.float32) if len(px_) else np.array([40., 36., 42.], np.float32))
            base = np.clip(base*0.40, 0, 255)
            deep_col = base*(1-tt) + np.clip(base*1.35, 0, 255)*tt
            rim_col = np.clip(base*1.15 + np.array([6., 8., 18.], np.float32), 0, 255)   # a touch warmer (BGR: more red)
        else:
            deep_col = np.array([4, 4, 12], np.float32)*(1-tt)+np.array([10, 10, 28], np.float32)*tt
            rim_col = np.array([22, 26, 62], np.float32)
    if mmode == 'ellipse' and not faceless:
        mcx, mcy = C['mouth_c'][0]*s-x0, C['mouth_c'][1]*s-y0; mw = C['mouth_w']*s
        band = S[y0:y1, x0:x1][max(0, int(mcy-mw*0.18)):int(mcy+mw*0.18), max(0, int(mcx-mw*0.7)):int(mcx+mw*0.7)]
        lip_col = band.reshape(-1, 3).mean(0) if band.size else np.array([90, 90, 120], np.float32)  # BGR hue of the real lips
        teeth_w = float(np.clip((float(lip_col.mean())-105)/50.0, 0, 1))   # bright band = the still already smiles with teeth showing
        below = np.clip((yy-mcy)/(mw*0.38), 0, 1).astype(np.float32); above = np.clip((mcy-yy)/(mw*0.30), 0, 1).astype(np.float32)
        wdn = gauss(rh, rw, (mcx, mcy+mw*0.15), mw*0.85, mw*0.55)*below
        wup = gauss(rh, rw, (mcx, mcy-mw*0.05), mw*0.75, mw*0.30)*above
        corn = gauss(rh, rw, (mcx+mw*0.95, mcy), mw*0.45, mw*0.35) - gauss(rh, rw, (mcx-mw*0.95, mcy), mw*0.45, mw*0.35)
        cheekG = gauss(rh, rw, (mcx-mw*1.25, mcy-mw*0.25), mw*0.55, mw*0.55) + gauss(rh, rw, (mcx+mw*1.25, mcy-mw*0.25), mw*0.55, mw*0.55)
    # eyes: precompute closed-lid plate by inpainting (texture base; recolored per frame from the band above the eye)
    emask = np.zeros((rh, rw), np.uint8)
    for (ex, ey, ax, ay) in eyes:
        cv2.ellipse(emask, (int(ex*s-x0), int(ey*s-y0)), (int(ax*s*1.18), int(ay*s*1.25)), 0, 0, 360, 255, -1)
    lidband = []; lidsrc = []; lidcol_flat = []    # per-eye skin band mask, gold-free slide source, flat lid colour
    for (ex, ey, ax, ay) in (eyes if emode == 'ellipse' else []):
        ecx, ecy, ax_, ay_ = ex*s-x0, ey*s-y0, ax*s, ay*s
        rr = np.sqrt(((xx-ecx)/(ax_*1.0))**2+((yy-ecy)/(ay_*1.0))**2)
        ring = (rr > 1.35) & (rr < 2.6) & (yy > ecy-ay_*2.0)
        px = S[y0:y1, x0:x1][ring] if ring.any() else np.zeros((1, 3), np.uint8)
        med = np.median(px, axis=0).astype(np.float32) if len(px) else np.array([110., 120., 150.], np.float32)
        lidcol_flat.append((med*0.94).astype(np.float32))
    if eyes:
        closed = cv2.inpaint(S[y0:y1, x0:x1], emask, 9, cv2.INPAINT_TELEA).astype(np.float32)
        closed = cv2.GaussianBlur(closed, (0,0), 1.5)*np.array(C.get('lid_tint', [1.0, 0.82, 0.66] if emode == 'beak' else [0.93, 0.95, 1.0]), np.float32)*(0.72 if emode == 'beak' else 1.0)
        for (ex, ey, ax, ay) in eyes:
            ecx, ecy, ax_, ay_ = ex*s-x0, ey*s-y0, ax*s, ay*s
            band = (((np.abs(xx-ecx) < ax_*0.9) & (yy > ecy-ay_*2.1) & (yy < ecy-ay_*1.4)) |
                    ((np.abs(xx-ecx) < ax_*1.2) & (yy > ecy+ay_*1.3) & (yy < ecy+ay_*2.2))).astype(np.float32)
            lidband.append(band/max(1.0, band.sum()))
            if emode == 'ellipse':                                    # lid skin only: no brow, no hairline
                ry0 = max(0, int(ecy-ay_*1.45)); ry1 = min(rh, int(ecy-ay_*0.05))
            else:
                ry0 = max(0, int(ecy-ay_*2.8)); ry1 = min(rh, int(ecy+ay_*0.3))
            rx0 = max(0, int(ecx-ax_*1.6)); rx1 = min(rw, int(ecx+ax_*1.6))
            patch = S[y0+ry0:y0+ry1, x0+rx0:x0+rx1].copy()
            if patch.size:
                b_, g_, r_ = patch[:,:,0].astype(np.int16), patch[:,:,1].astype(np.int16), patch[:,:,2].astype(np.int16)
                gold = ((r_ > 1.42*b_+16) & (r_ > 90) & (g_ > 0.62*r_)).astype(np.uint8)   # yellow/metal trim, not skin
                if emode == 'ellipse':                                      # human only: hair/brow must not slide over the eye
                    lum_ = (patch.astype(np.float32)*np.array([0.114, 0.587, 0.299], np.float32)).sum(2)
                    dark = (lum_ < 0.62*np.median(lum_)).astype(np.uint8)
                    if dark.any():
                        ok = (gold == 0) & (lum_ > 0.9*np.median(lum_))
                        sk = np.median(patch[ok], axis=0) if ok.any() else np.median(patch.reshape(-1,3), axis=0)   # fix: axis=0 on (h,w,3) returns (w,3) and crashes when every pixel reads gold/dark
                        patch[dark == 1] = sk.astype(np.uint8)
                if gold.any():
                    # de-gold instead of inpaint: keep the trim's own texture, repaint it in the face's skin hue and shade it down
                    soft = cv2.GaussianBlur(gold.astype(np.float32), (0,0), 2.5)[..., None]
                    skin = np.median(patch[gold == 0], axis=0) if (gold == 0).any() else np.array([110., 100., 90.])
                    tint = skin/max(float(skin.mean()), 1.0)
                    lum = (patch.astype(np.float32)*np.array([0.114, 0.587, 0.299], np.float32)).sum(2)[..., None]
                    synth = tint[None, None, :]*lum*0.80
                    patch = (patch.astype(np.float32)*(1-soft) + synth*soft)
            src = S[y0:y1, x0:x1].astype(np.float32).copy()
            if patch.size and patch.shape[:2] == (ry1-ry0, rx1-rx0):
                src[ry0:ry1, rx0:rx1] = patch.astype(np.float32)
            lidsrc.append(src)
    if C.get('brow'):
        browG = gauss(rh, rw, (C['brow'][0]*s-x0, C['brow'][1]*s-y0), 38*s, 11*s)
    _L = locals()
    return dict(C=C, mode=mode, s=s, x0=x0, y0=y0, x1=x1, y1=y1, rh=rh, rw=rw, yy=yy, xx=xx, eyes=eyes,
                browG=_L.get('browG'), lidband=lidband, lidsrc=lidsrc, lidcol_flat=lidcol_flat,
                hinge=_L.get('hinge'), jawf=_L.get('jawf'), deep_col=_L.get('deep_col'), rim_col=_L.get('rim_col'), jaww=_L.get('jaww'),
                mcx=_L.get('mcx'), mcy=_L.get('mcy'), mw=_L.get('mw'), lip_col=_L.get('lip_col'),
                teeth_w=_L.get('teeth_w', 0.0), wdn=_L.get('wdn'), wup=_L.get('wup'),
                corn=_L.get('corn'), cheekG=_L.get('cheekG'))

def _face_patch(S, ctx, o, bl, br, gz_xy, wd_i, mv=None, slow=0.5):
    """v33: one subject's whole per-frame treatment (brow, gaze, blink, mouth) on its own ROI."""
    C = ctx['C']; mode = ctx['mode']; s = ctx['s']
    mmode = mode; emode = 'ellipse' if mode in ('ellipse', 'jaw') else 'beak'   # v42: mouth vs eye treatment
    x0, y0, x1, y1 = ctx['x0'], ctx['y0'], ctx['x1'], ctx['y1']; rh, rw = ctx['rh'], ctx['rw']
    yy, xx = ctx['yy'], ctx['xx']; eyes = ctx['eyes']; browG = ctx['browG']
    lidband, lidsrc, lidcol_flat = ctx['lidband'], ctx['lidsrc'], ctx['lidcol_flat']
    hinge, jawf = ctx['hinge'], ctx['jawf']; deep_col, rim_col = ctx['deep_col'], ctx['rim_col']; jaww = ctx.get('jaww')
    mcx, mcy, mw = ctx['mcx'], ctx['mcy'], ctx['mw']; lip_col = ctx['lip_col']; teeth_w = ctx['teeth_w']
    wdn, wup, corn, cheekG = ctx['wdn'], ctx['wup'], ctx['corn'], ctx['cheekG']
    gz = [gz_xy]; wide = [wd_i]; i = 0          # the body indexes these per frame; one subject, one value
    roi = S[y0:y1, x0:x1].copy()
    _bl_slow = 0.15*(1.0-float(slow))                 # v41: lids settle when he is quiet, open when he pushes
    bl = min(0.45, bl + _bl_slow)
    _br_slow = 2.6*(float(slow)-0.5)                  # the ridge above the eye rises with the line and settles back
    if abs(_br_slow) > 0.02 and C.get('brow'):
        roi = cv2.remap(roi, xx, (yy + browG*(br*5.0 - _br_slow)*s).astype(np.float32), cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
    elif br > 0.02 and C.get('brow'):
        roi = cv2.remap(roi, xx, (yy+browG*br*5.0*s).astype(np.float32), cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
    roif = roi.astype(np.float32)
    if C.get('gaze') and eyes:                       # eye gaze: shift iris content inside each eye ellipse
        gsc = float(C.get('gaze_scale', 1.0 if emode == 'ellipse' else 0.45))   # v36: a big beak eye needs less travel
        gdx = np.zeros((rh, rw), np.float32); gdy = np.zeros((rh, rw), np.float32)
        for (ex, ey, ax, ay) in eyes:
            wgt = gauss(rh, rw, (ex*s-x0, ey*s-y0), ax*s*0.55, ay*s*0.9)
            gdx += wgt*gz[i][0]*ax*s*0.28*gsc; gdy += wgt*gz[i][1]*ay*s*0.22*gsc
        _gm = (np.abs(gdx) > 0.02) | (np.abs(gdy) > 0.02)      # v36: resample the eye area only, not the whole face
        if _gm.any():
            _ys, _xs = np.nonzero(_gm)
            _ya, _yb = max(0, _ys.min()-2), min(rh, _ys.max()+3)
            _xa, _xb = max(0, _xs.min()-2), min(rw, _xs.max()+3)
            roif[_ya:_yb, _xa:_xb] = cv2.remap(roif[_ya:_yb, _xa:_xb], ((xx-gdx)[_ya:_yb, _xa:_xb]-_xa).astype(np.float32),
                                               ((yy-gdy)[_ya:_yb, _xa:_xb]-_ya).astype(np.float32),
                                               cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
    if bl > 0.05:
        for k, (ex, ey, ax, ay) in enumerate(eyes):
            ecx, ecy, ax, ay = ex*s-x0, ey*s-y0, ax*s, ay*s
            lidcol = (roif*lidband[k][..., None]).sum((0,1))          # real skin color around the eye (for crease/lines)
            arc = ay*0.30*bl*np.clip(1-((xx-ecx)/(ax*1.15))**2, 0, 1)  # lid edge follows the eye curve, sagging at center
            topE = ecy-ay*1.15
            edge = topE + bl*ay*2.2 + arc                              # per-column lid edge position
            covered = (((xx-ecx)/(ax*1.15))**2 + ((yy-ecy)/(ay*1.2))**2 < 1) & (yy < edge)
            bandH = ay*0.9                                             # slide the real textured skin above the eye down over it
            frac = np.clip((yy-topE)/np.maximum(edge-topE, 1.0), 0, 1)
            sy_ = np.where(covered, topE-bandH*(1-frac), yy).astype(np.float32)
            if emode == 'ellipse' and lidcol_flat:                      # flat lid skin + a little real texture, never a brow/hair patch
                flat = np.broadcast_to(lidcol_flat[k], (rh, rw, 3)).astype(np.float32)
                tex = cv2.GaussianBlur(lidsrc[k], (0, 0), 1.6)
                pulled = flat*0.45 + tex*0.55
            else:
                pulled = cv2.remap(lidsrc[k], xx, sy_, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
            shade = (0.97-0.16*frac)[..., None]                        # lid darkens a touch toward its edge
            m = cv2.GaussianBlur(covered.astype(np.float32), (0,0), max(2.0, min(5.0, ay*0.35)))[..., None]   # soft lid edge
            roif = roif*(1-m) + pulled*shade*m
            if bl > 0.3:                                               # lower lid rises slightly, pulling skin from below
                botE = ecy+ay*1.05; lfrac = 0.28*bl
                below = (((xx-ecx)/(ax*1.15))**2+((yy-ecy)/(ay*1.2))**2 < 1) & (yy > botE-lfrac*ay) & (yy < botE)
                syl = np.where(below, yy+ay*0.9*(1-np.clip((yy-(botE-lfrac*ay))/(lfrac*ay+1e-3), 0, 1)), yy).astype(np.float32)
                pulledl = cv2.remap(roif, xx, syl, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
                ml = cv2.GaussianBlur(below.astype(np.float32), (0,0), 1.4)[..., None]
                roif = roif*(1-ml) + pulledl*0.95*ml
            if bl > 0.55:                                              # crease along the moving lid edge
                cr = np.clip(1-np.abs(yy-edge)/(2.0*s), 0, 1)**2*covered*(bl-0.55)/0.45
                cr = cv2.GaussianBlur(cr.astype(np.float32), (0,0), 1.0)[..., None]*0.6
                roif = roif*(1-cr) + lidcol*0.35*cr
            if bl > 0.75:                                              # lid-meeting line across a fully closed eye
                meet = ecy+ay*0.30 + ay*0.18*np.clip(1-((xx-ecx)/(ax*1.0))**2, 0, 1)
                ln = np.clip(1-np.abs(yy-meet)/(1.6*s), 0, 1)**2*(np.abs(xx-ecx) < ax*0.95)*(bl-0.75)/0.25
                ln = cv2.GaussianBlur(ln.astype(np.float32), (0,0), 1.2)[..., None]*0.75
                roif = roif*(1-ln) + lidcol*0.25*ln
    if o > 0.02 and mmode in ('beak', 'jaw'):
        _drop = float(C.get('jaw_drop', 0.0))*s*o
        if mmode == 'jaw' and _drop > 0.01 and jaww is not None:
            # v42: a front-on muzzle's chin drops straight down, most at the middle of the mouth and not at all at the corners
            _dy = (_drop*jaww).astype(np.float32)
            rj = cv2.remap(roif, xx, (yy-_dy), cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE)
            jm = cv2.remap(jawf, xx, (yy-_dy), cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
        else:
            M = cv2.getRotationMatrix2D(hinge, -C['max_angle']*o, 1.0)
            rj = cv2.warpAffine(roif, M, (rw, rh), flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE)
            jm = cv2.warpAffine(jawf, M, (rw, rh))
        gap = np.clip(jawf-jm, 0, 1)
        gb = cv2.GaussianBlur(gap, (0,0), 2.0)[..., None]*min(1, o*5)*0.92
        deep = np.clip(cv2.GaussianBlur(gap, (0,0), 5.0)[..., None]*1.6-0.25, 0, 1)   # darker core, lighter rim
        col = rim_col*(1-deep) + deep_col*deep
        roif = roif*(1-gb) + col*gb
        rm = jm[..., None]; roif = roif*(1-rm) + rj*rm
    elif o > 0.02 and mmode == 'ellipse':
        wd = wide[i]
        dy = (wdn*o*mw*0.50 - wup*o*mw*0.08 + cheekG*o*mw*0.06*(0.4+wd)).astype(np.float32)    # lips part; cheeks rise a touch
        dx2 = (corn*o*mw*0.14*(wd-0.4)).astype(np.float32)
        roif = cv2.remap(roif, (xx-dx2).astype(np.float32), (yy-dy).astype(np.float32), cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
        # mouth interior: hue taken from the real lips, darkened; no pasted white strip
        g = gauss(rh, rw, (mcx, mcy+o*mw*0.08), mw*0.50*(0.75+0.35*wd), max(mw*0.07, o*mw*0.24))
        gm = np.clip(g*min(1, o*4)*1.35, 0, 1)[..., None]*(1-0.6*teeth_w)   # keep the still's own teeth visible
        deepcol = lip_col*np.array([0.30, 0.25, 0.38], np.float32)                           # darker, slightly red (BGR)
        if teeth_w > 0: deepcol = deepcol*(1-0.72*teeth_w) + np.array([206, 212, 218], np.float32)*0.72*teeth_w
        grad = (0.70+0.30*np.clip((yy-(mcy-o*mw*0.10))/(o*mw*0.5+1e-3), 0, 1))[..., None]
        roif = roif*(1-gm) + deepcol*grad*gm
        if o > 0.4 and wd > 0.35:                                                            # small soft bright patch under the upper lip, not a full-width line
            tgx = gauss(rh, rw, (mcx, mcy+o*mw*0.02), mw*0.30, max(mw*0.04, o*mw*0.05))
            tw_ = np.clip(tgx*min(1, o*3), 0, 1)[..., None]*0.38
            roif = roif*(1-tw_) + np.array([225, 228, 235], np.float32)*tw_
    if mv is not None:                       # v38: this subject breathes and nods inside its own patch
        dyh, dyb = mv
        wt = np.clip((yy - rh*0.55)/(max(1.0, rh*0.35)), 0, 1)     # 1 in the head, 0 in the body
        roif = cv2.remap(roif, xx, (yy - (dyb + (dyh-dyb)*wt)).astype(np.float32), cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
    return np.clip(roif, 0, 255).astype(np.uint8)


def verify_motion_depth_features(mp4, depth_map, thr=0.30, mratio_thr=1.03):
    """Diagnostic only (feature tracks). The gate is verify_station() below - the station's definition."""
    """v49: does the pixel motion follow the depth map, or is it just a flat zoom?
    Tracks features between the first and last frame, takes the radial component (the part a forward
    move produces), and correlates it with the depth under each feature. A flat zoom gives ~0; a real
    dolly gives a high positive number. Returns the correlation (None if it could not measure)."""
    cap = cv2.VideoCapture(mp4)
    n = int(cap.get(cv2.CAP_PROP_FRAME_COUNT)) or 1
    ok, f0 = cap.read()
    cap.set(cv2.CAP_PROP_POS_FRAMES, max(0, n - 1)); ok2, f1 = cap.read()
    cap.release()
    if not (ok and ok2):
        print('verify: could not read the clip back'); return None
    g0 = cv2.cvtColor(f0, cv2.COLOR_BGR2GRAY); g1 = cv2.cvtColor(f1, cv2.COLOR_BGR2GRAY)
    Hh, Ww = g0.shape
    p0 = cv2.goodFeaturesToTrack(g0, maxCorners=4000, qualityLevel=0.01, minDistance=10, blockSize=7)
    if p0 is None or len(p0) < 40:
        print('verify: too few features to measure'); return None
    crit = (cv2.TERM_CRITERIA_EPS | cv2.TERM_CRITERIA_COUNT, 40, 0.01)
    p1, st, _ = cv2.calcOpticalFlowPyrLK(g0, g1, p0, None, winSize=(31, 31), maxLevel=4, criteria=crit)
    p0b, st2, _ = cv2.calcOpticalFlowPyrLK(g1, g0, p1, None, winSize=(31, 31), maxLevel=4, criteria=crit)
    p0 = p0.reshape(-1, 2); p1 = p1.reshape(-1, 2)
    okp = st.reshape(-1).astype(bool) & st2.reshape(-1).astype(bool)
    okp &= np.linalg.norm(p0b.reshape(-1, 2) - p0, axis=1) < 1.0
    c = np.array([Ww / 2.0, Hh / 2.0]); v = p0 - c; r = np.linalg.norm(v, axis=1)
    u = v / np.maximum(r, 1e-6)[:, None]
    mag = 1.0 + ((p1 - p0) * u).sum(axis=1) / np.maximum(r, 1e-6)
    d = cv2.resize(np.asarray(depth_map, np.float32), (Ww, Hh), interpolation=cv2.INTER_LINEAR)
    dp = d[np.clip(p0[:, 1].astype(int), 0, Hh - 1), np.clip(p0[:, 0].astype(int), 0, Ww - 1)]
    sel = okp & (r > 100) & (np.abs(mag - 1.0) < 0.5)
    if int(sel.sum()) < 40:
        print('verify: too few usable tracks to measure'); return None
    mm = mag[sel]; dd = dp[sel]
    corr = float(np.corrcoef(mm, dd)[0, 1]) if (mm.std() > 1e-7 and dd.std() > 1e-7) else 0.0
    lo, hi = np.percentile(dd, [10, 90])
    near = dd >= hi; far = dd <= lo
    dr = ((p1 - p0) * u).sum(axis=1)[sel]
    # v49: ratios of MAGNIFICATION, not of |m-1|. Dividing by a nearly-zero far motion makes the number
    # explode on a shot that barely moves; the magnification ratio stays stable.
    m_near = float(np.median(mm[near])) if near.sum() >= 10 else float('nan')
    m_far = float(np.median(mm[far])) if far.sum() >= 10 else float('nan')
    mratio = m_near / m_far if (m_far == m_far and m_far) else float('nan')
    d_near = float(np.median(dr[near])) if near.sum() >= 10 else float('nan')
    d_far = float(np.median(dr[far])) if far.sum() >= 10 else float('nan')
    dratio = d_near / d_far if (d_far == d_far and abs(d_far) > 1e-6) else float('nan')
    print(f'verify: motion-depth correlation {corr:+.3f}   magnification near {m_near:.3f} / far {m_far:.3f} '
          f'= {mratio:.3f}x   radial near {d_near:+.1f}px / far {d_far:+.1f}px = {dratio:.2f}x   '
          f'({int(sel.sum())} tracks)')
    # v49: correlation alone is not enough. A frame-filling close-up keeps a small but consistent depth
    # gradient, so it correlates well while the move is still a zoom. The differential magnification is
    # what catches it: parallax needs the near decile to magnify at least 3% more than the far decile.
    # v49: the gate samples the first and the last frame on purpose - that is the whole move. A fixed
    # 25/50/75 grid would dilute the ratio (it is 1.00 at the start and grows), and would fail a good
    # dolly. What a non-linear or reversing move needs is a monotonicity check, which is what this is.
    mono = ''
    if n >= 8:
        _fr = [int(round(f * (n - 1))) for f in (0.0, 0.2, 0.4, 0.6, 0.8, 1.0)]
        cap = cv2.VideoCapture(mp4)
        series = []
        for j, fi in enumerate(_fr):
            cap.set(cv2.CAP_PROP_POS_FRAMES, fi); okj, fj = cap.read()
            if not okj:
                series = []; break
            gj = cv2.cvtColor(fj, cv2.COLOR_BGR2GRAY)
            pj, stj, _ = cv2.calcOpticalFlowPyrLK(g0, gj, p0.reshape(-1, 1, 2).astype(np.float32), None,
                                                 winSize=(31, 31), maxLevel=4,
                                                 criteria=(cv2.TERM_CRITERIA_EPS | cv2.TERM_CRITERIA_COUNT, 30, 0.01))
            pj = pj.reshape(-1, 2); okj2 = stj.reshape(-1).astype(bool) & okp
            mj = 1.0 + ((pj - p0) * u).sum(axis=1) / np.maximum(r, 1e-6)
            series.append(float(np.median(mj[okj2 & (r > 100)])) if int((okj2 & (r > 100)).sum()) > 30 else float('nan'))
        cap.release()
        if len(series) == 6 and all(v == v for v in series):
            _d = np.diff(series)
            rev = int(((_d < -0.002).sum()))
            mono = ('monotonic ' + ('out' if series[-1] >= series[0] else 'in') if rev == 0
                    else f'NOT monotonic ({rev} reversing step(s))')
            print('verify: magnification over the clip ' + ' '.join(f'{v:.3f}' for v in series) + f'  -> {mono}')
    flat = (corr < thr) or not (mratio == mratio and mratio >= mratio_thr) or mono.startswith('NOT')
    print(f'  gate: correlation >= {thr:.2f} and magnification ratio >= {mratio_thr:.3f}x -> '
          + ('PASS (real parallax)' if not flat else 'FLAT SHOT'))
    if flat:
        print('WARNING: FLAT SHOT - the pixels move like a plain zoom, not with the depth map. '
              'This plate has little depth separation (a frame-filling close-up, or a flat/night plate); '
              'use a plain push here, or a generative move if the shot needs real parallax.')
    return corr, mratio, (not flat)


def _gate_frame(clip, t, w=270, h=480):
    for tt in (t, max(0.0, t - 0.25), max(0.0, t - 0.6), 0.0):     # v51: a short clip can seek past its own end
        raw = subprocess.check_output(['ffmpeg', '-v', 'error', '-ss', '%.3f' % tt, '-i', clip,
                                       '-frames:v', '1', '-vf', 'scale=%d:%d' % (w, h),
                                       '-f', 'rawvideo', '-pix_fmt', 'gray', '-'])
        if len(raw) == w * h:
            return np.frombuffer(raw, np.uint8).reshape(h, w)
    raise RuntimeError('could not read a frame at %.2fs from %s' % (t, clip))


def _gate_depth(plate, shape):
    d = get_depth(plate, (shape[1], shape[0])) if not os.path.exists(os.path.splitext(plate)[0] + '.depth.npy') \
        else np.load(os.path.splitext(plate)[0] + '.depth.npy')
    d = np.nan_to_num(np.asarray(d, np.float32), nan=0.0)
    d = cv2.resize(d, (shape[1], shape[0]), interpolation=cv2.INTER_CUBIC)
    lo, hi = np.percentile(d, 1), np.percentile(d, 99)
    return np.clip((d - lo) / (hi - lo + 1e-6), 0, 1)


def verify_station(clip, plate, thr=0.30):
    """v50: the station's production gate, implemented literally (dolly_gate.py, 2026-12-16).
    Dense Farneback flow between the first frame and (duration - 0.08 s) at 270x480, one comparison of the
    total displacement; depth clipped at the 1st/99th percentile and scaled to 0..1; near = depth >= p75,
    far = depth <= p25; correlation is Pearson over EVERY PIXEL of flow magnitude against that depth.
    Correlation >= 0.30 is the gate; the near/far ratio is reported for information only."""
    try:
        dur = float(subprocess.check_output(['ffprobe', '-v', 'error', '-show_entries', 'format=duration',
                                             '-of', 'csv=p=0', clip]).decode().strip())
        f0 = _gate_frame(clip, 0.0)
        f1 = _gate_frame(clip, max(0.0, dur - 0.08))
    except Exception as exc:
        print('verify: STATION GATE ERROR %s' % exc)
        return None
    flow = cv2.calcOpticalFlowFarneback(f0, f1, None, 0.5, 3, 15, 3, 5, 1.2, 0)
    mag = np.sqrt((flow ** 2).sum(axis=2))
    dep = _gate_depth(plate, f0.shape)
    near = float(mag[dep >= np.percentile(dep, 75)].mean())
    far = float(mag[dep <= np.percentile(dep, 25)].mean())
    corr = float(np.corrcoef(mag.ravel(), dep.ravel())[0, 1])
    ok = corr >= thr
    print('verify: STATION GATE  corr(flow,depth) %+.3f  near/far %.2f  mean flow %.2f px  threshold %.2f  -> %s'
          % (corr, near / max(far, 1e-3), float(mag.mean()), thr, 'PASS' if ok else 'FAIL'))
    if not ok:
        print('WARNING: FLAT SHOT by the station gate - a flat zoom wearing a dolly\'s name. '
              'Use a normal push (no --dolly) or the generative model for this plate.')
    return corr, ok


def flat_control_corr(S, depth_map, zrec, dur, W, H, sw, sh, zwx, zwy, thr_frame=None):
    """v51: what the station gate would score on this plate with NO depth - the same camera path applied
    as a plain flat zoom. Cheap: two remaps and one Farneback call, about a second, no re-render.
    The gate needs the real move to beat this by a margin, because the absolute correlation is confounded:
    a zoom's flow grows with distance from the frame centre, and on these plates depth follows screen
    position, so a flat zoom scores high on its own."""
    if not zrec:
        return None
    nfr = max(zrec) + 1
    i1 = thr_frame if thr_frame is not None else min(nfr - 1, int(round(max(0.0, dur - 0.08) * FPS)))
    za, ca = zrec[0]
    zb, cb = zrec.get(i1, zrec[max(zrec)])
    g = cv2.cvtColor(S, cv2.COLOR_BGR2GRAY) if S.ndim == 3 else S
    gx, gy = np.meshgrid(np.arange(W, dtype=np.float32), np.arange(H, dtype=np.float32))

    def warp(z, camx):
        sxx = sw / 2.0 + camx + (gx - zwx) / z
        syy = sh / 2.0 + (gy - zwy) / z
        return cv2.remap(g, sxx, syy, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)

    a = cv2.resize(warp(za, ca), (270, 480), interpolation=cv2.INTER_AREA)
    b = cv2.resize(warp(zb, cb), (270, 480), interpolation=cv2.INTER_AREA)
    flow = cv2.calcOpticalFlowFarneback(a, b, None, 0.5, 3, 15, 3, 5, 1.2, 0)
    mag = np.sqrt((flow ** 2).sum(axis=2))
    d = np.nan_to_num(np.asarray(depth_map, np.float32), nan=0.0)
    d = cv2.resize(d, (270, 480), interpolation=cv2.INTER_CUBIC)
    lo, hi = np.percentile(d, 1), np.percentile(d, 99)
    dep = np.clip((d - lo) / (hi - lo + 1e-6), 0, 1)
    return float(np.corrcoef(mag.ravel(), dep.ravel())[0, 1])

def main():
    ap = argparse.ArgumentParser(); ap.add_argument('img'); ap.add_argument('wav', nargs='?'); ap.add_argument('out', nargs='?')
    ap.add_argument('--dur', type=float, default=None); ap.add_argument('--start', type=float, default=0)
    ap.add_argument('--stills', default=''); ap.add_argument('--seed', type=int, default=7)
    ap.add_argument('--cfg', default=None); ap.add_argument('--setup', action='store_true')
    ap.add_argument('--camera', default='drift', choices=['drift','push_in','pull_out','pan_left','pan_right']); ap.add_argument('--thoth', action='store_true', help='use built-in Thoth config')
    ap.add_argument('--steady', action='store_true', help='v48: tripod. No handheld shake, no idle drift, no breathing sway, no zoom wobble - only the camera move you asked for')
    ap.add_argument('--dolly', type=float, nargs='?', const=0.08, default=0.0, help='v48: depth-aware forward push, off by default. Near pixels magnify more than far ones (2*depth-1 weighting), so a real dolly gets real parallax instead of a flat zoom. Bare --dolly = 0.08 (the approved default). Hard limit 0.10: above that silhouettes bend, so the value is clamped and a warning printed')
    ap.add_argument('--clean', action='store_true', help='v48: no haze, glow, dust motes or vignette - the plate as it is, only the camera moves')
    ap.add_argument('--verify-min-corr', type=float, default=0.30, help='v50: station-gate correlation below this counts as a flat shot (default 0.30)')
    ap.add_argument('--verify-min-delta', type=float, default=0.15, help='v51: the dolly must beat the same plate\'s analytic flat control by this much correlation (default 0.15)')
    ap.add_argument('--verify-min-ratio', type=float, default=1.03, help='v49: nearest-decile magnification must exceed the farthest by this factor (default 1.03 = 3%%)')
    ap.add_argument('--verify', action='store_true', help='v51: after the render, run the DIFFERENTIAL gate: the station metric (dense Farneback flow vs the depth field, per-pixel Pearson) must reach 0.30 AND beat the same plate\'s analytic flat-zoom control by --verify-min-delta (default 0.15). Prints all three numbers, prints FLAT SHOT and exits 1 when it fails. Runs automatically whenever --dolly is used')
    ap.add_argument('--z', default='', help='explicit zoom range "a,b" (overrides the preset zoom, keeps pans); chain shots with end=start')
    ap.add_argument('--camx', default='', help='explicit horizontal pan range "a,b" in source pixels; chain shots with end=start')
    ap.add_argument('--t0', type=float, default=0.0, help='global time offset in seconds: periodic motions (nod, breath, haze) stay continuous across shots')
    ap.add_argument('--preview', action='store_true', help='half resolution and half fps draft (about 4x faster); check framing, then render full')
    ap.add_argument('--res', default=None, help='LOCAL PATCH 1: render at WxH instead of 1080x1920 (memory/speed on a small host)')
    ap.add_argument('--out-res', default=None, help='LOCAL PATCH 2: scale the encoded video to WxH in the same ffmpeg pass')
    ap.add_argument('--depth-only', action='store_true', help='LOCAL PATCH 3: compute and cache the depth map, then exit')
    ap.add_argument('--gate-dump', default=None, help='LOCAL PATCH 5a: write the station gate its inputs here and skip the in-process gate')
    ap.add_argument('--gate-only', default=None, help='LOCAL PATCH 5b: run the station gate on the inputs in this .npz and print GATEJSON')
    ap.add_argument('--sheet', type=int, default=0, help='also write OUT_sheet.png: N evenly spaced frames side by side')
    ap.add_argument('--tts', default=None, help='speak this text with free Gemini TTS and use it as the narration (no WAV needed)')
    ap.add_argument('--tts-file', default=None, help='same, text read from a UTF-8 file')
    ap.add_argument('--voice', default='Kore', help='Gemini TTS voice name (default Kore)')
    ap.add_argument('--tts-style', default=None, help='delivery style, e.g. "warm and calm" or "whispered urgently"')
    ap.add_argument('--tts-model', default='gemini-3.8-flash-tts', help='free-tier TTS model')
    ap.add_argument('--tts-out', default=None, help='keep the generated narration WAV at this path')
    ap.add_argument('--nod', type=float, default=None, help='head-nod amplitude as a fraction of frame height (default 0.006, cfg "nod")')
    ap.add_argument('--turn', type=float, default=None, help='head turn/yaw amplitude as a fraction of frame height (default 0, cfg "turn"); ~0.01-0.015 reads as a real turn')
    ap.add_argument('--body', type=float, default=None, help='body weight: the torso leans about a hip pivot and the shoulders lead one at a time on stressed syllables, each settling on its own spring (0 = off, 1 = normal, cfg "body")')
    ap.add_argument('--smoke', default='', help='incense plume: its origin in ORIGINAL image pixels, "x,y" (or cfg "smoke"); a warm plume rises from there, drifts with the camera at its own depth and stays behind the subject')
    ap.add_argument('--smoke-amount', type=float, default=None, help='plume brightness, 0.4-1.6 (default 1.0)')
    ap.add_argument('--cfg2', default=None, help='second subject in the same plate: "auto" measures the other face itself (v32), or a json with mouth_c and mouth_w in ORIGINAL image pixels. Its mouth opens on the same narration (or on --wav2), through a local warp of its own, so one plate can hold two characters')
    ap.add_argument('--wav2', default=None, help='narration for the second subject; omit to reuse the main line, delayed by --wav2-delay')
    ap.add_argument('--wav2-delay', type=float, default=0.6, help='seconds the second subject lags the main line when no --wav2 is given')
    ap.add_argument('--dialog', default='', help='turn-taking with --cfg2: the second subject owns the line inside these windows, "a,b" or "a,b;c,d" in seconds from the shot start, and the first subject is shut for exactly those frames')
    ap.add_argument('--bird', type=float, default=None, help='one bird crosses the background once per shot, at its own depth (cfg "bird": true, or a dict with y / t0 / span / size). Switches itself off when the sky behind it is too dark for a silhouette to read')
    ap.add_argument('--light', default=None, help='directional light "dir,amp" in degrees and 0-0.3 (or cfg "light": {"dir": -30, "amp": 0.14, "warm": 1.0}): a warm fall-off from one side of the frame, cool in the shadow. 0 = from the left, -90 = from the top')
    ap.add_argument('--flicker', type=float, default=None, help='firelight flicker 0-1 (cfg "flicker"): a warm, uneven light on the shot, the way a brazier or an oil lamp moves. Reads in motion, invisible in a still')
    ap.add_argument('--dof', type=float, default=None, help='lens depth of field: background blur in output pixels at 1080 wide (0 = off; 5-9 reads like a real lens). The in-focus face stays sharp (default cfg "dof", else 0)')
    ap.add_argument('--coverage', default='', choices=['', 'auto', 'wide', 'medium', 'close'], help='framing preset for coverage from one plate: wide (z 1.04-1.08), medium (z 1.30-1.36, shifted), close (z 1.58-1.68, shifted onto the face, shallower dof, less body sway). Chain the three with --t0 for cuts that hold')
    ap.add_argument('--zoom-at', default='', help='zoom centre as fractions "x,y" of the frame (default 0.5,0.5 = centre). "close" coverage puts it on the face automatically')
    ap.add_argument('--dof-focus', type=float, default=None, help='depth of the focus plane, 0 far .. 1 near (default: the mean depth of the middle of the frame, i.e. the subject)' )
    A, extra = ap.parse_known_args()
    if A.dolly > 0.10:      # v48: measured limit - past 0.10 the depth warp bends silhouettes
        print(f'dolly {A.dolly} is above the safe limit 0.10 (silhouettes bend past it) - clamped to 0.10')
        A.dolly = 0.10
    if extra:
        if A.wav is None and len(extra) == 1: A.wav = extra[0]
        elif A.out is None and len(extra) == 1: A.out = extra[0]
        else: raise SystemExit('unrecognized arguments: ' + ' '.join(extra))
    global W, H, FPS
    if A.preview: W, H, FPS = W//2, H//2, FPS//2
    if getattr(A, 'res', None):                    # LOCAL PATCH 1: explicit render size
        _rw, _rh = [int(v) for v in A.res.lower().split('x')]
        W, H = _rw, _rh
    if getattr(A, 'depth_only', False):            # LOCAL PATCH 3: warm the depth cache in its own process
        get_depth(A.img, (H, W)); return
    if getattr(A, 'gate_only', None):              # LOCAL PATCH 5b: run the station gate on a finished clip, alone
        _d = np.load(A.gate_only, allow_pickle=False)
        _st = verify_station(str(_d['out']), str(_d['img']), A.verify_min_corr)
        if _st is None:
            print('GATEJSON ' + json.dumps({'ok': False, 'error': 'the gate could not measure this clip'}))
            sys.exit(2)
        _zrec = {int(k): (float(v[0]), float(v[1])) for k, v in zip(_d['zrec_keys'], _d['zrec_vals'])}
        _cf = flat_control_corr(_d['S'], _d['depth_raw'], _zrec,
                                float(_d['dur']), int(_d['W']), int(_d['H']),
                                int(_d['sw']), int(_d['sh']), float(_d['zwx']), float(_d['zwy']))
        _delta = (_st[0] - _cf) if _cf is not None else None
        _ok = bool(_st[1]) and (_delta is None or _delta >= A.verify_min_delta)
        print('GATEJSON ' + json.dumps({
            'ok': _ok,
            'corr': round(float(_st[0]), 4),
            'flat_control': None if _cf is None else round(float(_cf), 4),
            'delta': None if _delta is None else round(float(_delta), 4),
            'min_corr': A.verify_min_corr,
            'min_delta': A.verify_min_delta,
        }))
        sys.exit(0 if _ok else 1)
    if A.tts or A.tts_file:
        if A.out is None and A.wav: A.out = A.wav; A.wav = None
        if A.out is None: raise SystemExit('give an output mp4 path')
        text = A.tts if A.tts else open(A.tts_file, encoding='utf-8').read()
        wav = A.tts_out or os.path.splitext(A.out)[0] + '.wav'
        print('tts', A.tts_model, A.voice, '->', wav)
        A.wav = gemini_tts(text.strip(), wav, A.voice, A.tts_style, A.tts_model)
    base_cfg = os.path.splitext(A.img)[0]+'.cfg.json'
    if A.setup:
        c = auto_config(A.img); json.dump(c, open(base_cfg, 'w'), indent=1, default=float)
        write_grid(A.img, os.path.splitext(A.img)[0]+'.grid.png'); cv2.imread  # depth cached lazily at render
        print('wrote', base_cfg, 'and grid.png; edit coordinates if the auto guess is off'); return
    if A.thoth: C = dict(THOTH)
    else:
        p = A.cfg or (base_cfg if os.path.exists(base_cfg) else None)
        C = json.load(open(p)) if p else auto_config(A.img)
    img = cv2.imread(A.img); oh, ow = img.shape[:2]
    s = H/oh; S = cv2.resize(img, (int(ow*s), H), interpolation=cv2.INTER_LANCZOS4)
    S = cv2.addWeighted(S, 1.25, cv2.GaussianBlur(S, (0,0), 2), -0.25, 0)
    sh, sw = S.shape[:2]; sc = lambda p: (p[0]*s, p[1]*s)
    _vis = (W/1.07)/s                                  # v28: source pixels across the frame at the widest zoom
    if _vis < 0.45*ow:
        print('note: a %dx%d frame shows about %d of this plate\'s %d px of width (%.0f%%); portrait plates frame best, or use --zoom-at to choose the centre' % (W, H, int(_vis), ow, 100*_vis/ow))
    elif _vis > 1.02*ow:
        print('note: this plate is narrower than the frame (%d px of %d visible): the sides are filled by repeating the edge pixels, so use a wider plate' % (int(_vis), ow))
    # v19: coverage presets - wide / medium / close framings of the same plate that cut together
    def _face_frac():                               # cfg coordinates are in ORIGINAL image pixels, not the resized plate
        if C.get('roi'):                            # the roi brackets the head: its centre keeps the whole head in frame
            r = C['roi']; return ((r[0]+r[2])*0.5/max(ow,1), (r[1]+r[3])*0.5/max(oh,1))
        pts = []
        if C.get('eyes'): pts += [(e[0], e[1]) for e in C['eyes']]
        if C.get('mouth'): pts += [tuple(m) for m in C['mouth']]
        if not pts: return (0.5, 0.40)
        return (sum(p[0] for p in pts)/len(pts)/max(ow,1), sum(p[1] for p in pts)/len(pts)/max(oh,1))
    _COV = {'wide':   ('1.04,1.08', '0,0',       0.00, 0.85, 1.00,  0.00),
            'medium': ('1.20,1.26', '16,22',     0.50, 1.00, 0.95, -0.02),
            'close':  ('1.42,1.50', '-12,-16',   1.00, 1.25, 0.85, -0.07)}   # last number: headroom shift, fraction of frame height
    dofk = movek = 1.0
    if A.coverage in _COV:
        zs, cs, pull, dofk, movek, vsh = _COV[A.coverage]
        if not A.z: A.z = zs
        if not A.camx: A.camx = cs
        if not A.zoom_at and pull > 0:            # keep the face in frame: move the zoom centre so the face lands near the frame centre
            fx, fy = _face_frac()
            try: zc_ = sum(float(v) for v in A.z.split(',') if v)/len([v for v in A.z.split(',') if v])
            except Exception: zc_ = 1.2
            try:
                cms = [float(v) for v in A.camx.split(',') if v]; cmx = sum(cms)/len(cms)
            except Exception: cmx = 0.0
            tx = sw*0.5 + pull*(fx*sw - sw*0.5)    # source point we want near the frame centre
            ty = sh*0.5 + pull*(fy*sh - sh*0.5) + vsh*sh    # a little headroom so the crown is not cut
            zwx = W*0.5 - zc_*(tx - sw*0.5 - cmx)
            zwy = H*0.5 - zc_*(ty - sh*0.5)
            A.zoom_at = f'{zwx/W:.3f},{zwy/H:.3f}'
    zwx, zwy = W*0.5, H*0.5          # output point that lands at the frame centre = the zoom centre (default: centre)
    if A.zoom_at:
        try:
            zx_, zy_ = [float(v) for v in A.zoom_at.split(',')[:2]]
            zwx, zwy = zx_*W, zy_*H
        except Exception:
            print('bad --zoom-at, using the frame centre')
    if A.coverage or A.zoom_at: print(f'zoom centre {zwx/W:.2f},{zwy/H:.2f}  z {A.z or "preset"}  camx {A.camx or "preset"}  dofx{dofk}  movex{movek}')
    aud, sr = load_audio(A.wav, A.start, A.dur); dur = A.dur or len(aud)/sr; nfr = int(dur*FPS)
    op, brow, wide = analyse(aud, sr, nfr); blink = blinks(nfr, np.random.default_rng(A.seed), FPS, op)
    if A.coverage == 'auto':
        auto_coverage(A, aud, sr, op); return
    # v41: a slow "attention" curve. One to two seconds of the line's own loudness, normalised over the shot, so the
    # face can settle when he is quiet and come alert when he pushes - an expression that changes across seconds
    # instead of a mask that is identical in the first frame and the last.
    _w = max(3, int(1.6*FPS)); _k = np.ones(_w)/_w
    slow = np.convolve(np.asarray(op, np.float32), _k, mode='same')
    _lo, _hi = float(np.percentile(slow, 8)), float(np.percentile(slow, 96))
    slow = np.clip((slow-_lo)/max(1e-3, _hi-_lo), 0, 1).astype(np.float32)
    grng = np.random.default_rng(A.seed+11); gz = np.zeros((nfr, 2)); cur = np.zeros(2); tgt = np.zeros(2); nxt = 0
    quiet = 1-np.clip(op*2.2, 0, 1)          # 1 in a pause, 0 mid-word: eyes move in the gaps, hold while speaking
    pf = 0; last_sac = -999
    for i in range(nfr):
        pf = pf+1 if quiet[i] > 0.55 else 0
        paused = quiet[i] > 0.55
        sac = (pf == 6 and i-last_sac > 60)   # a real saccade once the pause has lasted ~200 ms
        if sac: last_sac = i
        if i >= nxt or sac:
            amp = 1.0 if paused else 0.40
            tgt = grng.uniform(-1, 1, 2)*[amp, amp*0.5]
            nxt = i + (int(grng.uniform(60, 140)) if paused else int(grng.uniform(90, 200)))
        cur += (tgt-cur)*(0.28 if paused else 0.08); gz[i] = cur
    faceless = C.get('faceless', False); mode = C.get('mode', 'beak')
    if faceless: op[:] = 0; brow[:] = 0; blink[:] = 0
    CTX = _face_ctx(S, C, s, mode, ow, oh, sw, sh, faceless)
    x0, y0, x1, y1 = CTX['x0'], CTX['y0'], CTX['x1'], CTX['y1']; rh, rw = CTX['rh'], CTX['rw']
    yy, xx = CTX['yy'], CTX['xx']; eyes = CTX['eyes']; browG = CTX['browG']
    # depth model -> parallax field and foreground matte
    depth_raw = get_depth(A.img, (sw, sh)); depth = cv2.GaussianBlur(depth_raw, (0,0), 2.0)
    disp = cv2.GaussianBlur(depth_raw, (0,0), 14.0)   # smooth field for displacement: no tearing
    fg = np.clip((depth-0.30)/0.2, 0, 1); fg = cv2.GaussianBlur(fg, (0,0), 3)
    if A.dolly:                                        # v49: gate before the render - a flat depth map cannot give parallax
        _spread = float(np.percentile(depth, 90) - np.percentile(depth, 10))
        if _spread < 0.15:
            print(f'warning: the depth map is nearly flat here (10-90% spread {_spread:.2f}) - the dolly will read as a plain zoom')
        else:
            print(f'depth spread {_spread:.2f} (10-90%), dolly {A.dolly}')
    dofv = float(A.dof if A.dof is not None else C.get('dof', 0.0))*dofk
    if dofv > 0:                                       # v18: lens depth of field, baked once into the plate (no per-frame cost)
        dh = np.nan_to_num(depth, nan=0.0)
        sh_, sw_ = S.shape[:2]
        if A.dof_focus is None:                        # focus on the subject itself: mean depth of the middle of the frame
            focus = float(dh[int(sh_*0.20):int(sh_*0.45), int(sw_*0.35):int(sw_*0.65)].mean())
        else:
            focus = float(A.dof_focus)
        spread = max(0.12, float(np.percentile(dh, 75) - np.percentile(dh, 25)))   # per-still depth scale
        wb = np.clip(np.abs(dh - focus)/spread, 0, 1)**1.2
        wb = cv2.GaussianBlur(wb, (0, 0), 10*s)        # soft transition, no banding ring at the focus plane
        q = max(2, int(round(4.0*s)))                  # blur at 1/q res: it is low frequency anyway
        small = cv2.resize(S, (max(1, sw_//q), max(1, sh_//q)), interpolation=cv2.INTER_AREA)
        small = cv2.GaussianBlur(small, (0, 0), max(0.6, dofv*W/1080.0/q))
        soft = cv2.resize(small, (sw_, sh_), interpolation=cv2.INTER_CUBIC)
        S = np.clip(S.astype(np.float32)*(1-wb[..., None]) + soft.astype(np.float32)*wb[..., None], 0, 255).astype(np.uint8)
    aura_src = cv2.GaussianBlur(fg, (0,0), 28)*(1-fg)
    gx, gy = np.meshgrid(np.arange(W, dtype=np.float32), np.arange(H, dtype=np.float32))
    vign = (1 - 0.38*(((gx-W/2)/(W*0.75))**2 + ((gy-H/2)/(H*0.75))**2))[..., None].astype(np.float32)
    if A.clean: vign = np.ones_like(vign)     # v48: no vignette, the plate keeps its own corners
    headm = (np.clip((sh*0.55 - gy)/(sh*0.35), 0, 1)*(0 if C.get('faceless', False) else 1)).astype(np.float32)  # upper-foreground = head
    headm = cv2.GaussianBlur(headm, (0, 0), 6*s)          # soft edge: nod/turn leave a seam without it
    roim = None                                           # v46: the first subject's own region, for the per-subject roll
    if C.get('roi') and not C.get('faceless', False):
        _r = C['roi']; _cx, _cy = (_r[0]+_r[2])*0.5*s, (_r[1]+_r[3])*0.5*s
        roim = gauss(sh, sw, (_cx, _cy), max(24.0, (_r[2]-_r[0])*0.62*s), max(24.0, (_r[3]-_r[1])*0.68*s)).astype(np.float32)
        roim = cv2.GaussianBlur(roim, (0, 0), 8)
    nodamp = float(sh*float(A.nod if A.nod is not None else C.get('nod', 0.006)))*movek
    yawamp = float(sh*float(A.turn if A.turn is not None else C.get('turn', 0.0)))*movek
    # v20: the head has weight. Drive nod/turn through a damped spring so a stress peak carries a little follow-through
    # and settles, instead of the head snapping back with the sine. Precomputed once, so the frame loop is unchanged.
    def _spring(tgt, freq=1.8, damp=0.55):
        dt = 1.0/FPS; w = 2*np.pi*freq
        x = float(tgt[0]); v = 0.0; out = np.empty(len(tgt), np.float64)
        for k in range(len(tgt)):
            v += (w*w*(float(tgt[k]) - x) - 2*damp*w*v)*dt; x += v*dt; out[k] = x
        return out
    _tgv = np.arange(nfr)/FPS + A.t0
    _op = np.asarray(op, np.float64); _brw = np.asarray(brow, np.float64)
    nod_seq = _spring(nodamp*(np.sin(2*np.pi*_tgv/4.6 + 1.0) + 1.1*_brw + 0.7*_op)
                      + nodamp*0.55*np.sin(2*np.pi*_tgv/1.55)*np.minimum(1.0, 1.6*_op))
    yaw_seq = _spring(yawamp*(np.sin(2*np.pi*_tgv/6.4 + 0.6) + 0.3*np.sin(2*np.pi*_tgv/2.9))) if yawamp else np.zeros(nfr)
    body = float(A.body if A.body is not None else C.get('body', 0.0))
    alt = np.zeros(nfr); body_seq = np.zeros(nfr); BPX = sw*0.5; BPY = sh*1.15   # hip pivot, below the frame
    if body > 0:
        # v24: body weight. Stress peaks alternate which shoulder leads, so he gestures with one side then the other
        # instead of both shoulders bobbing together, and the torso leans a hair about a pivot under the frame so the
        # weight shift reads as a lean rather than a slide. Every term settles through a spring (v20 machinery).
        pk = []
        for i in range(2, nfr-2):
            if _brw[i] >= _brw[i-1] and _brw[i] > _brw[i+1] and _brw[i] > 0.28: pk.append(i)
            elif _op[i] >= _op[i-1] and _op[i] > _op[i+1] and _op[i] > 0.55: pk.append(i)
        pk.sort()
        keep = []
        for i in pk:
            if not keep or i - keep[-1] > int(0.40*FPS): keep.append(i)
        for j, i in enumerate(keep):
            sg = 1.0 if j % 2 == 0 else -1.0
            ln = min(nfr, i + int(0.95*FPS)); seg = np.arange(ln-i)/FPS
            alt[i:ln] += sg*np.minimum(1.0, seg/0.12)*np.exp(-np.maximum(0.0, seg-0.12)/0.30)
        alt = np.clip(cv2.GaussianBlur(alt.astype(np.float32), (0,0), 2.0).ravel(), -1.0, 1.0)   # smooth, and never let peaks stack
        _lean = body*(0.0060*np.sin(2*np.pi*_tgv/7.3) + 0.0034*np.sin(2*np.pi*_tgv/3.1 + 1.2)) + body*0.0030*alt
        body_seq = _spring(_lean, freq=1.1, damp=0.80)
    DPX = float(sh*0.06); DMID = 0.55; HX = sw*0.5      # depth->pixels scale, mid depth, head centre (turntable model)
    wingm = np.zeros((sh, sw), np.float32)
    for wx, wy in (C.get('wings') or []): wingm = np.maximum(wingm, gauss(sh, sw, sc((wx, wy)), 130*s, 90*s))
    wingm *= fg
    shmask = np.zeros((sh, sw), np.float32)        # shoulders: rise with breath, lift on stressed syllables
    for p in (C.get('shoulders') or []): shmask = np.maximum(shmask, gauss(sh, sw, sc(p), 150*s, 75*s))
    shmask = cv2.GaussianBlur(shmask, (0,0), 6)*fg
    thmask = np.zeros((sh, sw), np.float32)        # throat/neck: small pulse on each syllable
    if C.get('throat'):
        thmask = cv2.GaussianBlur(gauss(sh, sw, sc(C['throat']), 105*s, 85*s)*fg, (0,0), 5)
    gmask = None; ganchor = None; gmax = 0.0       # optional hand/prop gesture: small rotation around an anchor
    if C.get('gesture'):
        G = C['gesture']; gx_, gy_, grx, gry = G['region']
        gmask = (gauss(sh, sw, sc((gx_, gy_)), grx*s, gry*s)*fg).astype(np.float32)
        gmask = cv2.GaussianBlur(gmask, (0,0), 5)
        ganchor = (G['anchor'][0]*s, G['anchor'][1]*s); gmax = math.radians(G.get('max_deg', 6.0))
        gsched = np.zeros(nfr); gcur = 0.0; gtgt = 0.0; gnxt = 0
        for i in range(nfr):
            if i >= gnxt:
                gtgt = float(grng.uniform(0.25, 1.0)*gmax) if op[i] > 0.25 else 0.0
                gnxt = i+int(grng.uniform(70, 170))
            gcur += (gtgt-gcur)*0.06; gsched[i] = gcur
    smside = np.zeros((sh, sw), np.float32)         # v24: signed shoulder lead (+right, -left) for the alternation
    if body > 0 and (C.get('shoulders') or []):
        for p in C['shoulders']:
            q = sc(p); smside += (1.0 if q[0] > sw/2 else -1.0)*gauss(sh, sw, q, 150*s, 75*s)
        smside = cv2.GaussianBlur(smside, (0,0), 6)*fg
    if faceless: wingm[:] = 0; shmask[:] = 0; thmask[:] = 0; smside[:] = 0
    CTX2 = None; op2 = None
    if A.cfg2:
        _a2m = str(A.cfg2).strip().lower() in ('auto', 'second', '2')     # v32: --cfg2 auto measures the second face itself
        C2 = second_face_config(A.img, C) if _a2m else json.load(open(A.cfg2))
        if C2 is None:
            print('cfg2 auto: only one face in this plate - the second subject is off')
        else:
            if _a2m: print('cfg2 auto: second mouth at %.0f,%.0f (w %.1f px)' % (C2['mouth_c'][0], C2['mouth_c'][1], C2['mouth_w']))
            if A.wav2:
                _a2, _sr2 = load_audio(A.wav2, A.start, A.dur or (len(a)/sr)); _o2, _, _ = analyse(_a2, _sr2, nfr); op2 = np.asarray(_o2)
            else:                                            # same line, a little later, so the two do not speak in unison
                _sh = int(A.wav2_delay*FPS); _src = np.asarray(op); op2 = np.zeros(nfr)
                if _sh > 0: op2[_sh:] = _src[:max(0, nfr-_sh)]
                else: op2 = _src[:nfr]
            if A.dialog:                                     # v46: hand the line back and forth
                _w = []
                for _seg in str(A.dialog).split(';'):
                    if not _seg.strip(): continue
                    try:
                        _a, _b = [float(v) for v in _seg.split(',')[:2]]
                    except Exception:
                        continue
                    if _b > _a: _w.append((_a, _b))
                if _w:
                    _m = np.zeros(nfr, np.float32)
                    for _a, _b in _w:
                        _m[max(0, int(round(_a*FPS))):min(nfr, int(round(_b*FPS)))] = 1.0
                    if not _m.any():        # v46: windows are shot-relative; an absolute time from a storyboard lands
                        print('dialog: window %s falls outside this %.2f s shot - nothing changed, both subjects keep the line'
                              % (A.dialog, dur))
                        _w = []
                    _was = np.asarray(op, np.float64).copy()
                    op2 = np.asarray(op2, np.float32)*_m
                    op = np.asarray(op, np.float32)*(1.0-_m)
                    _in = _m > 0.5
                    print('dialog: second subject speaks %s; first subject shut for those frames'
                          % ', '.join('%.2f-%.2f s' % w for w in _w))
                    print('dialog check: first subject mouth openness inside the window max %.2f (was %.2f), outside max %.2f (was %.2f)'
                          % (float(op[_in].max()) if _in.any() else -1, float(_was[_in].max()) if _in.any() else -1,
                             float(op[~_in].max()) if (~_in).any() else -1, float(_was[~_in].max()) if (~_in).any() else -1))
                else:
                    print('dialog: no usable window in "%s", both subjects keep the whole line' % A.dialog)
            if not A.wav2 and nfr <= _sh:
                print('cfg2: the shot is %.2f s and --wav2-delay is %.2f s, so the second subject has nothing to say inside it - lower the delay or render a longer window' % (dur, A.wav2_delay))
            CTX2 = _second_ctx(S, C, C2, s, ow, oh, sw, sh)      # v33: the real face pipeline, not the Gaussian prototype
    masks = np.dstack([wingm, shmask, thmask, smside])
    if CTX2 is not None:                               # v33: the two blink out of step, so they do not look wired together
        _sh2 = int(round(0.9*FPS)); _n = len(blink)
        bl2 = np.concatenate([np.asarray(blink)[_sh2:], np.zeros(_sh2)])[:_n]
        br2 = np.concatenate([np.asarray(brow)[_sh2:], np.zeros(_sh2)])[:_n]
        gz2 = np.asarray(gz)
        _ns = int(round(A.wav2_delay*FPS)) if not A.wav2 else 0
        nod2 = np.concatenate([np.asarray(nod_seq)[_ns:], np.zeros(_ns)])[:len(blink)] if _ns else np.asarray(nod_seq)
        C2X0, C2X1, C2Y0, C2Y1 = CTX2['x0'], CTX2['x1'], CTX2['y0'], CTX2['y1']
    bd = A.bird if A.bird is not None else C.get('bird', 0.0)
    bird_on = False; fgW = None
    bt0, bsp, bsz = 0.18, 0.55, 0.010
    if bd:
        if isinstance(bd, dict):
            bt0 = float(bd.get('t0', bt0)); bsp = float(bd.get('span', bsp)); bsz = float(bd.get('size', bsz))
        # v30: the crossing line is chosen, not guessed: the brightest horizontal band that is mostly background, so the
        # bird never flies across the subject's face and always has something light behind it.
        _lum2 = (S.astype(np.float32)*np.array([0.114, 0.587, 0.299], np.float32)).sum(2)
        _best = (-1.0, 0.30)
        for _k in range(10):
            _a = int(sh*0.04) + int(_k*sh*0.085); _b = min(sh, _a + int(sh*0.075))
            if _b <= _a: continue
            _seg = _lum2[_a:_b]; _bgf = float((fg[_a:_b] < 0.2).mean())
            if _bgf < 0.70: continue
            _med = float(np.median(_seg[fg[_a:_b] < 0.2])) if _bgf > 0 else 0.0
            if _med > _best[0]: _best = (_med, (_a + _b)*0.5/sh)
        by = float((bd.get('y') if isinstance(bd, dict) else None) or _best[1])
        _bl = _best[0] if not (isinstance(bd, dict) and bd.get('y')) else float(np.median(_lum2[int(max(0,by*sh-0.06*sh)):int(min(sh,by*sh+0.06*sh))]))
        if _bl < 70:                                     # a dark bird on a dark sky is not life, it is a smudge
            print('bird: off, the sky here is too dark for a silhouette to read (median luminance %.0f/255)' % _bl)
        else:
            bird_on = True
            fgW = cv2.resize(fg, (W, H), interpolation=cv2.INTER_LINEAR)
            print('bird: on (crossing at %.0f%% height, sky luminance %.0f/255)' % (by*100, _bl))
    # v43: a light with a direction. One smooth ramp across the frame, warm where it comes from and cool in the shadow,
    # built once as a per-channel gain map (uint8) so the per-frame cost is a multiply, not a recompute.
    lt = A.light if getattr(A, 'light', None) is not None else C.get('light')
    light_gain = None
    if lt:
        if isinstance(lt, str):
            _q = [v for v in lt.replace(' ', '').split(',') if v != '']
            _d0 = _q[0] if _q else 'auto'
            lt = dict(dir=(_d0 if _d0.lower() in ('auto', 'plate') else float(_d0)),
                      amp=(float(_q[1]) if len(_q) > 1 else 0.14))
        elif isinstance(lt, (int, float)):
            lt = dict(dir='auto', amp=float(lt))
        # v47: the plate's own light decides the direction. A screen-space ramp can only agree with a baked light,
        # never create one, so measure which side of the plate is lit (background only, the subject is not a light
        # source) and use that. A dir that points the other way prints a warning and yields to the plate.
        _auto = None
        try:
            _Lm = (S.astype(np.float32)*np.array([0.114, 0.587, 0.299], np.float32)).sum(2)
            _bgw = np.clip(1.0 - cv2.resize(fg, (S.shape[1], S.shape[0])), 0.0, 1.0)
            _prof = (_Lm*_bgw).sum(0)/np.maximum(_bgw.sum(0), 1.0)
            _slope = float(np.polyfit(np.arange(len(_prof), dtype=np.float32), _prof.astype(np.float32), 1)[0])
            _auto = 180.0 if _slope > 0 else 0.0
        except Exception:
            _auto = None
        _given = lt.get('dir', 'auto')
        _given = None if str(_given).strip().lower() in ('auto', 'plate') else float(_given)
        if _auto is not None and (_given is None or math.cos(math.radians(_given) - math.radians(_auto)) < 0.0):
            if _given is not None:
                print('light: dir %.0f deg fights the plate (its own light comes from %.0f deg) - using the plate direction' % (_given, _auto))
            else:
                print('light: dir auto from the plate -> %.0f deg' % _auto)
            _given = _auto
        _ang = math.radians(_given if _given is not None else -30.0)
        _amp = float(lt.get('amp', 0.14)); _wm = float(lt.get('warm', 1.0))
        _dx, _dy = -math.cos(_ang), -math.sin(_ang)   # "dir" is where the light comes from, so the ramp rises toward it
        _rx = (np.arange(W, dtype=np.float32)/max(1.0, W-1.0) - 0.5)[None, :]
        _ry = (np.arange(H, dtype=np.float32)/max(1.0, H-1.0) - 0.5)[:, None]
        _d = np.clip(2.0*(_dx*_rx + _dy*_ry), -1.0, 1.0)          # -1 on the shadow side .. +1 where the light comes from
        _lum = 1.0 + _amp*_d
        _g = np.empty((H, W, 3), np.float32)
        _g[..., 0] = _lum*(1.0 - 0.12*_wm*_d)                     # blue falls away on the lit side
        _g[..., 1] = _lum
        _g[..., 2] = _lum*(1.0 + 0.10*_wm*_d)                     # red comes up
        # stored at 128 = gain 1.0, so the lit side (gain > 1) has headroom instead of clipping at 255
        light_gain = np.clip(_g*128.0, 0, 255).astype(np.uint8)
        print('light: %.0f deg, amp %.2f, warm %.2f' % (math.degrees(_ang), _amp, _wm))

    fl = float(A.flicker if A.flicker is not None else C.get('flicker', 0.0))
    flick_seq = np.zeros(nfr)
    if fl > 0:
        # v29: firelight. A sum of slow sines plus an occasional draught dip, normalised so the peak is 1, then applied
        # as a warm multiplicative light: a touch less blue, a touch more red, brightness breathing by about 3%.
        _fr = np.random.default_rng(A.seed + 77); _t = np.arange(nfr)/FPS; sig = np.zeros(nfr)
        for _hz, _am in ((0.9, 0.5), (2.1, 0.26), (4.7, 0.12), (0.31, 0.14)):
            sig += _am*np.sin(2*np.pi*_hz*_t + _fr.uniform(0, 6.28))
        for _ in range(max(1, int(nfr/(3.0*FPS)))):
            c = int(_fr.integers(0, nfr)); w = int(0.45*FPS); lo, hi = max(0, c-w), min(nfr, c+w)
            sig[lo:hi] -= 0.55*np.exp(-0.5*((np.arange(lo, hi)-c)/(0.35*FPS))**2)
        flick_seq = fl*sig/(np.abs(sig).max()+1e-6)
    rng = np.random.default_rng(A.seed); n = 0 if A.clean else 120      # v48: --clean draws no dust motes
    P = dict(x=rng.uniform(0, W, n), y=rng.uniform(0, H, n), v=rng.uniform(15, 60, n), r=rng.uniform(1.0, 3.2, n),
             ph=rng.uniform(0, 6.28, n), z=rng.uniform(0.2, 1.2, n))
    def noise(sz, sig):
        z = cv2.GaussianBlur(rng.random(sz).astype(np.float32), (0,0), sig); return (z-z.min())/(np.ptp(z)+1e-6)
    haze = np.clip(((0.65*noise((H//6, W//6), 14)+0.35*noise((H//6, W//6), 5))-0.35)*1.8, 0, 1).astype(np.float32)
    HW, HH, S6W, S6H = W//2, H//2, W//6, H//6
    vign8 = np.clip(vign[..., 0]*255, 0, 255).astype(np.uint8)
    vign3 = cv2.merge([vign8, vign8, vign8])
    # static low-res copies for the atmosphere pass: 4x-36x cheaper than full res
    fg6 = cv2.resize(fg, (S6W, S6H), interpolation=cv2.INTER_AREA)
    fgH = cv2.resize(fg, (HW, HH), interpolation=cv2.INTER_AREA)
    aura6s = cv2.resize(aura_src, (S6W, S6H), interpolation=cv2.INTER_AREA)
    disp6 = cv2.resize(disp, (S6W, S6H), interpolation=cv2.INTER_AREA)
    gx6, gy6 = np.meshgrid(np.arange(S6W, dtype=np.float32), np.arange(S6H, dtype=np.float32))
    sp = None                                           # v25: incense plume origin, in plate coords
    if A.smoke or C.get('smoke'):
        _v = A.smoke or C.get('smoke')
        sp = (float(_v[0]), float(_v[1])) if isinstance(_v, (list, tuple)) else tuple(float(q) for q in str(_v).split(','))
        GXh, GYh = np.meshgrid(np.arange(HW, dtype=np.float32), np.arange(HH, dtype=np.float32))
        _srng = np.random.default_rng(A.seed + 991)     # own stream: switching the plume on must not reshuffle the motes
        _n1 = _srng.random((256, 256)).astype(np.float32); _n2 = _srng.random((256, 256)).astype(np.float32)
        smk = cv2.GaussianBlur(_n1, (0,0), 1.6) + 0.6*cv2.GaussianBlur(_n2, (0,0), 6.0)
        smk = ((smk-smk.min())/(np.ptp(smk)+1e-6)).astype(np.float32)
        SMOKECOL = np.array([78, 138, 202], np.float32); smoke_amt = float(A.smoke_amount if A.smoke_amount is not None else C.get('smoke_amount', 1.0))
    HAZECOL = np.array([8, 18, 30], np.float32); AURACOL = np.array([40, 95, 150], np.float32)
    if A.clean: HAZECOL = np.zeros(3, np.float32); AURACOL = np.zeros(3, np.float32)   # v48: no haze, no glow

    zr = [float(v) for v in A.z.split(',') if v] if A.z else None
    cxr = [float(v) for v in A.camx.split(',') if v] if A.camx else None
    ff = subprocess.Popen(['ffmpeg','-y','-loglevel','error','-f','rawvideo','-pix_fmt','bgr24','-s',f'{W}x{H}','-r',str(FPS),'-i','-',
        '-ss',str(A.start),'-t',str(dur),'-i',A.wav,'-map','0:v','-map','1:a','-c:v','libx264','-preset',os.environ.get('X264_PRESET','veryfast'),'-crf','17',
        '-pix_fmt','yuv420p'] + (['-vf','scale=%d:%d:flags=lanczos' % tuple(int(v) for v in A.out_res.lower().split('x'))] if getattr(A, 'out_res', None) else []) + ['-c:a','aac','-b:a','192k','-af','apad','-t',str(dur),A.out], stdin=subprocess.PIPE)   # LOCAL PATCH 2   # v34: pad the audio to the shot, so -shortest cannot end the video early
    stills = [int(float(t)*FPS) for t in A.stills.split(',') if t]
    sheets = []; sheet_idx = set()
    if A.sheet > 0:
        sheet_idx = set(int(v) for v in np.linspace(0, max(0, nfr-1), min(A.sheet, max(1, nfr))).round())
    base = S.copy()                       # v17: one copy reused; the face ROI rect is fully rewritten every frame
    far = np.zeros((HH, HW, 3), np.float32); near = np.zeros((HH, HW, 3), np.float32)   # v17: reused particle buffers
    _zrec = {}
    for i in range(nfr):
        t = i/FPS; tg = t+A.t0; o = float(op[i]); br = float(brow[i]); bl = float(blink[i])
        bl = max(bl, float(np.clip((br - 0.40)*0.70, 0.0, 0.35)))   # v21: emphasis narrows the eye (a squint, not a blink)
        if not faceless:
            base[y0:y1, x0:x1] = _face_patch(S, CTX, o, bl, br, gz[i], wide[i], slow=float(slow[i]))
        if CTX2 is not None:                       # v33: the same pipeline, run a second time for the other character
            _br2 = math.sin(2*math.pi*(tg+1.3)/3.6)          # its own breath, out of phase with the first subject
            base[C2Y0:C2Y1, C2X0:C2X1] = _face_patch(S, CTX2, float(op2[i]), float(bl2[i]), float(br2[i]), gz2[i], wide[i],
                                                     mv=(float(nod2[i])*1.2*s + 0.45*float(_br2)*3.5*s, float(_br2)*3.5*s),
                                                     slow=float(slow[i]))
        # camera + true depth parallax + breathing + body/wing/shoulder motion
        u = t/dur; shake = 1.2*np.sin(tg*7.3)+0.8*np.sin(tg*11.1+1)
        if A.steady: shake = 0.0                                      # v48: tripod
        cam = A.camera; camx = cxr[0]+(cxr[1]-cxr[0])*u if cxr else 0.0
        if zr: z = zr[0]+(zr[1]-zr[0])*u
        elif cam == 'push_in':   z = 1.06+0.14*u
        elif cam == 'pull_out': z = 1.22-0.14*u
        elif cam == 'pan_left': z = 1.13; camx = 70*(0.5-u)*2
        elif cam == 'pan_right': z = 1.13; camx = -70*(0.5-u)*2
        else: z = 1.07+0.06*u
        if not cxr:
            if cam == 'pan_left': camx = 70*(0.5-u)*2
            elif cam == 'pan_right': camx = -70*(0.5-u)*2
        z += 0.0 if A.steady else 0.004*np.sin(2*np.pi*tg/3.2); z = float(z)
        panx = float(34*np.sin(2*np.pi*tg/9.0+0.5) + shake); pany = float(-14*np.sin(2*np.pi*tg/7.0) + 0.7*shake)
        if A.steady: panx = 0.0; pany = 0.0                            # v48: no idle drift
        breath = 0.0 if A.steady else float(np.sin(2*np.pi*tg/3.6))
        if A.dolly or A.verify:            # v51: keep the camera path so the flat control can replay it
            _zrec[i] = (float(z), float(camx))
        sx = sw/2 + camx + (gx-zwx)/z; sy = sh/2 + (gy-zwy)/z
        if A.dolly:                                  # v48: a real dolly magnifies by depth, not by one flat zoom
            d0 = cv2.remap(disp, sx, sy, cv2.INTER_LINEAR)
            m = np.maximum(1.0 + A.dolly*u*(2.0*d0 - 1.0), 0.2)        # near (d=1) expands, far (d=0) barely moves
            sx = zwx + (sx - zwx)/m; sy = zwy + (sy - zwy)/m
        d = cv2.remap(disp, sx, sy, cv2.INTER_LINEAR); f = cv2.remap(fg, sx, sy, cv2.INTER_LINEAR)
        mm = cv2.remap(masks, sx, sy, cv2.INTER_LINEAR)
        roim_ = cv2.remap(roim, sx, sy, cv2.INTER_LINEAR) if roim is not None else None
        wm, sm, thm, sms = mm[..., 0], mm[..., 1], mm[..., 2], mm[..., 3]
        bsh = 5.5*float(alt[i]) if body > 0 else 0.0        # v24: one shoulder leads at a time
        roll = float(np.radians(C.get('roll', 0.0)*(0.6*np.sin(2*np.pi*tg/5.5)+0.5*o+0.3*br)))
        if roll:
            # v46: the roll belongs to the subject, not to the frame. It is weighted by the first subject's own
            # region mask times the foreground matte, so the background and any second subject stay put. Before
            # this the whole frame rotated, which also meant muting one character (--dialog) moved everything.
            px_, py_ = sw/2, sh*0.8; cx_, cy_ = sx-px_, sy-py_
            _ang = roll*(roim_ if roim_ is not None else 1.0)*f
            cr, sr_ = np.cos(_ang), np.sin(_ang)
            sx = px_ + cx_*cr - cy_*sr_; sy = py_ + cx_*sr_ + cy_*cr
        lowmask = np.clip((sy-sh*0.45)/(sh*0.3), 0, 1)
        sway = 0.0 if A.steady else float(3.0*np.sin(tg*0.9))
        nod = float(nod_seq[i])                  # slow sway + syllable-synced micro-nods, through the spring (v20)
        yaw = float(yaw_seq[i]) if yawamp else 0.0
        yth = yaw/DPX if DPX else 0.0            # turn as a small rotation about a vertical axis
        yct, yst = math.cos(yth), math.sin(yth)
        hsway = float(1.5*np.sin(2*np.pi*tg/6.3))
        sxn = (sx - panx*(d-0.45)*1.1 + sway*lowmask*f + hsway*headm*f)
        syn = (sy - pany*(d-0.45)*1.1 - 5.0*breath*lowmask*f*(0.5+d) - o*4*d - bl*1.5*d - nod*headm*f
               - sm*(2.0*breath + 5.0*br + 1.2*o)                            # shoulders: breathe, lift on stress
               - sms*bsh                                                     # v24: shoulders take turns leading
               - thm*(o*3.2 + 1.1*breath)                                    # throat/neck pulse under the jaw
               - wm*(3.0*np.sin(tg*1.7+sx/140.0) + 1.5*np.sin(tg*2.9+sx/60.0)))
        if yawamp:                                            # v17: skip the two full-res turn terms when the shot does not turn
            sxn += headm*f*((sx-HX)*(yct-1) + (d-DMID)*DPX*yst)     # turntable: near parts swing more, far parts compress
            syn -= headm*f*(sx-HX)*yst*0.30                          # the turned side of the head drops a touch
        if body > 0 and abs(body_seq[i]) > 1e-6:                # v24: torso leans about the hip pivot, weighted to the body
            thb = float(body_seq[i]); cth, sth = math.cos(thb), math.sin(thb)
            dxb, dyb = sx-BPX, sy-BPY; bfw = lowmask*f
            sxn += bfw*((cth-1)*dxb - sth*dyb); syn += bfw*(sth*dxb + (cth-1)*dyb)
        if gmask is not None:
            gm2 = cv2.remap(gmask, sx, sy, cv2.INTER_LINEAR); ga_ = float(gsched[i])
            if abs(ga_) > 1e-4:
                ca, sa = math.cos(ga_), math.sin(ga_); cxg, cyg = sx-ganchor[0], sy-ganchor[1]
                sxn = sxn + gm2*((ca-1)*cxg + sa*cyg); syn = syn + gm2*(-sa*cxg + (ca-1)*cyg)
        out = cv2.remap(base, sxn, syn, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
        # atmosphere at low res: scrolling haze + foreground glow + sparkles, composited in uint8
        hz = cv2.warpAffine(haze, np.float32([[1,0,-tg*4+panx*0.1],[0,1,-tg*3]]), (S6W, S6H), borderMode=cv2.BORDER_WRAP)
        atm = hz[..., None]*(1-fg6)[..., None]*HAZECOL
        sx6 = sw/2 + camx + (gx6*6-zwx)/z + panx*(0.45-disp6)*1.1
        sy6 = sh/2 + (gy6*6-zwy)/z - pany*(0.45-disp6)*1.1
        aur = cv2.remap(aura6s, (sx6/6.0).astype(np.float32), (sy6/6.0).astype(np.float32), cv2.INTER_LINEAR)[..., None]   # v27: the glow texture is at 1/6 res, so the map must be too
        atm += aur*AURACOL*float(0.65*(0.6+0.4*np.sin(2*np.pi*tg/4.0)+0.25*o))
        atm2 = cv2.resize(atm, (HW, HH), interpolation=cv2.INTER_LINEAR)
        if sp is not None:
            # v25: incense. A plume rises from the source, widens and thins out with height, wobbles on two slow
            # frequencies, and is masked by the foreground matte so it stays behind the subject. It sits at the depth
            # of its own origin, so the camera push and pan move it exactly like a background object.
            _ax, _ay = sc(sp); _ax = min(max(_ax, 1), sw-2); _ay = min(max(_ay, 1), sh-2)
            _d0 = float(disp[int(_ay), int(_ax)])
            axo = ((_ax - sw/2 - camx - panx*(0.45-_d0)*1.1)*z + zwx)/2.0
            ayo = ((_ay - sh/2 + pany*(0.45-_d0)*1.1)*z + zwy)/2.0
            hh = ayo - GYh; hpos = np.maximum(hh, 0.0)
            wid = 4.0 + 0.150*hpos
            cx = axo + 0.085*hpos*np.sin(1.1*tg + hpos*0.012) + 0.030*hpos*np.sin(2.3*tg + hpos*0.041)
            _dd = (GXh-cx)/wid
            dens = np.exp(-_dd*_dd*1.1)*np.clip(hh/6.0, 0, 1)*np.exp(-hpos/300.0)
            _tile = cv2.warpAffine(smk, np.float32([[1,0,-tg*3.5],[0,1,tg*9.0]]), (256, 256), borderMode=cv2.BORDER_WRAP)
            _tile = cv2.resize(_tile, (HW, HH), interpolation=cv2.INTER_LINEAR)
            atm2 += ((dens*np.clip(_tile*2.1-0.75, 0, 1)*(1-fgH))*(smoke_amt*1.35))[..., None]*SMOKECOL
        far[:] = 0; near[:] = 0
        for k in range(n):
            px = (P['x'][k] + 18*np.sin(tg*0.7+P['ph'][k]) - panx*P['z'][k]*2) % W
            py = (P['y'][k] - P['v'][k]*tg*P['z'][k]) % H
            tw = 0.5+0.5*np.sin(tg*2.2+P['ph'][k])
            cv2.circle(far if P['z'][k] < 0.7 else near, (int(px/2), int(py/2)), max(1, int(np.ceil(P['r'][k]*P['z'][k]*0.7))),
                       (60*tw+20, 160*tw+40, 230*tw+25), -1, cv2.LINE_AA)
        atm2 += cv2.GaussianBlur(far, (0,0), 0.8)*0.9*(1-fgH)[..., None] + cv2.GaussianBlur(near, (0,0), 0.9)
        layer = cv2.resize(np.clip(atm2, 0, 255).astype(np.uint8), (W, H), interpolation=cv2.INTER_LINEAR)
        fr = cv2.multiply(cv2.add(out, layer), vign3, scale=1/255)
        if bird_on:
            # v30: a bird crossing the background. It sits at its own depth (a distant bird hardly moves with the camera),
            # flaps at about 6.5 Hz, is motion-blurred along its path, and is cut by the subject matte so it can never
            # paint over him.
            _u = (i/float(nfr) - bt0)/max(bsp, 1e-3)
            if 0.0 <= _u <= 1.0:
                _bx = (-0.10 + 0.95*_u)*W + panx*0.25
                _by = (by + 0.018*np.sin(np.pi*_u))*H + pany*0.25
                _sz = bsz*H*(0.9 + 0.25*_u)
                _flp = float(np.sin(2*np.pi*6.5*tg + 0.7))
                _hw = _sz*1.15; _hh = _sz*(0.22 + 0.55*abs(_flp)); _th = _sz*0.17
                _pts = np.array([[_bx-_hw, _by-_hh], [_bx-_hw*0.50, _by-_hh*0.45+_th], [_bx, _by+_sz*0.12],
                                 [_bx+_hw*0.50, _by-_hh*0.45+_th], [_bx+_hw, _by-_hh],
                                 [_bx+_hw*0.50, _by-_hh*0.45-_th], [_bx, _by-_sz*0.02],
                                 [_bx-_hw*0.50, _by-_hh*0.45-_th]], np.int32)
                _x0, _x1 = int(max(0, _bx-_hw-6)), int(min(W, _bx+_hw+6))
                _y0, _y1 = int(max(0, _by-_hh-6)), int(min(H, _by+_hh+6))
                if _x1 > _x0+2 and _y1 > _y0+2:
                    _m = np.zeros((_y1-_y0, _x1-_x0), np.uint8)
                    cv2.fillPoly(_m, [_pts - np.array([_x0, _y0])], 255, cv2.LINE_AA)
                    _m = cv2.blur(_m, (9, 1))                        # it is moving: a little smear along the path
                    _mm = cv2.GaussianBlur(_m.astype(np.float32), (0,0), 0.7)[..., None]/255.0
                    _mm *= (1.0 - fgW[_y0:_y1, _x0:_x1])[..., None]
                    _roi = fr[_y0:_y1, _x0:_x1].astype(np.float32)
                    fr[_y0:_y1, _x0:_x1] = np.clip(_roi*(1-_mm) + np.array([44, 40, 36], np.float32)*_mm, 0, 255).astype(np.uint8)
        if light_gain is not None:
            fr = np.clip((fr.astype(np.uint16)*light_gain)//128, 0, 255).astype(np.uint8)
        if fl > 0:
            _k = float(flick_seq[i])                     # a per-channel LUT: same result as a float multiply, ~10x cheaper
            _sc = np.array([1.0 - 0.030*_k, 1.0 - 0.008*_k, 1.0 + 0.022*_k], np.float32)
            _lut = np.clip(np.arange(256, dtype=np.float32)[None, :, None]*_sc[None, None, :], 0, 255).astype(np.uint8)
            fr = cv2.LUT(fr, _lut)
        ff.stdin.write(fr.tobytes())
        if i in stills: cv2.imwrite(f'/tmp/still_{i:04d}.png', fr)
        if i in sheet_idx: sheets.append(fr.copy())
    ff.stdin.close(); ff.wait()
    if (A.dolly or A.verify) and getattr(A, 'gate_dump', None):
        # LOCAL PATCH 5a: hand the gate its exact inputs and let it run in its own process. Same function,
        # same arguments, same thresholds - only the caller moved, so the peak is max(render, gate) not their sum.
        _zk = np.array(sorted(_zrec.keys()), dtype=np.int64)          # {frame: (z, camx)} -> two arrays
        _zv = np.array([_zrec[int(k)] for k in _zk], dtype=np.float64)
        np.savez(A.gate_dump, S=S, depth_raw=depth_raw, zrec_keys=_zk, zrec_vals=_zv,
                 dur=np.float64(dur), W=np.int64(W), H=np.int64(H), sw=np.int64(sw), sh=np.int64(sh),
                 zwx=np.float64(zwx), zwy=np.float64(zwy), img=A.img, out=A.out)
    elif A.dolly or A.verify:                          # v51: the station metric, minus the same plate's flat control
        _st = verify_station(A.out, A.img, A.verify_min_corr)
        if _st is None:
            if A.verify:
                sys.exit(2)
            _st = (0.0, False)
        if not (A.steady and A.clean):
            print('verify: NOTE the analytic flat control has no shake, no haze and no particles, so it is only a '
                  'fair baseline for a --steady --clean render. Compare like with like: render the control with the '
                  'same flags, differing only in --dolly.')
        _cf = flat_control_corr(S, depth_raw, _zrec, dur, W, H, sw, sh, zwx, zwy)
        _delta = (_st[0] - _cf) if _cf is not None else None
        if _delta is None:
            print('verify: flat control unavailable (no camera path recorded)')
            _ok = _st[1]
        else:
            _ok = _st[1] and (_delta >= A.verify_min_delta)
            print('verify: DIFFERENTIAL GATE  corr(dolly) %+.3f  corr(flat control) %+.3f  delta %+.3f  '
                  '(needs delta >= %.2f and corr >= %.2f)  -> %s'
                  % (_st[0], _cf, _delta, A.verify_min_delta, A.verify_min_corr, 'PASS' if _ok else 'FAIL'))
            if not _ok:
                print('WARNING: FLAT SHOT - the move does not beat a plain zoom of the same plate by enough. '
                      'Use a normal push (no --dolly) or the generative model here.')
        try:
            print('verify: diagnostic (feature tracks, not the gate)')
            verify_motion_depth_features(A.out, depth_raw, A.verify_min_corr, A.verify_min_ratio)
        except Exception as _e:
            print('verify: diagnostic failed:', _e)
        if A.verify and not _ok:
            sys.exit(1)
    if sheets:
        th = max(120, H//3); tiles = [cv2.resize(f, (max(1, int(f.shape[1]*th/f.shape[0])), th)) for f in sheets]
        cv2.imwrite(os.path.splitext(A.out)[0]+'_sheet.png', np.hstack(tiles))
        print('sheet', os.path.splitext(A.out)[0]+'_sheet.png')
if __name__ == '__main__': main()
