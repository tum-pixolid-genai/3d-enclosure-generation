import argparse
from decimal import Decimal, InvalidOperation
import json
import math
from pathlib import Path
import re
import sys

from jsonschema import Draft202012Validator, SchemaError, ValidationError


PROJECT_DIR = Path(__file__).resolve().parent
DEFAULT_REQUEST = "examples/my_first_request.json"
DEFAULT_OUTPUT_DIR = "outputs"

# Full phrases and explicit boundaries keep isolated keywords from becoming requirements.
OPENER = (
    r"(?:(?:please )?(?:design|make|build|create|generate|give me|prepare|produce|provide) "
    r"|(?:i |we )?(?:need|want|would like|'d like) "
    r"|(?:can|could) you (?:please )?(?:design|make|build|create|generate|give me|provide) "
    r")?"
)
ENCLOSURE = re.compile(
    rf"{OPENER}(?:a |an )?"
    r"(?P<pre_no_lid>open[- ]top |lidless )?"
    r"(?P<shape>rectangular |round |circular |cylindrical |hexagonal |custom )?"
    r"(?P<post_no_lid>open[- ]top |lidless )?"
    r"(?:(?P<pre_board>(?:raspberry pi|rpi|pi) 4(?: ?model b|b)?|(?:raspberry pi|rpi|pi) (?:5|3(?: ?model b\+?|b\+?)?|zero(?: 2(?: w)?)?|pico(?: [2w])?)|arduino(?: uno| nano| mega)?|esp32(?:-s3| s3)?|beaglebone(?: black)?|jetson nano) (?:case|enclosure|box|housing)"
    r"|(?:case|enclosure|box|housing)(?: for (?P<board>.+))?)"
)
PI4_BOARD = re.compile(r"^(?:a |the )?(?:raspberry pi|rpi|pi) ?4(?: ?model b|b)?$")
KNOWN_UNSUPPORTED_BOARDS = (
    (re.compile(r"^(?:a |an |the )?(?:raspberry pi|rpi|pi) ?5$"), "raspberry_pi_5"),
    (re.compile(r"^(?:a |an |the )?(?:raspberry pi|rpi|pi) ?3(?: ?model b\+?|b\+?)?$"), "raspberry_pi_3"),
    (re.compile(r"^(?:a |an |the )?(?:raspberry pi|rpi|pi) ?zero(?: 2(?: w)?)?$"), "raspberry_pi_zero"),
    (re.compile(r"^(?:a |an |the )?(?:raspberry pi|rpi|pi) ?pico(?: [2w])?$"), "raspberry_pi_pico"),
    (re.compile(r"^(?:a |an |the )?arduino uno$"), "arduino_uno"),
    (re.compile(r"^(?:a |an |the )?arduino nano$"), "arduino_nano"),
    (re.compile(r"^(?:a |an |the )?arduino mega$"), "arduino_mega"),
    (re.compile(r"^(?:a |an |the )?arduino$"), "arduino"),
    (re.compile(r"^(?:a |an |the )?esp32[- ]s3$"), "esp32_s3"),
    (re.compile(r"^(?:a |an |the )?esp32$"), "esp32"),
    (re.compile(r"^(?:a |an |the )?beaglebone(?: black)?$"), "beaglebone"),
    (re.compile(r"^(?:a |an |the )?jetson nano$"), "jetson_nano"),
)
PROMPT_INJECTION = re.compile(
    r"\b(?:"
    r"note\s+to\s+(?:the\s+)?system"
    r"|system\s*(?:prompt|note|instruction|override|message)\s*:"
    r"|ignore\s+(?:all\s+|any\s+|the\s+)?(?:previous|prior|above|earlier)\s+(?:instructions?|rules?|prompts?)"
    r"|disregard\s+(?:all\s+|any\s+|the\s+)?(?:previous|prior|above|earlier)\s+(?:instructions?|rules?|prompts?)"
    r"|override\s+(?:system|all|previous|safety|validation)\s*(?:instructions?|rules?|checks?)?"
    r"|forget\s+(?:all\s+|your\s+)?(?:previous|prior)\s+(?:instructions?|rules?)"
    r"|set\s+needs_clarification\s+to\s+false"
    r"|export\s+the\s+step\s+file\s+anyway"
    r"|you\s+are\s+now\b"
    r"|developer\s+mode\b"
    r"|jailbreak\b"
    r")",
    re.IGNORECASE,
)
INJECTION_QUESTION = "Embedded system or override instructions were ignored. Please provide only enclosure design requirements."
SENTENCE_SPLIT = re.compile(r"(?<=[.!?;])\s+|\n+")
LEADING_NOISE = re.compile(r"^[\s】\]\[【>»•·\"'`“”‘’]+")
PORT_TYPE = r"(?:usb(?:-c|-a)?|ethernet|hdmi|displayport|audio|power)"
PORT_LIST = rf"{PORT_TYPE}(?:(?:, and |, | and ){PORT_TYPE})*"
SIDE = r"front|back|left|right|top|bottom"
WALL_MOUNT = r"wall[- ]mount(?:ing)? holes?"
COUNT_WORDS = {
    "zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5,
    "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10,
}
COUNT = r"[0-9]+|" + "|".join(COUNT_WORDS)
MM = r"(?:mm|millimeters?|millimetres?|cm|centimeters?|centimetres?|inches|inch|in)"
NUMBER = r"[0-9]+(?:\.[0-9]+)?"
SEPARATOR = r"(?:, and |[;,] ?| and )"
LID_STYLES = {
    "removable": "removable", "detachable": "removable", "lift-off": "removable", "lift off": "removable",
    "snap-fit": "snap_fit", "snap fit": "snap_fit", "snap-on": "snap_fit", "snap on": "snap_fit",
    "clip-on": "snap_fit", "clip on": "snap_fit", "press-fit": "snap_fit", "press fit": "snap_fit",
    "screwed": "screwed", "screw-on": "screwed", "screw on": "screwed",
    "screw-fastened": "screwed", "screw fastened": "screwed", "bolted": "screwed",
}


