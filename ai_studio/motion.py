"""Original procedural motion graphics, typography, and storyboard key art."""

import math
import os
import random
from functools import lru_cache
from pathlib import Path
from xml.sax.saxutils import escape

from PIL import Image, ImageColor, ImageDraw, ImageFont


PALETTES = {
    "cinematic": ("#0E151E", "#F2D6A5", "#ED924C", "#727D8B", "#202B38"),
    "stickman": ("#F1E9D7", "#19282C", "#C23F37", "#275D59", "#DBCDAE"),
    "cartoon": ("#222141", "#FFF4DB", "#FFB54C", "#AD9CEF", "#343056"),
    "whiteboard": ("#F4F1E7", "#252A34", "#C34735", "#24547B", "#DEDFD0"),
    "flat": ("#132829", "#F6E6C3", "#DDAF5F", "#78AC9D", "#1A3838"),
    "parallax": ("#271E35", "#E2D4CC", "#F39879", "#B784AC", "#3A2B49"),
    "typography": ("#22211D", "#F5F2DE", "#E9DE57", "#A5B4BA", "#34342C"),
    "data": ("#112239", "#E7F4FF", "#56C9FF", "#84D8BC", "#19334B"),
    "3d": ("#171F33", "#F5EAF6", "#F1A7C4", "#72ADE1", "#283753"),
    "screen": ("#232526", "#F1F3EC", "#7FD2AB", "#E2C475", "#37403F"),
}


def style_name(value):
    normalized = str(value or "").lower()
    for name, fragments in {
        "stickman": ("stickman", "doodle"),
        "cartoon": ("cartoon",),
        "whiteboard": ("whiteboard",),
        "cinematic": ("cinematic", "documentary"),
        "parallax": ("parallax", "photo"),
        "typography": ("kinetic", "typography"),
        "data": ("data", "chart", "infographic"),
        "3d": ("3d",),
        "screen": ("screen", "tutorial"),
    }.items():
        if any(fragment in normalized for fragment in fragments):
            return name
    return "flat"


def motif_name(raw, style):
    normalized = str(raw or "").lower()
    for name, fragments in {
        "orbital": ("orbit", "saturn", "planet", "ring"),
        "comparison": ("comparison", "scale"),
        "chart": ("chart", "data", "bars"),
        "character": ("character", "stick", "doodle", "cartoon"),
        "landscape": ("landscape", "scene", "environment", "parallax"),
        "kinetic": ("kinetic", "letter", "type", "word", "text"),
        "screen": ("screen", "interface", "tutorial"),
        "sphere": ("sphere", "3d", "depth"),
    }.items():
        if any(fragment in normalized for fragment in fragments):
            return name
    return {
        "stickman": "character", "cartoon": "character", "cinematic": "landscape",
        "parallax": "landscape", "typography": "kinetic", "data": "chart",
        "3d": "sphere", "screen": "screen",
    }.get(style, "diagram")


@lru_cache(maxsize=36)
def font(size, tamil=False, bold=True):
    override = os.environ.get("AI_STUDIO_FONT_TA" if tamil else "AI_STUDIO_FONT_EN")
    windows = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts"
    if tamil:
        choices = [
            override, "/usr/share/fonts/truetype/noto/NotoSansTamil-Bold.ttf",
            windows / "NirmalaB.ttf", windows / "Nirmala.ttf", windows / "latha.ttf",
        ]
    else:
        choices = [
            override, "DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf",
            windows / ("segoeuib.ttf" if bold else "segoeui.ttf"),
            windows / ("arialbd.ttf" if bold else "arial.ttf"),
        ]
    for name in choices:
        if name:
            try:
                return ImageFont.truetype(str(name), size)
            except OSError:
                continue
    if tamil:
        raise RuntimeError("Tamil text requires Noto Sans Tamil or Nirmala UI in AI_STUDIO_FONT_TA.")
    return ImageFont.load_default(size=size)


def blend(start, end, fraction):
    rgb_a = ImageColor.getrgb(start) if isinstance(start, str) else start
    rgb_b = ImageColor.getrgb(end) if isinstance(end, str) else end
    return tuple(round(a + (b - a) * fraction) for a, b in zip(rgb_a, rgb_b, strict=True))


def tau(seconds, speed=1):
    return math.tau * seconds * speed


