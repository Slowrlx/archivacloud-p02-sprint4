/**
 * ArchivaCloud P-02 — Frontend React (Sprint 4)
 *
 * Parámetros P-02:
 *   Tipos permitidos : JPG, PNG, GIF
 *   Tamaño máximo    : 15 MB
 *   Bucket / Región  : archivacloud-p02 / us-east-1
 *   Feature extra    : Reducir automáticamente imágenes JPG/PNG sobre 1 MB
 *                      usando Pillow en el servidor antes de subir.
 *                      Archivos de 1 MB o menos se suben sin modificar.
 *
 * CU-03 (Sprint 4): enlace en cada fila para abrir o descargar el archivo.
 */

import { useState, useEffect, useRef, useCallback } from "react";
import axios from "axios";

// ──────────────────────────────────────────────
// Configuración
// ──────────────────────────────────────────────
const API_BASE = import.meta.env.VITE_API_URL || "http://localhost:8000";
const ALLOWED_EXT = ["jpg", "jpeg", "png", "gif"];
const MAX_SIZE_MB = 15;
const MAX_SIZE_BYTES = MAX_SIZE_MB * 1024 * 1024;

// ──────────────────────────────────────────────
// Utilidades
// ──────────────────────────────────────────────
function formatBytes(bytes) {
  if (bytes === 0) return "0 B";
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
}

function formatDate(iso) {
  return new Date(iso).toLocaleString("es-CL", {
    day: "2-digit", month: "2-digit", year: "numeric",
    hour: "2-digit", minute: "2-digit",
  });
}

// ──────────────────────────────────────────────
// Componentes auxiliares
// ──────────────────────────────────────────────
function Alert({ type, children, onClose }) {
  const colors = {
    error:   { bg: "#fef2f2", border: "#fca5a5", text: "#dc2626", icon: "⚠️" },
    success: { bg: "#f0fdf4", border: "#86efac", text: "#16a34a", icon: "✅" },
    warning: { bg: "#fffbeb", border: "#fcd34d", text: "#d97706", icon: "🔧" },
  };
  const c = colors[type] || colors.error;
  return (
    <div style={{
      background: c.bg, border: `1px solid ${c.border}`, borderRadius: 8,
      padding: "10px 14px", marginTop: 12, display: "flex",
      alignItems: "flex-start", gap: 8, fontSize: 14, color: c.text,
    }}>
      <span>{c.icon}</span>
      <span style={{ flex: 1 }}>{children}</span>
      {onClose && (
        <button onClick={onClose} style={{
          background: "none", border: "none", cursor: "pointer",
          color: c.text, fontSize: 16, padding: 0, lineHeight: 1,
        }}>×</button>
      )}
    </div>
  );
}

function Badge({ children, color = "#6366f1" }) {
  return (
    <span style={{
      background: color, color: "#fff", borderRadius: 4,
      padding: "1px 7px", fontSize: 11, fontWeight: 600,
      letterSpacing: "0.03em",
    }}>{children}</span>
  );
}

function SecurityBadge({ label, ok }) {
  return (
    <div style={{ display: "flex", alignItems: "center", gap: 6, fontSize: 12, color: ok ? "#16a34a" : "#dc2626" }}>
      <span>{ok ? "🔒" : "⚠️"}</span>
      <span>{label}</span>
    </div>
  );
}

