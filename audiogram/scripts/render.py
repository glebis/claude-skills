"""Frame drawing (Pillow) + encoding (ffmpeg).

Each voice gets a lane of mirrored rounded bars that scroll past a centre playhead: already-spoken audio
on the left in full colour, what's coming on the right as a faint preview. The voice that is speaking
glows; its name lights up. Captions sit below, word by word, the current word in the speaker's colour.
Lanes are drawn at 2x and box-reduced, which is what keeps the bars smooth without cairo/skia.
"""
import functools, math, os, pathlib, re, subprocess, tempfile
from concurrent.futures import ProcessPoolExecutor
import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

import captions as cap

SS = 2            # lane supersampling
HOP = 0.055       # seconds of audio per bar

THEMES = {
    "night": {"glow": 0.85, "bg": ((13, 14, 19), (24, 21, 33)), "text": (242, 239, 232), "dim": (118, 117, 130),
              "voices": [(255, 122, 89), (79, 209, 197), (178, 140, 255), (255, 199, 84)]},
    "paper": {"glow": 0.0, "bg": ((246, 241, 232), (234, 226, 212)), "text": (30, 27, 24), "dim": (150, 141, 128),
              "voices": [(212, 82, 50), (26, 118, 128), (108, 78, 188), (196, 136, 18)]},
    "ocean": {"glow": 0.85, "bg": ((8, 17, 36), (16, 32, 62)), "text": (236, 242, 250), "dim": (110, 128, 160),
              "voices": [(255, 168, 82), (114, 200, 255), (240, 120, 180), (160, 230, 140)]},
}

FORMATS = {
    # safe = (top, right, bottom, left) px kept clear of platform UI.
    # 9x16 is the union of Instagram Reels and TikTok overlays on 1080x1920: account/header row at the top,
    # caption + audio row + nav at the bottom, like/comment/share rail on the right. YouTube Shorts fits inside.
    "9x16": {"size": (1080, 1920), "safe": (220, 140, 480, 60), "cap_px": 60, "pitch": 14, "bar_w": 8},
    "1x1": {"size": (1080, 1080), "safe": (64, 64, 64, 64), "cap_px": 50, "pitch": 13, "bar_w": 7},
    "16x9": {"size": (1920, 1080), "safe": (64, 96, 64, 96), "cap_px": 54, "pitch": 15, "bar_w": 8},
}
PLAIN_MARGIN = 0.075          # --safe off: plain even margins, use the whole frame


def layout(fmt, n_lanes, title_lines=1, eyebrow=True, captions=True, overview=False, safe=True):
    """Stack header / lanes / captions / overview-or-progress / timer inside the safe box.
    Horizontal margins are symmetric (the larger side wins) so centred captions stay centred on screen."""
    spec = FORMATS[fmt]; W, H = spec["size"]; px = spec["cap_px"]
    top, right, bottom, left = spec["safe"] if safe else (int(PLAIN_MARGIN * min(W, H)),) * 4
    side = max(left, right)
    L = {"W": W, "H": H, "x0": side, "x1": W - side, "w": W - 2 * side, "cap_px": px,
         "pitch": spec["pitch"], "bar_w": spec["bar_w"], "safe_box": (left, top, W - right, H - bottom)}
    gap = int(px * 0.8)
    y = top
    L["eyebrow_px"], L["title_px"] = int(px * 0.36), int(px * 0.82)
    if eyebrow:
        L["eyebrow_y"] = y; y += L["eyebrow_px"] + 14
    L["title_y"] = y; y += int(L["title_px"] * 1.15 * title_lines) if title_lines else 0
    lanes_y0 = y + gap if (title_lines or eyebrow) else y
    # bottom-up
    L["small_px"] = int(px * 0.36)
    y = H - bottom - L["small_px"] - 4
    L["time_y"] = y
    if overview:
        L["ov_row"] = int(px * 0.62); L["ov_gap"] = 8
        ov_h = n_lanes * L["ov_row"] + (n_lanes - 1) * L["ov_gap"]
        L["ov"] = (y - 16 - ov_h, y - 16); block = L["ov"][0]
    else:
        L["prog_y"] = y - 18; block = L["prog_y"] - 10
    if captions:
        L["cap"] = (block - gap - int(px * 1.22 * 2 + 24), block - gap)
        lanes_y1 = L["cap"][0] - gap // 2
    else:
        lanes_y1 = block - gap
    L["lane_h"] = int((lanes_y1 - lanes_y0) / max(1, n_lanes))
    L["lanes"] = [(L["x0"], lanes_y0 + i * L["lane_h"]) for i in range(n_lanes)]
    return L

