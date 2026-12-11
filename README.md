# Combinador de PDFs

Combina las páginas de un PDF de dos en dos, una encima de otra, en hojas del doble de alto.

Patrones:
- **Por mitades** (por defecto): el total se divide entre 2. Con 60 páginas: 1+31, 2+32 … 30+60. Si es impar, la última se descarta.
- **Alterno**: 1+3, 2+4, 5+7, 6+8 …

## Versiones

| Archivo | Qué es | Cómo se usa |
|---|---|---|
| `combinador.html` | **Versión principal.** Motor en Rust compilado a WebAssembly dentro de un solo HTML. | Doble clic. Funciona sin internet y los PDFs no salen del ordenador. |
| `combinador-js.html` | La misma página con el motor en JavaScript (`pdf-lib`). | Doble clic. Alternativa; no aplica la rotación de páginas giradas. |
| `app.py` | Web en Streamlit, publicada en Streamlit Community Cloud. | `streamlit run app.py` |
| `combinar_pdf.py` | Versión de escritorio con Tkinter. | `python combinar_pdf.py` |

`app.py` y `combinar_pdf.py` comparten la lógica de `combinador.py` (con `pikepdf`).

## Estructura

```
combinador.html        versión principal (Rust/WebAssembly)
combinador-js.html     versión JavaScript
combinador_wasm/       código Rust del motor
  src/lib.rs           emparejado y combinación
  construir.py         compila a WebAssembly y lo incrusta en combinador.html
  examples/run.rs      prueba nativa por línea de comandos
app.py                 web Streamlit (Streamlit Cloud la despliega desde aquí: no mover)
combinador.py          lógica Python compartida + control de memoria
combinar_pdf.py        versión de escritorio
requirements.txt       dependencias de la web Streamlit
```

## Recompilar el motor Rust

```sh
rustup target add wasm32-unknown-unknown   # una sola vez
python combinador_wasm/construir.py
```

Prueba nativa: `cargo run --release --example run -- entrada.pdf salida.pdf mitad` (desde `combinador_wasm/`).

## Pruebas

```sh
python combinador.py                       # autocomprobación de la lógica Python
cd combinador_wasm && cargo test           # emparejado en Rust
```

## Despliegue

Cada push a `main` redespliega `app.py` en Streamlit Community Cloud.
