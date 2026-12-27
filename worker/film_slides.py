"""Draws a checked storyboard as SVG slides (SPEC, Films). Pure: words in, markup out.

A scene is one or more *slides*: the heading first, then one more for each item as it is spoken
about, so things appear as they are explained. Every word is escaped here, and nothing is ever
loaded from outside the slide.
"""

from __future__ import annotations

from typing import Any, Dict, List, NamedTuple, Sequence
from xml.sax.saxutils import escape

WIDTH, HEIGHT = 1920, 1080
MARGIN = 140
# The weights sips draws well: asked for 700 of Helvetica Neue it answers with a condensed black.
SANS, MONO = "Helvetica Neue", "Menlo"
BOLD, MEDIUM, PLAIN = 600, 500, 400
# The app's night colours (ui/web/styles.css).
GROUND, WELL, CARD, LINE = "#0D1826", "#132132", "#172536", "#3A4F70"
INK, INK_2, MUTED, LAMP = "#F2F6FA", "#DCE4EE", "#B7C3D2", "#F5C04E"
GLOW = "#3C3A30"  # the lamp over the ground, mixed here because sips draws no see-through colour
GHOST = "#1D2B3F"  # the outline of what is still to come
TONE_LINE = {"plain": LINE, "bad": "#FF8A91", "good": "#5CC08D"}
TONE_FILL = {"plain": CARD, "bad": "#3A1A1F", "good": "#12301F"}
MONO_WIDTH = 0.602  # of the size, for every Menlo character
CAPTION_TOP = 880


class Slide(NamedTuple):
    svg: str
    say: str
    scene: int


def text_width(text: str, size: float) -> float:
    """Close to Helvetica's own widths, a little over: a line that is guessed too long wraps early."""
    total = 0.0
    for letter in text:
        if letter in "iljI.,:;'|!()[] ftr\"":
            total += 0.34
        elif letter in "mwMW@%":
            total += 0.92
        elif letter.isupper() or letter.isdigit():
            total += 0.70
        else:
            total += 0.58 if ord(letter) < 0x2E80 else 1.0
    return total * size


def wrap(text: str, size: float, width: float, most: int) -> List[str]:
    """Whole words on at most `most` lines; what does not fit ends in an ellipsis."""
    lines: List[str] = [""]
    for word in text.split():
        while text_width(word, size) > width:  # one word wider than the line: cut it
            cut = max(1, int(len(word) * width / text_width(word, size)) - 1)
            lines.append(word[:cut])
            word = word[cut:]
        joined = (lines[-1] + " " + word).strip()
        if text_width(joined, size) <= width:
            lines[-1] = joined
        else:
            lines.append(word)
    lines = [line for line in lines if line]
    if len(lines) > most:
        lines = lines[:most]
        while lines[-1] and text_width(lines[-1] + "…", size) > width:
            lines[-1] = lines[-1][:-1]
        lines[-1] = lines[-1].rstrip() + "…"
    return lines


def _text(lines: Sequence[str], x: float, y: float, size: float, fill: str, weight: int = PLAIN, anchor: str = "start",
          family: str = SANS, leading: float = 1.28) -> str:
    return "".join('<text x="%.1f" y="%.1f" font-family="%s" font-size="%.1f" font-weight="%d" fill="%s" text-anchor="%s"'
                   ' xml:space="preserve">%s</text>' % (x, y + index * size * leading, family, size, weight, fill, anchor,
                                                        escape(line)) for index, line in enumerate(lines))


def _box(x: float, y: float, width: float, height: float, fill: str, line: str, radius: float = 22,
         stroke: float = 3) -> str:
    return '<rect x="%.1f" y="%.1f" width="%.1f" height="%.1f" rx="%.1f" fill="%s" stroke="%s" stroke-width="%.1f"/>' \
        % (x, y, width, height, radius, fill, line, stroke)


