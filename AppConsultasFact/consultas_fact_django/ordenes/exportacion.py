"""
Exportacion a Excel (openpyxl) y PDF (ReportLab) -- FASE 4 del plan de
migracion. Puerto LITERAL de app.py (Flask): _generar_excel,
_criterios_reporte, _generar_pdf. Mismas columnas, mismo formato, misma
paleta -- ni una regla de negocio nueva.
"""
from datetime import datetime
from io import BytesIO

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill

from calculo_desperdicio import _nivel_desperdicio

from .presentacion import MIN_ORDENES_KPI


def _generar_excel(ordenes):
    """
    .xlsx en memoria: una fila por OP, columnas OP/Código/Nombre/Fecha/
    Metros/Kg compuesto/Kg desperdicio/Unidad/% desperdicio.
    """
    wb = Workbook()
    ws = wb.active
    ws.title = "Órdenes de Producción"

    header_font = Font(bold=True, color="334155")
    header_fill = PatternFill("solid", fgColor="F1F5F9")
    left = Alignment(horizontal="left", vertical="center")

    encabezados = [
        "OP", "Código", "Nombre", "Fecha", "Metros",
        "Kg compuesto", "Kg desperdicio", "Unidad", "% desperdicio",
    ]
    for i, texto in enumerate(encabezados, start=1):
        c = ws.cell(row=1, column=i, value=texto)
        c.font = header_font
        c.fill = header_fill
        c.alignment = left

    fila = 2
    for orden in ordenes:
        cab = orden.get("cabecera") or {}
        d = orden.get("desperdicio", {})
        alerta = d.get("alerta")

        if alerta:
            kg_desperdicio = d.get("desperdicio_kg")
            porcentaje = alerta
        else:
            kg_desperdicio = d.get("desperdicio_kg")
            porcentaje = d.get("porcentaje")

        fecha_i = cab.get("FECHA_I")
        if isinstance(fecha_i, datetime):
            fecha_i = fecha_i.date()

        valores = [
            orden.get("op"),
            cab.get("COD"),
            cab.get("NOM"),
            fecha_i,
            cab.get("CANTE"),
            d.get("suma_cant1"),
            kg_desperdicio,
            d.get("unidad"),
            porcentaje,
        ]
        for i, valor in enumerate(valores, start=1):
            celda = ws.cell(row=fila, column=i, value=valor)
            if i == 4 and valor is not None:
                celda.number_format = "yyyy-mm-dd"
        fila += 1

    anchos = [12, 14, 30, 14, 12, 16, 16, 10, 26]
    for i, ancho in enumerate(anchos, start=1):
        ws.column_dimensions[ws.cell(row=1, column=i).column_letter].width = ancho

    salida = BytesIO()
    wb.save(salida)
    salida.seek(0)
    return salida


