//! Combinador de PDFs: apila páginas de dos en dos en hojas del doble de alto.
//!
//! En vez de copiar páginas a un PDF nuevo, transforma el propio documento: cada página
//! usada se convierte en un Form XObject (reutilizando sus recursos tal cual) y se crea
//! un árbol de páginas nuevo. Lo que deja de usarse se elimina al final.

use lopdf::{dictionary, Dictionary, Document, Object, ObjectId, Stream};

/// Índices 0-based (arriba, abajo).
/// - mitad:   con 60 páginas (0,30), (1,31) … (29,59); si es impar la última sobra.
/// - alterno: (0,2), (1,3), (4,6), (5,7) …
pub fn pares(n: usize, mitad: bool) -> Vec<(usize, usize)> {
    if mitad {
        let m = n / 2;
        (0..m).map(|i| (i, i + m)).collect()
    } else {
        (0..n)
            .step_by(4)
            .flat_map(|b| [(b, b + 2), (b + 1, b + 3)])
            .filter(|&(_, abajo)| abajo < n)
            .collect()
    }
}

/// Busca una clave en la página o en sus padres (MediaBox y Resources se heredan).
fn heredado(doc: &Document, mut id: ObjectId, clave: &[u8]) -> Option<Object> {
    for _ in 0..64 {
        let d = doc.get_dictionary(id).ok()?;
        if let Ok(v) = d.get(clave) {
            return Some(v.clone());
        }
        id = d.get(b"Parent").ok()?.as_reference().ok()?;
    }
    None
}

fn numero(o: &Object) -> Option<f64> {
    o.as_float().ok().map(f64::from).or_else(|| o.as_i64().ok().map(|v| v as f64))
}

/// [x0, y0, x1, y1] de la MediaBox de la página (A4 si falta o está rota).
fn caja(doc: &Document, pagina: ObjectId) -> [f64; 4] {
    let leer = || -> Option<[f64; 4]> {
        let obj = heredado(doc, pagina, b"MediaBox")?;
        let arr = doc.dereference(&obj).ok()?.1.as_array().ok()?;
        let v: Vec<f64> = arr.iter().filter_map(|o| doc.dereference(o).ok().and_then(|(_, o)| numero(o))).collect();
        let c = [v.first()?.min(*v.get(2)?), v[1].min(v[3]), v[0].max(v[2]), v[1].max(v[3])];
        (c[2] > c[0] && c[3] > c[1]).then_some(c)
    };
    leer().unwrap_or([0.0, 0.0, 595.0, 842.0])
}

/// Saca el contenido de la página sin descomprimir si es un solo stream (lo normal).
fn contenido(doc: &mut Document, pagina: ObjectId) -> Stream {
    let contents = doc.get_dictionary(pagina).ok().and_then(|d| d.get(b"Contents").ok().cloned());
    if let Some(Object::Reference(id)) = contents {
        if let Ok(Object::Stream(s)) = doc.get_object_mut(id) {
            // La página original se descarta: se puede mover el contenido en vez de copiarlo.
            let mut dict = Dictionary::new();
            for clave in [&b"Filter"[..], b"DecodeParms"] {
                if let Ok(v) = s.dict.get(clave) {
                    dict.set(clave, v.clone());
                }
            }
            return Stream::new(dict, std::mem::take(&mut s.content));
        }
    }
    // Varios streams (o ninguno): unirlos descomprimidos y volver a comprimir.
    let mut s = Stream::new(Dictionary::new(), doc.get_page_content(pagina));
    let _ = s.compress();
    s
}

#[derive(Clone, Copy)]
struct Forma {
    id: ObjectId,
    caja: [f64; 4],
    giro: i64, // /Rotate de la página: 0, 90, 180 o 270
}