FONT_PATHS = [
    "~/Library/Fonts/Inter-VariableFont_opsz,wght.ttf", "/Library/Fonts/Inter-VariableFont_opsz,wght.ttf",
    "/usr/share/fonts/truetype/inter/Inter-VariableFont_opsz,wght.ttf",
    "/System/Library/Fonts/Avenir Next.ttc", "/System/Library/Fonts/HelveticaNeue.ttc",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
]


@functools.lru_cache(maxsize=64)
def font(size, weight=600, path=None):
    for p in ([path] if path else []) + FONT_PATHS:
        p = os.path.expanduser(p)
        if not os.path.exists(p):
            continue
        f = ImageFont.truetype(p, size)
        try:                                   # variable font (Inter): pick weight + optical size
            axes = f.get_variation_axes()
            vals = []
            for ax in axes:
                name = ax["name"].decode() if isinstance(ax["name"], bytes) else str(ax["name"])
                lo, hi = ax["minimum"], ax["maximum"]
                v = weight if "eight" in name else min(hi, max(lo, size * 0.75)) if "ptical" in name else ax["default"]
                vals.append(min(hi, max(lo, v)))
            f.set_variation_by_axes(vals)
        except (OSError, AttributeError):
            pass
        return f
    return ImageFont.load_default(size)


def blend(a, b, k):
    k = max(0.0, min(1.0, k))
    return tuple(int(round(x + (y - x) * k)) for x, y in zip(a, b))


def smooth(x):
    x = max(0.0, min(1.0, x)); return x * x * (3 - 2 * x)


def fmt_time(s):
    return f"{int(s) // 60}:{int(s) % 60:02d}"