def _generar_excel_consumo(filas_export):
    """
    .xlsx en memoria del módulo "Consumo de órdenes" (botón "Excel", ver
    PENDIENTES.md) -- FORMATO PECULIAR pedido explícitamente: NO una fila
    por orden, sino una fila por cada ítem de detalle real (op1 o Kardex),
    con la cabecera de la OP (más CMP/Materiales, CMO/Mano de obra, CCF/CF
    y su Total) REPETIDA en cada fila. Una orden con 3 ítems de detalle
    genera 3 filas seguidas con la misma cabecera y un ítem distinto cada
    vez -- confirmado con Rodrigo (no es la forma habitual "una fila por
    orden" del otro Excel de `_generar_excel`).

    op1 y Kardex tienen columnas de detalle distintas (ver
    `DETALLE_COLUMNAS`/`KARDEX_COLUMNAS`) -- se usa la UNIÓN de ambos
    conjuntos en una sola hoja (columna "Fuente" indica cuál aplica por
    fila); los campos que no correspondan a esa fuente quedan en blanco.
    `filas_export` viene de `_consultar_consumo_completo` -- ya excluye las
    órdenes sin ningún ítem de detalle (decisión de negocio confirmada), y
    ya trae la comparación teórica (MASTER/MASTER1, en un solo lote de
    consultas -- ver `_anexar_consumo_teorico_lote`): "Lotes teóricos" por
    cabecera y "Consumo teórico"/"% Excedente" por ítem, mismos campos que
    se ven al expandir una orden en pantalla.

    "Descripción del código" (columna "NOMBRE_COMPONENTE" del detalle --
    JOIN contra MAESTRO, catálogo de productos de la MISMA base Factory/
    EMP001_INV, al consultar op1/Kardex) va INMEDIATAMENTE al lado de
    "Código (Detalle)" -- a propósito, no al final junto con el resto de
    la comparación teórica: es el nombre del código del ítem, para poder
    identificarlo (el código solo no se entendía, pedido explícito de
    negocio, ver PENDIENTES.md). Se descartó MASTER1.DESCRIP (EMP001_PROD)
    como fuente porque viene vacío para la mayoría de códigos reales
    (confirmado con evidencia real) -- MAESTRO sí lo tiene, y no depende de
    si el % Excedente se pudo calcular.

    "Materiales (CMP)" usa la columna `CMP` de OP -- confirmado con 5
    órdenes reales que `CMP`/`CMO`/`CCF` son EXACTAMENTE iguales a
    `LMP`/`LMO`/`LCF` (columnas gemelas en OP); se usan estas por pedido
    explícito de negocio, sin traer las otras 3 por separado. Las columnas
    "Componente (OP)"/"Componente (Detalle)" (mismo campo `CMP`, de la
    cabecera y del detalle op1) se quitaron del Excel a pedido explícito
    de negocio -- no aportan información distinta de "Materiales (CMP)".

    4 columnas nuevas (pedido explícito de negocio, ver PENDIENTES.md):
    "Clase OP" (4 primeros caracteres de `cab.COD`, calculado en
    `_consultar_consumo_completo`) va INMEDIATAMENTE antes de "Código";
    "Clase Prod" (mismo criterio, sobre `det.COD` -- el producto que se
    CONSUME, no el de la OP) va antes de "Código (Detalle)"; "Tamaño"
    (número pegado a "ml" extraído de `cab.NOM`, ver `_extraer_tamano_ml`)
    y "CEN" (centro de costos, `cab.CEN`, CHAR(4) en OP) van pegados
    después de "Nombre", en ese orden.

    "Suma producto" (`registro.SUMA_PRODUCTO_TOTAL`, ver
    `_marcar_suma_producto`): cuando un mismo componente se reparte en 2+
    ítems de la misma OP, muestra el TOTAL (suma de todos los ítems del
    grupo) solo en la fila del ítem de MAYOR cantidad; en las demás filas
    del grupo queda vacía -- pedido explícito de negocio para que el %
    Excedente (ya calculado sobre esa suma) se entienda visualmente sin
    tener que buscar las otras filas del mismo código (caso real OP
    466602 / "2B02006350": 11200 + 246 = 11446). Va pegada a "Cantidad
    (Detalle)". Los componentes que NO se repiten en la OP tambien llevan
    su cantidad en esta columna (pedido de negocio 13-dic-2026, "por temas
    de analisis" -- ver `_completar_suma_producto_unicos`); en los repetidos
    la regla de arriba no cambia (total en la fila de mayor cantidad, el
    resto vacio).

    "DES (Nota)" (`cab.DES_NOTA`, calculado en `_consultar_consumo_completo`
    con `_es_fila_desperdicio`, MISMO patrón "DES X ..." que el módulo
    protegido): nota de desperdicio real encontrada en el campo DES de
    CUALQUIER ítem Kardex de la orden (op1 no tiene DES) -- se excluyen a
    propósito los DES que son solo un número de referencia (ej. "50909",
    caso real OP 466602). Va pegada después de "Cant. Entregada", a nivel
    de cabecera (se repite igual en todas las filas de la orden, como
    CEN/Clase OP) -- pedido explícito de negocio, SOLO para Excel, la
    pantalla no cambia (el DES crudo por ítem sigue viéndose igual en el
    detalle, columna "DES" al final).
    """
    wb = Workbook()
    ws = wb.active
    ws.title = "Consumo de órdenes"

    header_font = Font(bold=True, color="334155")
    header_fill = PatternFill("solid", fgColor="F1F5F9")
    left = Alignment(horizontal="left", vertical="center")

    encabezados = [
        "OP", "Clase OP", "Código", "Nombre", "Tamaño", "CEN",
        "Cant. Programada", "Cant. Entregada", "DES (Nota)", "Cant. Merma",
        "Fecha Inicio", "Fecha Término", "Nota",
        "Materiales (CMP)", "Mano de obra (CMO)", "CF (CCF)", "Total",
        "Lotes teóricos",
        "Fuente",
        "Clase Prod", "Código (Detalle)", "Descripción del código",
        "Cantidad (Detalle)", "Suma producto", "Documento", "Lote",
        "Cantidad 1", "Vencimiento", "VMP", "DES",
        "Consumo teórico", "% Excedente",
    ]
    for i, texto in enumerate(encabezados, start=1):
        c = ws.cell(row=1, column=i, value=texto)
        c.font = header_font
        c.fill = header_fill
        c.alignment = left

    COL_FECHA_I, COL_FECHA_T = 11, 12
    COL_PCT_EXCEDENTE = 32

    fila = 2
    for registro in filas_export:
        cab = registro["cabecera"]
        det = registro["detalle"]
        es_kardex = registro["fuente"] == "kardex"

        fecha_i, fecha_t = cab.get("FECHA_I"), cab.get("FECHA_T")
        if isinstance(fecha_i, datetime):
            fecha_i = fecha_i.date()
        if isinstance(fecha_t, datetime):
            fecha_t = fecha_t.date()

        valores = [
            cab.get("OP"), cab.get("CLASE_OP"), cab.get("COD"), cab.get("NOM"),
            cab.get("TAMANO"), cab.get("CEN"),
            cab.get("CANTP"), cab.get("CANTE"), cab.get("DES_NOTA"), cab.get("CANTM"),
            fecha_i, fecha_t, cab.get("NOTA"),
            cab.get("CMP"), cab.get("CMO"), cab.get("CCF"), cab.get("TOTAL_COSTO"),
            cab.get("LOTES_TEORICOS"),
            "Kardex" if es_kardex else "op1",
            det.get("CLASE_PROD"), det.get("COD"), det.get("NOMBRE_COMPONENTE"),
            det.get("CANT"), registro.get("SUMA_PRODUCTO_TOTAL"),
            det.get("DOC"), det.get("LOTE"),
            None if es_kardex else det.get("CANT1"),
            None if es_kardex else det.get("VENCE"),
            det.get("VMP") if es_kardex else None,
            det.get("DES") if es_kardex else None,
            registro.get("CONSUMO_TEORICO"), registro.get("PCT_EXCEDENTE"),
        ]
        for i, valor in enumerate(valores, start=1):
            celda = ws.cell(row=fila, column=i, value=valor)
            if i in (COL_FECHA_I, COL_FECHA_T) and valor is not None:
                celda.number_format = "yyyy-mm-dd"
            elif i == COL_PCT_EXCEDENTE and valor is not None:
                celda.number_format = '0.00"%"'
        fila += 1

    anchos = [10, 10, 14, 30, 10, 8, 14, 14, 24, 12, 14, 14, 24,
              14, 14, 12, 14, 13,
              9,
              11, 16, 30, 16, 14, 14, 12, 12, 14, 12, 24,
              15, 13]
    for i, ancho in enumerate(anchos, start=1):
        ws.column_dimensions[ws.cell(row=1, column=i).column_letter].width = ancho
    ws.freeze_panes = "A2"

    salida = BytesIO()
    wb.save(salida)
    salida.seek(0)
    return salida


