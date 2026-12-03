import json
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Response
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

DATA_FILE = Path(__file__).resolve().parents[1] / "tiendaDeRopa.json"
_data_lock = threading.RLock()

app = FastAPI(
    title="API Tienda de Ropa",
    description="API REST para catálogo, inventario y órdenes de una tienda de ropa.",
    version="1.0.0",
    redirect_slashes=False,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)


class Comprador(BaseModel):
    nombre: str = Field(min_length=1)
    direccion: str = Field(min_length=1)
    metodoPago: str = Field(default="Simulado", min_length=1)


class ItemCarrito(BaseModel):
    id: int
    cantidad: int = Field(gt=0)
    talla: str | None = None


class CheckoutRequest(BaseModel):
    comprador: Comprador
    items: list[ItemCarrito] = Field(min_length=1)
    total: float | None = Field(default=None, ge=0)


class ProductoCrear(BaseModel):
    nombre: str = Field(min_length=1)
    descripcion: str = Field(min_length=1)
    precio: float = Field(gt=0)
    imagen: str = ""
    categoria: str = Field(min_length=1)
    tallas: list[str] = Field(default_factory=list)
    color: str = ""
    stock: int = Field(default=0, ge=0)


class ProductoActualizar(BaseModel):
    nombre: str | None = Field(default=None, min_length=1)
    descripcion: str | None = Field(default=None, min_length=1)
    precio: float | None = Field(default=None, gt=0)
    imagen: str | None = None
    categoria: str | None = Field(default=None, min_length=1)
    tallas: list[str] | None = None
    color: str | None = None
    stock: int | None = Field(default=None, ge=0)


def _leer_datos() -> dict[str, Any]:
    with DATA_FILE.open("r", encoding="utf-8") as archivo:
        datos = json.load(archivo)
    if not isinstance(datos, dict) or not isinstance(datos.get("productos"), list):
        raise ValueError("El archivo de datos debe contener una lista 'productos'.")
    datos.setdefault("ordenes", [])
    return datos


def _guardar_datos(datos: dict[str, Any]) -> None:
    archivo_temporal = DATA_FILE.with_suffix(DATA_FILE.suffix + ".tmp")
    with archivo_temporal.open("w", encoding="utf-8") as archivo:
        json.dump(datos, archivo, ensure_ascii=False, indent=2)
        archivo.write("\n")
    archivo_temporal.replace(DATA_FILE)


@app.get("/")
def inicio() -> dict[str, str]:
    return {"status": "ok", "mensaje": "API de tienda de ropa funcionando"}


@app.get("/health")
def salud() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/productos/")
def listar_productos(
    buscar: str | None = None,
    categoria: str | None = None,
    talla: str | None = None,
) -> list[dict[str, Any]]:
    with _data_lock:
        productos = _leer_datos()["productos"]

    if buscar:
        termino = buscar.casefold()
        productos = [
            producto
            for producto in productos
            if termino in producto["nombre"].casefold()
            or termino in producto["descripcion"].casefold()
        ]
    if categoria:
        productos = [
            producto
            for producto in productos
            if producto["categoria"].casefold() == categoria.casefold()
        ]
    if talla:
        productos = [
            producto
            for producto in productos
            if talla.casefold() in [valor.casefold() for valor in producto["tallas"]]
        ]
    return productos


@app.get("/productos/{producto_id}")
def obtener_producto(producto_id: int) -> dict[str, Any]:
    with _data_lock:
        producto = next(
            (p for p in _leer_datos()["productos"] if p["id"] == producto_id),
            None,
        )
    if producto is None:
        raise HTTPException(status_code=404, detail="Producto no encontrado")
    return producto


@app.post("/productos/", status_code=201)
def crear_producto(producto: ProductoCrear) -> dict[str, Any]:
    with _data_lock:
        datos = _leer_datos()
        nuevo = producto.model_dump()
        nuevo["id"] = max((p["id"] for p in datos["productos"]), default=0) + 1
        datos["productos"].append(nuevo)
        _guardar_datos(datos)
    return nuevo


@app.patch("/productos/{producto_id}")
def actualizar_producto(
    producto_id: int,
    cambios: ProductoActualizar,
) -> dict[str, Any]:
    with _data_lock:
        datos = _leer_datos()
        producto = next(
            (p for p in datos["productos"] if p["id"] == producto_id),
            None,
        )
        if producto is None:
            raise HTTPException(status_code=404, detail="Producto no encontrado")
        producto.update(cambios.model_dump(exclude_unset=True, exclude_none=True))
        _guardar_datos(datos)
    return producto


@app.delete("/productos/{producto_id}", status_code=204)
def eliminar_producto(producto_id: int) -> Response:
    with _data_lock:
        datos = _leer_datos()
        indice = next(
            (i for i, producto in enumerate(datos["productos"]) if producto["id"] == producto_id),
            None,
        )
        if indice is None:
            raise HTTPException(status_code=404, detail="Producto no encontrado")
        datos["productos"].pop(indice)
        _guardar_datos(datos)
    return Response(status_code=204)


@app.get("/categorias/")
def listar_categorias() -> list[str]:
    with _data_lock:
        categorias = {
            producto["categoria"] for producto in _leer_datos()["productos"]
        }
    return sorted(categorias, key=str.casefold)


@app.post("/checkout")
def checkout(pedido: CheckoutRequest) -> dict[str, Any]:
    with _data_lock:
        datos = _leer_datos()
        productos_por_id = {p["id"]: p for p in datos["productos"]}
        cantidades: dict[int, int] = {}
        for item in pedido.items:
            cantidades[item.id] = cantidades.get(item.id, 0) + item.cantidad

        for producto_id, cantidad in cantidades.items():
            producto = productos_por_id.get(producto_id)
            if producto is None:
                raise HTTPException(
                    status_code=404,
                    detail=f"Producto {producto_id} no encontrado",
                )
            if producto["stock"] < cantidad:
                raise HTTPException(
                    status_code=409,
                    detail=f"Stock insuficiente para {producto['nombre']}",
                )

        items_orden = []
        total_calculado = 0.0
        for item in pedido.items:
            producto = productos_por_id[item.id]
            subtotal = round(producto["precio"] * item.cantidad, 2)
            total_calculado += subtotal
            producto["stock"] -= item.cantidad
            items_orden.append(
                {
                    "id": producto["id"],
                    "nombre": producto["nombre"],
                    "cantidad": item.cantidad,
                    "talla": item.talla,
                    "precio": producto["precio"],
                    "subtotal": subtotal,
                }
            )

        numero_orden = f"ORD-{uuid.uuid4().hex[:12].upper()}"
        orden = {
            "numero_orden": numero_orden,
            "comprador": pedido.comprador.model_dump(),
            "items": items_orden,
            "total": round(total_calculado, 2),
            "fecha": datetime.now(timezone.utc).isoformat(),
            "estado": "pendiente",
        }
        datos["ordenes"].append(orden)
        _guardar_datos(datos)

    return {
        "success": True,
        "numeroOrden": numero_orden,
        "total": orden["total"],
        "mensaje": "Orden creada. El pago es simulado.",
    }


@app.get("/ordenes/{numero_orden}")
def obtener_orden(numero_orden: str) -> dict[str, Any]:
    with _data_lock:
        orden = next(
            (o for o in _leer_datos()["ordenes"] if o["numero_orden"] == numero_orden),
            None,
        )
    if orden is None:
        raise HTTPException(status_code=404, detail="Orden no encontrada")
    return orden
