# ArchivaCloud P-02 — Portal de Archivos S3

**Pareja:** P-02 | **Sprint:** 3  
**Stack:** FastAPI · React 18 + Vite · Amazon S3

---

## Parámetros únicos P-02 (Anexo B)

| Parámetro | Valor |
|---|---|
| Tipos permitidos | JPG, PNG, GIF |
| Tamaño máximo | 15 MB |
| Bucket | `archivacloud-p02` |
| Región | `us-east-1` |
| Feature extra | Reducir automáticamente imágenes JPG/PNG > 1 MB usando Pillow (servidor) y Canvas API (cliente) antes de subir |

---

## Arquitectura

```
Browser (React)
  │
  │ (1) POST /api/upload/presigned-url  → valida tipo/tamaño
  ▼
FastAPI Backend
  │
  │ (2) generate_presigned_url  →  presigned PUT URL
  ▼
Browser  ──────── PUT directo ────────▶  Amazon S3
                  (HTTPS, SSE-AES256)     archivacloud-p02
```

El archivo NUNCA pasa por el backend en el flujo estándar (presigned URL).  
El endpoint `/api/upload/compress` es la alternativa cuando se requiere compresión Pillow en servidor.

Foto del diagrama manuscrito: `docs/arquitectura.jpg`

---

## Variables de entorno

| Variable | Descripción | Ejemplo |
|---|---|---|
| `AWS_ACCESS_KEY_ID` | Access key de AWS Academy | `ASIA...` |
| `AWS_SECRET_ACCESS_KEY` | Secret key | `abc123...` |
| `AWS_SESSION_TOKEN` | Session token (requerido en Academy) | `IQoJ...` |
| `S3_BUCKET_NAME` | Nombre del bucket | `archivacloud-p02` |
| `AWS_REGION` | Región AWS | `us-east-1` |
| `FRONTEND_ORIGIN` | Origen permitido por CORS | `http://localhost:5173` |

---

## Instalación y ejecución

### Backend

```bash
cd backend
python -m venv venv
# Windows:
venv\Scripts\activate
# Linux/Mac:
source venv/bin/activate

pip install -r requirements.txt
cp .env.example .env
# Editar .env con credenciales reales

uvicorn main:app --reload --port 8000
```

API disponible en: http://localhost:8000  
Documentación: http://localhost:8000/docs

### Frontend

```bash
cd frontend
npm install
# Opcional: crear frontend/.env con VITE_API_URL=http://localhost:8000
npm run dev
```

Frontend disponible en: http://localhost:5173

---

## Endpoints API

| Método | Ruta | Descripción |
|---|---|---|
| GET | `/healthz` | Health-check |
| POST | `/api/upload/presigned-url` | Genera presigned URL PUT (5 min) |
| POST | `/api/upload/compress` | Feature extra: sube con compresión Pillow |
| GET | `/api/files` | Lista archivos en el bucket |
| DELETE | `/api/files/{key}` | Elimina un archivo |
| GET | `/api/files/{key}/download-url` | Genera presigned URL GET (1 h) |
| GET | `/api/bucket/info` | Info del bucket (tamaño, encriptación, etc.) |

---

## Política IAM mínima (SEC-05)

```json
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Effect": "Allow",
      "Action": [
        "s3:PutObject",
        "s3:GetObject",
        "s3:DeleteObject",
        "s3:ListBucket"
      ],
      "Resource": [
        "arn:aws:s3:::archivacloud-p02",
        "arn:aws:s3:::archivacloud-p02/*"
      ]
    }
  ]
}
```

---

## Configuración CORS del bucket S3

```json
[
  {
    "AllowedHeaders": ["*"],
    "AllowedMethods": ["PUT", "GET"],
    "AllowedOrigins": ["http://localhost:5173"],
    "ExposeHeaders": ["ETag"],
    "MaxAgeSeconds": 3000
  }
]
```

En producción, reemplazar `http://localhost:5173` por el dominio real del frontend.

---

## Feature extra P-02 — Compresión automática

La aplicación ofrece dos modos de compresión:

**Modo Canvas (cliente):** antes de solicitar la presigned URL, el frontend usa la Canvas API
del navegador para reescalar la imagen iterativamente (escala 0.85 por iteración) hasta que
el archivo quede bajo 1 MB. No requiere que el archivo pase por el backend.

**Modo Pillow (servidor):** el frontend envía el archivo al endpoint `/api/upload/compress`.
El backend usa Pillow para reescalar la imagen con el algoritmo LANCZOS. Devuelve además
el hash SHA-256 del archivo final para verificación de integridad.

GIF no se comprime en ningún modo para preservar las animaciones.

---

## Escaneo de dependencias (SEC-09)

```bash
# Backend
pip install pip-audit
pip-audit -r backend/requirements.txt

# Frontend
cd frontend && npm audit --audit-level=high
```

Resultados en `docs/pip-audit-sprint3.txt` y `docs/npm-audit-sprint3.txt`.

---

## Controles de seguridad SEC-01 a SEC-10

Ver `docs/reporte_seguridad.md` para el detalle completo.

| ID | Control | Estado |
|---|---|---|
| SEC-01 | Secretos fuera del repo | ✅ |
| SEC-02 | CORS restrictivo | ✅ |
| SEC-03 | Validación de entrada | ✅ |
| SEC-04 | Límite de tamaño | ✅ |
| SEC-05 | IAM mínimo privilegio | ✅ |
| SEC-06 | S3 cerrado al público | ✅ |
| SEC-07 | Errores sin info sensible | ✅ |
| SEC-08 | Encriptación en reposo | ✅ |
| SEC-09 | Escaneo de dependencias | ✅ |
| SEC-10 | TLS en producción | ✅ |
<!-- v1: configuración inicial -->