def _criterios_reporte(filtro):
    """Texto legible de los criterios de la consulta para la portada del PDF."""
    if not filtro:
        return "Todos los resultados"
    if filtro.get("modo") == "orden":
        ops = ", ".join(str(o) for o in filtro.get("ordenes", []))
        return f"Órdenes (OP): {ops}"
    return (f"Producto {filtro.get('cod', '')}% · "
            f"Fechas {filtro.get('fecha_desde', '')} a {filtro.get('fecha_hasta', '')}")


def _generar_pdf(ordenes, analisis, resumen, filtro):
    """"Reporte de desperdicio" en PDF -- reutiliza los datos ya calculados
    por _consultar_ordenes/_analizar_ordenes/_resumen_ordenes."""
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.units import mm
    from reportlab.lib import colors
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.pdfgen import canvas as _canvas
    from reportlab.platypus import (SimpleDocTemplate, Paragraph, Spacer,
                                    Table, TableStyle, LongTable)

    PRIMARIO = colors.HexColor("#4F46E5")
    PRIMARIO_OSC = colors.HexColor("#4338CA")
    PRIMARIO_SUAVE = colors.HexColor("#EEF0FE")
    TEXTO = colors.HexColor("#141519")
    TEXTO2 = colors.HexColor("#5C6270")
    TEXTO3 = colors.HexColor("#9296A1")
    BORDE = colors.HexColor("#EAEBEF")
    FONDO = colors.HexColor("#FBFBFC")
    VERDE = colors.HexColor("#0E9F6E")
    AMBER = colors.HexColor("#E8A317")
    NARANJA = colors.HexColor("#F07A1E")
    HEX_PCT = {"verde": "#0E9F6E", "amber": "#A67908", "naranja": "#D9631A"}
    BAR_COL = {"verde": VERDE, "amber": AMBER, "naranja": NARANJA}

    fecha_gen = datetime.now().strftime("%Y-%m-%d %H:%M")
    ancho_util = A4[0] - 36 * mm

    def esc(s):
        return (str(s) if s is not None else "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")

    def hex_pct(pct):
        return HEX_PCT.get(_nivel_desperdicio(pct), "#5C6270")

    def fmt_num(x):
        if x is None:
            return "—"
        try:
            f = float(x)
        except (TypeError, ValueError):
            return esc(x)
        if abs(f - round(f)) < 1e-9:
            return str(int(round(f)))
        return f"{f:.2f}"

    def fmt_fecha(f):
        if isinstance(f, datetime) or hasattr(f, "strftime"):
            try:
                return f.strftime("%Y-%m-%d")
            except (ValueError, AttributeError):
                return "—"
        return "—"

    S = {
        "title": ParagraphStyle("title", fontName="Helvetica-Bold", fontSize=20,
                                textColor=PRIMARIO_OSC, leading=23, spaceAfter=3),
        "sub": ParagraphStyle("sub", fontName="Helvetica", fontSize=9.5, textColor=TEXTO2, leading=13),
        "h2": ParagraphStyle("h2", fontName="Helvetica-Bold", fontSize=13, textColor=TEXTO,
                            leading=16, spaceBefore=16, spaceAfter=8),
        "cell": ParagraphStyle("cell", fontName="Helvetica", fontSize=8.5, textColor=TEXTO, leading=11),
        "cellr": ParagraphStyle("cellr", fontName="Helvetica", fontSize=8.5, textColor=TEXTO, leading=11, alignment=2),
        "cellc": ParagraphStyle("cellc", fontName="Helvetica", fontSize=8.5, textColor=TEXTO, leading=11, alignment=1),
        "th": ParagraphStyle("th", fontName="Helvetica-Bold", fontSize=7.5, textColor=TEXTO3, leading=10),
        "thr": ParagraphStyle("thr", fontName="Helvetica-Bold", fontSize=7.5, textColor=TEXTO3, leading=10, alignment=2),
        "thc": ParagraphStyle("thc", fontName="Helvetica-Bold", fontSize=7.5, textColor=TEXTO3, leading=10, alignment=1),
        "klab": ParagraphStyle("klab", fontName="Helvetica", fontSize=8, textColor=TEXTO2, leading=10),
        "kval": ParagraphStyle("kval", fontName="Helvetica-Bold", fontSize=19, textColor=TEXTO, leading=21, spaceBefore=3),
        "ksub": ParagraphStyle("ksub", fontName="Helvetica", fontSize=7.5, textColor=TEXTO3, leading=10, spaceBefore=2),
        "empty": ParagraphStyle("empty", fontName="Helvetica", fontSize=12, textColor=TEXTO2, alignment=1, leading=18),
    }

    class _CanvasReporte(_canvas.Canvas):
        def __init__(self, *a, **k):
            super().__init__(*a, **k)
            self._paginas = []

        def showPage(self):
            self._paginas.append(dict(self.__dict__))
            self._startPage()

        def save(self):
            total = len(self._paginas)
            for i, estado in enumerate(self._paginas, start=1):
                self.__dict__.update(estado)
                self._encabezado_pie(i, total)
                super().showPage()
            super().save()

        def _encabezado_pie(self, num, total):
            w, h = A4
            lm, rm = 18 * mm, 18 * mm
            self.setFillColor(PRIMARIO)
            self.setFont("Helvetica-Bold", 11)
            self.drawString(lm, h - 15 * mm, "PLASTITEC")
            x2 = lm + self.stringWidth("PLASTITEC", "Helvetica-Bold", 11) + 5
            self.setFillColor(TEXTO3)
            self.setFont("Helvetica", 9)
            self.drawString(x2, h - 15 * mm, "— Cálculo de desperdicio")
            self.setStrokeColor(BORDE)
            self.setLineWidth(0.7)
            self.line(lm, h - 17 * mm, w - rm, h - 17 * mm)
            self.line(lm, 15 * mm, w - rm, 15 * mm)
            self.setFillColor(TEXTO3)
            self.setFont("Helvetica", 8)
            self.drawString(lm, 10.5 * mm, f"Generado: {fecha_gen}")
            self.drawRightString(w - rm, 10.5 * mm, f"Página {num} de {total}")

    flow = []
    flow.append(Paragraph("Reporte de desperdicio", S["title"]))
    flow.append(Paragraph(esc(_criterios_reporte(filtro)), S["sub"]))
    flow.append(Paragraph(f"Fecha de generación: {fecha_gen}", S["sub"]))
    flow.append(Spacer(1, 4 * mm))

    if not ordenes:
        flow.append(Spacer(1, 40 * mm))
        flow.append(Paragraph(
            "Sin datos para el reporte.<br/>"
            "La consulta no devolvió órdenes con el filtro indicado.", S["empty"]))
        buf = BytesIO()
        doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=18 * mm, rightMargin=18 * mm,
                                topMargin=24 * mm, bottomMargin=20 * mm,
                                title="Reporte de desperdicio")
        doc.build(flow, canvasmaker=_CanvasReporte)
        buf.seek(0)
        return buf

    productos = resumen.get("productos", [])

    flow.append(Paragraph("Resumen ejecutivo", S["h2"]))

    def kpi_cell(label, valor, color_hex, sub):
        return [
            Paragraph(esc(label), S["klab"]),
            Paragraph(f'<font color="{color_hex}">{esc(valor)}</font>', S["kval"]),
            Paragraph(esc(sub), S["ksub"]),
        ]

    maxk, mink = resumen.get("max"), resumen.get("min")
    prom = resumen.get("promedio_ponderado")
    kpis = [[
        kpi_cell("Órdenes encontradas", resumen.get("total", 0), "#141519",
                 f"{len(analisis.get('por_producto', []))} producto(s)"),
        kpi_cell("Desperdicio más alto", f"{maxk['porcentaje']}%" if maxk else "—",
                 hex_pct(maxk["porcentaje"]) if maxk else "#5C6270",
                 f"{maxk['cod']} — {maxk['nom']} ({maxk['n_ordenes']} órdenes)" if maxk else f"sin producto con ≥{MIN_ORDENES_KPI} órdenes"),
        kpi_cell("Desperdicio más bajo", f"{mink['porcentaje']}%" if mink else "—",
                 hex_pct(mink["porcentaje"]) if mink else "#5C6270",
                 f"{mink['cod']} — {mink['nom']} ({mink['n_ordenes']} órdenes)" if mink else f"sin producto con ≥{MIN_ORDENES_KPI} órdenes"),
        kpi_cell("Promedio ponderado", f"{prom}%" if prom is not None else "—",
                 hex_pct(prom) if prom is not None else "#5C6270", "sobre volumen total"),
    ]]
    t_kpi = Table(kpis, colWidths=[ancho_util / 4.0] * 4)
    t_kpi.setStyle(TableStyle([
        ("GRID", (0, 0), (-1, -1), 0.7, BORDE),
        ("BACKGROUND", (0, 0), (-1, -1), colors.white),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 10), ("RIGHTPADDING", (0, 0), (-1, -1), 10),
        ("TOPPADDING", (0, 0), (-1, -1), 11), ("BOTTOMPADDING", (0, 0), (-1, -1), 11),
    ]))
    flow.append(t_kpi)
    flow.append(Spacer(1, 3 * mm))
    flow.append(Paragraph(
        "El % ponderado se calcula solo sobre las órdenes con nota de desperdicio; "
        "el consumo de órdenes sin nota no se incluye en el denominador.", S["ksub"]))

    flow.append(Paragraph("Ranking de desperdicio por producto", S["h2"]))
    if productos:
        maximo = productos[0]["porcentaje"] or 0
        datos = [[Paragraph("PRODUCTO", S["th"]), Paragraph("ÓRDENES", S["thc"]),
                  Paragraph("NIVEL", S["th"]), Paragraph("% DESP.", S["thr"])]]
        for p in productos:
            barw = (p["porcentaje"] / maximo * 42 * mm) if maximo else 0
            barw = max(barw, 1.5)
            barra = Table([[""]], colWidths=[barw], rowHeights=[5 * mm])
            barra.setStyle(TableStyle([
                ("BACKGROUND", (0, 0), (-1, -1), BAR_COL.get(p["nivel"], TEXTO3)),
                ("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                ("TOPPADDING", (0, 0), (-1, -1), 0), ("BOTTOMPADDING", (0, 0), (-1, -1), 0),
            ]))
            datos.append([
                Paragraph(f'{esc(p["nom"])}<br/><font color="#9296A1" size="7">{esc(p["cod"])}</font>', S["cell"]),
                Paragraph(str(p["n_ordenes"]), S["cellc"]),
                barra,
                Paragraph(f'<b><font color="{hex_pct(p["porcentaje"])}">{p["porcentaje"]}%</font></b>', S["cellr"]),
            ])
        t_rank = Table(datos, colWidths=[70 * mm, 24 * mm, 50 * mm, 30 * mm], repeatRows=1)
        t_rank.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), PRIMARIO_SUAVE),
            ("LINEBELOW", (0, 0), (-1, -1), 0.5, BORDE),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("ALIGN", (2, 1), (2, -1), "LEFT"),
            ("LEFTPADDING", (0, 0), (-1, -1), 8), ("RIGHTPADDING", (0, 0), (-1, -1), 8),
            ("TOPPADDING", (0, 0), (-1, -1), 6), ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
        ]))
        flow.append(t_rank)
        flow.append(Spacer(1, 3 * mm))
        # NOTA (H1 en PENDIENTES.md): esta leyenda usa los umbrales VIEJOS
        # (<10/10-15/>15) mientras hex_pct()/_nivel_desperdicio() ya usan
        # 5/10 -- mismo hallazgo que en la plantilla HTML, tambien presente
        # en Flask hoy. Puerto literal, no corregido aqui (fuera de alcance
        # de "portar sin cambiar comportamiento").
        flow.append(Paragraph(
            '<font color="#0E9F6E">■</font> Aceptable (&lt;10%)&nbsp;&nbsp;'
            '<font color="#E8A317">■</font> Atención (10–15%)&nbsp;&nbsp;'
            '<font color="#F07A1E">■</font> Alto (&gt;15%)', S["ksub"]))
    else:
        flow.append(Paragraph("Sin productos con desperdicio calculable.", S["sub"]))

    flow.append(Paragraph("Tendencia por producto", S["h2"]))
    if productos:
        DIR = {"baja": ("↓ Baja", "#0E9F6E"), "sube": ("↑ Sube", "#D9631A"),
               "estable": ("Estable", "#9296A1")}
        datos = [[Paragraph("PRODUCTO", S["th"]), Paragraph("% ACTUAL", S["thr"]),
                  Paragraph("DIRECCIÓN", S["thr"])]]
        for p in productos:
            dtipo = p["direccion"]["tipo"]
            if dtipo in DIR:
                dtxt, dcol = DIR[dtipo]
            else:
                dtxt, dcol = esc(p["direccion"]["texto"]), "#9296A1"
            datos.append([
                Paragraph(f'{esc(p["nom"])}<br/><font color="#9296A1" size="7">{esc(p["cod"])} · {p["n_ordenes"]} orden(es)</font>', S["cell"]),
                Paragraph(f'<b><font color="{hex_pct(p["porcentaje"])}">{p["porcentaje"]}%</font></b>', S["cellr"]),
                Paragraph(f'<font color="{dcol}">{dtxt}</font>', S["cellr"]),
            ])
        t_tend = Table(datos, colWidths=[104 * mm, 30 * mm, 40 * mm], repeatRows=1)
        t_tend.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), PRIMARIO_SUAVE),
            ("LINEBELOW", (0, 0), (-1, -1), 0.5, BORDE),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("LEFTPADDING", (0, 0), (-1, -1), 8), ("RIGHTPADDING", (0, 0), (-1, -1), 8),
            ("TOPPADDING", (0, 0), (-1, -1), 6), ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
        ]))
        flow.append(t_tend)
        flow.append(Spacer(1, 2 * mm))
        flow.append(Paragraph(
            "Baja = el desperdicio mejora · Sube = empeora. "
            "La dirección solo se calcula con 3+ órdenes.", S["ksub"]))
    else:
        flow.append(Paragraph("Sin productos con desperdicio calculable.", S["sub"]))

    flow.append(Paragraph("Detalle de órdenes", S["h2"]))
    datos = [[Paragraph("OP", S["th"]), Paragraph("CÓDIGO", S["th"]), Paragraph("NOMBRE", S["th"]),
              Paragraph("FECHA", S["th"]), Paragraph("CONSUMO", S["thr"]),
              Paragraph("DESPERD.", S["thr"]), Paragraph("%", S["thr"])]]
    for orden in ordenes:
        cab = orden.get("cabecera") or {}
        d = orden.get("desperdicio") or {}
        pct = d.get("porcentaje")
        if pct is not None:
            pct_par = Paragraph(f'<b><font color="{hex_pct(pct)}">{pct}%</font></b>', S["cellr"])
        else:
            pct_par = Paragraph(f'<font color="#9296A1" size="7">{esc(d.get("alerta") or "—")}</font>', S["cellr"])
        sufijo_unidad = f" {d['unidad']}" if d.get("metodo") == "kardex" and d.get("unidad") else ""

        def fmt_con_unidad(x):
            txt = fmt_num(x)
            return txt + sufijo_unidad if (txt != "—" and sufijo_unidad) else txt

        datos.append([
            Paragraph(esc(orden.get("op")), S["cell"]),
            Paragraph(esc(cab.get("COD")), S["cell"]),
            Paragraph(esc(cab.get("NOM")), S["cell"]),
            Paragraph(fmt_fecha(cab.get("FECHA_I")), S["cell"]),
            Paragraph(esc(fmt_con_unidad(d.get("suma_cant1"))), S["cellr"]),
            Paragraph(esc(fmt_con_unidad(d.get("desperdicio_kg"))), S["cellr"]),
            pct_par,
        ])
    t_det = LongTable(datos, colWidths=[16 * mm, 24 * mm, 54 * mm, 22 * mm, 24 * mm, 18 * mm, 16 * mm], repeatRows=1)
    t_det.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), PRIMARIO_SUAVE),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, FONDO]),
        ("LINEBELOW", (0, 0), (-1, -1), 0.4, BORDE),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("LEFTPADDING", (0, 0), (-1, -1), 7), ("RIGHTPADDING", (0, 0), (-1, -1), 7),
        ("TOPPADDING", (0, 0), (-1, -1), 5), ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
    ]))
    flow.append(t_det)

    buf = BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=18 * mm, rightMargin=18 * mm,
                            topMargin=24 * mm, bottomMargin=20 * mm,
                            title="Reporte de desperdicio", author="PLASTITEC")
    doc.build(flow, canvasmaker=_CanvasReporte)
    buf.seek(0)
    return buf
