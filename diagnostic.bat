@echo off
cd "E:\Proyectos IA\orodesk"
echo === MEDICIÓN ACTUAL ===
python scripts\mide_analista.py 12 8 > medicion.txt 2>&1
findstr /c:"Evaluados" medicion.txt
findstr /c:"trades" medicion.txt

echo.
echo === HISTORIAL ACTUAL ===
python -c "from engine.estrategias import HISTORIAL; total=sum(v.get('n',0) for v in HISTORIAL.values() if isinstance(v,dict)); print(f'TOTAL HISTORIAL: {total}')"

echo.
echo === DISCREPANCIA ===
set /a DIF=830-810
echo Diferencia: %DIF% trades

echo.
echo === DETALLE HISTORIAL ===
python -c "from engine.estrategias import HISTORIAL; [print(f'{k}: n={v.get(\"n\",\"\")}') for k,v in HISTORIAL.items() if isinstance(v,dict)]"