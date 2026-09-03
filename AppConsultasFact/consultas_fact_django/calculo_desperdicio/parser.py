"""Parser del campo NOTA / DES: extrae valor + unidad de desperdicio."""
import re


# Patrones para extraer "valor + unidad" de un texto tipo "DES X <valor>
# <UND> ...". GENERALIZADO a CUALQUIER unidad (KG, UN, u otras de hasta 6
# letras), no solo KG: la unidad es un grupo opcional/capturado, no literal.
# El token de desperdicio acepta "DES" o "DS" (sin la E) — dato de planta:
# en algunas notas lo escriben abreviado, p. ej. "DS X 613.69 K" (confirmado
# con negocio; el valor sigue siendo el desperdicio real, solo cambia cómo lo
# tipean). "\b" antes del token evita matchear "DS"/"DES" como sufijo de otra
# palabra (p. ej. no debe dispararse dentro de una palabra que termine en esas
# letras). La unidad ya era genérica (1-6 letras) y por eso "K" (sin la G) ya
# entra sin cambios adicionales — solo importa para Kardex/farma, la nota
# siempre se trata como kg sin mirar la unidad (ver _parse_desperdicio_nota).
#
# La "X" inmediatamente después de DES/DS es OPCIONAL ("DES 58 KG X" -> 58,
# dato de planta: no siempre la tipean) y el número tolera espacio alrededor
# del separador decimal ("DES X 45 .5 KG X" -> 45.5, ver _NUM_PATRON). Ambos
# ajustes son PURAMENTE de tolerancia de formato: no cambian qué se considera
# un desperdicio válido, solo qué tan laxo es el tipeo aceptado.
#
# Se intentan en orden y se usa el primero que matchee:
#   1. "(DES|DS) [X] <valor> <UND?> X"  (unidad opcional, con X de cierre) ->
#      "DES X 136.12 KG X ...", "DES X 2488 UN X VARIOS 50743",
#      "DES X 339.7 X" (sin unidad; el grupo opcional queda vacío)
#   2. "(DES|DS) [X] <valor> <UND>"     (SIN exigir X de cierre; fallback — la
#      unidad es obligatoria aquí, es lo único que acota el número) ->
#      "DES X 128 KG AJST ARRAN DESC PELUZA F 18", "DS X 613.69 K" (sin X de
#      cierre — este es el caso real que rescata la variante DS/K)
# Este patrón lo reutilizan tanto la NOTA de la OP (_parse_desperdicio_nota,
# que ignora la unidad: para la nota siempre es kg) como los movimientos
# Kardex de la regla farmacéutica (_sumar_kardex_farmaceutico, que sí necesita
# la unidad real del movimiento, p. ej. "UN"). Validado (ver test de
# regresión) que aflojar la X/el decimal NO cambia el parseo farma real (OP
# 462854, "DES X 373 UN X VARIOS" -> 373 UN, idéntico); si algún día un caso
# farma real SÍ cambiara, hay que separar un patrón propio para Kardex en vez
# de seguir compartiendo estas constantes.
_NUM_PATRON = r"\d+(?:\s*[.,]\s*\d+)?"

NOTA_DESPERDICIO_PATRONES = (
    re.compile(rf"\b(?:DES|DS)\s*(?:X\s*)?({_NUM_PATRON})\s*([A-Za-z]{{1,6}})?\s*X", re.IGNORECASE),
    re.compile(rf"\b(?:DES|DS)\s*(?:X\s*)?({_NUM_PATRON})\s*([A-Za-z]{{1,6}})\b", re.IGNORECASE),
)


def _parse_desperdicio_valor_unidad(texto):
    """
    Extrae (valor, unidad) de un texto con el patrón "DES X <valor> <UND> ...".
    `unidad` es la que aparece en el texto (p. ej. "KG", "UN"), en mayúsculas,
    o None si el texto no trae unidad (caso "DES X 339.7 X"). Devuelve
    (None, None) si no hay patrón o el valor no es numérico.
    """
    if not texto:
        return None, None
    cadena = str(texto)
    m = None
    for patron in NOTA_DESPERDICIO_PATRONES:
        m = patron.search(cadena)
        if m:
            break
    if not m:
        return None, None
    # El valor puede venir con punto ("23.5"), coma decimal manual ("23,5") o
    # espacio alrededor del separador ("23 .5", "23. 5") — se quita TODO
    # espacio interno antes de normalizar el separador. Los valores son < 1000
    # con punto decimal, así que NO se manejan separadores de miles; si por
    # robustez llegaran ambos separadores, se prioriza el punto como decimal y
    # se descartan las comas (evita que float() falle y devuelva None).
    crudo = re.sub(r"\s+", "", m.group(1).strip())
    if "." in crudo:
        crudo = crudo.replace(",", "")
    else:
        crudo = crudo.replace(",", ".")
    try:
        valor = float(crudo)
    except ValueError:
        return None, None
    unidad = (m.group(2) or "").strip().upper() or None
    return valor, unidad


def _parse_desperdicio_nota(nota):
    """
    Extrae el valor de desperdicio (KG) del campo NOTA. Ignora la unidad (para
    la nota de la OP siempre es kg, confirmado con negocio); el patrón está
    generalizado en _parse_desperdicio_valor_unidad, que también reutiliza la
    regla farmacéutica sobre movimientos Kardex (unidad UN u otras).
    Devuelve un float, o None si no se encuentra el patrón o el valor no es
    numérico.
    """
    valor, _unidad = _parse_desperdicio_valor_unidad(nota)
    return valor