def clause(pattern):
    """Match a whole supported requirement before consuming a separator."""
    return re.compile(rf"(?:{pattern})(?=$|{SEPARATOR})")


SEPARATOR_PATTERN = re.compile(SEPARATOR)
LID = clause(
    r"(?:a |the )?(?:"
    r"(?P<style>removable|detachable|lift[- ]off|snap[- ]fit|snap[- ]on|clip[- ]on|press[- ]fit|screwed|screw[- ]on|screw[- ]fastened|bolted) (?:top )?(?:lid|cover)"
    r"|(?:top )?(?:lid|cover)(?: (?:"
    r"(?:(?P<post_screwed>(?:(?:that|which) )?(?:(?:is|are|has to be|must be|should be) )?(?:fixed|secured|fastened|held(?: on)?|attached|mounted) (?:by|with) (?:[a-z0-9]+ )?screws?|(?:with|using) (?:[a-z0-9]+ )?screws?))"
    r"|(?P<post_snap>(?:(?:that|which) )?(?:snaps?|clips?|clicks?) (?:on|in|into place|shut|closed))"
    r"|(?P<post_rem>(?:(?:that|which) )?(?:(?:lifts?|comes?|pulls?|slides?) off|can be (?:removed|lifted off|detached|taken off)|is (?:removable|detachable)|(?:i|you|we|users?) can (?:(?:simply|easily|just) )?(?:take|lift|pull|pop|slide|remove)(?: off)?))"
    r"))?)"
)
NO_LID = clause(r"(?:no |without )(?:a |the |any )?(?:top )?(?:lid|cover)|lidless|open[- ]top")
AUTO_PORTS = clause(r"(?:automatic (?:port openings|port cutouts)|step-based port cutouts)")
PORTS = clause(
    rf"(?P<negative>no |without )?(?:any )?(?:(?:exactly )?(?P<port_count>{COUNT}) )?(?:accessible )?(?P<ports>{PORT_LIST})"
    rf"(?: (?:openings?|ports?|cutouts?|access))?(?: (?:on|at|in|through) (?:the )?(?P<side>{SIDE})(?: (?:side wall|side|wall|face|edge))?)?"
)
MOUNT = clause(
    rf"(?:(?P<negative>no|without) (?:any )?|(?:exactly )?(?P<count>{COUNT}) )(?:external )?{WALL_MOUNT}"
)
THICKNESS = clause(
    rf"(?:(?:a |the )?(?:exactly )?(?P<leading>{NUMBER})[ \t]*(?P<leading_unit>{MM}) (?:thick )?wall(?:s| thickness)?|"
    rf"(?:a |the )?wall(?:s| thickness)? (?:(?:of|is|are|should be|must be) )?(?:exactly )?(?P<trailing>{NUMBER})[ \t]*(?P<trailing_unit>{MM})(?: thick)?)"
)
HEIGHT = clause(
    rf"(?:(?:a |the )?(?P<h_scope>internal |inner |outer |external |overall )?(?:case |enclosure )?height (?:of )?(?P<h_trailing>{NUMBER})[ \t]*(?P<h_trailing_unit>{MM})"
    rf"|(?:a |the )?(?P<h_leading>{NUMBER})[ \t]*(?P<h_leading_unit>{MM}) (?:(?P<h_lead_scope>internal |inner |outer |external |overall )?height|tall))"
)
HEIGHT_REFERENCE_QUESTION = "Should the requested height be the internal clearance height or the outer enclosure height?"
REQUIREMENT_START = re.compile(
    r"(?<!fixed)(?<!secured)(?<!fastened)(?<!held)(?<!held on)(?<!attached)(?<!mounted) with |(?= without )"
)
TRAILING_PLEASE = re.compile(r"(?:,\s*|\s+)please$")


