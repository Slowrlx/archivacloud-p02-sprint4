"""
ArchivaCloud SpA — Backend API (P-02)
Sprint 4: Documentación final + defensa

Parámetros P-02:
  - Tipos permitidos : JPG, PNG, GIF
  - Tamaño máximo    : 15 MB
  - Bucket / Región  : archivacloud-p02 / us-east-1
  - Feature extra    : Reducir automáticamente imágenes JPG/PNG sobre 1 MB
                       usando Pillow antes de subir. Archivos bajo 1 MB
                       se suben sin modificar.

Controles SEC-01 a SEC-10 implementados.
"""

import hashlib
import io
import logging
import os
import re
import time
from collections import defaultdict
from datetime import datetime, timezone

import boto3
from botocore.exceptions import ClientError
from dotenv import load_dotenv
from fastapi import FastAPI, File, HTTPException, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from PIL import Image
from pydantic import BaseModel, field_validator

load_dotenv()

# ──────────────────────────────────────────────────────────────
# Configuración — P-02
# ──────────────────────────────────────────────────────────────
ALLOWED_EXTENSIONS: set[str] = {"jpg", "jpeg", "png", "gif"}
MAX_SIZE_MB: int = 15
MAX_SIZE_BYTES: int = MAX_SIZE_MB * 1024 * 1024
COMPRESS_THRESHOLD_BYTES: int = 1 * 1024 * 1024  # 1 MB

BUCKET_NAME: str = os.getenv("S3_BUCKET_NAME", "archivacloud-p02")
AWS_REGION: str = os.getenv("AWS_REGION", "us-east-1")
FRONTEND_ORIGIN: str = os.getenv("FRONTEND_ORIGIN", "http://localhost:5173")
DYNAMODB_TABLE_NAME: str = os.getenv("DYNAMODB_TABLE_NAME", "archivacloud_files")

# SEC-07: logger interno
logger = logging.getLogger("archivacloud")
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s — %(message)s",
)

# ──────────────────────────────────────────────────────────────
# Rate-limiter simple en memoria
# ──────────────────────────────────────────────────────────────
_rate_store: dict[str, list[float]] = defaultdict(list)
RATE_LIMIT_REQUESTS = 30
RATE_LIMIT_WINDOW = 60


def _check_rate_limit(ip: str) -> None:
    now = time.time()
    window_start = now - RATE_LIMIT_WINDOW
    _rate_store[ip] = [t for t in _rate_store[ip] if t > window_start]
    if len(_rate_store[ip]) >= RATE_LIMIT_REQUESTS:
        raise HTTPException(
            status_code=429,
            detail="Demasiadas solicitudes. Intenta de nuevo en un momento.",
        )
    _rate_store[ip].append(now)


# ──────────────────────────────────────────────────────────────
# Cliente S3 — credenciales desde .env (SEC-01)
# ──────────────────────────────────────────────────────────────
s3_client = boto3.client(
    "s3",
    region_name=AWS_REGION,
    aws_access_key_id=os.getenv("AWS_ACCESS_KEY_ID"),
    aws_secret_access_key=os.getenv("AWS_SECRET_ACCESS_KEY"),
    aws_session_token=os.getenv("AWS_SESSION_TOKEN"),
)

# ──────────────────────────────────────────────────────────────
# Cliente DynamoDB — metadatos de archivos (mismas credenciales .env)
# ──────────────────────────────────────────────────────────────
dynamodb_resource = boto3.resource(
    "dynamodb",
    region_name=AWS_REGION,
    aws_access_key_id=os.getenv("AWS_ACCESS_KEY_ID"),
    aws_secret_access_key=os.getenv("AWS_SECRET_ACCESS_KEY"),
    aws_session_token=os.getenv("AWS_SESSION_TOKEN"),
)
files_table = dynamodb_resource.Table(DYNAMODB_TABLE_NAME)


