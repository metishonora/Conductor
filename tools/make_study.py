"""Regenerate the two fictional AUTOSAR specifications with ReportLab (development only)."""

from pathlib import Path

from reportlab.lib.colors import HexColor
from reportlab.pdfbase.pdfmetrics import stringWidth
from reportlab.pdfgen import canvas

BASE = Path(__file__).resolve().parents[1] / "examples/study"
INK, MUTED, LINE, BLUE, PALE = "#142C40", "#536A7C", "#C9D7DF", "#006452", "#ECF5F2"
WIDTH, HEIGHT = 612, 792


def chapters(new):
    return [
        (
            "Common",
            [
                ("SYS-001", "Rule", "Evaluate control logic every 10 ms."),
                ("SYS-002", "Rule", "All Boolean outputs use 0 for false and 1 for true."),
            ],
            "Shared rules apply to all five components.",
        ),
        (
            "SW-C SignalRx",
            [
                ("RX-001", "Role", "Check frame freshness and expose reception validity."),
                ("RX-010", "Input", "FrameCrcOk | Boolean | bus frame check"),
                ("RX-020", "Output", "RxValid | Boolean | reception validity"),
                (
                    "RX-030",
                    "Rule",
                    f"Clear RxValid at age >= {400 if new else 500} ms after the last valid frame.",
                ),
                *([("RX-030", "Rule", "Keep RxValid true until age reaches 500 ms.")] if new else []),
                ("RX-040", "State", "Listening -> Tracking on the first valid frame."),
                ("RX-050", "Rule", "Latch a debug flag for the remainder of the ignition cycle."),
                ("RX-060", "State", "Tracking -> Listening when RxValid becomes false."),
            ],
            "Frame age is measured in milliseconds.",
        ),
        (
            "SW-C LightCtrl",
            [
                ("LC-001", "Role", "Control the automatic lighting request."),
                ("LC-010", "Input", "RxValid | Boolean | from SignalRx"),
                ("LC-011", "Input", "LampMode | enum | driver selection"),
                ("LC-020", "Output", "AutoLamp | Boolean | automatic light request"),
                ("LC-030", "Rule", "Set AutoLamp only when RxValid is true and LampMode is AUTO."),
                ("LC-040", "State", "Active -> Off when RxValid becomes false."),
            ],
            "Use the port value supplied by the receiving component.",
        ),
        (
            "SW-C Dimmer",
            [
                ("DIM-001", "Role", "Limit backlight intensity under low supply voltage."),
                ("DIM-010", "Input", "SupplyMv | uint16 | supply voltage in mV"),
                ("DIM-020", "Output", "Brightness | uint8 | backlight percentage"),
                ("DIM-030", "State", "Normal -> Limited below 9000 mV."),
                (
                    "DIM-040",
                    "State",
                    f"Limited -> Normal after {3 if new else 1} s at or above 9500 mV.",
                ),
                *(
                    ([("DIM-050", "Rule", "Cap Brightness at 30 percent while Limited.")])
                    if new
                    else [("DIM-060", "Rule", "Record the supply minimum at shutdown.")]
                ),
            ],
            "Thresholds are compared to the filtered supply.",
        ),
        (
            "SW-C DoorLock",
            [
                ("DL-001", "Role", "Request automatic locking when the vehicle moves."),
                ("DL-010", "Input", "SpeedKph | uint16 | vehicle speed"),
                ("DL-011", "Input", "DoorClosed | Boolean | door contact"),
                ("DL-020", "Output", "LockRequest | Boolean | central locking request"),
                ("DL-030", "State", "Unlocked -> Locked when DoorClosed is true and SpeedKph > 15."),
                ("DL-040", "Rule", "See the state diagram on the following page for service mode."),
            ],
            "The service path is defined by the drawing.",
        ),
        ("SW-C DoorLock", [], "State diagram for the service path."),
        (
            "SW-C MirrorCtrl",
            [
                ("MIR-001", "Role", "Fold the exterior mirrors on a park request."),
                ("MIR-010", "Input", "ParkRequest | Boolean | driver park request"),
                ("MIR-020", "Output", "MirrorFold | Boolean | fold command"),
                (
                    "MIR-030",
                    "State",
                    "Open -> Folded after ParkRequest stays true for "
                    + ("TBD" if new else "200")
                    + " ms.",
                ),
                ("MIR-040", "Rule", "Clear MirrorFold automatically at the end of the cycle."),
                *([("MIR-050", "Note", "Diagnostic label spelling is TBD.")] if new else []),
            ],
            "A diagnostic label has no effect on the fold command.",
        ),
    ]


