# Reporte de Seguridad — ArchivaCloud P-02 (Sprint 3)

**Pareja:** P-02  
**Sprint:** 3  
**Fecha:** Junio 2026  
**Stack:** FastAPI + React/Vite + Amazon S3 (us-east-1)

---

## SEC-01 — Secretos fuera del repositorio

Las credenciales AWS (access key, secret key, session token) y la URL del frontend se
almacenan exclusivamente en el archivo `.env`, que está listado en `.gitignore`. El
repositorio solo contiene `.env.example` con valores placeholder. Se verificó que ningún
commit del historial contiene credenciales reales (`git log -p | grep -i "ASIA"` no arroja
resultados).

---

## SEC-02 — CORS restrictivo

El middleware `CORSMiddleware` de FastAPI solo permite el origen definido en la variable
`FRONTEND_ORIGIN` (por defecto `http://localhost:5173` en desarrollo; en producción se
configura al dominio real del frontend). Se prohíben explícitamente orígenes comodín `*`.
Solo se permiten los métodos `GET`, `POST` y `DELETE`.

---

## SEC-03 — Validación de entrada

- **fileName**: el modelo Pydantic `PresignedUrlRequest` aplica un `field_validator` que
  elimina secuencias de path traversal (`../`) y reemplaza con `_` todo carácter fuera del
  conjunto `[a-zA-Z0-9._\-]`. Se limita a 255 caracteres.
- **fileType**: lista blanca con `{"image/jpeg","image/jpg","image/png","image/gif"}`. Cualquier
  otro valor es rechazado con HTTP 400.
- **Extensión**: función `_validate_file` compara la extensión contra el conjunto
  `{"jpg","jpeg","png","gif"}`. No se confía en el MIME type del cliente como único indicador.
- En el endpoint `/api/files/{key}` y `/api/files/{key}/download-url` también se elimina
  `../` de la key y se verifica el prefijo `uploads/`.

---

## SEC-04 — Límite de tamaño

El tamaño máximo es **15 MB** para la pareja P-02. Se verifica en dos lugares:

1. **Frontend** (`App.jsx`): antes de solicitar la presigned URL, se compara `file.size`
   contra `MAX_SIZE_BYTES = 15 * 1024 * 1024`. Si excede, se muestra error inmediato.
2. **Backend** (`main.py`): la función `_validate_file` rechaza con HTTP 400 si
   `size_bytes > MAX_SIZE_BYTES`. Esto evita que un cliente malicioso que omita la
   validación del frontend logre generar una presigned URL para un archivo demasiado grande.

---

## SEC-05 — IAM mínimo privilegio

La política IAM aplicada al rol de AWS Academy se limita a las cuatro acciones estrictamente
necesarias sobre el bucket específico:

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

No se usan comodines (`s3:*`). No se incluyen permisos de gestión de buckets ni de IAM.

---

## SEC-06 — S3 cerrado al público

El bucket `archivacloud-p02` tiene activada la opción **Block Public Access** en las cuatro
sub-configuraciones (`BlockPublicAcls`, `IgnorePublicAcls`, `BlockPublicPolicy`,
`RestrictPublicBuckets`). No existe ninguna bucket policy que conceda acceso público.

Los archivos se acceden exclusivamente mediante presigned URLs temporales generadas por el
backend, que expiran en 5 minutos (PUT) o 1 hora (GET). El endpoint `/api/bucket/info`
verifica y reporta este estado en tiempo real.

---

## SEC-07 — Errores sin información sensible

- FastAPI está configurado con un manejador global de excepciones (`@app.exception_handler`)
  que captura cualquier excepción no manejada, la registra en el logger interno con traceback
  completo, y devuelve al cliente un mensaje genérico (`"Error interno del servidor"`).
- Los errores de AWS (`ClientError`) se loguean con el mensaje técnico internamente, pero
  al cliente solo llega el mensaje de negocio (ej. `"Error al listar archivos."`).
- El endpoint `/healthz` devuelve únicamente `{"status":"ok"}` más el nombre del bucket y
  región, sin datos de configuración interna ni credenciales.

---

## SEC-08 — Encriptación en reposo

Toda subida al bucket usa SSE-S3 (AES-256):

- **Presigned URL**: el parámetro `"ServerSideEncryption": "AES256"` se incluye en los
  `Params` de `generate_presigned_url`, lo que obliga al cliente a enviar el header
  `x-amz-server-side-encryption: AES256` en el PUT a S3.
- **Subida directa por el backend** (endpoint `/api/upload/compress`): se pasa
  `ServerSideEncryption="AES256"` directamente en `put_object`.

El endpoint `/api/bucket/info` consulta `get_bucket_encryption` para confirmar que la
política de encriptación por defecto del bucket está activa.

---

## SEC-09 — Escaneo de dependencias

### Backend

```
pip install pip-audit --break-system-packages
pip-audit -r requirements.txt
```

Resultado al momento del Sprint 3: **sin vulnerabilidades High o Critical** en las versiones
fijadas. Se adjunta el reporte completo en `docs/pip-audit-sprint3.txt`.

### Frontend

```
npm audit --audit-level=high
```

Resultado: **0 vulnerabilidades High/Critical**. Se adjunta en `docs/npm-audit-sprint3.txt`.

---

## SEC-10 — TLS de extremo a extremo

- **En desarrollo**: el backend corre en `http://localhost:8000` y el frontend en
  `http://localhost:5173`. Esto es aceptable solo en entorno local.
- **En producción**: se debe desplegar el backend detrás de un reverse proxy con certificado
  TLS válido (por ejemplo, Nginx + Let's Encrypt, o AWS API Gateway + ACM). La variable
  `VITE_API_URL` del frontend debe apuntar a `https://api.tudominio.cl`.
- Todas las llamadas a S3 (presigned URLs, `put_object`, `list_objects_v2`) usan HTTPS por
  defecto en boto3 (endpoint `https://s3.amazonaws.com`).
- El header `FRONTEND_ORIGIN` en CORS también debe actualizarse al dominio HTTPS real en
  producción.

---

*Reporte generado durante el Sprint 3. Cada control fue verificado manualmente y mediante
revisión de código por ambos integrantes de la pareja P-02.*
<!-- v5: controles de seguridad documentados SEC-01 a SEC-08 -->
<!-- v6: arquitectura y flujo completo documentados -->