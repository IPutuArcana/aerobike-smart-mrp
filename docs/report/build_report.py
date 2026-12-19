"""Build docs/Aerobike_Final_Report.docx from docs/FINAL_REPORT_DRAFT.md.

Usage (from the project root): python docs/report/build_report.py
Needs pandoc on PATH, plus matplotlib and lxml. Open the result in Word once and update the
table of contents (or run docs/report/finish_in_word.ps1).
"""
from __future__ import annotations

import re
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

from lxml import etree

ROOT = Path(__file__).resolve().parents[2]
DOCS = ROOT / "docs"
SRC = DOCS / "FINAL_REPORT_DRAFT.md"
OUT = DOCS / "Aerobike_Final_Report.docx"
CAP_PNG = DOCS / "diagrams" / "capacity_2026.png"
REPLAY_JSON = DOCS / "evidence" / "replay_results.json"
REPLAY_PNG = DOCS / "diagrams" / "replay_cells.png"
DIVISIONS = [("Sales", "Sales: a large dealer order"), ("Production", "Production: assembly line capacity"),
             ("Procurement", "Procurement: supplier delay"),
             ("Warehouse", "Warehouse: short delivery and room limit"),
             ("Finance", "Finance: 3-way match and budget")]
W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
NS = {"w": W}

FIGURES = {
    1: ("docs/diagrams/AsIs_workflow.png", "Current (as-is) workflow in BPMN 2.0, with seven pain points"),
    2: ("docs/diagrams/ToBe_workflow.png", "New (to-be) workflow across five divisions, with six changes"),
    3: ("docs/diagrams/ERD.png", "ERD of the Odoo tables we use and of our planning store"),
    4: ("docs/diagrams/AI_position.png", "Where the three AI parts sit in the flow, the gateway they cannot pass, and where people approve"),
}
MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov"]
DEMAND_2026 = [234, 297, 398, 396, 445, 520, 535, 485, 450, 370, 315]  # evidence/capacity_measurements.txt
LINE_CAPACITY = 360


def capacity_chart() -> None:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    within = [min(d, LINE_CAPACITY) for d in DEMAND_2026]
    above = [max(0, d - LINE_CAPACITY) for d in DEMAND_2026]
    fig, ax = plt.subplots(figsize=(8, 3.6), dpi=200)
    ax.bar(MONTHS, within, color="#2E6FB7", label=f"Within line capacity ({LINE_CAPACITY})")
    ax.bar(MONTHS, above, bottom=within, color="#B5531A", label="Above line capacity")
    for i, d in enumerate(DEMAND_2026):
        ax.text(i, d + 8, str(d), ha="center", fontsize=8, color="#13212E")
    ax.set_ylim(0, 600)
    ax.set_ylabel("Bikes per month")
    ax.spines[["top", "right"]].set_visible(False)
    ax.grid(axis="y", color="#D9D6CC", linewidth=0.6)
    ax.set_axisbelow(True)
    ax.legend(frameon=False, loc="upper left", fontsize=8)
    fig.tight_layout()
    fig.savefig(CAP_PNG)
    plt.close(fig)


def replay_chart() -> None:
    """Figure 5: cells on hand per day under the static and the dynamic rule (replay evidence)."""
    import json
    from datetime import date, timedelta

    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.dates as mdates
    import matplotlib.pyplot as plt
    data = json.loads(REPLAY_JSON.read_text(encoding="utf-8"))
    y, m = map(int, data["window"][0].split("-"))
    days = [date(y, m, 1) + timedelta(days=i) for i in range(len(data["cells_daily"]["static"]))]
    fig, ax = plt.subplots(figsize=(8, 3.6), dpi=200)
    for key, color, label in [("static", "#B5531A", "Static rule (today)"),
                              ("dynamic", "#2E6FB7", "Dynamic rule (our system)")]:
        ax.plot(days, [v / 1000 for v in data["cells_daily"][key]], color=color, linewidth=1.4, label=label)
    ax.axhline(30, color="#13212E", linestyle="--", linewidth=0.8)
    ax.text(days[3], 30.6, "room limit 30,000 cells", fontsize=7, color="#13212E")
    ax.set_ylabel("Cells on hand (thousands)")
    ax.set_ylim(0, 34)
    ax.xaxis.set_major_formatter(mdates.DateFormatter("%b %y"))
    ax.spines[["top", "right"]].set_visible(False)
    ax.grid(axis="y", color="#D9D6CC", linewidth=0.6)
    ax.set_axisbelow(True)
    ax.legend(frameon=False, loc="upper right", fontsize=8)
    fig.tight_layout()
    fig.savefig(REPLAY_PNG)
    plt.close(fig)