def _put_file_metadata(item: dict) -> None:
    """Guarda/actualiza el registro de metadatos de un archivo en DynamoDB."""
    try:
        files_table.put_item(Item=item)
    except ClientError as exc:
        logger.error("Error guardando metadata en DynamoDB: %s", exc)
        raise HTTPException(
            status_code=500, detail="Error al guardar metadatos del archivo."
        )


def _delete_file_metadata(key: str) -> None:
    """Elimina el registro de metadatos de un archivo en DynamoDB."""
    try:
        files_table.delete_item(Key={"key": key})
    except ClientError as exc:
        # No queremos romper el flujo de borrado en S3 por esto, solo lo logueamos.
        logger.warning("Error eliminando metadata en DynamoDB para %s: %s", key, exc)

# ──────────────────────────────────────────────────────────────
# App FastAPI
# ──────────────────────────────────────────────────────────────
app = FastAPI(
    title="ArchivaCloud P-02 API",
    version="4.0.0",
    docs_url="/docs",
    redoc_url=None,
    openapi_url="/openapi.json",
)

# SEC-02: CORS restrictivo
app.add_middleware(
    CORSMiddleware,
    allow_origins=[FRONTEND_ORIGIN],
    allow_methods=["GET", "POST", "DELETE"],
    allow_headers=["Content-Type"],
    allow_credentials=False,
)


# ──────────────────────────────────────────────────────────────
# Modelos Pydantic — SEC-03
# ──────────────────────────────────────────────────────────────
class PresignedUrlRequest(BaseModel):
    fileName: str
    fileType: str
    fileSize: int

    @field_validator("fileName")
    @classmethod
    def sanitize_filename(cls, v: str) -> str:
        v = re.sub(r"\.\./", "", v)
        sanitized = re.sub(r"[^\w.\-]", "_", v)
        if not sanitized or sanitized.startswith("."):
            raise ValueError("Nombre de archivo inválido.")
        if len(sanitized) > 255:
            raise ValueError("Nombre de archivo demasiado largo.")
        return sanitized

    @field_validator("fileSize")
    @classmethod
    def validate_size(cls, v: int) -> int:
        if v <= 0:
            raise ValueError("El tamaño del archivo debe ser mayor a 0.")
        return v

    @field_validator("fileType")
    @classmethod
    def validate_content_type(cls, v: str) -> str:
        allowed_types = {"image/jpeg", "image/jpg", "image/png", "image/gif"}
        if v not in allowed_types:
            raise ValueError("Content-Type no permitido.")
        return v


# ──────────────────────────────────────────────────────────────
# Utilidades internas
# ──────────────────────────────────────────────────────────────

def _get_extension(filename: str) -> str:
    parts = filename.rsplit(".", 1)
    return parts[-1].lower() if len(parts) == 2 else ""


def _validate_file(filename: str, size_bytes: int) -> str:
    """SEC-03 + SEC-04: valida extensión y tamaño."""
    ext = _get_extension(filename)
    if ext not in ALLOWED_EXTENSIONS:
        raise HTTPException(
            status_code=400,
            detail="Tipo de archivo no permitido. Solo JPG, PNG y GIF.",
        )
    if size_bytes > MAX_SIZE_BYTES:
        raise HTTPException(
            status_code=400,
            detail=f"El archivo supera el límite de {MAX_SIZE_MB} MB.",
        )
    if size_bytes == 0:
        raise HTTPException(status_code=400, detail="El archivo está vacío.")
    return ext