def box(x, y, rx, ry=None):
    ry = rx if ry is None else ry
    return (x - rx, y - ry, x + rx, y + ry)


class Scene:
    def __init__(self, size, style):
        self.width, self.height = size
        self.style = style
        self.short = self.height > self.width
        self.base, self.paper, self.accent, self.secondary, self.block = PALETTES[style]
        self.canvas = self.background()
        self.labels = {}

    def background(self):
        backdrop = Image.new("RGB", (self.width, self.height), self.base)
        draw = ImageDraw.Draw(backdrop)
        for y in range(self.height):
            strength = 0.18 + abs(y - self.height * 0.36) / self.height * 0.35
            draw.line((0, y, self.width, y), fill=blend(self.base, self.block, strength))
        rng = random.Random(7072)
        for _ in range(int(self.width * self.height / 280)):
            x, y = rng.randrange(self.width), rng.randrange(self.height)
            color = blend(backdrop.getpixel((x, y)), self.paper, rng.uniform(0.03, 0.19))
            draw.point((x, y), fill=color)
        halo = blend(self.base, self.secondary, 0.21)
        for x in range(48, self.width, 36):
            for y in range(38, self.height, 36):
                draw.point((x, y), fill=halo)
        draw.line((37, 53, self.width - 43, 53), fill=halo)
        draw.ellipse(box(39, 53, 2), fill=self.accent)
        return backdrop

    def frame(self, shot, seconds, progress, caption, language):
        image = self.canvas.copy()
        draw = ImageDraw.Draw(image)
        motif = motif_name(shot.get("motif"), self.style)
        view = int(shot["id"][1:]) - 1
        x = self.width * (0.46 if self.short else 0.69)
        y = self.height * (0.415 if self.short else 0.49)
        scale = min(self.width, self.height) * (0.26 if self.short else 0.32)
        self.draw_motif(draw, motif, x, y, scale, seconds, view)

        title = shot.get("on_screen_text", "").strip()
        if title:
            tamil = any("\u0b80" <= character <= "\u0bff" for character in title)
            if title not in self.labels:
                self.labels[title] = self.make_title(title, tamil)
            image.paste(self.labels[title], (37, 80 if self.short else round(self.height * 0.29)), self.labels[title])
        if caption:
            self.caption(draw, caption, language)
        progress_y = round(self.height * 0.83) if self.short else self.height - 37
        far_edge = self.width - (80 if self.short else 37)
        draw.line((37, progress_y, far_edge, progress_y), fill=blend(self.base, self.paper, 0.24), width=2)
        draw.line((37, progress_y, 37 + (far_edge - 37) * progress, progress_y), fill=self.accent, width=3)
        return image

    def make_title(self, title, tamil):
        max_width = round(self.width * (0.78 if self.short else 0.37))
        image = Image.new("RGBA", (max_width, 170), (0, 0, 0, 0))
        draw = ImageDraw.Draw(image)
        clean = " ".join(title.split())
        size = 53 if self.short else 48
        while size > 20:
            chosen = font(size, tamil)
            lines = label_wrap(draw, clean, max_width - 10, chosen)
            if len(lines) <= 2:
                break
            size -= 2
        draw.rounded_rectangle((0, 2, 30, 6), radius=2, fill=self.accent)
        draw.multiline_text((0, 24), "\n".join(lines), font=chosen, fill=self.paper, spacing=1,
                            stroke_width=1, stroke_fill=self.base)
        return image

    def caption(self, draw, value, language):
        tamil = language == "ta"
        chosen = font(28 if tamil else 31, tamil)
        x = self.width * 0.445
        y = self.height * 0.737
        lines = label_wrap(draw, value, self.width * 0.70, chosen)
        width = max(draw.textlength(line, font=chosen) for line in lines)
        draw.rounded_rectangle(
            (x - width / 2 - 14, y - 23, x + width / 2 + 14, y + (len(lines) - 1) * 37 + 22),
            radius=12, fill=self.base, outline=blend(self.accent, self.base, 0.5),
        )
        for index, line in enumerate(lines):
            words = line.rsplit(maxsplit=1)
            offset = x - draw.textlength(line, font=chosen) / 2
            if len(words) > 1:
                draw.text((offset, y + index * 37), words[0] + " ", font=chosen, fill=self.paper, anchor="lm")
                offset += draw.textlength(words[0] + " ", font=chosen)
            draw.text((offset, y + index * 37), words[-1], font=chosen, fill=self.accent, anchor="lm")

    def draw_motif(self, draw, motif, x, y, scale, seconds, take):
        draw.ellipse(box(x, y, scale * 1.35), outline=blend(self.block, self.paper, 0.13), width=1)
        method = {
            "orbital": self.orbital, "character": self.character, "chart": self.chart,
            "comparison": self.comparison,
            "landscape": self.landscape, "kinetic": self.kinetic, "screen": self.screen,
            "sphere": self.sphere, "diagram": self.diagram,
        }[motif]
        method(draw, x, y, scale, seconds, take)

    def orbital(self, draw, x, y, radius, seconds, take):
        movement = seconds + take * 1.06
        if take % 5 in {2, 3}:
            for index in range(72):
                phase = index * 2.399 + movement * (0.14 + (index % 7) * 0.027)
                inner = radius * (0.17 + (index % 12) / 10.5)
                px = x + math.cos(phase) * inner
                py = y + math.sin(phase) * inner * 0.69
                size = 1.4 + (index % 8) * 0.53
                color = blend(self.paper, self.accent if index % 3 else self.secondary, (index % 12) / 12)
                draw.ellipse(box(px, py, size), fill=color)
            if take % 5 == 3:
                draw.arc(box(x + 0.25 * radius, y, 0.56 * radius), 15, 206, fill=self.accent, width=4)
                draw.ellipse(box(x + 0.50 * radius, y + 0.46 * radius, 9), fill=self.paper)
            return
        y += math.sin(tau(movement, 0.27)) * radius * 0.055
        radius *= 0.92 + 0.065 * math.sin(tau(movement, 0.28))
        planet = radius * 0.48
        tilt = 0.35 + 0.055 * math.sin(tau(movement, 0.32))
        for index in range(8):
            rings = box(x, y, radius * (0.72 + index * 0.079), radius * tilt * (0.72 + index * 0.079))
            draw.arc(rings, 180, 360, fill=blend(self.secondary, self.accent, index / 9), width=3)
        draw.ellipse(box(x, y, planet), fill=blend(self.accent, self.base, 0.31), outline=self.paper, width=2)
        for index in range(19):
            offset = (index - 9) * planet / 11
            span = math.sqrt(max(0, planet ** 2 - offset ** 2))
            band = blend(self.accent, self.paper if index < 9 else self.block, 0.18 + (index % 4) * 0.10)
            draw.arc((x - span, y + offset - 12, x + span, y + offset + 12), 3, 177, fill=band, width=3)
        for index in range(8):
            rings = box(x, y, radius * (0.72 + index * 0.079), radius * tilt * (0.72 + index * 0.079))
            draw.arc(rings, 0, 180, fill=blend(self.accent, self.paper, index / 11), width=3)
        phase = tau(movement, 0.22)
        draw.ellipse(box(x + math.cos(phase) * radius * 1.22, y + math.sin(phase) * radius * tilt, 4),
                     fill=self.paper)

    def character(self, draw, x, y, scale, seconds, take):
        swing = math.sin(tau(seconds + take * 0.12, 0.75))
        y += swing * scale * 0.04
        ink = self.paper
        width = 7 if self.style == "cartoon" else 4
        draw.line((x, y - scale * 0.28, x, y + scale * 0.33), fill=ink, width=width)
        draw.ellipse(box(x, y - scale * 0.58, scale * 0.27),
                     fill=self.block, outline=self.accent, width=width)
        for delta in (-0.09, 0.09):
            draw.ellipse(box(x + scale * delta, y - scale * 0.61, 4), fill=ink)
        draw.arc(box(x, y - scale * 0.52, scale * 0.10, scale * 0.07), 0, 180, fill=ink, width=3)
        for side in (-1, 1):
            draw.line((x, y + scale * 0.27, x + side * scale * 0.42, y + scale * (0.9 + side * swing * 0.12)),
                      fill=ink, width=width)
            hand_x = x + side * scale * 0.60
            hand_y = y + scale * (0.14 + side * swing * 0.48)
            draw.line((x, y - scale * 0.10, hand_x, hand_y), fill=ink, width=width)
            draw.ellipse(box(hand_x, hand_y, 5), fill=self.accent)
        draw.line((x - scale * 0.83, y + scale, x + scale * 0.83, y + scale), fill=self.secondary, width=3)

    def comparison(self, draw, x, y, scale, seconds, take):
        shift = math.sin(tau(seconds, .38)) * scale * .035
        specimen_x = x + scale * .42
        specimen_y = y - scale * .08 + shift
        rock = [(specimen_x + math.cos(tau(i / 10)) * scale * (.49 + .09 * math.cos(i * 7)),
                 specimen_y + math.sin(tau(i / 10)) * scale * (.56 + .08 * math.sin(i * 6)))
                for i in range(10)]
        draw.polygon(rock, fill=self.secondary, outline=self.paper, width=3)
        draw.line((specimen_x - scale * .23, specimen_y + scale * .05, specimen_x + scale * .21,
                   specimen_y + scale * .3, specimen_x + scale * .34, specimen_y - scale * .13),
                  fill=self.block, width=3)
        for i in range(6):
            phase = tau(i / 6 + seconds * .12)
            px = x - scale * .75 + math.cos(phase) * scale * .27
            py = y + math.sin(phase) * scale * .28
            draw.ellipse(box(px, py, 2 + i % 3), fill=self.accent)
        row = y + scale * .75
        draw.line((x - scale, row, x + scale * 1.05, row), fill=self.accent, width=3)
        for index in range(11):
            mark = x + scale * (index * .2 - 1)
            draw.line((mark, row - (12 if index % 5 == 0 else 5), mark, row + 3),
                      fill=self.accent, width=2)

    def chart(self, draw, x, y, scale, seconds, take):
        motif = take % 3
        if motif == 1:
            for index in range(4):
                offset = (index - 1.5) * scale * 0.43
                draw.line((x - scale, y + offset, x + scale, y + offset), fill=self.block, width=2)
            points = [(x + scale * (i / 3 - 1), y - scale * (0.2 + 0.56 * math.sin(i * 0.9 + seconds)))
                      for i in range(7)]
            draw.line(points, fill=self.secondary, width=5)
            for px, py in points:
                draw.ellipse(box(px, py, 6), fill=self.accent)
            return
        grow = 0.55 + 0.45 * (1 - math.exp(-3.5 * max(0.04, seconds)))
        for index, height in enumerate((0.45, 0.72, 0.56, 1.08, 1.38)):
            left = x + (index - 2.5) * scale * 0.36
            vertical = y + scale * (0.62 - grow * height)
            draw.rounded_rectangle((left, vertical, left + scale * 0.24, y + scale * 0.62), radius=8,
                                   fill=self.accent if index == 4 else self.secondary)
        draw.line((x - scale, y + scale * 0.72, x + scale, y + scale * 0.72), fill=self.paper, width=2)

    def landscape(self, draw, x, y, scale, seconds, take):
        shift = math.sin(tau(seconds + take, 0.15)) * scale * 0.23
        draw.ellipse(box(x + scale * 0.36, y - scale * 0.42, scale * 0.26), fill=self.accent)
        for layer in range(4):
            baseline = y + (layer - 1.5) * scale * 0.31
            points = [(x + (i - 4) * scale * 0.36,
                       baseline + math.cos(i * 1.73 + layer + shift / scale) * scale * (0.24 + layer * 0.03))
                      for i in range(9)]
            points.extend(((points[-1][0], y + scale), (points[0][0], y + scale)))
            draw.polygon(points, fill=blend(self.secondary, self.base, 0.24 + layer * 0.18))

    def kinetic(self, draw, x, y, scale, seconds, take):
        travel = math.sin(tau(seconds, 0.35))
        for index in range(8):
            side = -1 if index % 2 else 1
            px = x + (index - 3.5) * scale * 0.25
            py = y + side * travel * scale * 0.21
            draw.rounded_rectangle(box(px, py, scale * 0.075, scale * (0.19 + index % 4 * 0.13)),
                                   radius=6, fill=self.accent if index % 3 else self.paper)

    def screen(self, draw, x, y, scale, seconds, take):
        draw.rounded_rectangle(box(x, y, scale, scale * .65), radius=18, fill=self.block,
                               outline=self.secondary, width=3)
        draw.line((x - scale, y - scale * .42, x + scale, y - scale * .42), fill=self.secondary, width=2)
        for index in range(3):
            draw.ellipse(box(x - scale * (.84 - .12 * index), y - scale * .54, 4), fill=self.accent)
            row_y = y - scale * (.22 - .25 * index)
            draw.line((x - scale * .72, row_y, x + scale * (.6 - index * .23), row_y),
                      fill=self.paper, width=6)
        cursor_x = x + scale * (.4 + .24 * math.sin(tau(seconds, .36)))
        cursor_y = y + scale * (.1 + .28 * math.cos(tau(seconds, .29)))
        draw.polygon([(cursor_x, cursor_y), (cursor_x + 7, cursor_y + 22),
                      (cursor_x + 12, cursor_y + 15), (cursor_x + 21, cursor_y + 13)], fill=self.accent)

    def sphere(self, draw, x, y, scale, seconds, take):
        pulse = .4 + .5 * abs(math.sin(tau(seconds + take * .39, .34)))
        draw.ellipse(box(x, y, scale * .83), fill=self.block, outline=self.accent, width=3)
        for index in range(1, 5):
            draw.ellipse(box(x, y, scale * .81, scale * index / 6), outline=self.secondary, width=2)
            draw.ellipse(box(x, y, scale * index * pulse / 5, scale * .81), outline=self.paper, width=2)

    def diagram(self, draw, x, y, scale, seconds, take):
        points = [(x + math.cos(tau(index / 6 + seconds * 0.09)) * scale * 0.9,
                   y + math.sin(tau(index / 6 + seconds * 0.09)) * scale * 0.9)
                  for index in range(6)]
        draw.line(points + [points[0]], fill=self.secondary, width=3)
        for i, (px, py) in enumerate(points):
            length = min(1, (seconds + .3) * (1.7 if self.style == "whiteboard" else 8))
            draw.line((x, y, x + (px - x) * length, y + (py - y) * length), fill=self.secondary, width=2)
            draw.ellipse(box(px, py, 11), fill=self.accent if i == take % 6 else self.secondary)
        draw.ellipse(box(x, y, scale * 0.29), fill=self.block, outline=self.paper, width=4)


