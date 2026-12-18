#!/usr/bin/env python3
"""Ver el contenido de estrategias.py en el commit anterior."""

import subprocess

# Ver el contenido en el commit 2e475a2
result = subprocess.run(['git', 'show', '2e475a2:engine/estrategias.py'], capture_output=True, text=True)
print("=== CONTENIDO EN COMMIT 2e475a2 ===")
print(result.stdout[:800])

print("\n=== CONTENIDO ACTUAL ===")
with open('engine/estrategias.py', 'r', encoding='utf-8') as f:
    print(f.read()[:800])