def make(version):
    new = version == "2.0"
    target = BASE / "pdf" / ("Beacon " + version + ".pdf")
    target.parent.mkdir(parents=True, exist_ok=True)
    pdf = canvas.Canvas(str(target), pagesize=(WIDTH, HEIGHT), invariant=1)
    pdf.setTitle("Beacon | Functional specification " + version)
    pdf.setAuthor("Conductor | Synthetic data")
    pages = []

    def text(x, y, value, size=10, color=INK, font="Helvetica", width=None, struck=False):
        w = stringWidth(value, font, size)
        if width:
            assert w <= width, (value, w)
        pdf.setFillColor(HexColor(color))
        pdf.setFont(font, size)
        pdf.drawString(x, HEIGHT - y, value)
        if struck:
            rule(x, y - size * 0.32, x + w, y - size * 0.32, "#963F31", 1.2)

    def rule(x1, y1, x2, y2, color=LINE, stroke=0.7):
        pdf.setStrokeColor(HexColor(color))
        pdf.setLineWidth(stroke)
        pdf.line(x1, HEIGHT - y1, x2, HEIGHT - y2)

    def box(x, y, w, h, color):
        pdf.setFillColor(HexColor(color))
        pdf.rect(x, HEIGHT - y - h, w, h, fill=1, stroke=0)

    def arrow(x1, x2, y):
        head = 10 if x1 < x2 else -10
        rule(x1, y, x2, y, BLUE, 2)
        rule(x2 - head, y - 6, x2, y, BLUE, 2)
        rule(x2 - head, y + 6, x2, y, BLUE, 2)

    for page, (title, rows, note) in enumerate(chapters(new), 1):
        header = "BEACON    /    FUNCTIONAL SPECIFICATION"
        revision = "REV   " + version
        heading = f"{page}. {title}"
        lines = [header + " " + revision, heading, "Note " + note]
        box(44, 41, 6, 15, BLUE)
        text(59, 52, header, 9, BLUE, "Helvetica-Bold")
        text(517, 52, revision, 9, MUTED, "Helvetica-Bold")
        rule(44, 73, 568, 73)
        text(44, 124, heading, 26, INK, "Helvetica-Bold")
        text(45, 150, "Note  " + note, 11, MUTED)
        if rows:
            box(44, 184, 524, 32, INK)
            columns = (55, 136, 201)
            for x, label in zip(columns, ("ID", "KIND", "DEFINITION")):
                text(x, 204, label, 9, "#FFFFFF", "Helvetica-Bold")
            lines.append("ID KIND DEFINITION")
            for n, row in enumerate(rows):
                y = 216 + n * 49
                struck = new and row[0] == "RX-050"
                if n % 2 == 0:
                    box(44, y, 524, 49, "#F2F6F8")
                for x, value, size, color, font, w in zip(
                    columns,
                    row,
                    (10, 10, 10.5),
                    (BLUE, MUTED, INK),
                    ("Courier-Bold", "Helvetica", "Helvetica"),
                    (76, 58, 354),
                ):
                    text(x, y + 29, value, size, color, font, w, struck)
                rule(44, y + 49, 568, y + 49)
                line = " ".join(row)
                lines.append("~~" + line + "~~" if struck else line)
        if page == 1:
            text(44, 376, "Component index", 17, INK, "Helvetica-Bold")
            lines.append("Component index")
            for n, (name, number) in enumerate(
                (
                    ("SignalRx", "02"),
                    ("LightCtrl", "03"),
                    ("Dimmer", "04"),
                    ("DoorLock", "05 - 06"),
                    ("MirrorCtrl", "07"),
                )
            ):
                y = 419 + n * 47
                text(45, y, "Index", 10, MUTED)
                text(136, y, name, 12, INK, "Helvetica-Bold")
                text(509, y, number, 11, BLUE, "Courier-Bold")
                rule(44, y + 13, 568, y + 13)
                lines.append("Index " + name + " " + number)
        if page == 6:
            for x, name in ((54, "Locked"), (389, "Service")):
                box(x, 304, 169, 102, PALE)
                rule(x, 304, x + 169, 304, BLUE, 2)
                text(x + 57, 360, name, 15, INK, "Helvetica-Bold")
            arrow(366, 246, 355) if new else arrow(246, 366, 355)
            lines.append("Locked Service")
            text(45, 508, "Figure 1    Service transition", 12, BLUE, "Helvetica-Bold")
            lines.append("Figure 1 Service transition")
        rule(44, 719, 568, 719)
        text(44, 744, "SYNTHETIC DATA    /    NOT FOR VEHICLE USE", 8.5, MUTED, "Helvetica-Bold")
        text(525, 744, f"{page:02} / 07", 9, MUTED, "Courier")
        lines.append(f"SYNTHETIC DATA / NOT FOR VEHICLE USE {page:02} / 07")
        pages.append("\n".join(lines) + "\n")
        pdf.showPage()
    pdf.save()
    output = BASE / "text" / ("Beacon " + version + ".txt")
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_bytes("\f".join(pages).encode("utf-8"))


if __name__ == "__main__":
    for release in ("1.0", "2.0"):
        make(release)
