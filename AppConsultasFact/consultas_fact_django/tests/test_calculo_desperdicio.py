"""
Suite de regresion del paquete `calculo_desperdicio` (FASE 0 del plan de
migracion a Django, ver PLAN_MIGRACION_DJANGO.md seccion 1.9 y CLAUDE.md).

Usa unicamente `unittest` (stdlib) para no agregar una dependencia nueva
(CLAUDE.md regla 3). Ejecutar con:

    python -m unittest discover -s tests -v

Cubre: los casos de referencia conocidos (OP 436615, OP 462854), los
casos limite documentados (ANULA, dimension, token sin parsear, 0% real,
sin datos), y las variantes de formato del parser de nota (seccion 1.3).
"""
import unittest

from calculo_desperdicio import (
    _parse_desperdicio_valor_unidad,
    _parse_desperdicio_nota,
    _nota_valor_es_dimension,
    _nota_tiene_token_desperdicio,
    _nota_es_anulacion,
    _tabla_kardex_por_fecha,
    _es_fila_desperdicio,
    _calcular_desperdicio,
    _calcular_desperdicio_2a02,
    _calcular_desperdicio_farmaceutico,
    _calcular_desperdicio_producto,
    _regla_desperdicio,
    _regla_compuesto_2a01,
    _regla_farmaceutica,
    _regla_nota,
    _es_pp_film_2a10,
    _en_lista_blanca_detalle_kardex,
    _clasificar_proceso_2c,
    _porcentaje_ponderado,
    _nivel_desperdicio,
)

from datetime import date


class ParserNotaTests(unittest.TestCase):
    """Seccion 1.3 del plan / 'Regla GENERAL' de CLAUDE.md: variantes de
    formato que el parser debe seguir soportando."""

    def test_formato_estandar_con_x_de_cierre(self):
        self.assertEqual(_parse_desperdicio_nota("DES X 325 KG X"), 325.0)

    def test_variante_ds_sin_x_de_cierre_con_unidad(self):
        self.assertEqual(_parse_desperdicio_nota("DS X 613.69 K"), 613.69)

    def test_espacio_alrededor_del_separador_decimal(self):
        self.assertEqual(_parse_desperdicio_nota("DES X 45 .5 KG X"), 45.5)

    def test_x_despues_del_token_es_opcional(self):
        self.assertEqual(_parse_desperdicio_nota("DES 58 KG X"), 58.0)

    def test_unidad_generica_tolera_typos(self):
        self.assertEqual(_parse_desperdicio_nota("DES X 27.5 KHG X"), 27.5)

    def test_dimension_pegada_no_parsea_como_valor(self):
        nota = "DES X 150*16.5 X FOR 18101"
        self.assertIsNone(_parse_desperdicio_nota(nota))
        self.assertTrue(_nota_valor_es_dimension(nota))

    def test_token_sin_unidad_ni_x_de_cierre_no_parsea(self):
        """
        HALLAZGO (a reportar, no corregido en esta fase): CLAUDE.md, seccion
        'Regla GENERAL', documenta un "fallback final sin unidad ni X de
        cierre" que haria parsear ".../DES X 231.79" -> 231.79. El codigo
        actual (NOTA_DESPERDICIO_PATRONES, 2 patrones: uno exige X de cierre
        con unidad opcional, el otro exige unidad obligatoria sin X) NO tiene
        ese tercer fallback -- un numero sin unidad y sin X de cierre no
        parsea, igual que el caso historico "DS X 613.69" (citado en el mismo
        CLAUDE.md, regla (e), como ejemplo de nota que se queda "Sin calculo"
        a proposito). Este test fija el comportamiento REAL del codigo hoy;
        si se decide implementar el fallback que describe CLAUDE.md, este
        test debe actualizarse junto con esa decision (fuera del alcance de
        la Fase 0, que es un refactor de ubicacion, no de comportamiento).
        """
        self.assertIsNone(_parse_desperdicio_nota("ALGO ANTES DES X 231.79"))
        self.assertIsNone(_parse_desperdicio_nota("DS X 613.69"))

    def test_token_presente_no_es_dimension_no_es_vacio(self):
        self.assertTrue(_nota_tiene_token_desperdicio("DS X 613.69"))
        self.assertFalse(_nota_valor_es_dimension("DS X 613.69"))

    def test_nota_operativa_sin_token(self):
        self.assertFalse(_nota_tiene_token_desperdicio("CONS F 18101"))
        valor, unidad = _parse_desperdicio_valor_unidad("CONS F 18101")
        self.assertIsNone(valor)
        self.assertIsNone(unidad)

    def test_unidad_farma_un(self):
        valor, unidad = _parse_desperdicio_valor_unidad("DES X 373 UN X VARIOS")
        self.assertEqual(valor, 373.0)
        self.assertEqual(unidad, "UN")