class Scene:
    """Everything needed to draw any frame. Picklable (fonts are looked up lazily per process)."""

    def __init__(self, src, lv, words, fmt="9x16", theme="night", show_captions=True, title="",
                 eyebrow="", footer="", font_path=None, overview=False, safe=True):
        self.th = THEMES[theme]; self.font_path = font_path
        self.tracks, self.lv, self.dur = src["tracks"], lv, src["duration"]
        self.words = words or []
        self.pages = cap.pages(self.words) if show_captions else []
        self.show_captions = show_captions and bool(self.pages)
        self.title, self.eyebrow, self.footer = title, eyebrow, footer
        self.overview = overview
        self.clip = (0.0, self.dur)          # progress + timer count the exported clip, not the whole episode
        self._ov_key = None
        spec = FORMATS[fmt]
        w_guess = spec["size"][0] - 2 * max(spec["safe"][1], spec["safe"][3])
        tlines = min(2, len(self._wrap(title, self.f(int(spec["cap_px"] * 0.82), 750), w_guess))) if title else 0
        self.L = L = layout(fmt, len(self.tracks), tlines, bool(eyebrow), self.show_captions, overview, safe)
        self.W, self.H, self.cap_px, self.pitch, self.bar_w = L["W"], L["H"], L["cap_px"], L["pitch"], L["bar_w"]
        self.margin, self.lane_w, self.lane_h, self.lanes = L["x0"], L["w"], L["lane_h"], L["lanes"]
        self.capbox = L.get("cap")
        self.bg = self._background()

    def f(self, size, weight=600):
        return font(size, weight, self.font_path)

    # ---------- static ----------
    def _background(self):
        top, bot = (np.array(c, dtype=np.float32) for c in self.th["bg"])
        y = np.linspace(0, 1, self.H, dtype=np.float32)[:, None]
        x = np.linspace(-1, 1, self.W, dtype=np.float32)[None, :]
        img = top + (bot - top) * y[..., None]
        yc = np.linspace(-1, 1, self.H, dtype=np.float32)[:, None]
        vign = 1 - 0.18 * np.clip(x ** 2 * 0.6 + yc ** 2 * 0.5, 0, 1)    # soft edges
        img = np.clip(img * vign[..., None], 0, 255).astype(np.uint8)
        self._bg_col = img[:, self.W // 2].copy()      # per-row colour, for text pre-blended over the gradient
        im = Image.fromarray(img); d = ImageDraw.Draw(im)                  # uint8 HxWx3 -> RGB
        th, m, L = self.th, self.margin, self.L
        if self.eyebrow:
            self._spaced(d, (m, L["eyebrow_y"]), self.eyebrow.upper(), self.f(L["eyebrow_px"], 700),
                         blend(self._bgat(L["eyebrow_y"]), th["voices"][0], 0.9), 4)
        if self.title:
            tf = self.f(L["title_px"], 750)
            for i, line in enumerate(self._wrap(self.title, tf, self.lane_w)[:2]):
                d.text((m, L["title_y"] + i * tf.size * 1.15), line, font=tf, fill=th["text"])
        if self.footer:
            d.text((m, L["time_y"]), self.footer, font=self.f(L["small_px"], 600), fill=th["dim"])
        return im

    def guides(self, im):
        """Tint what platform UI covers (for checking a still; never in the video)."""
        x0, y0, x1, y1 = self.L["safe_box"]
        ov = Image.new("RGBA", im.size, (255, 40, 40, 70)); d = ImageDraw.Draw(ov)
        d.rectangle([x0, y0, x1 - 1, y1 - 1], fill=(0, 0, 0, 0))
        out = im.convert("RGBA"); out.alpha_composite(ov)
        return out.convert("RGB")

    # ---------- overview strip ----------
    def _overview_build(self):
        """Whole-clip mini waveform, one row per voice: a dim copy and a bright copy, drawn once.
        Per frame the bright copy is revealed up to the playhead."""
        c0, c1 = self.clip
        L, w = self.L, self.lane_w
        row, gap = L["ov_row"], L["ov_gap"]
        h = len(self.tracks) * row + (len(self.tracks) - 1) * gap
        pitch, bw = 4 * SS, 2 * SS
        ncol = (w * SS) // pitch
        dim = Image.new("RGBA", (w * SS, h * SS), (0, 0, 0, 0)); bright = dim.copy()
        dd, db = ImageDraw.Draw(dim), ImageDraw.Draw(bright)
        for i, lv in enumerate(self.lv):
            col = self.th["voices"][i % len(self.th["voices"])]
            cy = (i * (row + gap) + row / 2) * SS
            edges = np.linspace(c0 / HOP, c1 / HOP, ncol + 1)
            for j in range(ncol):
                a, b = int(edges[j]), max(int(edges[j]) + 1, int(edges[j + 1]))
                seg = lv[max(0, a):max(0, min(len(lv), b))]
                v = float(seg.max()) if seg.size else 0.0
                if v < 0.02:
                    continue
                bh = max(bw * 0.5, v * row * 0.48 * SS)
                x = j * pitch + pitch / 2
                box = [x - bw / 2, cy - bh, x + bw / 2, cy + bh]
                dd.rounded_rectangle(box, radius=bw / 2, fill=(*col, 80))
                db.rounded_rectangle(box, radius=bw / 2, fill=(*col, 255))
        self._ov = (dim.reduce(SS), bright.reduce(SS))
        self._ov_key = self.clip

    def _draw_overview(self, im, d, t):
        if self._ov_key != self.clip:
            self._overview_build()
        dim, bright = self._ov
        x0, (y0, y1) = self.margin, self.L["ov"]
        c0, c1 = self.clip
        p = max(0.0, min(1.0, (t - c0) / (c1 - c0))) if c1 > c0 else 0
        px = int(round(self.lane_w * p))
        im.paste(dim, (x0, y0), dim)
        if px > 0:
            done = bright.crop((0, 0, px, bright.height)); im.paste(done, (x0, y0), done)
        hx = x0 + px
        d.line([(hx, y0 - 8), (hx, y1 + 8)], fill=self.th["text"], width=3)
        r = 6
        d.ellipse([hx - r, y0 - 8 - r, hx + r, y0 - 8 + r], fill=self.th["text"])

    def _bgat(self, y):
        return tuple(int(v) for v in self._bg_col[int(max(0, min(self.H - 1, y)))])

    def _spaced(self, d, xy, text, f, fill, spacing):
        x, y = xy
        for ch in text:
            d.text((x, y), ch, font=f, fill=fill); x += f.getlength(ch) + spacing
        return x

    @staticmethod
    def _wrap(text, f, width):
        lines, cur = [], ""
        for w in text.split():
            nxt = (cur + " " + w).strip()
            if cur and f.getlength(nxt) > width:
                lines.append(cur); cur = w
            else:
                cur = nxt
        return lines + ([cur] if cur else [])

    # ---------- per frame ----------
    def activity(self, li, t):
        lv = self.lv[li]
        a, b = int((t - 0.12) / HOP), int((t + 0.05) / HOP) + 1
        seg = lv[max(0, a):max(0, min(len(lv), b))]
        return float(seg.mean()) if seg.size else 0.0

    def _lane(self, li, t, act):
        w, h = self.lane_w * SS, self.lane_h * SS
        img = Image.new("RGBA", (w, h), (0, 0, 0, 0)); d = ImageDraw.Draw(img)
        col, lv = self.th["voices"][li % len(self.th["voices"])], self.lv[li]
        pitch, bw = self.pitch * SS, self.bar_w * SS
        cx, cy = w / 2, h * 0.56
        maxh = h * 0.36
        k0 = math.floor((t - cx / pitch * HOP) / HOP) - 1
        k1 = math.ceil((t + cx / pitch * HOP) / HOP) + 1
        for k in range(k0, k1 + 1):
            tb = (k + 0.5) * HOP
            x = cx + (tb - t) / HOP * pitch
            if x < -bw or x > w + bw:
                continue
            level = float(lv[k]) if 0 <= k < len(lv) else 0.0
            bh = max(bw * 0.45, level * maxh)
            edge = smooth(min(x, w - x) / (w * 0.14))                        # fade at lane ends
            alpha = (1.0 if tb <= t else 0.26) * edge
            if alpha <= 0.01:
                continue
            d.rounded_rectangle([x - bw / 2, cy - bh, x + bw / 2, cy + bh], radius=bw / 2,
                                fill=(*col, int(255 * alpha)))
        lane = img.reduce(SS)
        glow = None
        if act > 0.04 and self.th["glow"]:              # light themes: a blur halo reads as a smudge
            glow = lane.filter(ImageFilter.GaussianBlur(16))
            k = min(1.0, act * 1.6) * self.th["glow"]
            glow.putalpha(glow.getchannel("A").point(lambda v: int(v * k)))
        return lane, glow, cy / SS

    def frame(self, t):
        im = self.bg.copy(); d = ImageDraw.Draw(im); th = self.th
        acts = [self.activity(i, t) for i in range(len(self.tracks))]
        lab_f = self.f(int(self.cap_px * 0.38), 700)
        reacts = cap.reactions_at(self.words, t)
        for i, (x0, y0) in enumerate(self.lanes):
            lane, glow, cy = self._lane(i, t, acts[i])
            if glow is not None:
                im.paste(glow, (x0, y0), glow)
            im.paste(lane, (x0, y0), lane)
            col = th["voices"][i % len(th["voices"])]
            a = smooth(min(1.0, acts[i] * 2.2))
            ly = y0 + int(cy) - int(self.lane_h * 0.36) - lab_f.size - 18
            bgc = self._bgat(ly)
            r = lab_f.size * 0.28
            d.ellipse([x0, ly + lab_f.size * 0.5 - r, x0 + 2 * r, ly + lab_f.size * 0.5 + r],
                      fill=blend(bgc, col, 0.25 + 0.75 * a))
            name = self.tracks[i]["name"]
            if name:
                self._spaced(d, (x0 + 2 * r + 14, ly), name.upper(), lab_f, blend(bgc, col, 0.35 + 0.65 * a), 3)
            for rw in (w for w in reacts if w["speaker"] == self.tracks[i]["id"]):
                k = min(1.0, (t - rw["start"]) / 0.12, (rw["end"] + 0.6 - t) / 0.25)
                txt = f"“{rw['text']}”"
                rx = x0 + self.lane_w - lab_f.getlength(txt)
                d.text((rx, ly), txt, font=lab_f, fill=blend(bgc, col, k))
        # playhead
        if self.lanes:
            px = self.margin + self.lane_w // 2
            ytop, ybot = self.lanes[0][1] + 20, self.lanes[-1][1] + self.lane_h - 20
            d.line([(px, ytop), (px, ybot)], fill=blend(self._bgat((ytop + ybot) / 2), th["text"], 0.12), width=2)
        if self.show_captions:
            self._captions(d, t)
        m, c0, c1 = self.margin, *self.clip
        if self.overview:
            self._draw_overview(im, d, t)
        else:
            y = self.L["prog_y"]
            d.rounded_rectangle([m, y - 3, m + self.lane_w, y + 3], radius=3, fill=blend(self._bgat(y), th["dim"], 0.35))
            p = max(0.0, min(1.0, (t - c0) / (c1 - c0))) if c1 > c0 else 0
            if p > 0:
                d.rounded_rectangle([m, y - 3, m + max(6, int(self.lane_w * p)), y + 3], radius=3, fill=th["voices"][0])
        tf = self.f(self.L["small_px"], 600)
        tt = f"{fmt_time(max(0.0, t - c0))} / {fmt_time(c1 - c0)}"
        d.text((m + self.lane_w - tf.getlength(tt), self.L["time_y"]), tt, font=tf, fill=th["dim"])
        return im

    def _captions(self, d, t):
        pg = cap.page_at(self.pages, t)
        if not pg:
            return
        ids = [tr["id"] for tr in self.tracks]
        col = self.th["voices"][ids.index(pg["speaker"]) % len(self.th["voices"])] if pg["speaker"] in ids \
            else self.th["voices"][0]
        y0, y1 = self.capbox
        size = self.cap_px
        for _ in range(4):
            f = self.f(size, 720)
            lines = self._wrap(" ".join(w["text"] for w in pg["words"]), f, self.lane_w)
            if len(lines) <= 2:
                break
            size = int(size * 0.86)
        fade = smooth((t - pg["start"]) / 0.14) * smooth((pg["end"] + 0.5 - t) / 0.2)
        lh = f.size * 1.22
        y = (y0 + y1) / 2 - lh * len(lines) / 2
        wi = 0
        for line in lines:
            n = len(line.split())
            x = self.W / 2 - f.getlength(line) / 2
            bgc = self._bgat(y + lh / 2)
            for w in pg["words"][wi:wi + n]:
                if w["end"] <= t:
                    c = self.th["text"]
                elif w["start"] <= t:
                    c = col
                else:
                    c = blend(bgc, self.th["text"], 0.34)
                d.text((x, y), w["text"], font=f, fill=blend(bgc, c, fade))
                x += f.getlength(w["text"] + " ")
            wi += n; y += lh


# ---------- encoding ----------
def _x264(W, H, fps):
    return ["-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(fps), "-i", "-"]


def _encode_chunk(args):
    scene, fps, t0, n0, n1, path = args
    p = subprocess.Popen(["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", *_x264(scene.W, scene.H, fps),
                          "-c:v", "libx264", "-preset", "medium", "-crf", "18", "-pix_fmt", "yuv420p",
                          "-profile:v", "high", path], stdin=subprocess.PIPE)
    for i in range(n0, n1):
        p.stdin.write(scene.frame(t0 + i / fps).tobytes())
    p.stdin.close()
    if p.wait():
        raise RuntimeError(f"ffmpeg failed on frames {n0}-{n1}")
    return path


def encode(scene, audio, out, fps=30, start=0.0, end=None, jobs=None):
    end = min(end or scene.dur, scene.dur)
    scene.clip = (start, end)
    n = int(math.ceil((end - start) * fps))
    jobs = max(1, min(jobs or os.cpu_count() or 1, 8, n // (fps * 3) or 1))
    with tempfile.TemporaryDirectory() as tmp:
        bounds = [round(n * k / jobs) for k in range(jobs + 1)]
        parts = [(scene, fps, start, bounds[k], bounds[k + 1], f"{tmp}/part{k:02d}.mp4") for k in range(jobs)]
        if jobs == 1:
            files = [_encode_chunk(parts[0])]
        else:
            with ProcessPoolExecutor(jobs) as ex:
                files = list(ex.map(_encode_chunk, parts))
        lst = pathlib.Path(tmp) / "parts.txt"
        lst.write_text("".join(f"file '{f}'\n" for f in files))
        af = []
        if start > 0:
            af.append("afade=t=in:d=0.15")
        if end < scene.dur - 0.05:
            af.append(f"afade=t=out:st={max(0, end - start - 0.3):.3f}:d=0.3")
        subprocess.run(["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-f", "concat", "-safe", "0",
                        "-i", str(lst), "-ss", f"{start:.3f}", "-t", f"{end - start:.3f}", "-i", str(audio),
                        "-map", "0:v", "-map", "1:a", "-c:v", "copy",
                        *(["-af", ",".join(af)] if af else []),
                        "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-shortest",
                        "-movflags", "+faststart", str(out)], check=True)
    return out
