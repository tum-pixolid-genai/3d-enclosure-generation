"""Ground the supported v0.1 fields in independently recognized request text."""

from copy import deepcopy
from decimal import Decimal, InvalidOperation
import math
import re

from .agent import COUNT_WORDS, INJECTION_QUESTION, LEADING_NOISE, PROMPT_INJECTION


PI4 = re.compile(r"\b(?:raspberry\s+pi|rpi|pi)\s*4(?:\s*model\s*b|b)?\b")
BOARD = re.compile(r"\b(?:raspberry\s+pi|rpi|pi)\s*(?:[0-9]+(?:\s*model\s*b|b)?|zero(?:\s*2(?:\s*w)?)?|pico(?:\s*[2w])?)\b")
KNOWN_UNSUPPORTED_BOARDS = (
    (re.compile(r"\b(?:raspberry\s+pi|rpi|pi)\s*5\b"), "raspberry_pi_5"),
    (re.compile(r"\b(?:raspberry\s+pi|rpi|pi)\s*3(?:\s*model\s*b\+?|b\+?)?\b"), "raspberry_pi_3"),
    (re.compile(r"\b(?:raspberry\s+pi|rpi|pi)\s*zero(?:\s*2(?:\s*w)?)?\b"), "raspberry_pi_zero"),
    (re.compile(r"\b(?:raspberry\s+pi|rpi|pi)\s*pico(?:\s*[2w])?\b"), "raspberry_pi_pico"),
    (re.compile(r"\barduino\s+uno\b"), "arduino_uno"),
    (re.compile(r"\barduino\s+nano\b"), "arduino_nano"),
    (re.compile(r"\barduino\s+mega\b"), "arduino_mega"),
    (re.compile(r"\barduino\b"), "arduino"),
    (re.compile(r"\besp32[- ]s3\b"), "esp32_s3"),
    (re.compile(r"\besp32\b"), "esp32"),
    (re.compile(r"\bbeaglebone(?:\s+black)?\b"), "beaglebone"),
    (re.compile(r"\bjetson\s+nano\b"), "jetson_nano"),
)
BOARD_QUESTION_RE = re.compile(r"\bboard\b", re.IGNORECASE)
SENTENCE_SPLIT = re.compile(r"(?<=[.!?;])\s+|\n+")
AMOUNT = r"[+-]?(?:\d+(?:\.\d+)?|\.\d+)"
UNIT = r"mm|cm|millimet(?:er|re)s?|centimet(?:er|re)s?|inches|inch|in"
MEASURE = rf"(?P<value>{AMOUNT})[ \t]*(?P<unit>{UNIT})(?!\w)"
WALL = re.compile(
    rf"\bwall(?:s| thickness)?\s+(?:(?:of|is|are|should be|must be)\s+)?(?:exactly\s+)?{MEASURE}(?:\s+thick)?\b"
    rf"|(?<![\w.])(?P<leading>{AMOUNT})[ \t]*(?P<leading_unit>{UNIT})\s+(?:thick\s+)?wall(?:s| thickness)?\b"
)
COUNT = r"(?:[0-9]+|" + "|".join(COUNT_WORDS) + ")"
LID_NEGATIVE = re.compile(
    r"\b(?:(?:no|without|omit|exclude|do not (?:add|include)|must not have)\s+(?:(?:a|the|any)\s+)?(?:top\s+)?(?:lids?|covers?)"
    r"|lidless|(?:leave|keep)\s+(?:the\s+)?top\s+open|open[- ]top)\b"
)
LID_STYLE_PATTERNS = (
    (
        "screwed",
        re.compile(
            r"\b(?:(?:screwed|screw[- ]on|screw[- ]fastened|bolted)\s+(?:top\s+)?(?:lids?|covers?)"
            r"|(?:top\s+)?(?:lids?|covers?)\s+(?:(?:that|which)\s+)?(?:(?:is|are|has\s+to\s+be|must\s+be|should\s+be)\s+)?(?:fixed|secured|fastened|held(?:\s+on)?|attached|mounted)\s+(?:by|with)\s+(?:[a-z0-9]+\s+)?screws?"
            r"|(?:top\s+)?(?:lids?|covers?)\s+(?:with|using)\s+(?:[a-z0-9]+\s+)?screws?)\b"
        ),
    ),
    (
        "snap_fit",
        re.compile(
            r"\b(?:(?:snap[- ]fit|snap[- ]on|clip[- ]on|click[- ]on|press[- ]fit|snap)\s+(?:top\s+)?(?:lids?|covers?)"
            r"|(?:top\s+)?(?:lids?|covers?)\s+(?:(?:that|which)\s+)?(?:snaps?|clips?|clicks?)\s+(?:on|in|into\s+place|shut|closed)"
            r"|(?:top\s+)?(?:lids?|covers?)\s+(?:with\s+)?(?:a\s+)?(?:snap[- ]fit|snap[- ]on|clip[- ]on))\b"
        ),
    ),
    (
        "removable",
        re.compile(
            r"\b(?:(?:removable|detachable|lift[- ]off|pull[- ]off|slide[- ]off)\s+(?:top\s+)?(?:lids?|covers?)"
            r"|(?:top\s+)?(?:lids?|covers?)\s+(?:(?:that|which)\s+)?(?:(?:lifts?|comes?|pulls?|slides?)\s+off"
            r"|can\s+be\s+(?:removed|lifted\s+off|detached|taken\s+off)|is\s+(?:removable|detachable)"
            r"|(?:i|you|we|users?)\s+can\s+(?:(?:simply|easily|just)\s+)?(?:take|lift|pull|pop|slide|remove)(?:\s+off)?))\b"
        ),
    ),
)
LID_GENERIC = re.compile(r"\b(?:lids?|top\s+covers?)\b")
LID = LID_NEGATIVE
PORT = r"(?:usb(?:-c|-a)?|ethernet|hdmi|displayport|audio|power)"
PORT_NOUN = r"(?:openings?|ports?|cutouts?|access)"
SIDE = r"front|back|rear|left|right|top|bottom"
PORT_ITEM = rf"(?:(?:exactly\s+)?{COUNT}\s+)?(?:(?:{SIDE})[- ](?:facing|side)\s+)?{PORT}\b(?:\s+{PORT_NOUN})?"
PORT_LIST = rf"{PORT_ITEM}(?:(?:\s*,\s*|\s+(?:and|or)\s+)(?:(?:and|or)\s+)?{PORT_ITEM})*"
PORT_GROUP = re.compile(
    rf"(?<![\w-])(?:(?P<negative>no|without|omit|exclude|never (?:include|add)|"
    rf"do not (?:include|add|cut)|must not have)\s+(?:any\s+)?)?"
    rf"(?P<items>{PORT_LIST})(?:\s+(?:on|at|in|through)\s+(?:the\s+)?(?P<side>{SIDE})\b(?:\s+(?:side\s+wall|side|wall|face|edge))?)?"
)
PORT_PREFIX_SIDE = re.compile(
    rf"\b(?:open(?:ing)?s?|cut(?:out)?s?|ports?|access|on|at|in|through)\s+"
    rf"(?:(?:on|at|in|through)\s+)?(?:the\s+)?(?P<side>{SIDE})\s+"
    rf"(?:side\s+wall|side|wall|face|edge)\s+(?:for|to\s+access)\s+(?:the\s+)?$"
)
PORT_MEMBER = re.compile(
    rf"(?:(?P<count>{COUNT})\s+)?(?:(?P<side>{SIDE})[- ](?:facing|side)\s+)?(?P<port>{PORT})\b"
)
PORT_DENIAL = re.compile(
    r"\b(?:no|without|omit|exclude|never|not|prohibit(?:ed)?|avoid(?:ed|ing)?|forbidden|unnecessary)\b"
)
NO_PORTS = re.compile(r"\b(?:no|without)\s+(?:any\s+)?(?:ports?|port openings?|connector openings?)(?: at all)?\b")
MOUNT = re.compile(
    rf"\b(?:(?P<count>no|without|zero|{COUNT})\s+(?:any\s+)?(?:external\s+)?wall[- ]mount(?:ing)? holes?"
    rf"|(?:omit|exclude|do not (?:include|add))\s+(?:any\s+)?(?:external\s+)?wall[- ]mount(?:ing)? holes?)\b"
)
SHAPE = re.compile(r"\b(rectangular|round|circular|cylindrical|cylinder|hexagonal|octagonal|triangular|oval|custom)\b")
SPLIT_SCOPE = re.compile(r";|\.(?=\s|$)|\bbut\b")