def screenshot_rows() -> list[tuple[str, str]]:
    rows = []
    for line in (DOCS / "screenshots" / "README.md").read_text(encoding="utf-8").splitlines():
        m = re.match(r"\| (\d\d\w?)_\S+\.png \| (.+?) \|", line)
        if m:
            name = next((DOCS / "screenshots").glob(m.group(1) + "_*.png")).name
            rows.append((name, m.group(2)))
    return rows


def figure(path: str, caption: str, width: str = "6.4in") -> str:
    return f"![{caption}]({path}){{width={width}}}"


def transform(md: str) -> str:
    lines = md.splitlines()
    assert lines[0].startswith("# "), "report must start with its title"
    body = "\n".join(lines[1:])
    body = re.sub(r"\AFinal report \(draft\).*?\n.*?\n\n", "", body.lstrip("\n"), flags=re.S)
    paras = body.split("\n\n")
    out = []
    pending: str | None = None  # a figure waiting until the list its intro paragraph announces
    for p in paras:
        if pending is not None:
            out.append(p); out.append(pending); pending = None
            continue
        if p.strip() == "---":
            continue
        m = re.match(r"Figure (\d) \(`([^`]+)`\)", p)
        if p.startswith("**The bottleneck is the assembly line"):
            out.append(figure("docs/diagrams/capacity_2026.png",
                              "Figure 6. Bikes needed per month in 2026 (Odoo sale orders) against the line capacity of 360", "6.2in"))
        if p.startswith("**What the replay shows"):
            out.append(figure("docs/diagrams/replay_cells.png",
                              "Figure 5. Lithium cells on hand each day, Dec 2025 to Nov 2026: where the line touches zero, assembly stops", "6.2in"))
        if p.startswith("Appendix: evidence files"):
            out.append(appendix())
            continue
        if m:
            n = int(m.group(1))
            p = p.replace(m.group(0), f"Figure {n}", 1)
            out.append(p)
            fig = figure(FIGURES[n][0], f"Figure {n}. {FIGURES[n][1]}")
            if p.rstrip().endswith(":"):
                pending = fig
            else:
                out.append(fig)
            continue
        out.append(p)
    text = "\n\n".join(out)
    text = text.replace("Screenshots are in `docs/screenshots/` (index in its README):",
                        "Screenshots are in Appendix A:")
    text = text.replace(" -> ", " → ")
    text = text.replace("The sections follow the order the lecturer gave in class on 8 Dec 2026. ", "")
    return text.rstrip().rstrip("-").rstrip() + "\n"


def appendix() -> str:
    parts = ["## Appendix A. Screenshots",
             "Taken on 15 Dec 2026 from the running Odoo 17 (database `aerobike`), each login in its "
             "own browser session. Screenshots 11 to 13 show command-line output saved in `docs/evidence/`."]
    for name, what in screenshot_rows():
        width = "4.6in" if name.startswith("12_") else "5.9in"  # tall terminal capture
        parts.append(figure(f"docs/screenshots/{name}", f"Screenshot {name[:3].rstrip('_')}. {what}", width))
    parts.append("## Appendix B. Division workflows")
    parts.append("One BPMN 2.0 diagram per division. All five share one case life cycle; only the rule, "
                 "the threshold and the approver differ. Each diagram lists the division's rules and controls.")
    for i, (key, caption) in enumerate(DIVISIONS, 1):
        parts.append(figure(f"docs/diagrams/Division_{key}.png", f"Figure B{i}. {caption}"))
    parts.append("## Appendix C. Evidence and source files")
    parts.append("All files are in the project repository: evidence files (`docs/evidence/`), screenshots "
                 "(`docs/screenshots/`), diagrams (`docs/diagrams/`), blueprint (`docs/BLUEPRINT.md`), "
                 "security policy (`docs/SECURITY.md`), capacity study (`docs/CAPACITY.md`), static-against-dynamic "
                 "replay (`docs/evidence/replay_static_vs_dynamic.txt`), scheduler run "
                 "(`docs/evidence/scheduler_watch.txt`) and test report (`docs/TEST_REPORT.md`).")
    return "\n\n".join(parts)