class AnulacionTests(unittest.TestCase):
    """Regla ANULA: patron \\bANULA con borde de palabra."""

    def test_detecta_anulada_con_texto_variado(self):
        self.assertTrue(_nota_es_anulacion("ORDEN ANULADA POR ERROR EN CANTIDAD"))
        self.assertTrue(_nota_es_anulacion("anulacion por digitacion"))

    def test_no_falso_positivo_dentro_de_otra_palabra(self):
        self.assertFalse(_nota_es_anulacion("GRANULADOR NUEVO"))

    def test_nota_vacia_no_es_anulacion(self):
        self.assertFalse(_nota_es_anulacion(None))
        self.assertFalse(_nota_es_anulacion(""))


class ReglaGeneralTests(unittest.TestCase):
    """_calcular_desperdicio: regla por NOTA (2A03/04/05/06/10 y demas sin
    regla especial), casos (a)-(e) de CLAUDE.md en su orden de evaluacion."""

    def test_sin_consumo_es_sin_calculo_pase_lo_que_pase_en_la_nota(self):
        r = _calcular_desperdicio("DES X 325 KG X", suma_cant1=0, n_filas_2a=0)
        self.assertIsNone(r["porcentaje"])
        self.assertIsNone(r["motivo"])
        self.assertIn("consumo", r["alerta"].lower())

    def test_anulada_se_excluye_del_ponderado_no_es_0_real(self):
        r = _calcular_desperdicio("ORDEN ANULADA ERROR CANTIDAD", suma_cant1=500, n_filas_2a=3)
        self.assertIsNone(r["porcentaje"])
        self.assertIsNone(r["num_ponderado"])
        self.assertIsNone(r["den_ponderado"])
        self.assertEqual(r["motivo"], "anulada")

    def test_nota_vacia_con_consumo_es_0_real(self):
        r = _calcular_desperdicio("   ", suma_cant1=250, n_filas_2a=2)
        self.assertEqual(r["porcentaje"], 0.0)
        self.assertEqual(r["num_ponderado"], 0.0)
        self.assertEqual(r["den_ponderado"], 250)
        self.assertIsNone(r["motivo"])

    def test_dimension_pegada_es_0_real_no_sin_calculo(self):
        r = _calcular_desperdicio("DES X 150*16.5 X FOR 18101", suma_cant1=100, n_filas_2a=1)
        self.assertEqual(r["porcentaje"], 0.0)
        self.assertEqual(r["num_ponderado"], 0.0)

    def test_nota_parseada_calcula_porcentaje(self):
        r = _calcular_desperdicio("DES X 325 KG X", suma_cant1=1958.5, n_filas_2a=2)
        self.assertAlmostEqual(r["porcentaje"], round(325 / 1958.5 * 100, 2))
        self.assertEqual(r["num_ponderado"], 325.0)
        self.assertEqual(r["den_ponderado"], 1958.5)

    def test_token_sin_parsear_es_sin_calculo_con_alerta_de_revision(self):
        r = _calcular_desperdicio("DS X 613.69", suma_cant1=400, n_filas_2a=1)
        self.assertIsNone(r["porcentaje"])
        self.assertIsNone(r["motivo"])
        self.assertIn("revisar", r["alerta"].lower())

    def test_texto_operativo_sin_token_es_0_real(self):
        r = _calcular_desperdicio("CONS F 18101", suma_cant1=300, n_filas_2a=1)
        self.assertEqual(r["porcentaje"], 0.0)
        self.assertEqual(r["num_ponderado"], 0.0)