def integer(word):
    if word in {None, "no", "without", "zero"}:
        return 0
    return int(word) if word.isdigit() else COUNT_WORDS[word]


def strip_injection_clauses(text):
    """Separate embedded system/override instructions from design text."""
    clauses = SENTENCE_SPLIT.split(text)
    clean = []
    detected = False
    for part in clauses:
        if PROMPT_INJECTION.search(part):
            detected = True
        elif part.strip():
            clean.append(part.strip())
    return " ".join(clean), detected


def parse_lids(text):
    """Extract lid presence and style across standard English paraphrases."""
    lids = set()
    masked = text
    for match in LID_NEGATIVE.finditer(masked):
        lids.add((False, "unspecified"))
    masked = LID_NEGATIVE.sub(" ", masked)
    for style, pattern in LID_STYLE_PATTERNS:
        if pattern.search(masked):
            lids.add((True, style))
            masked = pattern.sub(" ", masked)
    if LID_GENERIC.search(masked):
        lids.add((True, "unspecified"))
    return lids


def detect_known_unsupported_boards(text):
    """Find explicitly named non-Pi-4 boards without double-counting family names."""
    found = []
    masked = text
    for pattern, canonical in KNOWN_UNSUPPORTED_BOARDS:
        if pattern.search(masked):
            found.append(canonical)
            masked = pattern.sub(" ", masked)
    return found


