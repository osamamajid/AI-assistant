"""Writes simple Word, Excel and PowerPoint files without needing Office or extra libraries."""
from __future__ import annotations

import re
import zipfile
from pathlib import Path
from xml.sax.saxutils import escape

_HEAD = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
_REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_PKG = "http://schemas.openxmlformats.org/package/2006"
_TYPE = "application/vnd.openxmlformats-officedocument."


def _arabic(text: str) -> bool:
    return bool(re.search("[\u0600-\u06ff]", text))


def _clean(text: str) -> str:
    return escape(re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", text))


def _rels(*links) -> str:
    return (f'<Relationships xmlns="{_PKG}/relationships">' + "".join(
        f'<Relationship Id="rId{i}" Type="{_REL}/{kind}" Target="{target}"/>' for i, (kind, target) in enumerate(links, 1))
        + "</Relationships>")


def _write(path: Path, main: str, parts: dict, types: dict) -> None:
    parts = {"_rels/.rels": _rels(("officeDocument", main)), **parts}
    parts["[Content_Types].xml"] = (
        f'<Types xmlns="{_PKG}/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.'
        'relationships+xml"/><Default Extension="xml" ContentType="application/xml"/>' + "".join(
            f'<Override PartName="/{name}" ContentType="{_TYPE}{kind}+xml"/>' for name, kind in types.items()) + "</Types>")
    with zipfile.ZipFile(path, "x", zipfile.ZIP_DEFLATED) as z:  # "x": never over an existing file
        for name, xml in parts.items():
            z.writestr(name, _HEAD + xml)


def word(path: Path, text: str) -> None:
    body = ""
    for line in text.split("\n"):
        rtl = _arabic(line or path.stem)
        body += (f'<w:p>{"<w:pPr><w:bidi/></w:pPr>" if rtl else ""}<w:r>'
                 f'<w:rPr>{"<w:rtl/>" if rtl else ""}</w:rPr><w:t xml:space="preserve">{_clean(line)}</w:t></w:r></w:p>')
    size = ('<w:rPr><w:rFonts w:ascii="Calibri" w:hAnsi="Calibri" w:cs="Arial"/><w:sz w:val="28"/><w:szCs w:val="28"/></w:rPr>')
    ns = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
    _write(path, "word/document.xml", {
        "word/document.xml": f"<w:document {ns}><w:body>{body}</w:body></w:document>",
        "word/_rels/document.xml.rels": _rels(("styles", "styles.xml"), ("settings", "settings.xml")),
        "word/styles.xml": f"<w:styles {ns}><w:docDefaults><w:rPrDefault>{size}</w:rPrDefault></w:docDefaults></w:styles>",
        # without this Word opens the file in compatibility mode
        "word/settings.xml": f'<w:settings {ns}><w:compat><w:compatSetting w:name="compatibilityMode" '
                             'w:uri="http://schemas.microsoft.com/office/word" w:val="15"/></w:compat></w:settings>',
    }, {"word/document.xml": "wordprocessingml.document.main", "word/styles.xml": "wordprocessingml.styles",
        "word/settings.xml": "wordprocessingml.settings"})


def excel(path: Path, text: str) -> None:
    """Each line is a row; commas separate its cells."""
    rows = ""
    for line in filter(str.strip, text.split("\n")):
        cells = ""
        for cell in re.split(r"\s*[،,;؛\t]\s*", line.strip()):
            plain = cell.translate(str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789"))
            cells += (f"<c><v>{plain}</v></c>" if re.fullmatch(r"-?(0|[1-9]\d{0,14})(\.\d+)?", plain) else
                      f'<c t="inlineStr"><is><t xml:space="preserve">{_clean(cell)}</t></is></c>')
        rows += f"<row>{cells}</row>"
    rtl = ' rightToLeft="1"' if _arabic(text or path.stem) else ""
    ns = 'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"'
    _write(path, "xl/workbook.xml", {
        "xl/workbook.xml": f'<workbook {ns} xmlns:r="{_REL}"><sheets><sheet name="1" sheetId="1" r:id="rId1"/></sheets></workbook>',
        "xl/_rels/workbook.xml.rels": _rels(("worksheet", "worksheets/sheet1.xml")),
        "xl/worksheets/sheet1.xml": f'<worksheet {ns}><sheetViews><sheetView workbookViewId="0"{rtl}/></sheetViews>'
                                    f'<sheetFormatPr defaultColWidth="16" defaultRowHeight="15"/><sheetData>{rows}</sheetData></worksheet>',
    }, {"xl/workbook.xml": "spreadsheetml.sheet.main", "xl/worksheets/sheet1.xml": "spreadsheetml.worksheet"})


_P = ('xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
      f'xmlns:r="{_REL}" xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main"')
_TREE = ('<p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr><p:grpSpPr><a:xfrm><a:off x="0" y="0"/>'
         '<a:ext cx="0" cy="0"/><a:chOff x="0" y="0"/><a:chExt cx="0" cy="0"/></a:xfrm></p:grpSpPr>')


def _box(n: int, kind: str, y: int, h: int, lines: list[str], size: int) -> str:
    paras = "".join(f'<a:p>{"<a:pPr algn=%sr%s rtl=%s1%s/>" % (("&",) * 4) if _arabic(t) else ""}'.replace("&", '"')
                    + (f'<a:r><a:rPr lang="{"ar-SA" if _arabic(t) else "en-US"}" sz="{size}"/><a:t>{_clean(t)}</a:t></a:r>' if t else "")
                    + "</a:p>" for t in lines or [""])
    return (f'<p:sp><p:nvSpPr><p:cNvPr id="{n}" name="{kind} {n}"/><p:cNvSpPr><a:spLocks noGrp="1"/></p:cNvSpPr>'
            f'<p:nvPr><p:ph type="{kind}"{"" if kind == "title" else " idx=%s1%s" % ((chr(34),) * 2)}/></p:nvPr></p:nvSpPr>'
            f'<p:spPr><a:xfrm><a:off x="838200" y="{y}"/><a:ext cx="10515600" cy="{h}"/></a:xfrm>'
            '<a:prstGeom prst="rect"><a:avLst/></a:prstGeom></p:spPr>'
            f'<p:txBody><a:bodyPr><a:normAutofit/></a:bodyPr><a:lstStyle/>{paras}</p:txBody></p:sp>')


def powerpoint(path: Path, text: str) -> None:
    """A title slide, then one slide for each line of text."""
    lines = [t.strip() for t in text.split("\n") if t.strip()]
    slides = [_box(2, "title", 2300000, 1500000, [path.stem], 5400)]
    slides += [_box(2, "title", 365125, 1325563, [path.stem], 3600) + _box(3, "body", 1825625, 4351338, [t], 2800) for t in lines]
    blank = _box(2, "title", 365125, 1325563, [], 4400) + _box(3, "body", 1825625, 4351338, [], 2800)
    cmap = ("bg1=lt1 tx1=dk1 bg2=lt2 tx2=dk2 accent1=accent1 accent2=accent2 accent3=accent3 accent4=accent4 accent5=accent5 "
            "accent6=accent6 hlink=hlink folHlink=folHlink")
    cmap = " ".join('%s="%s"' % tuple(pair.split("=")) for pair in cmap.split())
    colors = dict(dk1="1F1A17", lt1="FFFFFF", dk2="5B4636", lt2="F4EEE7", accent1="C57A3B", accent2="7A8F5A", accent3="4F7C8A",
                  accent4="D9A441", accent5="8A5A7A", accent6="6B6B6B", hlink="2F6F9F", folHlink="7A5A8A")
    fill = '<a:solidFill><a:schemeClr val="phClr"/></a:solidFill>'
    font = '<a:latin typeface="Calibri"/><a:ea typeface=""/><a:cs typeface="Arial"/>'
    theme = ('<a:theme xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" name="Moawin"><a:themeElements><a:clrScheme name="m">'
             + "".join(f'<a:{k}><a:srgbClr val="{v}"/></a:{k}>' for k, v in colors.items())
             + f'</a:clrScheme><a:fontScheme name="m"><a:majorFont>{font}</a:majorFont><a:minorFont>{font}</a:minorFont></a:fontScheme>'
             f'<a:fmtScheme name="m"><a:fillStyleLst>{fill * 3}</a:fillStyleLst><a:lnStyleLst>' + f'<a:ln w="9525">{fill}</a:ln>' * 3
             + '</a:lnStyleLst><a:effectStyleLst>' + "<a:effectStyle><a:effectLst/></a:effectStyle>" * 3
             + f'</a:effectStyleLst><a:bgFillStyleLst>{fill * 3}</a:bgFillStyleLst></a:fmtScheme></a:themeElements></a:theme>')
    count = range(1, len(slides) + 1)
    parts = {
        "ppt/presentation.xml": f'<p:presentation {_P}><p:sldMasterIdLst><p:sldMasterId id="2147483648" r:id="rId1"/></p:sldMasterIdLst>'
                                "<p:sldIdLst>" + "".join(f'<p:sldId id="{255 + i}" r:id="rId{i + 1}"/>' for i in count)
                                + '</p:sldIdLst><p:sldSz cx="12192000" cy="6858000"/><p:notesSz cx="6858000" cy="9144000"/></p:presentation>',
        "ppt/_rels/presentation.xml.rels": _rels(("slideMaster", "slideMasters/slideMaster1.xml"),
                                                 *(("slide", f"slides/slide{i}.xml") for i in count)),
        "ppt/slideMasters/slideMaster1.xml": f'<p:sldMaster {_P}><p:cSld><p:bg><p:bgPr><a:solidFill><a:schemeClr val="bg1"/></a:solidFill>'
                                             f"<a:effectLst/></p:bgPr></p:bg><p:spTree>{_TREE}{blank}</p:spTree></p:cSld><p:clrMap {cmap}/>"
                                             '<p:sldLayoutIdLst><p:sldLayoutId id="2147483649" r:id="rId1"/></p:sldLayoutIdLst></p:sldMaster>',
        "ppt/slideMasters/_rels/slideMaster1.xml.rels": _rels(("slideLayout", "../slideLayouts/slideLayout1.xml"),
                                                              ("theme", "../theme/theme1.xml")),
        "ppt/slideLayouts/slideLayout1.xml": f'<p:sldLayout {_P} type="obj"><p:cSld name="m"><p:spTree>{_TREE}{blank}</p:spTree></p:cSld>'
                                             "<p:clrMapOvr><a:masterClrMapping/></p:clrMapOvr></p:sldLayout>",
        "ppt/slideLayouts/_rels/slideLayout1.xml.rels": _rels(("slideMaster", "../slideMasters/slideMaster1.xml")),
        "ppt/theme/theme1.xml": theme,
    }
    types = {"ppt/presentation.xml": "presentationml.presentation.main", "ppt/theme/theme1.xml": "theme",
             "ppt/slideMasters/slideMaster1.xml": "presentationml.slideMaster",
             "ppt/slideLayouts/slideLayout1.xml": "presentationml.slideLayout"}
    for i, shapes in enumerate(slides, 1):
        parts[f"ppt/slides/slide{i}.xml"] = (f"<p:sld {_P}><p:cSld><p:spTree>{_TREE}{shapes}</p:spTree></p:cSld>"
                                             "<p:clrMapOvr><a:masterClrMapping/></p:clrMapOvr></p:sld>")
        parts[f"ppt/slides/_rels/slide{i}.xml.rels"] = _rels(("slideLayout", "../slideLayouts/slideLayout1.xml"))
        types[f"ppt/slides/slide{i}.xml"] = "presentationml.slide"
    _write(path, "ppt/presentation.xml", parts, types)