class Regla2A02Tests(unittest.TestCase):
    """_calcular_desperdicio_2a02: compuesto por diferencia. Caso de
    referencia obligatorio: OP 436615 -> 2,87 %."""

    def test_op_436615_referencia_obligatoria(self):
        r = _calcular_desperdicio_2a02(entregado=3570, suma_2a01=3672.40, n_filas_2a01=3)
        self.assertEqual(r["desperdicio_kg"], 102.40)
        self.assertEqual(r["porcentaje"], 2.87)
        # num_ponderado guarda el valor SIN redondear (consumido - entregado);
        # con floats de Python da 102.40000000000009, no 102.40 exacto -- por
        # eso assertAlmostEqual aqui, no assertEqual (esto es asi en el
        # codigo real, no un efecto de la extraccion de la Fase 0).
        self.assertAlmostEqual(r["num_ponderado"], 102.40)
        self.assertEqual(r["den_ponderado"], 3570)

    def test_cante_cero_sin_anulacion_es_sin_calculo(self):
        r = _calcular_desperdicio_2a02(entregado=0, suma_2a01=1200, n_filas_2a01=5, nota="")
        self.assertIsNone(r["porcentaje"])
        self.assertIsNone(r["motivo"])

    def test_cante_cero_con_anulacion_se_excluye_del_ponderado(self):
        r = _calcular_desperdicio_2a02(
            entregado=0, suma_2a01=1200, n_filas_2a01=5, nota="ANULADA ERROR EN CANTIDAD")
        self.assertIsNone(r["porcentaje"])
        self.assertEqual(r["motivo"], "anulada")

    def test_consumido_menor_a_entregado_es_0_porciento(self):
        r = _calcular_desperdicio_2a02(entregado=1000, suma_2a01=900, n_filas_2a01=2)
        self.assertEqual(r["porcentaje"], 0.0)
        self.assertEqual(r["desperdicio_kg"], 0.0)

    def test_sin_filas_2a01_es_sin_calculo(self):
        r = _calcular_desperdicio_2a02(entregado=1000, suma_2a01=0, n_filas_2a01=0)
        self.assertIsNone(r["porcentaje"])


class ReglaFarmaceuticaTests(unittest.TestCase):
    """_calcular_desperdicio_farmaceutico: Kardex 2B/2C. Caso de referencia
    obligatorio: OP 462854, "DES X 373 UN X VARIOS" -> 4,24 %."""

    def test_op_462854_referencia_obligatoria(self):
        r = _calcular_desperdicio_farmaceutico(
            num_kardex=373, den_kardex=8800, n_filas_des=1, n_filas_usadas=1,
            unidad="UN", tabla_kardex="Kardex")
        self.assertEqual(r["porcentaje"], 4.24)
        self.assertEqual(r["desperdicio_kg"], 373.0)
        self.assertEqual(r["num_ponderado"], 373.0)
        self.assertEqual(r["den_ponderado"], 8800.0)

    def test_sin_fila_des_pero_cante_mayor_a_0_es_0_real(self):
        r = _calcular_desperdicio_farmaceutico(
            num_kardex=0, den_kardex=0, n_filas_des=0, n_filas_usadas=0,
            unidad=None, tabla_kardex="Kardex", cante=500)
        self.assertEqual(r["porcentaje"], 0.0)
        self.assertEqual(r["num_ponderado"], 0.0)
        self.assertEqual(r["den_ponderado"], 500.0)

    def test_sin_fila_des_y_cante_0_es_sin_calculo(self):
        r = _calcular_desperdicio_farmaceutico(
            num_kardex=0, den_kardex=0, n_filas_des=0, n_filas_usadas=0,
            unidad=None, tabla_kardex="Kardex", cante=0)
        self.assertIsNone(r["porcentaje"])

    def test_sin_tabla_resoluble_es_sin_calculo(self):
        r = _calcular_desperdicio_farmaceutico(
            num_kardex=0, den_kardex=0, n_filas_des=0, n_filas_usadas=0,
            unidad=None, tabla_kardex=None, cante=500)
        self.assertIsNone(r["porcentaje"])
        self.assertIn("FECHA_T", r["alerta"])


class TablaKardexPorFechaTests(unittest.TestCase):
    """Seleccion de UNA sola tabla Kardex por FECHA_T (ya no UNION ALL,
    CLAUDE.md 'Regla FARMACEUTICO', actualizado por rendimiento)."""

    def test_mismo_mes_va_a_kardex(self):
        hoy = date(2026, 7, 15)
        self.assertEqual(_tabla_kardex_por_fecha(date(2026, 7, 6), hoy=hoy), "Kardex")

    def test_mes_anterior_mismo_anio_va_a_kardexa(self):
        hoy = date(2026, 7, 15)
        self.assertEqual(_tabla_kardex_por_fecha(date(2026, 6, 20), hoy=hoy), "KardexA")

    def test_anio_anterior_va_a_kardexhi(self):
        hoy = date(2026, 7, 15)
        self.assertEqual(_tabla_kardex_por_fecha(date(2025, 12, 22), hoy=hoy), "Kardexhi")

    def test_fecha_nula_o_fuera_de_rango_devuelve_none(self):
        hoy = date(2026, 7, 15)
        self.assertIsNone(_tabla_kardex_por_fecha(None, hoy=hoy))
        self.assertIsNone(_tabla_kardex_por_fecha(date(2026, 8, 1), hoy=hoy))  # fecha futura