def _card(item: Dict[str, Any], x: float, y: float, width: float, height: float) -> str:
    inner = width - 64
    label = wrap(item["label"], 40, inner, 2)
    detail = wrap(item["detail"], 29, inner, 4)
    tall = len(label) * 50 + (18 + len(detail) * 38 if detail else 0)
    top = y + (height - tall) / 2 + 38
    return (_box(x, y, width, height, TONE_FILL[item["tone"]], TONE_LINE[item["tone"]])
            + _text(label, x + 32, top, 40, INK, BOLD, leading=1.25)
            + _text(detail, x + 32, top + len(label) * 50 + 10, 29, INK_2, leading=1.31))


def _flow(items: List[Dict[str, Any]], shown: int) -> str:
    gap = 84
    count = len(items)
    width = min(520.0, (WIDTH - 2 * MARGIN - gap * (count - 1)) / count)
    left = (WIDTH - (width * count + gap * (count - 1))) / 2
    parts = []
    for index, item in enumerate(items):
        x = left + index * (width + gap)
        if index >= shown:
            parts.append(_box(x, 420, width, 280, "none", GHOST))
            continue
        if index:
            colour = TONE_LINE[item["tone"]] if item["tone"] != "plain" else MUTED
            parts.append('<path d="M%.1f 560 H%.1f M%.1f 543 L%.1f 560 L%.1f 577" fill="none" stroke="%s" stroke-width="6"'
                         ' stroke-linecap="round" stroke-linejoin="round"/>'
                         % (x - gap + 14, x - 18, x - 35, x - 18, x - 35, colour))
        parts.append(_card(item, x, 420, width, 280))
    return "".join(parts)


def _compare(items: List[Dict[str, Any]], shown: int) -> str:
    width = (WIDTH - 2 * MARGIN - 60) / 2
    return "".join(_card(item, MARGIN + index * (width + 60), 400, width, 330) if index < shown
                   else _box(MARGIN + index * (width + 60), 400, width, 330, "none", GHOST) for index, item in enumerate(items))


def _list(items: List[Dict[str, Any]], shown: int) -> str:
    height, gap = (118, 18) if len(items) > 3 else (136, 24)
    top = 350 + (500 - len(items) * (height + gap)) / 2
    parts = []
    for index, item in enumerate(items):
        y = top + index * (height + gap)
        if index >= shown:
            parts.append(_box(MARGIN, y, WIDTH - 2 * MARGIN, height, "none", GHOST))
            continue
        label, detail = wrap(item["label"], 38, 560, 2), wrap(item["detail"], 29, WIDTH - 2 * MARGIN - 800, 2)
        parts.append(_box(MARGIN, y, WIDTH - 2 * MARGIN, height, TONE_FILL[item["tone"]], TONE_LINE[item["tone"]])
                     + '<circle cx="%.1f" cy="%.1f" r="30" fill="%s"/>' % (MARGIN + 66, y + height / 2, LAMP)
                     + _text([str(index + 1)], MARGIN + 66, y + height / 2 + 12, 34, GROUND, BOLD, "middle")
                     + _text(label, MARGIN + 130, y + height / 2 + 13 - (len(label) - 1) * 23, 38, INK, BOLD, leading=1.2)
                     + _text(detail, MARGIN + 750, y + height / 2 + 10 - (len(detail) - 1) * 18, 29, INK_2, leading=1.25))
    return "".join(parts)