def _compress_image(data: bytes, ext: str) -> tuple[bytes, bool]:
    """
    Feature extra P-02 — Reducción con Pillow.

    Reglas:
      - Solo aplica a JPG/PNG.
      - Si el archivo pesa 1 MB o menos → se devuelve sin modificar.
      - Si pesa más de 1 MB → se reescala iterativamente con LANCZOS
        hasta llegar lo más cerca posible de 1 MB por abajo.
      - GIF nunca se modifica (preserva animaciones).

    Retorna (bytes_resultado, fue_comprimido).
    """
    # Archivos bajo o igual a 1 MB: no tocar
    if ext not in {"jpg", "jpeg", "png"} or len(data) <= COMPRESS_THRESHOLD_BYTES:
        return data, False

    try:
        img = Image.open(io.BytesIO(data))

        # JPEG necesita modo RGB
        if img.mode in ("RGBA", "P") and ext in ("jpg", "jpeg"):
            img = img.convert("RGB")

        format_map = {"jpg": "JPEG", "jpeg": "JPEG", "png": "PNG"}
        pil_format = format_map[ext]

        original_w, original_h = img.width, img.height
        best_result = data   # fallback: devolver original si algo falla
        scale = 0.90         # reducción inicial más fina para acercarse a 1 MB

        while True:
            new_w = max(1, int(original_w * scale))
            new_h = max(1, int(original_h * scale))
            resized = img.resize((new_w, new_h), Image.LANCZOS)

            output = io.BytesIO()
            if pil_format == "JPEG":
                # quality=85 + optimize da buena relación tamaño/calidad
                resized.save(output, format=pil_format, quality=85, optimize=True)
            else:
                resized.save(output, format=pil_format, optimize=True)

            candidate = output.getvalue()

            if len(candidate) <= COMPRESS_THRESHOLD_BYTES:
                # Quedó bajo 1 MB → guardamos como mejor resultado
                best_result = candidate
                break

            # Aún supera 1 MB → reducir más
            best_result = candidate  # guardamos igual por si acaso
            scale *= 0.85

            # Límite de seguridad: no reducir a menos del 5% del original
            if scale < 0.05:
                break

        was_compressed = len(best_result) < len(data)
        return best_result, was_compressed

    except Exception as exc:
        logger.warning("Error comprimiendo imagen: %s", exc)
        return data, False


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


# ──────────────────────────────────────────────────────────────
# Manejador global de errores — SEC-07
# ──────────────────────────────────────────────────────────────
@app.exception_handler(Exception)
async def generic_exception_handler(request: Request, exc: Exception):
    logger.error("Error inesperado en %s: %s", request.url.path, exc, exc_info=True)
    return JSONResponse(
        status_code=500,
        content={"detail": "Error interno del servidor. Intenta de nuevo más tarde."},
    )


# ──────────────────────────────────────────────────────────────
# Endpoints
# ──────────────────────────────────────────────────────────────

@app.get("/healthz", tags=["Sistema"])
def health_check():
    return {"status": "ok", "bucket": BUCKET_NAME, "region": AWS_REGION}


# ── POST /api/upload/presigned-url ───────────────────────────

@app.post("/api/upload/presigned-url", tags=["Archivos"])
def get_presigned_url(request_body: PresignedUrlRequest, request: Request):
    _check_rate_limit(request.client.host if request.client else "unknown")
    ext = _validate_file(request_body.fileName, request_body.fileSize)
    key = f"uploads/{request_body.fileName}"

    try:
        presigned_url = s3_client.generate_presigned_url(
            "put_object",
            Params={
                "Bucket": BUCKET_NAME,
                "Key": key,
                "ContentType": request_body.fileType,
                "ServerSideEncryption": "AES256",  # SEC-08
            },
            ExpiresIn=300,
        )
    except ClientError as exc:
        logger.error("Error generando presigned URL: %s", exc)
        raise HTTPException(status_code=500, detail="Error al generar la URL de subida.")

    return {
        "presignedUrl": presigned_url,
        "key": key,
        "publicUrl": f"https://{BUCKET_NAME}.s3.{AWS_REGION}.amazonaws.com/{key}",
    }


# ── POST /api/upload/confirm ──────────────────────────────────
# El flujo de presigned URL sube el archivo directo Browser → S3,
# por lo que el backend nunca ve esos bytes. Este endpoint registra
# (o actualiza) el metadato en DynamoDB una vez que el PUT a S3 terminó.

class ConfirmUploadRequest(BaseModel):
    key: str
    fileName: str
    fileSize: int
    fileType: str