class DetalleKardexYFilaDesperdicioTests(unittest.TestCase):
    def test_es_fila_desperdicio_ancla_al_inicio(self):
        self.assertTrue(_es_fila_desperdicio("DES X 373 UN X VARIOS"))
        self.assertTrue(_es_fila_desperdicio("  DES X 373 UN X VARIOS  "))
        self.assertFalse(_es_fila_desperdicio("VARIOS DES X 373 UN"))
        self.assertFalse(_es_fila_desperdicio("CONSUMO NORMAL"))

    def test_lista_blanca_detalle_kardex(self):
        self.assertTrue(_en_lista_blanca_detalle_kardex({"COD": "2A03008128", "DES": ""}))
        self.assertTrue(_en_lista_blanca_detalle_kardex({"COD": "2B01008128", "DES": ""}))
        self.assertTrue(_en_lista_blanca_detalle_kardex(
            {"COD": "2C01008128", "DES": "DES X 100 UN X"}))
        self.assertFalse(_en_lista_blanca_detalle_kardex(
            {"COD": "2C01008128", "DES": "ALGO SIN PATRON"}))
        self.assertFalse(_en_lista_blanca_detalle_kardex({"COD": "6A01008128", "DES": ""}))


class DispatchPorProductoTests(unittest.TestCase):
    """_regla_desperdicio / _calcular_desperdicio_producto: registro por
    prefijo (startswith), sin regla -> regla general."""

    def test_2a02_usa_regla_compuesto(self):
        self.assertIs(_regla_desperdicio("2A02008128"), _regla_compuesto_2a01)

    def test_2b_y_2c_usan_regla_farmaceutica(self):
        self.assertIs(_regla_desperdicio("2B01008128"), _regla_farmaceutica)
        self.assertIs(_regla_desperdicio("2C34008128"), _regla_farmaceutica)

    def test_sin_regla_especial_usa_regla_general(self):
        self.assertIs(_regla_desperdicio("2A03008128"), _regla_nota)
        self.assertIs(_regla_desperdicio("9999999999"), _regla_nota)

    def test_punto_unico_de_entrada_2a02(self):
        r = _calcular_desperdicio_producto(
            cod="2A02008128", nota=None, suma_cant1=None, n_filas_2a=0,
            cante=3570, suma_2a01=3672.40, n_filas_2a01=3)
        self.assertEqual(r["porcentaje"], 2.87)
        self.assertEqual(r["metodo"], "diferencia")

    def test_punto_unico_de_entrada_general(self):
        r = _calcular_desperdicio_producto(
            cod="2A03008128", nota="DES X 325 KG X", suma_cant1=1958.5, n_filas_2a=2)
        self.assertEqual(r["metodo"], "nota")
        self.assertAlmostEqual(r["porcentaje"], round(325 / 1958.5 * 100, 2))


class PpFilmYClasificacion2cTests(unittest.TestCase):
    def test_pp_film_excluido_solo_si_prefijo_y_nombre_coinciden(self):
        self.assertTrue(_es_pp_film_2a10("2A10008128", "PP FILM 40 X 60"))
        self.assertFalse(_es_pp_film_2a10("2A10008128", "BOLSA NORMAL"))
        self.assertFalse(_es_pp_film_2a10("2A03008128", "ALGO FILM"))

    def test_clasificacion_automatico_semi_sin_clasificar(self):
        self.assertEqual(_clasificar_proceso_2c(True, False), "automatico")
        self.assertEqual(_clasificar_proceso_2c(False, True), "semi")
        self.assertEqual(_clasificar_proceso_2c(False, False), "sin_clasificar")

    def test_caso_mixto_prioriza_automatico(self):
        self.assertEqual(_clasificar_proceso_2c(True, True), "automatico")


class PonderadoYNivelTests(unittest.TestCase):
    def test_porcentaje_ponderado_formula_universal(self):
        self.assertEqual(_porcentaje_ponderado(102.40, 3570), 2.87)

    def test_porcentaje_ponderado_sin_base_es_none(self):
        self.assertIsNone(_porcentaje_ponderado(0, 0))
        self.assertIsNone(_porcentaje_ponderado(10, None))

    def test_escala_de_color_actualizada_5_10(self):
        # CLAUDE.md ("Convenciones de codigo", ACTUALIZADA): verde 0-5%,
        # ambar 5-10%, naranja >=10% (antes era 10/15, ver hallazgo reportado
        # al usuario en el analisis previo a esta Fase 0).
        self.assertEqual(_nivel_desperdicio(4.99), "verde")
        self.assertEqual(_nivel_desperdicio(5.0), "amber")
        self.assertEqual(_nivel_desperdicio(9.99), "amber")
        self.assertEqual(_nivel_desperdicio(10.0), "naranja")
        self.assertIsNone(_nivel_desperdicio(None))


if __name__ == "__main__":
    unittest.main()
