import os
import shutil
import tempfile
import threading
import time
import zipfile
from pathlib import Path

import pikepdf
import streamlit as st
from pikepdf import Pdf
from streamlit.runtime.scriptrunner import get_script_run_ctx

from combinador import MB, MODOS, combinar, memoria_libre_mb, memoria_necesaria_mb

AVISO_LOTE_MB = 300  # avisar si lo subido supera esto
AVISO_LIBRE_MB = 300  # avisar si al servidor le queda menos que esto

st.set_page_config(page_title="Combinador de PDFs", page_icon="📄", layout="wide")
st.session_state.setdefault("uploader_key", 0)
st.session_state.setdefault("resultados", [])


def limpiar():
    """Borra del disco los resultados anteriores de esta sesión y los de sesiones abandonadas (> 1 h)."""
    carpeta = st.session_state.pop("carpeta", None)
    if carpeta:
        shutil.rmtree(carpeta, ignore_errors=True)
    st.session_state.resultados = []
    # /tmp puede estar en memoria (tmpfs): no dejar que se acumulen carpetas de pestañas cerradas.
    for vieja in Path(tempfile.gettempdir()).glob("combinador_*"):
        if time.time() - vieja.stat().st_mtime > 3600:
            shutil.rmtree(vieja, ignore_errors=True)


st.title("📄 Combinador de PDFs")
st.write("Combina páginas de un PDF en parejas verticales (una arriba, otra abajo).")
modo = st.radio("Patrón de combinación", list(MODOS), format_func=MODOS.get, horizontal=True, index=list(MODOS).index("mitad"))

archivos = st.file_uploader(
    "Sube uno o varios PDFs",
    type=["pdf"],
    accept_multiple_files=True,
    key=f"file_uploader_{st.session_state.uploader_key}",
)

if not archivos:
    limpiar()
    st.info("👆 Sube uno o varios archivos PDF para comenzar")
    st.markdown("""
---
### 📝 Cómo funciona
1. **Sube uno o varios PDFs** usando el selector de archivos de arriba
2. **Haz clic en "Procesar"** y espera a que termine el procesamiento
3. **Descarga los archivos:** todos juntos en un ZIP o uno por uno

### 🔄 Patrones de combinación
**Alterno:** 1 (arriba) + 3 (abajo), 2 + 4, 5 + 7, 6 + 8...

**Por mitades:** el total se divide entre 2. Con 60 páginas: 1 + 31, 2 + 32, ... 30 + 60.
Si el total es impar, la última página queda sin pareja y se descarta.

El resultado son páginas del doble de altura con dos páginas del documento original.
""")
    st.stop()

col1, col2 = st.columns([3, 1])
col1.info(f"📁 {len(archivos)} archivo(s) subido(s)")
if col2.button("🗑️ Borrar todos", width="stretch"):
    # Cambiar el key vacía el widget, pero Streamlit sigue guardando los PDFs subidos en memoria
    # hasta que se cierra la sesión. Hay que borrarlos a mano o la memoria crece con cada lote.
    ctx = get_script_run_ctx()
    ctx.uploaded_file_mgr.remove_session_files(ctx.session_id)
    st.session_state.uploader_key += 1
    st.rerun()

with st.expander(f"📋 Ver los {len(archivos)} archivo(s) subido(s)"):
    st.markdown("\n".join(f"{i}. {a.name}" for i, a in enumerate(archivos, 1)))


def tamano(archivo):
    return archivo.getbuffer().nbytes


total_mb = sum(map(tamano, archivos)) / MB
if total_mb > AVISO_LOTE_MB:
    st.warning(
        f"⚠️ Has subido {total_mb:.0f} MB en total. El servidor tiene poca memoria: "
        "si falla, procesa los archivos en tandas más pequeñas."
    )
libre = memoria_libre_mb()
if libre is not None and libre < AVISO_LIBRE_MB:
    st.warning(
        f"⚠️ Al servidor le quedan solo {libre} MB de memoria. Pulsa «Borrar todos» "
        "o recarga la página para liberarla antes de procesar."
    )


@st.cache_resource
def candado():
    """Compartido por todas las sesiones: solo se procesa un lote a la vez en el servidor."""
    return threading.Lock()