def pandoc(md_text: str, title: str) -> None:
    with tempfile.TemporaryDirectory() as tmp:
        src = Path(tmp) / "report.md"
        src.write_text(md_text, encoding="utf-8")
        cmd = ["pandoc", str(src), "-f", "markdown-implicit_figures+implicit_figures", "-o", str(OUT),
               "--shift-heading-level-by=-1", "--toc", "--toc-depth=2", f"--resource-path={ROOT}",
               "-M", f"title={title}",
               "-M", "subtitle=Final report · ERP course, Track C: Dynamic Demand Planning and Smart MRP",
               "-M", "author=Zulaekha Preshanda, Brandon Jaya Susanto, Nicholas Enfarin, Yan-Jun Lai, I Putu Arcana",
               "-M", "date=December 2026", "-M", "toc-title=Contents"]
        subprocess.run(cmd, check=True)


def el(tag: str, **attrs: str) -> etree._Element:
    e = etree.Element(f"{{{W}}}{tag}")
    for k, v in attrs.items():
        e.set(f"{{{W}}}{k}", v)
    return e


def style_tables(doc: etree._Element) -> None:
    for tbl in doc.iter(f"{{{W}}}tbl"):
        pr = tbl.find("w:tblPr", NS)
        for old in pr.findall("w:tblBorders", NS) + pr.findall("w:tblW", NS):
            pr.remove(old)
        pr.insert(1, el("tblW", w="5000", type="pct"))
        borders = el("tblBorders")
        for side in ("top", "left", "bottom", "right", "insideH", "insideV"):
            borders.append(el(side, val="single", sz="4", space="0", color="BFBFBF"))
        pr.append(borders)
        mar = el("tblCellMar")
        for side in ("top", "bottom"):
            mar.append(el(side, w="40", type="dxa"))
        for side in ("left", "right"):
            mar.append(el(side, w="80", type="dxa"))
        pr.append(mar)
        column_widths(tbl)
        first = tbl.find("w:tr", NS)
        for tc in first.findall("w:tc", NS):
            tcpr = tc.find("w:tcPr", NS)
            if tcpr is None:
                tcpr = el("tcPr"); tc.insert(0, tcpr)
            tcpr.append(el("shd", val="clear", color="auto", fill="F3F1EA"))
            for r in tc.iter(f"{{{W}}}r"):
                rpr = r.find("w:rPr", NS)
                if rpr is None:
                    rpr = el("rPr"); r.insert(0, rpr)
                rpr.insert(0, el("b"))


def column_widths(tbl: etree._Element) -> None:
    """Give each column a share of the page width that follows how much text it holds."""
    rows = tbl.findall("w:tr", NS)
    ncols = len(rows[0].findall("w:tc", NS))
    lengths: list[list[int]] = [[] for _ in range(ncols)]
    for tr in rows:
        for j, tc in enumerate(tr.findall("w:tc", NS)[:ncols]):
            lengths[j].append(len("".join(tc.itertext())))
    weights = [max(0.5 * min(max(l), 45) + 0.5 * min(1.5 * sum(l) / len(l), 45) + 3, 8) for l in lengths]
    pct = [round(5000 * w / sum(weights)) for w in weights]
    grid = tbl.find("w:tblGrid", NS)
    for col, share in zip(grid.findall("w:gridCol", NS), pct):
        col.set(f"{{{W}}}w", str(round(9026 * share / 5000)))
    for tr in rows:
        for tc, share in zip(tr.findall("w:tc", NS), pct):
            tcw = tc.find("w:tcPr/w:tcW", NS)
            if tcw is not None:
                tcw.set(f"{{{W}}}w", str(share)); tcw.set(f"{{{W}}}type", "pct")


def page_breaks_around_toc(doc: etree._Element) -> None:
    body = doc.find("w:body", NS)
    sdt = body.find("w:sdt", NS)
    if sdt is None:
        return
    def brk():
        p = el("p"); r = el("r"); r.append(el("br", type="page")); p.append(r); return p
    sdt.addprevious(brk())
    sdt.addnext(brk())


