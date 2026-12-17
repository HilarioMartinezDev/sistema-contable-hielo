import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Optional

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

app = FastAPI(title="Sistema Contable - Fábrica de Hielo")

BASE_DIR = Path(__file__).resolve().parent
DB_PATH = BASE_DIR / "hielo.db"
STATIC_DIR = BASE_DIR / "static"
STATIC_DIR.mkdir(exist_ok=True)


def get_conn():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    conn = get_conn()
    cur = conn.cursor()

    cur.execute("""
        CREATE TABLE IF NOT EXISTS productos (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            nombre TEXT UNIQUE NOT NULL,
            peso_kg INTEGER NOT NULL,
            precio INTEGER NOT NULL,
            stock INTEGER NOT NULL DEFAULT 0
        )
    """)

    cur.execute("""
        CREATE TABLE IF NOT EXISTS produccion (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            producto_id INTEGER NOT NULL,
            cantidad INTEGER NOT NULL,
            nota TEXT DEFAULT '',
            fecha TEXT NOT NULL,
            FOREIGN KEY (producto_id) REFERENCES productos (id)
        )
    """)

    cur.execute("""
        CREATE TABLE IF NOT EXISTS ventas (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            producto_id INTEGER NOT NULL,
            cantidad INTEGER NOT NULL,
            precio_unitario INTEGER NOT NULL,
            total INTEGER NOT NULL,
            metodo_pago TEXT NOT NULL,
            estado TEXT NOT NULL DEFAULT 'Pagada',
            cliente TEXT DEFAULT '',
            fecha TEXT NOT NULL,
            FOREIGN KEY (producto_id) REFERENCES productos (id)
        )
    """)

    cur.execute("""
        CREATE TABLE IF NOT EXISTS gastos (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            concepto TEXT NOT NULL,
            categoria TEXT NOT NULL,
            monto INTEGER NOT NULL,
            nota TEXT DEFAULT '',
            fecha TEXT NOT NULL
        )
    """)

    # Insertar los dos productos iniciales si la tabla está vacía
    cur.execute("SELECT COUNT(*) FROM productos")
    if cur.fetchone()[0] == 0:
        cur.executemany(
            "INSERT INTO productos (nombre, peso_kg, precio, stock) VALUES (?, ?, ?, ?)",
            [
                ("Bolsa 12 kg", 12, 10000, 0),
                ("Bolsa 6 kg", 6, 6000, 0),
            ],
        )

    conn.commit()
    conn.close()


init_db()


# --- Modelos de entrada ---
class ProduccionCreate(BaseModel):
    producto_id: int
    cantidad: int = Field(gt=0)
    nota: Optional[str] = ""


class VentaCreate(BaseModel):
    producto_id: int
    cantidad: int = Field(gt=0)
    metodo_pago: str = "Efectivo"
    estado: str = "Pagada"  # Pagada | Fiada
    cliente: Optional[str] = ""


class GastoCreate(BaseModel):
    concepto: str = Field(min_length=1)
    categoria: str = "Operativo"
    monto: int = Field(gt=0)
    nota: Optional[str] = ""


class PrecioUpdate(BaseModel):
    precio: int = Field(gt=0)


# --- Endpoints de la API ---
@app.get("/api/productos")
def listar_productos():
    conn = get_conn()
    rows = conn.execute("SELECT * FROM productos ORDER BY peso_kg DESC").fetchall()
    conn.close()
    return [dict(r) for r in rows]


@app.put("/api/productos/{producto_id}/precio")
def actualizar_precio(producto_id: int, data: PrecioUpdate):
    conn = get_conn()
    cur = conn.execute(
        "UPDATE productos SET precio = ? WHERE id = ?", (data.precio, producto_id)
    )
    if cur.rowcount == 0:
        conn.close()
        raise HTTPException(status_code=404, detail="Producto no encontrado")
    conn.commit()
    conn.close()
    return {"mensaje": "Precio actualizado"}


@app.post("/api/produccion")
def registrar_produccion(data: ProduccionCreate):
    conn = get_conn()
    prod = conn.execute(
        "SELECT id FROM productos WHERE id = ?", (data.producto_id,)
    ).fetchone()
    if not prod:
        conn.close()
        raise HTTPException(status_code=404, detail="Producto no encontrado")

    fecha = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    conn.execute(
        "INSERT INTO produccion (producto_id, cantidad, nota, fecha) VALUES (?, ?, ?, ?)",
        (data.producto_id, data.cantidad, data.nota or "", fecha),
    )
    conn.execute(
        "UPDATE productos SET stock = stock + ? WHERE id = ?",
        (data.cantidad, data.producto_id),
    )
    conn.commit()
    conn.close()
    return {"mensaje": "Producción registrada y stock actualizado"}