@app.post("/api/upload/confirm", tags=["Archivos"])
def confirm_upload(body: ConfirmUploadRequest):
    key = re.sub(r"\.\./", "", body.key)
    if not key.startswith("uploads/"):
        raise HTTPException(status_code=400, detail="Key inválida.")

    try:
        head = s3_client.head_object(Bucket=BUCKET_NAME, Key=key)
    except ClientError:
        raise HTTPException(
            status_code=404,
            detail="El archivo no existe en S3 todavía. Verifica que el PUT haya terminado.",
        )

    _put_file_metadata({
        "key": key,
        "name": body.fileName,
        "size": head.get("ContentLength", body.fileSize),
        "originalSize": body.fileSize,
        "contentType": body.fileType,
        "compressed": False,
        "sha256": "",
        "lastModified": datetime.now(timezone.utc).isoformat(),
        "url": f"https://{BUCKET_NAME}.s3.{AWS_REGION}.amazonaws.com/{key}",
    })

    return {"message": "Metadatos registrados en DynamoDB.", "key": key}


# ── GET /api/files ────────────────────────────────────────────

@app.get("/api/files", tags=["Archivos"])
def list_files():
    """Lista los archivos a partir de los metadatos guardados en DynamoDB."""
    try:
        files = []
        response = files_table.scan()
        files.extend(response.get("Items", []))

        # DynamoDB scan pagina con LastEvaluatedKey si hay muchos items
        while "LastEvaluatedKey" in response:
            response = files_table.scan(ExclusiveStartKey=response["LastEvaluatedKey"])
            files.extend(response.get("Items", []))

        files.sort(key=lambda f: f.get("lastModified", ""), reverse=True)
    except ClientError as exc:
        logger.error("Error listando metadatos en DynamoDB: %s", exc)
        raise HTTPException(status_code=500, detail="Error al listar archivos.")

    return {"files": files, "total": len(files)}


# ── DELETE /api/files/{key} ───────────────────────────────────

@app.delete("/api/files/{key:path}", tags=["Archivos"])
def delete_file(key: str, request: Request):
    _check_rate_limit(request.client.host if request.client else "unknown")

    key = re.sub(r"\.\./", "", key)
    if not key.startswith("uploads/"):
        raise HTTPException(status_code=400, detail="Key inválida.")
    if not key[len("uploads/"):]:
        raise HTTPException(status_code=400, detail="Key inválida.")

    try:
        s3_client.delete_object(Bucket=BUCKET_NAME, Key=key)
    except ClientError as exc:
        logger.error("Error eliminando objeto %s: %s", key, exc)
        raise HTTPException(status_code=500, detail="Error al eliminar el archivo.")

    _delete_file_metadata(key)

    return {"message": "Archivo eliminado correctamente.", "key": key}


# ── POST /api/upload/compress — Feature extra P-02 ───────────

@app.post("/api/upload/compress", tags=["Feature Extra — P-02"])
async def compress_and_upload(file: UploadFile = File(...), request: Request = None):
    """
    Feature extra P-02 — Reducción automática con Pillow.

    - Archivos JPG/PNG sobre 1 MB: se reducen hasta ~1 MB con LANCZOS.
    - Archivos JPG/PNG de 1 MB o menos: se suben sin modificar.
    - GIF: siempre se sube sin modificar.
    """
    if request:
        _check_rate_limit(request.client.host if request.client else "unknown")

    original_data = await file.read()
    if not original_data:
        raise HTTPException(status_code=400, detail="El archivo está vacío.")

    # SEC-03: sanitizar nombre
    raw_name = file.filename or "upload.bin"
    filename = re.sub(r"\.\./", "", raw_name)
    filename = re.sub(r"[^\w.\-]", "_", filename)
    if filename.startswith("."):
        filename = "archivo_" + filename

    ext = _get_extension(filename)
    _validate_file(filename, len(original_data))

    # Reducir solo si supera 1 MB y es JPG/PNG
    processed_data, was_compressed = _compress_image(original_data, ext)

    file_hash = _sha256(processed_data)
    content_type = file.content_type or f"image/{ext}"
    key = f"uploads/{filename}"

    try:
        s3_client.put_object(
            Bucket=BUCKET_NAME,
            Key=key,
            Body=processed_data,
            ContentType=content_type,
            ServerSideEncryption="AES256",  # SEC-08
        )
    except ClientError as exc:
        logger.error("Error subiendo objeto: %s", exc)
        raise HTTPException(status_code=500, detail="Error al subir el archivo al almacenamiento.")

    last_modified = datetime.now(timezone.utc).isoformat()

    _put_file_metadata({
        "key": key,
        "name": filename,
        "size": len(processed_data),
        "originalSize": len(original_data),
        "contentType": content_type,
        "compressed": was_compressed,
        "sha256": file_hash,
        "lastModified": last_modified,
        "url": f"https://{BUCKET_NAME}.s3.{AWS_REGION}.amazonaws.com/{key}",
    })

    logger.info(
        "Archivo subido: %s | original=%d B | final=%d B | comprimido=%s | sha256=%s",
        key, len(original_data), len(processed_data), was_compressed, file_hash,
    )

    return {
        "key": key,
        "url": f"https://{BUCKET_NAME}.s3.{AWS_REGION}.amazonaws.com/{key}",
        "originalSize": len(original_data),
        "finalSize": len(processed_data),
        "compressed": was_compressed,
        "compressionRatio": round(
            (1 - len(processed_data) / len(original_data)) * 100, 1
        ) if was_compressed else 0.0,
        "sha256": file_hash,
    }


