from flask import Flask, render_template, request, redirect, url_for, make_response
from weasyprint import HTML
import sqlite3
from datetime import date
import os

app = Flask(__name__)

# Render uses an ephemeral filesystem. SQLite is fine for demos/tests.
# For production data, use a managed DB (PostgreSQL/MySQL).
DB_PATH = os.path.join(os.path.dirname(__file__), "db.sqlite3")

def get_conn():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn

def format_cop(value: int) -> str:
    s = f"{int(value):,}".replace(",", ".")
    return s

def format_num6(n: int) -> str:
    return f"{n:06d}"

def init_db():
    conn = get_conn()
    cur = conn.cursor()

    cur.execute("""
    CREATE TABLE IF NOT EXISTS clientes (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        nombre TEXT NOT NULL,
        doc TEXT NOT NULL,
        telefono TEXT,
        email TEXT,
        direccion TEXT,
        ciudad TEXT
    )
    """)

    cur.execute("""
    CREATE TABLE IF NOT EXISTS consecutivos (
        tipo TEXT PRIMARY KEY,
        ultimo_numero INTEGER NOT NULL
    )
    """)

    cur.execute("""
    CREATE TABLE IF NOT EXISTS documentos (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        tipo TEXT NOT NULL,
        numero INTEGER NOT NULL,
        fecha TEXT NOT NULL,
        cliente_id INTEGER NOT NULL,
        observaciones TEXT,
        total INTEGER NOT NULL,
        FOREIGN KEY(cliente_id) REFERENCES clientes(id)
    )
    """)

    cur.execute("""
    CREATE TABLE IF NOT EXISTS documento_items (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        documento_id INTEGER NOT NULL,
        descripcion TEXT NOT NULL,
        cantidad INTEGER NOT NULL,
        v_unit INTEGER NOT NULL,
        subtotal INTEGER NOT NULL,
        FOREIGN KEY(documento_id) REFERENCES documentos(id)
    )
    """)

    # Inicializa consecutivos si no existen
    # Facturas desde 000100 => ultimo_numero = 99
    for tipo in ["FAC", "COT", "CC"]:
        cur.execute("SELECT tipo FROM consecutivos WHERE tipo = ?", (tipo,))
        if cur.fetchone() is None:
            cur.execute("INSERT INTO consecutivos (tipo, ultimo_numero) VALUES (?, ?)", (tipo, 99))

    conn.commit()
    conn.close()

def next_numero(tipo: str) -> int:
    conn = get_conn()
    cur = conn.cursor()
    cur.execute("SELECT ultimo_numero FROM consecutivos WHERE tipo = ?", (tipo,))
    row = cur.fetchone()
    if row is None:
        cur.execute("INSERT INTO consecutivos (tipo, ultimo_numero) VALUES (?, ?)", (tipo, 99))
        last = 99
    else:
        last = row["ultimo_numero"]

    nxt = last + 1
    cur.execute("UPDATE consecutivos SET ultimo_numero = ? WHERE tipo = ?", (nxt, tipo))
    conn.commit()
    conn.close()
    return nxt

def tipo_title(tipo: str) -> str:
    return {"FAC":"FACTURA", "COT":"COTIZACIÓN", "CC":"CUENTA DE COBRO"}.get(tipo, "DOCUMENTO")

def tipo_prefix(tipo: str) -> str:
    return {"FAC":"FAC", "COT":"COT", "CC":"CC"}.get(tipo, "DOC")

@app.before_request
def _ensure_db():
    # Ensure DB exists even on fresh deploys
    init_db()

@app.get("/")
def home():
    return redirect(url_for("documento_new"))

@app.get("/clientes/nuevo")
def clientes_new():
    return render_template("clientes_new.html")

@app.post("/clientes/nuevo")
def clientes_create():
    nombre = (request.form.get("nombre") or "").strip()
    doc = (request.form.get("doc") or "").strip()
    telefono = (request.form.get("telefono") or "").strip()
    email = (request.form.get("email") or "").strip()
    direccion = (request.form.get("direccion") or "").strip()
    ciudad = (request.form.get("ciudad") or "").strip()

    if not nombre or not doc:
        return render_template("clientes_new.html", error="Nombre y NIT/CC son obligatorios.", form=request.form)

    conn = get_conn()
    cur = conn.cursor()
    cur.execute("""
        INSERT INTO clientes (nombre, doc, telefono, email, direccion, ciudad)
        VALUES (?, ?, ?, ?, ?, ?)
    """, (nombre, doc, telefono, email, direccion, ciudad))
    conn.commit()
    conn.close()

    return redirect(url_for("documento_new"))