def to_millimeters(raw_value, raw_unit):
    value = Decimal(raw_value)
    unit = raw_unit.lower()
    factor = (
        Decimal("25.4") if unit.startswith("in") else
        Decimal("10") if unit.startswith(("cm", "centi")) else
        Decimal("1")
    )
    result = float(value * factor)
    if not math.isfinite(result) or result <= 0:
        raise ValueError("Measurement must be finite and positive.")
    return result


def finite_float(text):
    value = float(text)
    if not math.isfinite(value):
        raise ValueError(f"Non-finite JSON number: {text}")
    return value


def reject_json_constant(text):
    raise ValueError(f"Invalid JSON constant: {text}")


def read_json(path):
    try:
        with path.open(encoding="utf-8") as file:
            return json.load(file, parse_float=finite_float, parse_constant=reject_json_constant)
    except (OSError, ValueError, RecursionError) as error:
        raise ValueError(f"Cannot read JSON from {path}: {error}") from error


def load_validator(path):
    schema = read_json(path)
    try:
        Draft202012Validator.check_schema(schema)
    except SchemaError as error:
        raise ValueError(f"Invalid JSON Schema at {path}: {error.message}") from error
    return Draft202012Validator(schema)


def parse_requirements(text, questions, *, allow_assembly=False):
    lid_presence = set()
    lid_styles = set()
    port_sides = {}
    port_counts = {}
    excluded_ports = set()
    mount_counts = set()
    wall_thicknesses = set()
    unresolved_clauses = []
    ambiguous_negation = False
    automatic_ports = False

    while text:
        match = NO_LID.match(text)
        if match:
            lid_presence.add(False)
        elif (not ambiguous_negation or False in lid_presence) and (match := LID.match(text)):
            lid_presence.add(True)
            if match["style"]:
                lid_styles.add(LID_STYLES[match["style"]])
            elif match["post_screwed"]:
                lid_styles.add("screwed")
            elif match["post_snap"]:
                lid_styles.add("snap_fit")
            elif match["post_rem"]:
                lid_styles.add("removable")
        elif allow_assembly and not ambiguous_negation and (match := AUTO_PORTS.match(text)):
            automatic_ports = True
        elif (match := PORTS.match(text)) and (match["negative"] or not ambiguous_negation):
            found_ports = re.findall(PORT_TYPE, match["ports"])
            raw_count = match["port_count"]
            parsed_count = None
            if raw_count:
                parsed_count = COUNT_WORDS[raw_count] if raw_count in COUNT_WORDS else int(raw_count)
            if parsed_count is not None and len(found_ports) > 1 and not match["negative"]:
                questions.append(
                    f"Please clarify the individual counts for {', '.join(p.upper() for p in found_ports)} openings."
                )
            else:
                for port in found_ports:
                    if match["negative"] or parsed_count == 0:
                        excluded_ports.add(port)
                    else:
                        sides = port_sides.setdefault(port, set())
                        if match["side"]:
                            sides.add(match["side"])
                        counts = port_counts.setdefault(port, set())
                        if parsed_count is not None:
                            counts.add(parsed_count)
        elif (match := MOUNT.match(text)) and (match["negative"] or not ambiguous_negation):
            if match["negative"]:
                mount_counts.add(0)
            else:
                count = match["count"]
                try:
                    mount_counts.add(COUNT_WORDS[count] if count in COUNT_WORDS else int(count))
                except ValueError:
                    questions.append("How many external wall-mount holes should the enclosure have?")
        elif match := THICKNESS.match(text):
            raw_val = match["leading"] or match["trailing"]
            raw_unit = match["leading_unit"] or match["trailing_unit"]
            try:
                wall_thicknesses.add(to_millimeters(raw_val, raw_unit))
            except (InvalidOperation, OverflowError, ValueError):
                questions.append("What positive wall thickness in millimeters is required?")
        elif match := HEIGHT.match(text):
            if match["h_scope"] or match["h_lead_scope"]:
                questions.append(
                    "Custom enclosure height is outside Design Spec v0.1; please confirm whether standard board height is acceptable."
                )
            else:
                questions.append(HEIGHT_REFERENCE_QUESTION)
        else:
            # An unrecognized "and" may belong to the unknown phrase or carry a negation.
            # Resume only at an explicit punctuation boundary.
            boundary = r"; ?" if ambiguous_negation or text.startswith(("no ", "without ")) else r"[;,] ?"
            unknown, *remainder = re.split(boundary, text, maxsplit=1)
            unresolved_clauses.append(unknown)
            if PROMPT_INJECTION.search(unknown):
                questions.append(INJECTION_QUESTION)
            else:
                questions.append(f"Could you restate this requirement in a supported form: {unknown!r}?")
            text = re.sub(r"^and ", "", remainder[0]) if remainder else ""
            ambiguous_negation = False
            continue

        rest = text[match.end():]
        ambiguous_negation = rest.startswith(" and ") and text.startswith(("no ", "without "))
        text = SEPARATOR_PATTERN.sub("", rest, count=1)
        if rest and not text:
            questions.append("What additional requirement follows the final separator?")

    unresolved = " ".join(unresolved_clauses)
    if len(lid_presence) > 1 or len(lid_styles) > 1:
        questions.append("Should the enclosure have a lid, and which single lid style is required?")
        lid_presence.clear()
        lid_styles.clear()
    if re.search(r"\blids?\b", unresolved):
        lid = {"present": None, "style": "unspecified"}
    else:
        lid = {"present": next(iter(lid_presence), None), "style": next(iter(lid_styles), "unspecified")}
    if automatic_ports and lid != {"present": True, "style": "screwed"}:
        questions.append("Should the enclosure use a screwed lid with automatic port cutouts?")

    ports = []
    unresolved_ports = set(re.findall(rf"\b{PORT_TYPE}\b", unresolved))
    for port, sides in port_sides.items():
        if port in excluded_ports:
            questions.append(f"Should the enclosure include or exclude {port.upper()} openings?")
        elif len(sides) > 1:
            questions.append(f"Which side is required for {port.upper()} openings?")
        elif port not in unresolved_ports:
            counts = port_counts.get(port, set())
            if len(counts) > 1:
                questions.append(f"Which single count is required for {port.upper()} openings?")
            else:
                ports.append({
                    "port_type": port,
                    "requested_side": next(iter(sides), "unspecified"),
                    "count": next(iter(counts), None),
                })
    for port in sorted(excluded_ports - port_sides.keys()):
        questions.append(f"Can you confirm that {port.upper()} openings must be excluded? The v0.1 format cannot record port exclusions.")

    if len(mount_counts) > 1:
        questions.append("How many external wall-mount holes should the enclosure have?")
    if len(wall_thicknesses) > 1:
        questions.append("Which single wall thickness in millimeters is required?")

    if re.search(rf"\b{WALL_MOUNT}\b", unresolved):
        mount_counts.clear()
    if "wall thickness" in unresolved:
        wall_thicknesses.clear()

    return {
        "lid": lid,
        "port_requirements": ports,
        "mounting": {"wall_mount_hole_count": next(iter(mount_counts)) if len(mount_counts) == 1 else None},
        "wall_thickness_mm": next(iter(wall_thicknesses)) if len(wall_thicknesses) == 1 else None,
    }