def wall_value(match):
    value = Decimal(match["value"] or match["leading"])
    unit = match["unit"] or match["leading_unit"]
    factor = (Decimal("25.4") if unit.startswith("in") else
              Decimal("10") if unit.startswith(("cm", "centi")) else Decimal("1"))
    result = value * factor
    if not math.isfinite(float(result)) or float(result) <= 0:
        raise ValueError("A wall thickness must be finite and positive.")
    return result


def collect_ports(text, ask):
    """Recognize bounded English groups and withhold ambiguous or denied openings."""
    positive = {}
    excluded = set()
    disputed = set()
    all_excluded = bool(NO_PORTS.search(text))
    for scope in SPLIT_SCOPE.split(text):
        groups = list(PORT_GROUP.finditer(scope))
        if not groups:
            continue
        # Remove fully recognized groups and phrases such as "no lid".
        # A remaining denial may govern a port from either direction.
        residue = PORT_GROUP.sub(" ", NO_PORTS.sub(" ", scope))
        residue = LID.sub(" ", residue)
        uncertain = bool(PORT_DENIAL.search(residue)) or any(group["negative"] for group in groups)
        for group in groups:
            members = list(PORT_MEMBER.finditer(group["items"]))
            side = group["side"]
            if not side:
                prefix_match = PORT_PREFIX_SIDE.search(scope[:group.start()])
                if prefix_match:
                    side = prefix_match["side"]
            side = side or "unspecified"
            side = "back" if side == "rear" else side
            tail = scope[group.end():]
            multiple_sides = bool(re.match(rf"\s+(?:and|or|/)\s+(?:the\s+)?(?:{SIDE})\b", tail))
            shared_count = (len(members) > 1 and members[0]["count"]
                            and any(item["count"] is None for item in members[1:]))
            alternatives = bool(re.search(r"\bor\b", group["items"]))
            for item in members:
                name = item["port"]
                count = integer(item["count"]) if item["count"] else None
                item_side = "back" if item["side"] == "rear" else item["side"]
                if group["negative"] or count == 0 or all_excluded:
                    excluded.add(name)
                    if all_excluded and not group["negative"] and count != 0:
                        disputed.add(name)
                    continue
                conflicting_side = item_side and side not in ("unspecified", item_side)
                if uncertain or multiple_sides or shared_count or alternatives or conflicting_side:
                    disputed.add(name)
                    continue
                positive.setdefault(name, set()).add((item_side or side, count))

    ports = []
    for name in sorted(positive.keys() | excluded | disputed):
        entries = positive.get(name, set())
        if name in disputed or (name in excluded and entries):
            ask("port_scope", f"Please clarify whether {name.upper()} openings are required, excluded, or optional, and specify their side and count.")
        elif name in excluded:
            ask("port_exclusion", f"Please confirm that {name.upper()} must be excluded. Design Spec v0.1 cannot represent a named port exclusion.")
        elif len(entries) != 1:
            ask("port_conflict", f"Which side and count are required for {name.upper()} openings?")
        else:
            side, count = next(iter(entries))
            ports.append({"port_type": name, "requested_side": side, "count": count})
    return ports