/// Matriz `cm` que coloca la página en un hueco de `ancho`×`alto` a la altura `dy`:
/// aplica su /Rotate, la escala sin deformar y la centra (igual que pikepdf/qpdf).
fn colocacion(f: Forma, ancho: f64, alto: f64, dy: f64) -> String {
    let [x0, y0, x1, y1] = f.caja;
    let (w, h) = (x1 - x0, y1 - y0);
    // Giro en sentido horario como lo muestra un visor: [a b c d e f] sobre la caja ya llevada a (0,0).
    let (m, vw, vh) = match f.giro {
        90 => ([0.0, -1.0, 1.0, 0.0, 0.0, w], h, w),
        180 => ([-1.0, 0.0, 0.0, -1.0, w, h], w, h),
        270 => ([0.0, 1.0, -1.0, 0.0, h, 0.0], h, w),
        _ => ([1.0, 0.0, 0.0, 1.0, 0.0, 0.0], w, h),
    };
    let [a, b, c, d, e, g] = m;
    let (e, g) = (e - a * x0 - c * y0, g - b * x0 - d * y0);
    let s = (ancho / vw).min(alto / vh);
    let (tx, ty) = ((ancho - vw * s) / 2.0, dy + (alto - vh * s) / 2.0);
    format!("{} {} {} {} {} {} cm", a * s, b * s, c * s, d * s, e * s + tx, g * s + ty)
}

/// Devuelve el PDF combinado y el número de hojas.
/// Recibe el PDF por valor para soltarlo justo después de leerlo (menos memoria en el pico).
pub fn combinar(datos: Vec<u8>, mitad: bool) -> Result<(Vec<u8>, usize), String> {
    let tam = datos.len();
    let mut doc = Document::load_mem(&datos).map_err(|e| format!("No se pudo leer el PDF ({e})"))?;
    drop(datos);
    if doc.is_encrypted() {
        if !doc.was_encrypted() {
            return Err("PDF protegido con contraseña".into());
        }
        // Se pudo descifrar sin contraseña (solo tenía restricciones): se guarda sin cifrar.
        doc.trailer.remove(b"Encrypt");
        doc.encryption_state = None;
    }

    let paginas: Vec<ObjectId> = doc.get_pages().into_values().collect();
    let lista = pares(paginas.len(), mitad);
    if lista.is_empty() {
        return Err("No tiene suficientes páginas para este modo".into());
    }
    let [x0, y0, x1, y1] = caja(&doc, paginas[0]);
    let (ancho, alto) = (x1 - x0, y1 - y0); // el tamaño de la primera página se usa para todas

    // 1. Cada página usada pasa a ser un Form XObject.
    let mut formas: Vec<Option<Forma>> = vec![None; paginas.len()];
    for &(a, b) in &lista {
        for i in [a, b] {
            let p = paginas[i];
            let c = caja(&doc, p);
            let giro = heredado(&doc, p, b"Rotate").and_then(|o| o.as_i64().ok()).unwrap_or(0).rem_euclid(360) / 90 * 90;
            let recursos = heredado(&doc, p, b"Resources").unwrap_or_else(|| Object::Dictionary(dictionary! {}));
            let mut s = contenido(&mut doc, p);
            s.dict.set("Type", "XObject");
            s.dict.set("Subtype", "Form");
            s.dict.set("BBox", c.iter().map(|&v| Object::Real(v)).collect::<Vec<_>>());
            s.dict.set("Resources", recursos);
            formas[i] = Some(Forma { id: doc.add_object(s), caja: c, giro });
        }
    }

    // 2. Hojas nuevas: cada forma escalada al tamaño de la primera página.
    let raiz = doc
        .catalog()
        .and_then(|c| c.get(b"Pages"))
        .and_then(Object::as_reference)
        .map_err(|_| "El PDF no tiene árbol de páginas".to_string())?;
    let colocar = |f: Forma, dy: f64| colocacion(f, ancho, alto, dy);
    let mut hijos = Vec::with_capacity(lista.len());
    for &(a, b) in &lista {
        let (arriba, abajo) = (formas[a].unwrap(), formas[b].unwrap());
        let ops = format!("q {} /B Do Q q {} /A Do Q", colocar(abajo, 0.0), colocar(arriba, alto));
        let cid = doc.add_object(Stream::new(dictionary! {}, ops.into_bytes()));
        let hoja = dictionary! {
            "Type" => "Page",
            "Parent" => raiz,
            "MediaBox" => vec![0.into(), 0.into(), Object::Real(ancho), Object::Real(alto * 2.0)],
            "Resources" => dictionary! { "XObject" => dictionary! { "A" => arriba.id, "B" => abajo.id } },
            "Contents" => cid,
        };
        hijos.push(Object::Reference(doc.add_object(hoja)));
    }

    // 3. Sustituir el árbol de páginas y quitar lo que apuntaba a las páginas viejas.
    let nodo = doc.get_object_mut(raiz).and_then(Object::as_dict_mut).map_err(|e| e.to_string())?;
    for clave in ["Rotate", "CropBox", "MediaBox", "Resources"] {
        nodo.remove(clave.as_bytes()); // heredables: no deben afectar a las hojas nuevas
    }
    nodo.set("Count", hijos.len() as i64);
    nodo.set("Kids", hijos);
    if let Ok(cat) = doc.catalog_mut() {
        for clave in ["Outlines", "StructTreeRoot", "Names", "Dests", "AcroForm", "PageLabels", "OpenAction"] {
            cat.remove(clave.as_bytes());
        }
    }
    doc.prune_objects();

    let hojas = lista.len();
    let mut salida = Vec::with_capacity(tam + tam / 8);
    doc.save_to(&mut salida).map_err(|e| format!("No se pudo guardar ({e})"))?;
    Ok((salida, hojas))
}