# ── GET /api/files/{key}/download-url — CU-03 ────────────────

@app.get("/api/files/{key:path}/download-url", tags=["Archivos"])
def get_download_url(key: str, ttl: int = 3600):
    """
    CU-03: genera una presigned URL GET para abrir o descargar el archivo.
    TTL default 1 hora. El bucket no es público (SEC-06), por eso se
    necesita este endpoint para que el usuario pueda acceder al archivo.
    """
    key = re.sub(r"\.\./", "", key)
    if not key.startswith("uploads/"):
        raise HTTPException(status_code=400, detail="Key inválida.")

    ttl = min(max(ttl, 60), 43200)

    try:
        url = s3_client.generate_presigned_url(
            "get_object",
            Params={"Bucket": BUCKET_NAME, "Key": key},
            ExpiresIn=ttl,
        )
    except ClientError as exc:
        logger.error("Error generando presigned download URL: %s", exc)
        raise HTTPException(status_code=500, detail="Error al generar el enlace de descarga.")

    return {"downloadUrl": url, "expiresIn": ttl, "key": key}


# ── GET /api/bucket/info ──────────────────────────────────────

@app.get("/api/bucket/info", tags=["Bucket"])
def bucket_info():
    try:
        paginator = s3_client.get_paginator("list_objects_v2")
        pages = paginator.paginate(Bucket=BUCKET_NAME, Prefix="uploads/")

        total_files = 0
        total_size = 0
        for page in pages:
            for obj in page.get("Contents", []):
                name = obj["Key"].split("/", 1)[-1]
                if name:
                    total_files += 1
                    total_size += obj["Size"]

        try:
            enc = s3_client.get_bucket_encryption(Bucket=BUCKET_NAME)
            encryption_status = enc["ServerSideEncryptionConfiguration"][
                "Rules"
            ][0]["ApplyServerSideEncryptionByDefault"]["SSEAlgorithm"]
        except ClientError:
            encryption_status = "AES256 (via put_object)"

        try:
            pab = s3_client.get_public_access_block(Bucket=BUCKET_NAME)
            block_public = pab["PublicAccessBlockConfiguration"]
            public_blocked = all(block_public.values())
        except ClientError:
            public_blocked = None

    except ClientError as exc:
        logger.error("Error obteniendo info del bucket: %s", exc)
        raise HTTPException(status_code=500, detail="Error al obtener información del bucket.")

    return {
        "bucket": BUCKET_NAME,
        "region": AWS_REGION,
        "totalFiles": total_files,
        "totalSizeBytes": total_size,
        "totalSizeMB": round(total_size / (1024 * 1024), 2),
        "encryptionAtRest": encryption_status,
        "publicAccessBlocked": public_blocked,
    }