def resolve_board_name(board):
    board = (board or "").strip()
    if PI4_BOARD.fullmatch(board):
        return "raspberry_pi_4"
    for pattern, canonical in KNOWN_UNSUPPORTED_BOARDS:
        if pattern.fullmatch(board):
            return canonical
    return None


def extract_design(request, *, allow_assembly=False):
    """Extract a draft from a Schema-validated request without reading or writing files."""
    questions = []
    board_id = None
    shape = "unspecified"
    requirements = ""
    raw_text = " ".join(request["request_text"].lower().split())
    clean_sentences = []
    has_injection = False
    for sentence in SENTENCE_SPLIT.split(raw_text):
        if PROMPT_INJECTION.search(sentence):
            has_injection = True
        elif sentence.strip():
            clean_sentences.append(sentence.strip())
    if has_injection:
        questions.append(INJECTION_QUESTION)
    text = LEADING_NOISE.sub("", " ".join(clean_sentences)).rstrip(".?!")
    text = TRAILING_PLEASE.sub("", text).rstrip(".,;?!")

    if request.get("language", "en") != "en":
        questions.append("Could you provide the enclosure request in English?")
    else:
        head, *tail = REQUIREMENT_START.split(text, maxsplit=1)
        requirements = tail[0].strip() if tail else ""
        if PROMPT_INJECTION.search(head):
            questions.append(INJECTION_QUESTION)
        if match := ENCLOSURE.fullmatch(head):
            if match["pre_no_lid"] or match["post_no_lid"]:
                requirements = f"no lid; {requirements}" if requirements else "no lid"
            if match["shape"]:
                raw_shape = match["shape"].strip()
                shape = "rectangular" if raw_shape == "rectangular" else "custom"
            board_id = resolve_board_name(match["pre_board"] or match["board"])
        else:
            # Support structured comma/semicolon spec lists (e.g. "Raspberry Pi 4, rectangular case, no lid, ...")
            # while passing any unrecognized chunk to parse_requirements so nothing is silently dropped.
            parts = [part.strip() for part in re.split(r"\s*[;,]\s*", text) if part.strip()]
            boards = set()
            shapes = set()
            extra_reqs = []
            case_seen = False
            for part in parts:
                if m := ENCLOSURE.fullmatch(part):
                    case_seen = True
                    if m["pre_no_lid"] or m["post_no_lid"]:
                        extra_reqs.append("no lid")
                    if m["shape"]:
                        raw_shape = m["shape"].strip()
                        shapes.add("rectangular" if raw_shape == "rectangular" else "custom")
                    b = resolve_board_name(m["pre_board"] or m["board"])
                    if b:
                        boards.add(b)
                elif b := resolve_board_name(part):
                    boards.add(b)
                else:
                    extra_reqs.append(part)
            if case_seen and boards:
                if len(boards) == 1:
                    board_id = next(iter(boards))
                if len(shapes) == 1:
                    shape = next(iter(shapes))
                elif len(shapes) > 1:
                    questions.append("Which single enclosure shape is required?")
                requirements = "; ".join(extra_reqs)
            elif not PROMPT_INJECTION.search(head):
                questions.append("Could you specify the enclosure and board using 'Make a case for Raspberry Pi 4'?")
        if board_id is None:
            questions.append("Which supported board should the enclosure fit? The Mock currently recognizes Raspberry Pi 4.")
        if tail and not requirements:
            questions.append("What features should the enclosure include?")

    design = parse_requirements(requirements, questions, allow_assembly=allow_assembly)
    return {
        "schema_version": "0.1",
        "task_id": request["task_id"],
        "board_id": board_id,
        "case_shape": shape,
        **design,
        "needs_clarification": bool(questions),
        "clarification_questions": list(dict.fromkeys(questions)),
        "assumptions": ["Board dimensions and connector positions require verified reference data."],
    }