// ---- Interfaz para JavaScript (WebAssembly sin dependencias extra) ----
#[cfg(target_arch = "wasm32")]
mod wasm {
    use std::sync::Mutex;

    static SALIDA: Mutex<Vec<u8>> = Mutex::new(Vec::new());

    #[unsafe(no_mangle)]
    pub extern "C" fn reservar(n: usize) -> *mut u8 {
        let mut v = Vec::<u8>::with_capacity(n);
        let p = v.as_mut_ptr();
        std::mem::forget(v);
        p
    }

    /// Procesa `n` bytes en `p` (y los libera). Devuelve hojas, o -1 si hay error (el mensaje queda en la salida).
    #[unsafe(no_mangle)]
    pub unsafe extern "C" fn procesar(p: *mut u8, n: usize, mitad: u32) -> i32 {
        let datos = unsafe { Vec::from_raw_parts(p, n, n) };
        let r = super::combinar(datos, mitad != 0);
        let mut salida = SALIDA.lock().unwrap();
        match r {
            Ok((pdf, hojas)) => {
                *salida = pdf;
                hojas as i32
            }
            Err(e) => {
                *salida = e.into_bytes();
                -1
            }
        }
    }

    #[unsafe(no_mangle)]
    pub extern "C" fn salida_ptr() -> *const u8 {
        SALIDA.lock().unwrap().as_ptr()
    }

    #[unsafe(no_mangle)]
    pub extern "C" fn salida_len() -> usize {
        SALIDA.lock().unwrap().len()
    }

    // lopdf pide bytes aleatorios al preparar el descifrado (nunca ciframos la salida).
    // ponytail: PRNG simple, no criptográfico; vale porque el resultado se guarda sin cifrar.
    static SEMILLA: Mutex<u64> = Mutex::new(0x9E37_79B9_7F4A_7C15);

    #[unsafe(no_mangle)]
    unsafe extern "Rust" fn __getrandom_v03_custom(dest: *mut u8, len: usize) -> Result<(), getrandom::Error> {
        let mut x = SEMILLA.lock().unwrap();
        for i in 0..len {
            *x ^= *x << 13;
            *x ^= *x >> 7;
            *x ^= *x << 17;
            unsafe { *dest.add(i) = *x as u8 };
        }
        Ok(())
    }
}

#[cfg(test)]
mod tests {
    use super::pares;

    #[test]
    fn emparejado() {
        assert_eq!(pares(8, false), [(0, 2), (1, 3), (4, 6), (5, 7)]);
        assert_eq!(pares(7, false), [(0, 2), (1, 3), (4, 6)]);
        assert_eq!(pares(5, true), [(0, 2), (1, 3)]);
        assert_eq!(pares(1, true), []);
        assert_eq!(pares(60, true)[29], (29, 59));
    }
}
