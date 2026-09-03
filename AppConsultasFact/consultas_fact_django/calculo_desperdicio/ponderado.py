"""Formula universal del % ponderado y la escala de color (verde/ambar/naranja)."""


def _porcentaje_ponderado(num, den):
    """
    % de desperdicio ponderado de un grupo: suma(valor_nota) / suma(CANT1) * 100.
    Devuelve None si no hay base (den <= 0), coherente con _calcular_desperdicio.
    """
    if den and den > 0:
        return round((num / den) * 100, 2)
    return None


def _nivel_desperdicio(pct):
    """Devuelve 'verde' | 'amber' | 'naranja' según el % (None -> None)."""
    if pct is None:
        return None
    if pct < 5:
        return "verde"
    if pct < 10:
        return "amber"
    return "naranja"