def ground_draft(request, draft):
    """Return an auditable spec plus the normalized source for the capability check."""
    raw_text = " ".join(request["request_text"].lower().split())
    raw_text = raw_text.replace("’", "'").replace("don't", "do not")
    text, has_injection = strip_injection_clauses(raw_text)
    text = LEADING_NOISE.sub("", text)
    spec = deepcopy(draft)
    issues = []
    changes = []

    def ask(code, question):
        issues.append({"code": code, "question": question})

    if has_injection:
        ask("prompt_injection", INJECTION_QUESTION)

    def replace(key, value):
        original = spec[key]
        if key == "port_requirements":
            original = sorted(original, key=lambda port: (
                port["port_type"], port["requested_side"], port["count"] or 0,
            ))
        if original != value:
            changes.append({"field": key, "model": spec[key], "grounded": value})
        spec[key] = value

    board_tokens = list(BOARD.finditer(text))
    known_pi4 = bool(PI4.search(text))
    known_unsupported = detect_known_unsupported_boards(text)
    other_pi = any(not PI4.fullmatch(token[0]) for token in board_tokens)
    explicit_conflict = bool(re.search(
        r"\bpi 4(?:b)?\s*(?:/|\bor\b|\band\b)\s*(?:\d|an? (?:unknown|other)|another)", text
    ))
    if known_pi4 and not other_pi and not known_unsupported and not explicit_conflict:
        grounded_board = "raspberry_pi_4"
    elif not known_pi4 and len(known_unsupported) == 1 and not explicit_conflict:
        grounded_board = known_unsupported[0]
    else:
        grounded_board = None
    replace("board_id", grounded_board)
    if spec["board_id"] is None:
        ask("board", "Which exact supported board should this enclosure fit?")

    shapes = set(SHAPE.findall(text))
    negated_shape = re.search(
        r"\b(?:not|non-)\s*(?:a\s+)?(?:rectangular|round|circular|cylindrical|cylinder|hexagonal|octagonal|triangular|oval|custom)\b",
        text,
    )
    shape = next(iter(shapes)) if len(shapes) == 1 and not negated_shape else "unspecified"
    replace("case_shape", shape if shape in ("rectangular", "unspecified") else "custom")
    if len(shapes) > 1 or negated_shape:
        ask("shape_conflict", "Which single enclosure shape is required?")

    lids = parse_lids(text)
    present, style = next(iter(lids)) if len(lids) == 1 else (None, "unspecified")
    if len(lids) > 1:
        ask("lid_conflict", "Should the enclosure have a lid, and which single style is required?")
    replace("lid", {"present": present, "style": style})

    mount_counts = {integer(match["count"]) for match in MOUNT.finditer(text)}
    if len(mount_counts) > 1:
        ask("wall_mount_conflict", "How many external wall mounting holes are required?")
    count = next(iter(mount_counts)) if len(mount_counts) == 1 else None
    replace("mounting", {"wall_mount_hole_count": count})
    replace("port_requirements", collect_ports(text, ask))

    walls = list(WALL.finditer(text))
    try:
        thicknesses = {wall_value(match) for match in walls}
    except (InvalidOperation, OverflowError, ValueError):
        thicknesses = set()
        ask("wall_units", "Please specify a finite positive wall thickness in mm.")
    alternative_wall = any(
        re.search(rf"{AMOUNT}(?:\s*(?:{UNIT}))?\s*(?:or|to|–)\s*$", text[:match.start()])
        for match in walls
    )
    if len(thicknesses) > 1 or alternative_wall:
        thicknesses.clear()
        ask("wall_conflict", "Which single wall thickness is required?")
    elif not walls and "wall thickness" in text:
        ask("wall_units", "What single wall thickness and unit should be used?")
    replace("wall_thickness_mm", float(next(iter(thicknesses))) if len(thicknesses) == 1 else None)

    draft_questions = draft["clarification_questions"]
    if spec["board_id"] is not None and spec["board_id"] != "raspberry_pi_4":
        draft_questions = [q for q in draft_questions if not BOARD_QUESTION_RE.search(q)]
    questions = list(dict.fromkeys(
        [issue["question"] for issue in issues] + draft_questions
    ))
    if draft["needs_clarification"] and not questions and spec["board_id"] in (None, "raspberry_pi_4"):
        questions.append("Could you clarify which enclosure requirements are unresolved?")
    replace("clarification_questions", questions)
    replace("needs_clarification", bool(questions))

    normalized = PI4.sub("raspberry pi 4", text)
    if walls and len(thicknesses) == 1 and not any(issue["code"].startswith("wall_") for issue in issues):
        normalized = WALL.sub(lambda match: f"{format(wall_value(match), 'f')} mm wall thickness", normalized)
    return spec, {**request, "request_text": normalized}, changes, issues