// ──────────────────────────────────────────────
// Componente principal
// ──────────────────────────────────────────────
export default function App() {
  const [files, setFiles]                     = useState([]);
  const [loading, setLoading]                 = useState(false);
  const [uploading, setUploading]             = useState(false);
  const [progress, setProgress]               = useState(0);
  const [error, setError]                     = useState("");
  const [success, setSuccess]                 = useState("");
  const [compressionInfo, setCompressionInfo] = useState(null);
  const [bucketInfo, setBucketInfo]           = useState(null);
  const [deleteConfirm, setDeleteConfirm]     = useState(null);
  // CU-03: presigned URLs de descarga, por key
  const [downloadUrls, setDownloadUrls]       = useState({});
  const [loadingDownload, setLoadingDownload] = useState({});
  const fileInputRef = useRef(null);

  useEffect(() => {
    fetchFiles();
    fetchBucketInfo();
  }, []);

  const fetchFiles = useCallback(async () => {
    setLoading(true);
    setError("");
    try {
      const res = await axios.get(`${API_BASE}/api/files`);
      setFiles(res.data.files || []);
    } catch {
      setError("No se pudo obtener la lista de archivos. Verifica la conexión con el backend.");
    } finally {
      setLoading(false);
    }
  }, []);

  const fetchBucketInfo = useCallback(async () => {
    try {
      const res = await axios.get(`${API_BASE}/api/bucket/info`);
      setBucketInfo(res.data);
    } catch {
      // No crítico
    }
  }, []);

  // ── Validación cliente — SEC-03, SEC-04 ───────
  function validateFile(file) {
    const ext = file.name.split(".").pop().toLowerCase();
    if (!ALLOWED_EXT.includes(ext))
      return `Tipo no permitido (.${ext}). Solo se aceptan: JPG, PNG, GIF.`;
    if (file.size > MAX_SIZE_BYTES)
      return `El archivo supera el límite de ${MAX_SIZE_MB} MB (tiene ${formatBytes(file.size)}).`;
    if (file.size === 0)
      return "El archivo está vacío.";
    return null;
  }

  // ── Subida con Pillow en servidor ─────────────
  async function handleUpload(e) {
    const file = e.target.files?.[0];
    if (!file) return;

    setError("");
    setSuccess("");
    setCompressionInfo(null);

    const validationError = validateFile(file);
    if (validationError) {
      setError(validationError);
      if (fileInputRef.current) fileInputRef.current.value = "";
      return;
    }

    setUploading(true);
    setProgress(0);

    try {
      const formData = new FormData();
      formData.append("file", file);

      const res = await axios.post(`${API_BASE}/api/upload/compress`, formData, {
        headers: { "Content-Type": "multipart/form-data" },
        onUploadProgress: (evt) => {
          if (evt.total) setProgress(Math.round((evt.loaded / evt.total) * 100));
        },
      });

      if (res.data.compressed) {
        setCompressionInfo({
          original: res.data.originalSize,
          compressed: res.data.finalSize,
          ratio: res.data.compressionRatio,
          sha256: res.data.sha256,
        });
      }

      setSuccess(`${file.name} subido correctamente.`);
      await fetchFiles();
      await fetchBucketInfo();
    } catch (err) {
      const msg = err?.response?.data?.detail || "Error al subir el archivo. Intenta de nuevo.";
      setError(msg);
    } finally {
      setUploading(false);
      setProgress(0);
      if (fileInputRef.current) fileInputRef.current.value = "";
    }
  }

  // ── Eliminar ──────────────────────────────────
  async function confirmDelete() {
    if (!deleteConfirm) return;
    const { key, name } = deleteConfirm;
    setDeleteConfirm(null);
    setError("");
    setSuccess("");
    try {
      await axios.delete(`${API_BASE}/api/files/${encodeURIComponent(key)}`);
      setSuccess(`"${name}" eliminado correctamente.`);
      setDownloadUrls((prev) => { const n = { ...prev }; delete n[key]; return n; });
      await fetchFiles();
      await fetchBucketInfo();
    } catch {
      setError("No se pudo eliminar el archivo. Intenta de nuevo.");
    }
  }

  // ── CU-03: abrir / descargar ──────────────────
  // Genera una presigned URL GET y abre el archivo en una nueva pestaña.
  async function handleOpenFile(key) {
    // Si ya tenemos la URL, abrir directamente
    if (downloadUrls[key]) {
      window.open(downloadUrls[key], "_blank", "noreferrer");
      return;
    }

    setLoadingDownload((prev) => ({ ...prev, [key]: true }));
    setError("");
    try {
      const res = await axios.get(
        `${API_BASE}/api/files/${encodeURIComponent(key)}/download-url?ttl=3600`
      );
      const url = res.data.downloadUrl;
      // Guardar para no volver a solicitarla en esta sesión
      setDownloadUrls((prev) => ({ ...prev, [key]: url }));
      window.open(url, "_blank", "noreferrer");
    } catch {
      setError("No se pudo generar el enlace de descarga. Intenta de nuevo.");
    } finally {
      setLoadingDownload((prev) => ({ ...prev, [key]: false }));
    }
  }

  // ──────────────────────────────────────────────
  // Render
  // ──────────────────────────────────────────────
  return (
    <div style={S.container}>

      {/* ── Header ── */}
      <header style={S.header}>
        <div style={{ display: "flex", alignItems: "center", gap: 12 }}>
          <h1 style={S.title}>☁️ ArchivaCloud</h1>
          <Badge>P-02</Badge>
          <Badge color="#0369a1">Sprint 4</Badge>
        </div>
        <p style={S.subtitle}>
          Portal de imágenes · JPG · PNG · GIF · máx {MAX_SIZE_MB} MB
        </p>
      </header>

      {/* ── Panel info bucket ── */}
      {bucketInfo && (
        <section style={{ ...S.card, padding: "16px 24px" }}>
          <div style={{ display: "flex", justifyContent: "space-between", flexWrap: "wrap", gap: 12 }}>
            <div>
              <p style={S.smallLabel}>Bucket</p>
              <p style={S.smallValue}>{bucketInfo.bucket} · {bucketInfo.region}</p>
            </div>
            <div>
              <p style={S.smallLabel}>Archivos / Tamaño</p>
              <p style={S.smallValue}>{bucketInfo.totalFiles} archivos · {bucketInfo.totalSizeMB} MB</p>
            </div>
            <div style={{ display: "flex", flexDirection: "column", gap: 4 }}>
              <SecurityBadge label={`Encriptación: ${bucketInfo.encryptionAtRest}`} ok={true} />
              <SecurityBadge label="Acceso público bloqueado (SEC-06)" ok={bucketInfo.publicAccessBlocked !== false} />
            </div>
          </div>
        </section>
      )}

      {/* ── Zona de carga ── */}
      <section style={S.card}>
        <h2 style={S.sectionTitle}>Subir archivo</h2>
        <p style={{ fontSize: 13, color: "#64748b", marginTop: -8, marginBottom: 16 }}>
          Las imágenes JPG/PNG mayores a 1 MB se reducen automáticamente con Pillow antes de subir.
        </p>

        <label style={uploading ? { ...S.dropzone, ...S.dropzoneDisabled } : S.dropzone}>
          <input
            ref={fileInputRef}
            type="file"
            accept=".jpg,.jpeg,.png,.gif"
            onChange={handleUpload}
            disabled={uploading}
            style={{ display: "none" }}
          />
          {uploading ? (
            <div style={{ width: "100%", textAlign: "center" }}>
              <div style={S.progressBar}>
                <div style={{ ...S.progressFill, width: `${progress}%` }} />
              </div>
              <span style={S.progressText}>Subiendo… {progress}%</span>
            </div>
          ) : (
            <span>📂 Haz clic para elegir un archivo o arrastra aquí</span>
          )}
        </label>

        {compressionInfo && (
          <Alert type="warning">
            Imagen reducida con Pillow: {formatBytes(compressionInfo.original)} → {formatBytes(compressionInfo.compressed)} (−{compressionInfo.ratio}%)
            {compressionInfo.sha256 && (
              <span style={{ display: "block", fontSize: 11, marginTop: 4, opacity: 0.8 }}>
                SHA-256: {compressionInfo.sha256}
              </span>
            )}
          </Alert>
        )}
        {error   && <Alert type="error"   onClose={() => setError("")}>{error}</Alert>}
        {success && <Alert type="success" onClose={() => setSuccess("")}>{success}</Alert>}
      </section>

      {/* ── Lista de archivos ── */}
      <section style={S.card}>
        <div style={S.listHeader}>
          <h2 style={S.sectionTitle}>
            Archivos en el bucket
            {files.length > 0 && (
              <span style={{ fontSize: 13, fontWeight: 400, color: "#64748b", marginLeft: 8 }}>
                ({files.length})
              </span>
            )}
          </h2>
          <button
            onClick={() => { fetchFiles(); fetchBucketInfo(); }}
            style={S.refreshBtn}
            disabled={loading}
          >
            {loading ? "Cargando…" : "↻ Actualizar"}
          </button>
        </div>

        {loading ? (
          <p style={S.emptyMsg}>Cargando lista…</p>
        ) : files.length === 0 ? (
          <p style={S.emptyMsg}>No hay archivos subidos aún.</p>
        ) : (
          <div style={{ overflowX: "auto" }}>
            <table style={S.table}>
              <thead>
                <tr>
                  <th style={S.th}>Nombre</th>
                  <th style={S.th}>Tamaño</th>
                  <th style={S.th}>Fecha</th>
                  <th style={S.th}>Acciones</th>
                </tr>
              </thead>
              <tbody>
                {files.map((f) => (
                  <tr key={f.key} style={S.tr}>
                    <td style={S.td}>
                      <span style={{ color: "#1e293b", fontWeight: 500 }}>{f.name}</span>
                    </td>
                    <td style={S.td}>{formatBytes(f.size)}</td>
                    <td style={S.td}>{formatDate(f.lastModified)}</td>
                    <td style={{ ...S.td, whiteSpace: "nowrap" }}>
                      {/* CU-03: abrir / descargar */}
                      <button
                        onClick={() => handleOpenFile(f.key)}
                        style={S.openBtn}
                        disabled={loadingDownload[f.key]}
                        title="Abre o descarga el archivo desde S3"
                      >
                        {loadingDownload[f.key] ? "…" : "↓ Abrir"}
                      </button>
                      <button
                        onClick={() => setDeleteConfirm({ key: f.key, name: f.name })}
                        style={S.deleteBtn}
                      >
                        🗑 Eliminar
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>

      {/* ── Modal confirmación borrado ── */}
      {deleteConfirm && (
        <div style={S.modalOverlay}>
          <div style={S.modal}>
            <h3 style={{ margin: "0 0 12px", fontSize: 16 }}>⚠️ Confirmar eliminación</h3>
            <p style={{ margin: "0 0 20px", color: "#475569" }}>
              ¿Eliminar <strong>"{deleteConfirm.name}"</strong>? Esta acción es <strong>irreversible</strong>.
            </p>
            <div style={{ display: "flex", gap: 10, justifyContent: "flex-end" }}>
              <button onClick={() => setDeleteConfirm(null)} style={S.cancelBtn}>Cancelar</button>
              <button onClick={confirmDelete} style={S.confirmDeleteBtn}>Eliminar</button>
            </div>
          </div>
        </div>
      )}

      {/* ── Footer ── */}
      <footer style={S.footer}>
        ArchivaCloud P-02 · Sprint 4 · SEC-01 a SEC-10 implementados · 🔒 TLS en producción (SEC-10)
      </footer>
    </div>
  );
}

// ──────────────────────────────────────────────
// Estilos
// ──────────────────────────────────────────────
const S = {
  container: {
    fontFamily: "'Segoe UI', system-ui, sans-serif",
    maxWidth: 900, margin: "0 auto",
    padding: "24px 16px 48px", color: "#1e293b",
  },
  header: { marginBottom: 24 },
  title: { fontSize: 28, fontWeight: 700, margin: 0 },
  subtitle: { color: "#64748b", marginTop: 6, marginBottom: 0 },
  card: {
    background: "#fff", borderRadius: 12,
    boxShadow: "0 1px 6px rgba(0,0,0,.09)",
    padding: 24, marginBottom: 20,
  },
  sectionTitle: { fontSize: 18, fontWeight: 600, margin: "0 0 16px" },
  dropzone: {
    display: "flex", alignItems: "center", justifyContent: "center",
    border: "2px dashed #6366f1", borderRadius: 10,
    padding: 32, cursor: "pointer", color: "#6366f1",
    fontSize: 15, transition: "background .2s", minHeight: 90,
  },
  dropzoneDisabled: { opacity: 0.5, cursor: "not-allowed" },
  progressBar: {
    background: "#e2e8f0", borderRadius: 8, height: 10,
    overflow: "hidden", margin: "0 auto 6px", maxWidth: 320,
  },
  progressFill: { background: "#6366f1", height: "100%", transition: "width .2s ease" },
  progressText: { fontSize: 13, color: "#6366f1" },
  listHeader: {
    display: "flex", justifyContent: "space-between",
    alignItems: "center", marginBottom: 16,
  },
  refreshBtn: {
    background: "#f1f5f9", border: "1px solid #cbd5e1",
    borderRadius: 6, padding: "6px 14px",
    cursor: "pointer", fontSize: 13, color: "#475569",
  },
  emptyMsg: { color: "#94a3b8", textAlign: "center", padding: 24 },
  table: { width: "100%", borderCollapse: "collapse", fontSize: 14 },
  th: {
    textAlign: "left", padding: "8px 12px",
    borderBottom: "2px solid #e2e8f0", color: "#475569",
    fontSize: 12, textTransform: "uppercase", letterSpacing: "0.05em",
  },
  tr: { borderBottom: "1px solid #f1f5f9" },
  td: { padding: "10px 12px", verticalAlign: "middle" },
  openBtn: {
    background: "none", border: "none",
    color: "#0369a1", cursor: "pointer",
    fontSize: 13, padding: 0, marginRight: 14,
  },
  deleteBtn: {
    background: "none", border: "none",
    color: "#dc2626", cursor: "pointer", fontSize: 13, padding: 0,
  },
  modalOverlay: {
    position: "fixed", inset: 0, background: "rgba(0,0,0,.45)",
    display: "flex", alignItems: "center", justifyContent: "center", zIndex: 100,
  },
  modal: {
    background: "#fff", borderRadius: 12, padding: 28,
    maxWidth: 380, width: "90%", boxShadow: "0 8px 32px rgba(0,0,0,.18)",
  },
  cancelBtn: {
    background: "#f1f5f9", border: "1px solid #cbd5e1",
    borderRadius: 6, padding: "8px 18px", cursor: "pointer", fontSize: 14,
  },
  confirmDeleteBtn: {
    background: "#dc2626", border: "none", borderRadius: 6,
    padding: "8px 18px", cursor: "pointer", fontSize: 14,
    color: "#fff", fontWeight: 600,
  },
  smallLabel: { margin: 0, fontSize: 11, color: "#94a3b8", textTransform: "uppercase", letterSpacing: "0.05em" },
  smallValue: { margin: "2px 0 0", fontSize: 14, fontWeight: 500 },
  footer: { textAlign: "center", fontSize: 12, color: "#94a3b8", paddingTop: 8 },
};
