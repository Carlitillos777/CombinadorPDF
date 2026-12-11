import time
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

import pikepdf
from pikepdf import Pdf

from combinador import combinar


def procesar_pdf():
    path_origen = filedialog.askopenfilename(title="Selecciona el PDF", filetypes=[("PDF files", "*.pdf")])
    if not path_origen:
        return
    modo = "mitad" if messagebox.askyesno(
        "Patrón de combinación",
        "¿Combinar por mitades? (con 60 páginas: 1+31, 2+32...)\n\nNo = patrón alterno (1+3, 2+4, 5+7...)",
    ) else "alterno"

    ventana = tk.Toplevel()
    ventana.title("Procesando PDF")
    ventana.geometry("400x120")
    ventana.resizable(False, False)
    estado = tk.Label(ventana, text="Combinando páginas...", font=("Arial", 10))
    estado.pack(pady=10)
    barra = ttk.Progressbar(ventana, length=350, mode="determinate")
    barra.pack(pady=10)

    def progreso(i, total):
        barra["maximum"] = total
        barra["value"] = i
        estado.config(text=f"Combinando par {i}/{total}")
        ventana.update()

    try:
        inicio = time.time()
        with Pdf.open(path_origen) as origen, combinar(origen, progreso, modo) as salida:
            ventana.destroy()
            path_destino = filedialog.asksaveasfilename(
                title="Guardar PDF combinado", defaultextension=".pdf", filetypes=[("PDF files", "*.pdf")]
            )
            if not path_destino:
                return
            salida.save(path_destino, compress_streams=True, object_stream_mode=pikepdf.ObjectStreamMode.generate)
            messagebox.showinfo(
                "Éxito",
                f"PDF generado correctamente\n"
                f"Páginas combinadas: {len(salida.pages)}\n"
                f"Tiempo total: {time.time() - inicio:.2f} segundos",
            )
    except Exception as e:
        if ventana.winfo_exists():
            ventana.destroy()
        messagebox.showerror("Error", f"Ocurrió un error: {e}")


root = tk.Tk()
root.withdraw()
procesar_pdf()
root.destroy()