def fonts(styles: etree._Element) -> None:
    def set_fonts(rpr: etree._Element, face: str) -> None:
        for old in rpr.findall("w:rFonts", NS):
            rpr.remove(old)
        rpr.insert(0, el("rFonts", ascii=face, hAnsi=face, cs=face, eastAsia=face))
    dd = styles.find("w:docDefaults/w:rPrDefault/w:rPr", NS)
    set_fonts(dd, "Calibri")
    for sz in dd.findall("w:sz", NS) + dd.findall("w:szCs", NS):
        dd.remove(sz)
    dd.append(el("sz", val="22")); dd.append(el("szCs", val="22"))
    for st in styles.findall("w:style", NS):
        sid = st.get(f"{{{W}}}styleId")
        rpr = st.find("w:rPr", NS)
        if rpr is None:
            continue
        if sid in {"Title", "Subtitle", "Heading1", "Heading2", "Heading3", "TOCHeading"}:
            set_fonts(rpr, "Cambria")
            for c in rpr.findall("w:color", NS):
                c.set(f"{{{W}}}val", "13212E")
        elif sid in {"BodyText", "FirstParagraph", "Compact", "Author", "Date", "ImageCaption", "TableCaption"}:
            set_fonts(rpr, "Calibri")


A4 = ("11906", "16838")
EMU_IN = 914400
WP = "http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing"
A = "http://schemas.openxmlformats.org/drawingml/2006/main"


def section_break(landscape: bool) -> etree._Element:
    p = el("p"); ppr = el("pPr"); sect = el("sectPr")
    w, h = A4
    sect.append(el("pgSz", w=h, h=w, orient="landscape") if landscape else el("pgSz", w=w, h=h))
    sect.append(el("pgMar", top="1440", right="1440", bottom="1440", left="1440",
                   header="720", footer="720", gutter="0"))
    ppr.append(sect); p.append(ppr)
    return p


def landscape_figures(doc: etree._Element) -> None:
    """Put Figures 1 to 4 and B1 to B5 (wide diagrams) on their own landscape A4 pages, at full width."""
    for docpr in list(doc.iter(f"{{{WP}}}docPr")):
        if not re.match(r"Figure ([1-4]|B\d)\.", docpr.get("descr", "")):
            continue
        para = next(a for a in docpr.iterancestors() if a.tag == f"{{{W}}}p")
        caption = para.getnext()
        inline = docpr.getparent()
        ext = inline.find(f"{{{WP}}}extent")
        cx, cy = int(ext.get("cx")), int(ext.get("cy"))
        ratio = cx / cy
        first_b = docpr.get("descr", "").startswith("Figure B1.")
        max_h = (4.7 if first_b else 5.5) * EMU_IN   # B1 shares its page with the appendix heading
        w = 9.6 * EMU_IN
        h = w / ratio
        if h > max_h:
            h = max_h; w = h * ratio
        for e in [ext] + list(inline.iter(f"{{{A}}}ext")):
            e.set("cx", str(int(w))); e.set("cy", str(int(h)))
        start = para.getprevious().getprevious() if first_b else para   # heading + intro go along
        start.addprevious(section_break(landscape=False))
        caption.addnext(section_break(landscape=True))


def a4_body(doc: etree._Element) -> None:
    body = doc.find("w:body", NS)
    old = body.find("w:sectPr", NS)
    new = section_break(landscape=False).find("w:pPr/w:sectPr", NS)
    if old is not None:
        for child in old:  # keep pandoc's footnote and column settings
            if child.tag not in (f"{{{W}}}pgSz", f"{{{W}}}pgMar"):
                new.append(child)
        body.remove(old)
    body.append(new)


def postprocess() -> None:
    with zipfile.ZipFile(OUT) as z:
        items = {n: z.read(n) for n in z.namelist()}
    doc = etree.fromstring(items["word/document.xml"])
    style_tables(doc)
    page_breaks_around_toc(doc)
    a4_body(doc)
    landscape_figures(doc)
    items["word/document.xml"] = etree.tostring(doc, xml_declaration=True, encoding="UTF-8", standalone=True)
    styles = etree.fromstring(items["word/styles.xml"])
    fonts(styles)
    items["word/styles.xml"] = etree.tostring(styles, xml_declaration=True, encoding="UTF-8", standalone=True)
    with zipfile.ZipFile(OUT, "w", zipfile.ZIP_DEFLATED) as z:
        for n, data in items.items():
            if not n.endswith("/"):
                z.writestr(n, data)


def main() -> int:
    md = SRC.read_text(encoding="utf-8")
    title = md.splitlines()[0][2:].strip()
    capacity_chart()
    replay_chart()
    pandoc(transform(md), title)
    postprocess()
    print(f"written {OUT}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