@app.get("/documentos/nuevo")
def documento_new():
    conn = get_conn()
    clientes = conn.execute("SELECT id, nombre, doc FROM clientes ORDER BY id DESC").fetchall()
    conn.close()
    return render_template("documentos_new.html", clientes=clientes)

@app.post("/documentos/nuevo")
def documento_create():
    tipo = (request.form.get("tipo") or "FAC").strip().upper()
    cliente_id = (request.form.get("cliente_id") or "").strip()
    fecha = (request.form.get("fecha") or "").strip() or date.today().strftime("%Y-%m-%d")
    observaciones = (request.form.get("observaciones") or "").strip()

    descs = request.form.getlist("descripcion[]")
    cants = request.form.getlist("cantidad[]")
    vunits = request.form.getlist("v_unit[]")

    if tipo not in ["FAC", "COT", "CC"]:
        tipo = "FAC"
    if not cliente_id:
        return "Falta cliente", 400

    items = []
    total = 0
    for d, c, v in zip(descs, cants, vunits):
        d = (d or "").strip()
        if not d:
            continue
        try:
            cant = int(c or "0")
            # allow users to type 350.000 or 350000
            vunit = int((v or "0").replace(".", "").replace(",", "").replace(" ", ""))
        except ValueError:
            continue
        if cant <= 0 or vunit < 0:
            continue

        subtotal = cant * vunit
        total += subtotal
        items.append({"descripcion": d, "cantidad": cant, "v_unit": vunit, "subtotal": subtotal})

    if len(items) == 0:
        return "Debes agregar al menos un ítem válido.", 400

    numero_int = next_numero(tipo)

    conn = get_conn()
    cur = conn.cursor()
    cur.execute("""
        INSERT INTO documentos (tipo, numero, fecha, cliente_id, observaciones, total)
        VALUES (?, ?, ?, ?, ?, ?)
    """, (tipo, numero_int, fecha, int(cliente_id), observaciones, total))
    doc_id = cur.lastrowid

    for it in items:
        cur.execute("""
            INSERT INTO documento_items (documento_id, descripcion, cantidad, v_unit, subtotal)
            VALUES (?, ?, ?, ?, ?)
        """, (doc_id, it["descripcion"], it["cantidad"], it["v_unit"], it["subtotal"]))

    conn.commit()
    conn.close()

    return redirect(url_for("documento_pdf", doc_id=doc_id))

@app.get("/documentos/<int:doc_id>/pdf")
def documento_pdf(doc_id: int):
    conn = get_conn()
    doc = conn.execute("""
        SELECT d.*, c.nombre as cliente_nombre, c.doc as cliente_doc
        FROM documentos d
        JOIN clientes c ON c.id = d.cliente_id
        WHERE d.id = ?
    """, (doc_id,)).fetchone()

    if doc is None:
        conn.close()
        return "Documento no existe", 404

    items = conn.execute("""
        SELECT descripcion, cantidad, v_unit, subtotal
        FROM documento_items
        WHERE documento_id = ?
        ORDER BY id ASC
    """, (doc_id,)).fetchall()
    conn.close()

    items_view = []
    for it in items:
        items_view.append({
            "descripcion": it["descripcion"],
            "cantidad": it["cantidad"],
            "v_unit_cop": format_cop(it["v_unit"]),
            "subtotal_cop": format_cop(it["subtotal"]),
        })

    numero_str = format_num6(doc["numero"])
    filename = f'{tipo_prefix(doc["tipo"])}-{numero_str}.pdf'

    data = {
        "doc_title": tipo_title(doc["tipo"]),
        "numero": f'{tipo_prefix(doc["tipo"])}-{numero_str}',
        "fecha": doc["fecha"],
        "cliente_nombre": doc["cliente_nombre"],
        "cliente_doc": doc["cliente_doc"],
        "observaciones": doc["observaciones"] or "",
        "items": items_view,
        "total_cop": format_cop(doc["total"]),
        "logo_url": "/static/logo_climaxservi.jpg",
        "watermark_url": "/static/logo_climaxservi.jpg",
    }

    html = render_template("documento_pdf.html", **data)
    base_url = os.path.abspath(os.path.dirname(__file__))
    pdf_bytes = HTML(string=html, base_url=base_url).write_pdf()

    resp = make_response(pdf_bytes)
    resp.headers["Content-Type"] = "application/pdf"
    resp.headers["Content-Disposition"] = f'attachment; filename="{filename}"'
    return resp

if __name__ == "__main__":
    init_db()
    app.run(debug=True)