def procesar(archivo, carpeta, barra):
    inicio = time.time()
    nombre = f"{os.path.splitext(archivo.name)[0]}_Combinado.pdf"
    ruta = os.path.join(carpeta, nombre)
    progreso = lambda i, n: barra.progress(i / n, text=f"{archivo.name}: {i}/{n}")
    archivo.seek(0)
    # Se lee directamente del archivo subido y se guarda en disco: sin copias extra en memoria.
    with Pdf.open(archivo) as origen, combinar(origen, progreso, modo) as salida:
        salida.save(ruta, compress_streams=True, object_stream_mode=pikepdf.ObjectStreamMode.generate)
        pares = len(salida.pages)
    return {"nombre": nombre, "nombre_original": archivo.name, "ruta": ruta, "tiempo": time.time() - inicio, "pares": pares}


def leer(ruta):
    """Se pasa a download_button: el archivo solo se carga en memoria cuando alguien pulsa descargar."""
    return lambda: Path(ruta).read_bytes()


if st.button("🚀 Procesar todos los PDFs", type="primary"):
    limpiar()
    # ponytail: si la sesión se abandona la carpeta queda en /tmp hasta que el servidor se reinicia.
    carpeta = st.session_state.carpeta = tempfile.mkdtemp(prefix="combinador_")
    resultados = []
    general = st.progress(0.0)
    inicio = time.time()
    lock = candado()
    # Dos personas procesando a la vez duplican el pico de memoria: se hace por turnos.
    if not lock.acquire(blocking=False):
        with st.spinner("⏳ Otra persona está procesando PDFs. Esperando turno..."):
            lock.acquire()
    try:
        with st.expander("📊 Ver detalles de procesamiento"):
            for n, archivo in enumerate(archivos):
                general.progress(n / len(archivos), text=f"Procesando {n + 1}/{len(archivos)}: {archivo.name}")
                necesaria, libre = memoria_necesaria_mb(tamano(archivo)), memoria_libre_mb()
                if libre is not None and libre < necesaria:
                    st.error(
                        f"❌ {archivo.name}: no hay memoria suficiente (necesita ~{necesaria} MB, "
                        f"quedan {libre} MB). Procésalo solo o en otro momento."
                    )
                    continue
                try:
                    resultados.append(procesar(archivo, carpeta, st.progress(0.0, text=archivo.name)))
                except MemoryError:
                    st.error(f"❌ {archivo.name}: el archivo es demasiado grande para la memoria del servidor.")
                except Exception as e:
                    st.error(f"❌ {archivo.name}: {e}")
    finally:
        lock.release()
    if len(resultados) > 1:
        # PDFs ya comprimidos: ZIP_STORED evita gastar CPU sin ganar tamaño. Escrito en disco, no en memoria.
        with zipfile.ZipFile(os.path.join(carpeta, "PDFs_Combinados.zip"), "w", zipfile.ZIP_STORED) as zf:
            for r in resultados:
                zf.write(r["ruta"], r["nombre"])
    general.progress(1.0, text=f"✅ Procesamiento completado en {time.time() - inicio:.2f}s")
    if not resultados:
        st.warning("⚠️ No se procesó ningún archivo correctamente")
    st.session_state.resultados = resultados

# Los resultados viven en session_state: descargar o cambiar el selectbox reejecuta el script sin perderlos.
resultados = st.session_state.resultados
if resultados:
    st.divider()
    st.header("📥 Descargar archivos procesados")
    st.success(f"🎉 {len(resultados)} archivo(s) procesado(s) correctamente")

    if len(resultados) > 1:
        st.download_button(
            "📦 Descargar todos (ZIP)",
            data=leer(os.path.join(st.session_state.carpeta, "PDFs_Combinados.zip")),
            file_name="PDFs_Combinados.zip",
            mime="application/zip",
            type="primary",
        )
        st.divider()

    st.subheader("📄 Descargar archivos individuales")
    sel = resultados[
        st.selectbox(
            "Selecciona un archivo para descargar:",
            range(len(resultados)),
            format_func=lambda i: f"{i + 1}. {resultados[i]['nombre_original']} → {resultados[i]['nombre']}",
        )
    ]
    col1, col2 = st.columns(2)
    col1.metric("Tiempo de proceso", f"{sel['tiempo']:.2f}s")
    col2.metric("Pares procesados", sel["pares"])
    st.download_button(
        f"⬇️ Descargar {sel['nombre']}",
        data=leer(sel["ruta"]),
        file_name=sel["nombre"],
        mime="application/pdf",
        width="stretch",
    )
