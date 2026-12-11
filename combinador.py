"""Lógica compartida: combina páginas de un PDF en parejas verticales.

Modos:
- "alterno": (1,3), (2,4), (5,7), (6,8)...
- "mitad":   con 60 páginas, (1,31), (2,32), ... (30,60)
"""
from pathlib import Path

from pikepdf import Pdf, Rectangle

MB = 1024 * 1024

MODOS = {
    "alterno": "Alterno: 1+3, 2+4, 5+7, 6+8...",
    "mitad": "Por mitades: 1+31, 2+32... (con 60 páginas)",
}


def pares(num_paginas, modo="alterno"):
    """Índices 0-based (arriba, abajo). Se descartan las páginas sin pareja (p. ej. la última si el total es impar en modo mitad)."""
    if modo == "mitad":
        mitad = num_paginas // 2
        return [(i, i + mitad) for i in range(mitad)]
    return [(b + i, b + i + 2) for b in range(0, num_paginas, 4) for i in (0, 1) if b + i + 2 < num_paginas]


def combinar(origen, progreso=None, modo="alterno"):
    """Devuelve un Pdf nuevo con cada par apilado en una página del doble de alto.

    Usa el tamaño de la primera página para todas. `progreso(i, total)` se llama tras cada par.
    """
    lista = pares(len(origen.pages), modo)
    if not lista:
        raise ValueError("El PDF no tiene suficientes páginas para este modo")

    caja = origen.pages[0].mediabox
    ancho, alto = float(caja[2] - caja[0]), float(caja[3] - caja[1])

    salida = Pdf.new()
    for i, (arriba, abajo) in enumerate(lista, 1):
        pagina = salida.add_blank_page(page_size=(ancho, alto * 2))
        pagina.add_overlay(origen.pages[abajo], Rectangle(0, 0, ancho, alto))
        pagina.add_overlay(origen.pages[arriba], Rectangle(0, alto, ancho, alto * 2))
        if progreso:
            progreso(i, len(lista))
    return salida


def memoria_necesaria_mb(tamano_bytes):
    """Memoria extra estimada para combinar un PDF de ese tamaño.

    Medido: un PDF de 173 MB usa ~190 MB extra. Se deja margen por si el PDF es más complejo.
    """
    # ponytail: estimación fija; si aun así hay OOM, subir el factor o el margen.
    return int(tamano_bytes / MB * 1.5) + 100


def memoria_libre_mb():
    """MB que quedan antes de que el servidor mate la app, o None si no se puede saber.

    Usa el límite del contenedor (cgroup v2 o v1) y la memoria libre del sistema; el menor de los dos.
    """
    libres = []
    try:
        info = dict(linea.split(":", 1) for linea in Path("/proc/meminfo").read_text().splitlines())
        libres.append(int(info["MemAvailable"].split()[0]) // 1024)
    except (OSError, KeyError, ValueError):
        pass
    cg = Path("/sys/fs/cgroup")
    for limite, uso, stat, cache in (
        ("memory.max", "memory.current", "memory.stat", "inactive_file"),
        ("memory/memory.limit_in_bytes", "memory/memory.usage_in_bytes", "memory/memory.stat", "total_inactive_file"),
    ):
        try:
            texto = (cg / limite).read_text().strip()
            if texto == "max":
                break
            # La caché de archivos inactiva se libera sola antes de un OOM: no cuenta como usada.
            stats = dict(linea.split() for linea in (cg / stat).read_text().splitlines())
            usado = int((cg / uso).read_text()) - int(stats.get(cache, 0))
            libres.append((int(texto) - usado) // MB)
            break
        except (OSError, ValueError):
            continue
    return min(libres) if libres else None


if __name__ == "__main__":
    assert memoria_necesaria_mb(173 * MB) >= 190
    libre = memoria_libre_mb()
    assert libre is None or libre > 0, libre

    assert pares(8) == [(0, 2), (1, 3), (4, 6), (5, 7)]
    assert pares(7) == [(0, 2), (1, 3), (4, 6)]
    assert pares(2) == []
    assert len(pares(400)) == 200  # sin el antiguo tope de 160 páginas
    assert pares(60, "mitad")[:2] == [(0, 30), (1, 31)] and pares(60, "mitad")[-1] == (29, 59)
    assert pares(5, "mitad") == [(0, 2), (1, 3)]  # la página 5 queda sin pareja
    assert pares(1, "mitad") == []

    origen = Pdf.new()
    for _ in range(8):
        origen.add_blank_page(page_size=(100, 200))
    salida = combinar(origen)
    assert len(salida.pages) == 4
    assert [float(v) for v in salida.pages[0].mediabox] == [0, 0, 100, 400]
    assert len(combinar(origen, modo="mitad").pages) == 4
    print("ok")
