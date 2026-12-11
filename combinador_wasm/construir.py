"""Compila el motor Rust a WebAssembly y lo incrusta en ../combinador.html.

Uso: python combinador_wasm/construir.py   (requiere: rustup target add wasm32-unknown-unknown)
Prueba nativa: cargo run --release --example run -- entrada.pdf salida.pdf [mitad|alterno]
"""
import base64, re, subprocess
from pathlib import Path

aqui = Path(__file__).resolve().parent
subprocess.run(["cargo", "build", "--release", "--target", "wasm32-unknown-unknown"], cwd=aqui, check=True)
wasm = (aqui / "target/wasm32-unknown-unknown/release/combinador_wasm.wasm").read_bytes()
html = aqui.parent / "combinador.html"
texto, n = re.subn(r'const WASM_B64 = "[^"]*";', lambda _: f'const WASM_B64 = "{base64.b64encode(wasm).decode()}";', html.read_text())
assert n == 1, "No se encontró WASM_B64 en el HTML"
html.write_text(texto)
print(f"OK: {len(wasm) // 1024} KB de WebAssembly incrustados en {html.name}")