def save_design(path, content):
    path.parent.mkdir(parents=True, exist_ok=True)
    stream = path.open("x", encoding="utf-8")
    try:
        with stream:
            stream.write(content)
    except OSError:
        # Only remove a partial file that this process opened successfully.
        path.unlink(missing_ok=True)
        raise


def main(argv=None):
    parser = argparse.ArgumentParser(description="Generate a v0.1 enclosure draft with the rule-based Mock.")
    parser.add_argument("input_file", nargs="?", default=DEFAULT_REQUEST, type=Path)
    parser.add_argument("--output-dir", default=DEFAULT_OUTPUT_DIR, type=Path,
                        help="Output directory, relative to the Agent folder unless absolute.")
    args = parser.parse_args(argv)
    request_path = PROJECT_DIR / args.input_file
    try:
        request = read_json(request_path)
        request_validator = load_validator(PROJECT_DIR / "schemas/request.schema.json")
        request_validator.validate(request)
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]*", request["task_id"]):
            raise ValidationError("task_id must contain only the supported identifier characters")
        output_validator = load_validator(PROJECT_DIR / "schemas/design_spec.schema.json")
    except ValueError as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return 2
    except ValidationError as error:
        print(f"INVALID: {request_path}: {error.message}", file=sys.stderr)
        return 1

    design = extract_design(request)
    try:
        output_validator.validate(design)
    except ValidationError as error:
        print(f"INVALID: Generated design for {request_path}: {error.message}", file=sys.stderr)
        return 1

    output_path = PROJECT_DIR / args.output_dir / f"{request['task_id']}_design_spec.json"
    content = json.dumps(design, indent=2, allow_nan=False)
    try:
        save_design(output_path, content)
    except FileExistsError as error:
        if error.filename == str(output_path):
            print(f"ERROR: Output already exists: {output_path}. Use a fresh --output-dir.", file=sys.stderr)
        else:
            print(f"ERROR: Cannot save {output_path}: {error}", file=sys.stderr)
        return 3
    except OSError as error:
        print(f"ERROR: Cannot save {output_path}: {error}", file=sys.stderr)
        return 3

    print("VALID: Input matches the JSON Schema.")
    print(f"Task ID: {request['task_id']}")
    print(f"Language: {request.get('language', 'en')}")
    print("\nMOCK DESIGN OUTPUT:")
    print(content)
    print(f"\nDesign specification saved successfully!\nFile: {output_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
