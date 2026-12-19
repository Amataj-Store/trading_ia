# -*- coding: utf-8 -*-
"""Regresión P1.2.0: resolver devuelve R:R real en ganadas (no ±1 falso)."""
from __future__ import annotations

import numpy as np

from scripts.mide_analista import resolver


def _arrays(high, low, close):
    return (
        np.array(high, dtype=float),
        np.array(low, dtype=float),
        np.array(close, dtype=float),
    )


def test_resolver_ganada_devuelve_rr_real_long():
    # entry=2000, invalid=1995 (risk 5), target=2010 (reward 10) -> R:R=2.0
    high, low, close = _arrays([2010], [1998], [2008])
    res, r, _ = resolver(high, low, close, 0, 2000.0, 1995.0, 2010.0, True, False)
    assert res == "ganada"
    assert abs(r - 2.0) < 1e-6, f"Esperaba R:R=2.0, got {r}"


def test_resolver_ganada_devuelve_rr_real_short():
    # entry=2000, invalid=2005 (risk 5), target=1990 (reward 10) -> R:R=2.0
    high, low, close = _arrays([2002], [1990], [1992])
    res, r, _ = resolver(high, low, close, 0, 2000.0, 2005.0, 1990.0, False, False)
    assert res == "ganada"
    assert abs(r - 2.0) < 1e-6, f"Esperaba R:R=2.0, got {r}"


def test_resolver_ganada_rr_fraccionario():
    # entry=2000, invalid=1995 (risk 5), target=2002.5 (reward 2.5) -> R:R=0.5
    high, low, close = _arrays([2003], [1998], [2002])
    res, r, _ = resolver(high, low, close, 0, 2000.0, 1995.0, 2002.5, True, False)
    assert res == "ganada"
    assert abs(r - 0.5) < 1e-6, f"Esperaba R:R=0.5, got {r}"


def test_resolver_perdida_sigue_siendo_menos_uno():
    # entry=2000, invalid=1995, target=2010, precio cae a 1994 -> SL hit
    high, low, close = _arrays([2001], [1994], [1995])
    res, r, _ = resolver(high, low, close, 0, 2000.0, 1995.0, 2010.0, True, False)
    assert res == "perdida"
    assert r == -1.0, f"Perdida debe ser -1.0, got {r}"


def test_resolver_tiempo_devuelve_r_real():
    # entry=2000, invalid=1995 (risk 5), target=2010, precio cierra en 2002.5 -> +0.5R
    high, low, close = _arrays([2003], [1998], [2002.5])
    res, r, _ = resolver(high, low, close, 0, 2000.0, 1995.0, 2010.0, True, False)
    assert res == "tiempo"
    assert abs(r - 0.5) < 1e-6, f"Esperaba 0.5R, got {r}"


def test_resolver_ambos_en_misma_vela_es_perdida():
    # high=2010 (TP) y low=1990 (SL) en la misma vela -> pesimista: perdida
    high, low, close = _arrays([2010], [1990], [2000])
    res, r, _ = resolver(high, low, close, 0, 2000.0, 1995.0, 2010.0, True, False)
    assert res == "perdida"
    assert r == -1.0


def test_resolver_rr_real_short_tiempo():
    # short: entry=2000, invalid=2005 (risk 5), target=1990; cierra en 1997.5 -> +0.5R
    high, low, close = _arrays([2001], [1997], [1997.5])
    res, r, _ = resolver(high, low, close, 0, 2000.0, 2005.0, 1990.0, False, False)
    assert res == "tiempo"
    assert abs(r - 0.5) < 1e-6, f"Esperaba 0.5R, got {r}"


def test_resolver_pendiente_llena_y_gana_rr_real():
    # Entrada pendiente long en 2000 (precio inicial 1998), invalid 1995, target 2010.
    # Vela 0: low 1996 (>1995, no cancela), high 2001 (llena en 2000). Vela 1: high 2010 -> gana 2R.
    high, low, close = _arrays([2001, 2010], [1996, 1999], [1997, 2009])
    res, r, hold = resolver(high, low, close, 0, 2000.0, 1995.0, 2010.0, True, True)
    assert res == "ganada"
    assert abs(r - 2.0) < 1e-6, f"Esperaba R:R=2.0, got {r}"
    assert hold == 1


def test_historial_guarda_r_real_no_2wr_menos_1():
    # Media ponderada de los R medios por setup en HISTORIAL (snapshot 785, HTF A).
    # Con R real da ~0.982; con la métrica falsa 2·WR−1 daría ~0.353.
    from engine.estrategias import HISTORIAL

    n = sum(d["n"] for d in HISTORIAL.values())
    r_medio = sum(d["n"] * d["r"] for d in HISTORIAL.values()) / n
    assert n == 785
    assert abs(r_medio - 0.982) < 0.005, f"R medio ponderado {r_medio:.4f} no es el real 0.982"
