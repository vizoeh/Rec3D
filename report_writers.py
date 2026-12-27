"""
Do conteúdo do relatório (report.build) para as páginas da tela, o PDF e o Word.

A tela e o PDF desenham o mesmo QTextDocument, montado em px de impressão: o que se vê é o que sai.
"""
import io
import os
from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QMarginsF, QRectF, QSizeF, Qt, QUrl
from PySide6.QtGui import (QAbstractTextDocumentLayout, QBrush, QColor, QFont, QPageLayout, QPageSize, QPainter, QPalette,
                           QPdfWriter, QTextBlockFormat, QTextCharFormat, QTextCursor, QTextDocument, QTextFormat,
                           QTextFrameFormat, QTextImageFormat, QTextLength, QTextTableFormat)

import help_window
from i18n import mark, tr
from report import DPI, MARGIN, PAPERS, SMALL, Heading, Paragraph, Picture, Table, font_pixels, page_pixels, text_width
from report_charts import INK, MUTED

WARNING = '#a34a00'
LINE = '#a9b1ae'
HEADING_SIZES = (1.8, 1.3, 1.1)
WORD_MISSING = mark("Para exportar em Word, instale o pacote python-docx: abra o terminal e rode\n\npip install python-docx")


class WriteError(Exception):
    """O arquivo não pôde ser gravado. O texto já é para o usuário."""


@dataclass
class Pages:
    document: QTextDocument
    size: tuple             # (largura, altura) da página em px de impressão
    starts: list            # Onde cada parte do conteúdo começa: (página, y)
    footer: str
    footer_font: QFont

    @property
    def count(self):
        return self.document.pageCount()

    def paint(self, painter, page):
        """Desenha uma página, com o canto dela em (0, 0)."""
        width, height = self.size
        painter.save()
        painter.setClipRect(QRectF(0, 0, width, height), Qt.IntersectClip)
        painter.setFont(self.footer_font)
        painter.setPen(QColor(MUTED))
        side, band = MARGIN / 25.4 * DPI, 0.75 * MARGIN / 25.4 * DPI
        area = QRectF(side, height - band, width - 2 * side, band / 2)
        painter.drawText(area, Qt.AlignLeft | Qt.AlignVCenter, self.footer)
        painter.drawText(area, Qt.AlignRight | Qt.AlignVCenter, f"{page + 1} / {self.count}")
        painter.translate(0, -page * height)
        context = QAbstractTextDocumentLayout.PaintContext()
        context.clip = QRectF(0, page * height, width, height)
        context.palette.setColor(QPalette.Text, QColor(INK))    # O modo escuro não vai para o papel
        painter.setClipRect(context.clip, Qt.IntersectClip)
        self.document.documentLayout().draw(painter, context)
        painter.restore()