def label_wrap(draw, title, width, face):
    lines, buffer = [], ""
    for word in title.split():
        candidate = f"{buffer} {word}".strip()
        if buffer and draw.textlength(candidate, font=face) > width:
            lines.append(buffer)
            buffer = word
        else:
            buffer = candidate
    return lines + [buffer]


def key_art_svg(shot, colors):
    base, paper, accent, secondary, block = colors
    title = escape(shot.get("on_screen_text") or "")
    motif = escape(shot.get("motif") or "diagram")
    forms = {
        "orbital": (
            f'<circle cx="320" cy="205" r="82" fill="{block}" stroke="{paper}" stroke-width="4"/>'
            f'<ellipse cx="320" cy="205" rx="167" ry="49" fill="none" stroke="{accent}" stroke-width="9"/>'
            f'<ellipse cx="320" cy="205" rx="145" ry="40" fill="none" stroke="{secondary}" stroke-width="3"/>'
        ),
        "character": (
            f'<circle cx="320" cy="108" r="38" fill="{block}" stroke="{accent}" stroke-width="5"/>'
            f'<path d="M320 146v83l-49 72m49-72l55 72m-55-134l-57 29m57-29l57-34" '
            f'fill="none" stroke="{paper}" stroke-linecap="round" stroke-width="7"/>'
        ),
        "chart": (
            f'<path d="M215 262h210m-185-15v-45m50 45v-71m50 71v-97m50 97V122" '
            f'fill="none" stroke="{accent}" stroke-linecap="round" stroke-width="19"/>'
        ),
    }
    graphic = forms.get(motif_name(motif, "flat"), (
        f'<path d="M215 205l55-78h100l55 78l-55 78H270z" fill="{block}" stroke="{secondary}" stroke-width="3"/>'
        f'<circle cx="320" cy="205" r="45" fill="none" stroke="{accent}" stroke-width="7"/>'
    ))
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" width="640" height="360" viewBox="0 0 640 360">'
        f'<title>{title or motif}</title><rect width="640" height="360" fill="{base}"/>'
        f'<text x="32" y="50" font-family="sans-serif" font-size="27" fill="{paper}">{title}</text>'
        f'{graphic}</svg>\n'
    )