@app.post("/api/ventas")
def registrar_venta(data: VentaCreate):
    conn = get_conn()
    prod = conn.execute(
        "SELECT id, nombre, precio, stock FROM productos WHERE id = ?",
        (data.producto_id,),
    ).fetchone()
    if not prod:
        conn.close()
        raise HTTPException(status_code=404, detail="Producto no encontrado")

    if prod["stock"] < data.cantidad:
        conn.close()
        raise HTTPException(
            status_code=400,
            detail=f"Stock insuficiente de {prod['nombre']}. Disponible: {prod['stock']}",
        )

    total = prod["precio"] * data.cantidad
    fecha = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    conn.execute(
        """INSERT INTO ventas
           (producto_id, cantidad, precio_unitario, total, metodo_pago, estado, cliente, fecha)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            data.producto_id,
            data.cantidad,
            prod["precio"],
            total,
            data.metodo_pago,
            data.estado,
            data.cliente or "",
            fecha,
        ),
    )
    conn.execute(
        "UPDATE productos SET stock = stock - ? WHERE id = ?",
        (data.cantidad, data.producto_id),
    )
    conn.commit()
    conn.close()
    return {"mensaje": "Venta registrada", "total": total}


@app.post("/api/gastos")
def registrar_gasto(data: GastoCreate):
    conn = get_conn()
    fecha = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    conn.execute(
        "INSERT INTO gastos (concepto, categoria, monto, nota, fecha) VALUES (?, ?, ?, ?, ?)",
        (data.concepto, data.categoria, data.monto, data.nota or "", fecha),
    )
    conn.commit()
    conn.close()
    return {"mensaje": "Gasto registrado"}


@app.get("/api/resumen")
def obtener_resumen():
    conn = get_conn()
    hoy = datetime.now().strftime("%Y-%m-%d")

    total_ventas = conn.execute(
        "SELECT COALESCE(SUM(total), 0) FROM ventas"
    ).fetchone()[0]
    total_fiado = conn.execute(
        "SELECT COALESCE(SUM(total), 0) FROM ventas WHERE estado = 'Fiada'"
    ).fetchone()[0]
    total_gastos = conn.execute(
        "SELECT COALESCE(SUM(monto), 0) FROM gastos"
    ).fetchone()[0]

    ventas_hoy = conn.execute(
        "SELECT COALESCE(SUM(total), 0) FROM ventas WHERE fecha LIKE ?", (f"{hoy}%",)
    ).fetchone()[0]
    gastos_hoy = conn.execute(
        "SELECT COALESCE(SUM(monto), 0) FROM gastos WHERE fecha LIKE ?", (f"{hoy}%",)
    ).fetchone()[0]

    productos = [
        dict(r)
        for r in conn.execute(
            "SELECT * FROM productos ORDER BY peso_kg DESC"
        ).fetchall()
    ]
    conn.close()

    return {
        "total_ventas": total_ventas,
        "total_fiado": total_fiado,
        "total_gastos": total_gastos,
        "ganancia_neta": total_ventas - total_gastos,
        "ventas_hoy": ventas_hoy,
        "gastos_hoy": gastos_hoy,
        "ganancia_hoy": ventas_hoy - gastos_hoy,
        "productos": productos,
    }


@app.get("/api/historial")
def obtener_historial():
    conn = get_conn()
    ventas = [
        dict(r)
        for r in conn.execute(
            """SELECT v.id, p.nombre AS producto, v.cantidad, v.precio_unitario,
                      v.total, v.metodo_pago, v.estado, v.cliente, v.fecha
               FROM ventas v
               JOIN productos p ON v.producto_id = p.id
               ORDER BY v.id DESC LIMIT 30"""
        ).fetchall()
    ]
    produccion = [
        dict(r)
        for r in conn.execute(
            """SELECT pr.id, p.nombre AS producto, pr.cantidad, pr.nota, pr.fecha
               FROM produccion pr
               JOIN productos p ON pr.producto_id = p.id
               ORDER BY pr.id DESC LIMIT 30"""
        ).fetchall()
    ]
    gastos = [
        dict(r)
        for r in conn.execute(
            "SELECT * FROM gastos ORDER BY id DESC LIMIT 30"
        ).fetchall()
    ]
    conn.close()
    return {"ventas": ventas, "produccion": produccion, "gastos": gastos}


# --- Servir la página web (Frontend) ---
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


@app.get("/")
def servir_inicio():
    index_path = STATIC_DIR / "index.html"
    if not index_path.exists():
        return {"mensaje": "Falta crear static/index.html"}
    return FileResponse(index_path)