class _Builder:
    def __init__(self, page):
        self.page, self.line = page, font_pixels(page)
        self.document = QTextDocument()
        self.document.setUndoRedoEnabled(False)
        self.document.setPageSize(QSizeF(*page_pixels(page)))
        self.document.setDocumentMargin(round(MARGIN / 25.4 * DPI))
        self.document.setDefaultFont(self.font())
        self.cursor = QTextCursor(self.document)
        self.empty = True
        self.together = []      # Pares de posições que devem ficar na mesma página
        self.pictures = 0

    def font(self, factor=1.0, bold=False):
        font = QFont(self.page['font'])
        font.setPixelSize(font_pixels(self.page, factor))
        font.setBold(bold)
        return font

    def style(self, factor=1.0, bold=False, color=INK):
        style = QTextCharFormat()
        style.setFont(self.font(factor, bold))
        style.setForeground(QColor(color))
        return style

    def block(self, before=0.0, after=0.4, align=Qt.AlignLeft):
        """Começa um parágrafo. before e after em linhas de texto. Devolve a posição dele."""
        layout = QTextBlockFormat()
        layout.setTopMargin(0 if self.empty else before * self.line)
        layout.setBottomMargin(after * self.line)
        layout.setAlignment(align)
        if self.empty:
            self.cursor.setBlockFormat(layout)
        else:
            self.cursor.insertBlock(layout)
        self.empty = False
        return self.cursor.position()

    def add(self, item):
        """
        Escreve um item e devolve onde ele começou. shown é onde está a primeira linha que importa dele: a de
        uma tabela vem depois do cabeçalho.
        """
        self.shown = None
        if isinstance(item, Heading):
            start = self.block(1.2 if item.level else 0, 0.4)
            self.cursor.insertText(item.text, self.style(HEADING_SIZES[item.level], True))
        elif isinstance(item, Paragraph):
            start = self.block(0, 0.6)
            small = item.kind != 'text'
            self.cursor.insertText(item.text, self.style(SMALL if small else 1.0, False, {
                'note': MUTED, 'warning': WARNING}.get(item.kind, INK)))
        elif isinstance(item, Picture):
            start = self.picture(item)
        else:
            start = self.table(item)
        self.shown = self.shown or start
        return start

    def picture(self, item):
        start = self.block(0.4, 0.2, Qt.AlignHCenter)
        self.pictures += 1
        url = QUrl(f"imagem:{self.pictures}")
        self.document.addResource(QTextDocument.ImageResource, url, item.image)
        layout = QTextImageFormat()
        layout.setName(url.toString())
        # A imagem e a legenda precisam caber em uma página
        limit = page_pixels(self.page)[1] - 2 * MARGIN / 25.4 * DPI - 8 * self.line
        width = min(item.width * text_width(self.page), limit * item.image.width() / item.image.height())
        layout.setWidth(width)
        layout.setHeight(width * item.image.height() / item.image.width())
        self.cursor.insertImage(layout)
        if item.caption:
            caption = self.block(0, 0.8, Qt.AlignHCenter)
            self.cursor.insertText(item.caption, self.style(SMALL, False, MUTED))
            self.together.append((start, caption))
        return start

    def table(self, item):
        start = self.block(0, 0)        # O Qt põe um parágrafo antes e outro depois da tabela; ficam sem altura
        self.cursor.setBlockCharFormat(self.style(0.05))
        layout = QTextTableFormat()
        layout.setCellSpacing(0)
        layout.setBorder(0)
        layout.setBorderCollapse(True)
        layout.setHeaderRowCount(1)
        layout.setWidth(QTextLength(QTextLength.PercentageLength, 100))
        layout.setBottomMargin(0.4 * self.line)
        rows = [item.header, *item.rows]
        table = self.cursor.insertTable(len(rows), len(item.header), layout)
        thick, thin = max(1, round(self.line / 14)), max(1, round(self.line / 28))
        for i, row in enumerate(rows):
            for j, text in enumerate(row):
                cell = table.cellAt(i, j)
                look = cell.format().toTableCellFormat()
                look.setFont(self.font(SMALL))      # Dá a altura de uma célula vazia
                look.setTopPadding(0.22 * self.line)
                look.setBottomPadding(0.22 * self.line)
                look.setLeftPadding(0.5 * self.line if j else 0.1 * self.line)
                look.setRightPadding(0.1 * self.line)
                look.setBottomBorderStyle(QTextFrameFormat.BorderStyle_Solid)
                strong = i in (0, len(rows) - 1) or item.footer and i == len(rows) - 1 - item.footer
                look.setBottomBorder(thick if strong else thin)
                look.setBottomBorderBrush(QBrush(QColor(INK if strong else LINE)))
                if i == 0:
                    look.setTopBorderStyle(QTextFrameFormat.BorderStyle_Solid)
                    look.setTopBorder(thick)
                    look.setTopBorderBrush(QBrush(QColor(INK)))
                cell.setFormat(look)
                cursor = cell.firstCursorPosition()
                align = QTextBlockFormat()
                align.setAlignment(Qt.AlignRight if item.numeric[j] else Qt.AlignLeft)
                cursor.setBlockFormat(align)
                cursor.insertText(text, self.style(SMALL, i == 0))
        # O cabeçalho não fica sozinho no fim da página
        self.shown = table.cellAt(min(1, len(rows) - 1), 0).firstPosition()
        self.together.append((start, self.shown))
        self.cursor.movePosition(QTextCursor.End)
        self.cursor.setBlockCharFormat(self.style(0.05))
        self.cursor.setBlockFormat(QTextBlockFormat())
        return start

    def place(self, position):
        """(página, y na página) de uma posição do texto."""
        block = self.document.findBlock(position)
        top = self.document.documentLayout().blockBoundingRect(block).top()
        layout = block.layout()
        if layout.lineCount():      # A linha pode ter descido para a página seguinte, sem o parágrafo
            top += layout.lineAt(0).y()
        height = page_pixels(self.page)[1]
        return int(top // height), top % height

    def break_before(self, position):
        cursor = QTextCursor(self.document.findBlock(position))
        layout = QTextBlockFormat()
        layout.setPageBreakPolicy(QTextFormat.PageBreak_AlwaysBefore)
        cursor.mergeBlockFormat(layout)


def lay_out(parts, page, breaks=(), footer=""):
    """
    Pages com o conteúdo de report.build().
    breaks: índices das partes que começam em página nova.
    """
    builder = _Builder(page)
    starts = []
    for index, part in enumerate(parts):
        previous = first = None
        for item in part:
            start = builder.add(item)
            first = start if first is None else first
            if isinstance(previous, Heading):       # Um título não fica sozinho no fim da página
                builder.together.append((before, builder.shown))
            previous, before = item, start
        starts.append(first)
        if index in breaks and first is not None:
            builder.break_before(first)
    # Cada quebra empurra o que vem depois, então os pares são conferidos na ordem do texto
    for start, end in sorted(builder.together):
        if builder.place(start)[0] != builder.place(end)[0]:
            builder.break_before(start)
    places, last = [], (0, 0.0)
    for start in starts:
        last = last if start is None else builder.place(start)
        places.append(last)
    return Pages(builder.document, page_pixels(page), places, footer, builder.font(SMALL))


def _replace(path, write):
    """write(caminho provisório) e, se deu certo, põe no lugar: um erro não estraga o arquivo que já existia."""
    path = Path(path)
    partial = path.with_name(f"{path.stem}.parcial{path.suffix}")
    try:
        write(partial)
        os.replace(partial, path)
    except PermissionError as error:
        raise WriteError(tr("O arquivo não pôde ser gravado. Ele está aberto em outro programa?")) from error
    except OSError as error:
        raise WriteError(tr("O arquivo não pôde ser gravado: {error}", error=error)) from error
    finally:
        partial.unlink(missing_ok=True)


def write_pdf(path, pages, page, title):
    def write(target):
        # A pasta é testada antes: o Qt não diz por que não conseguiu gravar
        with open(target, 'wb'):
            pass
        writer = QPdfWriter(str(target))
        writer.setResolution(DPI)
        writer.setTitle(title)
        writer.setCreator(f"Rec3D {help_window.VERSION}")
        size = QPageSize(QSizeF(*PAPERS[page['paper']]), QPageSize.Millimeter)
        writer.setPageLayout(QPageLayout(size, QPageLayout.Landscape if page['landscape'] else QPageLayout.Portrait,
                                         QMarginsF(0, 0, 0, 0)))
        painter = QPainter()
        if not painter.begin(writer):
            raise OSError(tr("o PDF não pôde ser criado"))
        painter.setRenderHint(QPainter.LosslessImageRendering)      # Uma foto medida não perde detalhe
        try:
            for index in range(pages.count):
                if index and not writer.newPage():
                    raise OSError(tr("disco cheio?"))
                pages.paint(painter, index)
        finally:
            painter.end()

    _replace(path, write)


# Word

def _png(image):
    data = QByteArray()
    buffer = QBuffer(data)
    buffer.open(QIODevice.WriteOnly)
    image.save(buffer, 'PNG')
    return io.BytesIO(bytes(data))


def _word_field(paragraph, code):
    """Número que o Word calcula: PAGE ou NUMPAGES."""
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    for kind in ('begin', None, 'end'):
        run = paragraph.add_run()
        if kind:
            element = OxmlElement('w:fldChar')
            element.set(qn('w:fldCharType'), kind)
        else:
            element = OxmlElement('w:instrText')
            element.set(qn('xml:space'), 'preserve')
            element.text = code
        run._r.append(element)


def _word_borders(cell, **sides):
    """sides: top e bottom, em oitavos de ponto."""
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    borders = OxmlElement('w:tcBorders')
    for side in ('top', 'bottom'):
        if side in sides:
            element = OxmlElement(f'w:{side}')
            for key, value in (('val', 'single'), ('sz', str(sides[side])), ('space', '0'),
                               ('color', (INK if sides[side] > 4 else LINE).lstrip('#'))):
                element.set(qn(f'w:{key}'), value)
            borders.append(element)
    cell._tc.get_or_add_tcPr().append(borders)


def write_docx(path, parts, page, breaks=(), footer=""):
    try:
        import docx
        from docx.enum.section import WD_ORIENT
        from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_TAB_ALIGNMENT
        from docx.oxml import OxmlElement
        from docx.oxml.ns import qn
        from docx.shared import Mm, Pt, RGBColor
    except ImportError as error:
        raise WriteError(tr(WORD_MISSING)) from error

    document = docx.Document()
    section = document.sections[0]
    width, height = PAPERS[page['paper']]
    if page['landscape']:
        width, height, section.orientation = height, width, WD_ORIENT.LANDSCAPE
    section.page_width, section.page_height = Mm(width), Mm(height)
    section.left_margin = section.right_margin = section.top_margin = section.bottom_margin = Mm(MARGIN)
    inside = width - 2 * MARGIN

    def set_style(name, size, bold=None, color=INK, before=0.0, after=0.4):
        style = document.styles[name]
        style.font.name, style.font.size, style.font.bold = page['font'], Pt(size), bold
        style.font.color.rgb = RGBColor.from_string(color.lstrip('#').upper())
        # Os títulos do modelo do Word usam a letra do tema, que passa na frente do nome
        fonts = style.element.get_or_add_rPr().get_or_add_rFonts()
        for key in list(fonts.attrib):
            if 'Theme' in key:
                del fonts.attrib[key]
        fonts.set(qn('w:eastAsia'), page['font'])
        style.paragraph_format.space_before = Pt(before * page['size'])
        style.paragraph_format.space_after = Pt(after * page['size'])

    base = page['size']
    set_style('Normal', base, after=0.6)
    set_style('Caption', SMALL * base, False, MUTED, after=0.8)
    for name, factor in zip(('Title', 'Heading 1', 'Heading 2'), HEADING_SIZES):
        set_style(name, factor * base, True, before=0 if name == 'Title' else 1.2)
    line = document.styles['Title'].element.pPr.find(qn('w:pBdr'))
    if line is not None:        # O traço azul do modelo
        document.styles['Title'].element.pPr.remove(line)

    def add(item, new_page):
        if isinstance(item, Heading):
            paragraph = document.add_paragraph(item.text, ('Title', 'Heading 1', 'Heading 2')[item.level])
        elif isinstance(item, Paragraph):
            paragraph = document.add_paragraph(item.text, 'Normal' if item.kind == 'text' else 'Caption')
            if item.kind == 'warning':
                paragraph.runs[0].font.color.rgb = RGBColor.from_string(WARNING.lstrip('#').upper())
        elif isinstance(item, Picture):
            paragraph = document.add_paragraph()
            paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
            paragraph.paragraph_format.keep_with_next = bool(item.caption)
            limit = (height - 2 * MARGIN) - 8 * base * 25.4 / 72
            size = min(item.width * inside, limit * item.image.width() / item.image.height())
            paragraph.add_run().add_picture(_png(item.image), width=Mm(size))
            if item.caption:
                document.add_paragraph(item.caption, 'Caption').alignment = WD_ALIGN_PARAGRAPH.CENTER
        else:
            if new_page:
                document.add_page_break()
                new_page = False
            paragraph = None
            _word_table(item)
        if new_page and paragraph is not None:
            paragraph.paragraph_format.page_break_before = True

    def _word_table(item):
        rows = [item.header, *item.rows]
        table = document.add_table(len(rows), len(item.header))
        table.autofit = True
        for i, (row, texts) in enumerate(zip(table.rows, rows)):
            properties = row._tr.get_or_add_trPr()
            properties.append(OxmlElement('w:cantSplit'))
            if i == 0:
                properties.append(OxmlElement('w:tblHeader'))       # Repete em cada página
            strong = i in (0, len(rows) - 1) or item.footer and i == len(rows) - 1 - item.footer
            for j, (cell, text) in enumerate(zip(row.cells, texts)):
                paragraph = cell.paragraphs[0]
                paragraph.paragraph_format.space_after = paragraph.paragraph_format.space_before = Pt(0.18 * base)
                # O cabeçalho fica com a primeira linha, e a última, com a nota abaixo da tabela
                paragraph.paragraph_format.keep_with_next = i in (0, len(rows) - 1)
                paragraph.alignment = WD_ALIGN_PARAGRAPH.RIGHT if item.numeric[j] else WD_ALIGN_PARAGRAPH.LEFT
                run = paragraph.add_run(text)
                run.font.size, run.font.bold = Pt(SMALL * base), i == 0
                _word_borders(cell, bottom=8 if strong else 4, **({'top': 8} if i == 0 else {}))
        space = document.add_paragraph()        # Sem ele, duas tabelas seguidas viram uma
        space.paragraph_format.space_after = Pt(0)
        space.paragraph_format.keep_with_next = True
        space.paragraph_format.line_spacing = Pt(0.5 * base)

    for index, part in enumerate(parts):
        for k, item in enumerate(part):
            add(item, k == 0 and index in breaks)

    foot = section.footer.paragraphs[0]
    foot.style = document.styles['Caption']
    foot.paragraph_format.tab_stops.add_tab_stop(Mm(inside), WD_TAB_ALIGNMENT.RIGHT)
    foot.add_run(f"{footer}\t")
    _word_field(foot, 'PAGE')
    foot.add_run(" / ")
    _word_field(foot, 'NUMPAGES')
    properties = document.core_properties
    properties.title, properties.author = parts[0][0].text, ""
    properties.comments = f"Rec3D {help_window.VERSION}"
    _replace(path, lambda target: document.save(str(target)))