def _code(entry: Dict[str, Any], items: List[Dict[str, Any]], shown: int) -> str:
    lines = [line.expandtabs(4) for line in entry["quote"].strip("\n").splitlines()]
    indent = min((len(line) - len(line.lstrip()) for line in lines if line.strip()), default=0)
    lines = [line[indent:].rstrip() for line in lines]
    if len(lines) > 9:
        lines = lines[:8] + ["…"]
    width = WIDTH - 2 * MARGIN
    longest = max([len(line) for line in lines] + [30])
    size = max(24.0, min(40.0, (width - 160) / (longest * MONO_WIDTH)))
    room = int((width - 160) / (size * MONO_WIDTH))
    lines = [line if len(line) <= room else line[: room - 1] + "…" for line in lines]
    leading = 1.5
    height = 100 + len(lines) * size * leading + 26
    below = 170 if items else 0
    top = 330 + max(0.0, (530 - height - below) / 2)
    note = items[0] if items and shown else None
    colour = TONE_LINE[note["tone"]] if note else LINE
    parts = [_box(MARGIN, top, width, height, WELL, colour),
             _text(wrap("%s, line %d" % (entry["path"], entry["line"]), 26, width - 80, 1), MARGIN + 40, top + 52, 26, MUTED),
             _text(lines, MARGIN + 40, top + 100 + size, size, INK, PLAIN, family=MONO, leading=leading)]
    if note:
        words = note["label"] + (": " + note["detail"] if note["detail"] else "")
        parts.append(_text(wrap(words, 34, width - 40, 2), MARGIN + 4, top + height + 62, 34,
                           INK if note["tone"] == "plain" else TONE_LINE[note["tone"]], MEDIUM))
    return "".join(parts)


def _slide(board: Dict[str, Any], number: int, shown: int, caption: str, brief: Dict[str, Any], done: float) -> str:
    scene = board["scenes"][number]
    opening = scene["layout"] == "statement"
    parts = ['<svg xmlns="http://www.w3.org/2000/svg" width="%d" height="%d" viewBox="0 0 %d %d">' % (WIDTH, HEIGHT, WIDTH, HEIGHT),
             '<defs><radialGradient id="lamp" gradientUnits="userSpaceOnUse" cx="%d" cy="0" r="1150">'
             '<stop offset="0" stop-color="%s"/><stop offset="1" stop-color="%s"/></radialGradient></defs>' % (WIDTH, GLOW, GROUND),
             '<rect x="0" y="0" width="%d" height="%d" fill="url(#lamp)"/>' % (WIDTH, HEIGHT),
             _text(wrap(brief["label"], 28, WIDTH - 2 * MARGIN, 1), MARGIN, 118, 28, LAMP, MEDIUM)]
    if opening:
        lines = wrap(scene["heading"], 92, WIDTH - 2 * MARGIN, 4)
        parts.append(_text(lines, MARGIN, 520 - (len(lines) - 1) * 54, 92, INK, BOLD, leading=1.17))
    else:
        parts.append(_text(wrap(scene["heading"], 62, WIDTH - 2 * MARGIN, 2), MARGIN, 214, 62, INK, BOLD, leading=1.17))
    if scene["layout"] == "flow":
        parts.append(_flow(scene["items"], shown))
    elif scene["layout"] == "compare":
        parts.append(_compare(scene["items"], shown))
    elif scene["layout"] == "list":
        parts.append(_list(scene["items"], shown))
    elif scene["layout"] == "code":
        parts.append(_code(brief["evidence"][scene["quote"] - 1], scene["items"], shown))
    words = wrap(caption, 36, WIDTH - 2 * MARGIN - 80, 3)
    parts.append(_text(words, WIDTH / 2, CAPTION_TOP + 50 + (3 - len(words)) * 23, 36, INK_2, PLAIN, "middle", leading=1.3))
    parts.append('<rect x="0" y="1068" width="%d" height="12" fill="%s"/><rect x="0" y="1068" width="%.1f" height="12" fill="%s"/>'
                 % (WIDTH, WELL, WIDTH * done, LAMP))
    return "".join(parts) + "</svg>"


def slides(board: Dict[str, Any], brief: Dict[str, Any]) -> List[Slide]:
    """`brief` gives the small line at the top (`label`) and the quotes a code slide shows (`evidence`)."""
    steps = [(number, shown, scene["say"] if shown == 0 else scene["items"][shown - 1]["say"])
             for number, scene in enumerate(board["scenes"]) for shown in range(len(scene["items"]) + 1)]
    return [Slide(_slide(board, number, shown, say, brief, (index + 1) / len(steps)), say, number)
            for index, (number, shown, say) in enumerate(steps)]
