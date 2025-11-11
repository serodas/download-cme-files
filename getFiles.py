import csv
import os
import time
import logging
from pathlib import Path
from dotenv import load_dotenv
import paramiko

# ======================
# Configuración
# ======================
load_dotenv()

SSH_USER = os.getenv("SSH_USER")
SSH_HOST = os.getenv("SSH_HOST")
SSH_PASS = os.getenv("SSH_PASS")
REMOTE_BASE = os.getenv("REMOTE_BASE")
LOCAL_BASE = os.getenv("LOCAL_BASE", "downloads")
PROGRESS_FILE = "progress.txt"
LOG_FILE = "descargas.log"
RESULT_FILE = "resultado_descargas.csv"

if not SSH_USER or not SSH_HOST or not REMOTE_BASE or not SSH_PASS:
    raise RuntimeError(
        "Faltan variables de entorno: SSH_USER, SSH_HOST, SSH_PASS o REMOTE_BASE"
    )

# ======================
# Logging
# ======================
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[
        logging.FileHandler(LOG_FILE, encoding="utf-8"),
        logging.StreamHandler(),  # también en consola
    ],
)
logger = logging.getLogger(__name__)


# ======================
# Funciones SFTP
# ======================
def existe_directorio(sftp, path):
    """Verifica si un directorio remoto existe."""
    try:
        sftp.listdir(path)
        return True
    except FileNotFoundError:
        return False


def descargar_directorio_recursivo(sftp, remote_dir, local_dir):
    """Descarga un directorio completo de forma recursiva."""
    os.makedirs(local_dir, exist_ok=True)
    for item in sftp.listdir_attr(remote_dir):
        remote_path = f"{remote_dir}/{item.filename}"
        local_path = os.path.join(local_dir, item.filename)

        if str(item.longname).startswith("d") or (item.st_mode & 0o40000):
            descargar_directorio_recursivo(sftp, remote_path, local_path)
        else:
            try:
                sftp.get(remote_path, local_path)
                logger.info(f"📥 Archivo descargado: {remote_path} → {local_path}")
            except Exception as e:
                logger.error(f"❌ Error al descargar {remote_path}: {e}")


def descargar_archivo(sftp, factura):
    """
    Descarga toda la carpeta de la factura desde REMOTE_BASE.
    Retorna una observación sobre el resultado.
    """
    factura_original = factura
    if "-" in factura:
        parte_izq, parte_der = factura.split("-", 1)
        parte_der = parte_der.zfill(6)
        factura_formateada = f"{parte_izq}-{parte_der}"
    else:
        factura_formateada = factura

    remote_path = f"{REMOTE_BASE}/{factura_formateada}"
    local_destino = Path(LOCAL_BASE) / factura_original

    if not existe_directorio(sftp, remote_path):
        logger.warning(f"⚠️ Carpeta no encontrada: {remote_path}")
        return "No encontrada en el servidor"

    try:
        descargar_directorio_recursivo(sftp, remote_path, str(local_destino))
        logger.info(f"✅ Carpeta '{factura_formateada}' descargada correctamente")
        return "Descargada correctamente"
    except Exception as e:
        logger.error(f"❌ Error al descargar {remote_path}: {e}")
        return f"Error durante descarga: {e}"


# ======================
# Control de progreso
# ======================
def leer_progreso():
    if os.path.exists(PROGRESS_FILE):
        with open(PROGRESS_FILE, "r") as f:
            return int(f.read().strip() or 0)
    return 0


def guardar_progreso(batch_num):
    with open(PROGRESS_FILE, "w") as f:
        f.write(str(batch_num))


# ======================
# Proceso principal
# ======================
def procesar_csv(csv_file, batch_size=10, sleep_time=2):
    total_registros = sum(1 for _ in open(csv_file, encoding="utf-8")) - 1
    total_batches = (total_registros // batch_size) + (
        1 if total_registros % batch_size else 0
    )

    batch_inicio = leer_progreso()
    logger.info(f"▶️ Reanudando desde el lote {batch_inicio+1}/{total_batches}...")

    ssh = paramiko.SSHClient()
    ssh.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    ssh.connect(SSH_HOST, username=SSH_USER, password=SSH_PASS)
    sftp = ssh.open_sftp()

    resultados = []

    try:
        with open(csv_file, newline="", encoding="utf-8") as f:
            reader = csv.DictReader(f)
            batch = []
            batch_num = 0

            for row in reader:
                factura = row.get("FACTURA", "").strip()
                if not factura:
                    continue
                batch.append(factura)

                if len(batch) >= batch_size:
                    if batch_num >= batch_inicio:
                        logger.info(
                            f"\n📦 Procesando lote {batch_num+1}/{total_batches} ({len(batch)} carpetas)"
                        )
                        for factura in batch:
                            observacion = descargar_archivo(sftp, factura)
                            resultados.append(
                                {"FACTURA": factura, "OBSERVACION": observacion}
                            )
                        guardar_progreso(batch_num)
                        logger.info(
                            f"⏸ Pausa {sleep_time}s para no saturar el servidor...\n"
                        )
                        time.sleep(sleep_time)

                    batch = []
                    batch_num += 1

            # Último lote
            if batch and batch_num >= batch_inicio:
                logger.info(
                    f"\n📦 Procesando lote {batch_num+1}/{total_batches} ({len(batch)} carpetas)"
                )
                for factura in batch:
                    observacion = descargar_archivo(sftp, factura)
                    resultados.append({"FACTURA": factura, "OBSERVACION": observacion})
                guardar_progreso(batch_num)

    finally:
        sftp.close()
        ssh.close()
        logger.info("✅ Conexión cerrada")

    # Guardar resultados al final
    with open(RESULT_FILE, "w", newline="", encoding="utf-8") as out:
        writer = csv.DictWriter(out, fieldnames=["FACTURA", "OBSERVACION"])
        writer.writeheader()
        writer.writerows(resultados)
    logger.info(f"📄 Resultados exportados a '{RESULT_FILE}'")


# ======================
# Entrada principal
# ======================
if __name__ == "__main__":
    import sys

    if len(sys.argv) < 2:
        logger.error("Uso: python getFiles.py <archivo.csv>")
        sys.exit(1)

    csv_file = sys.argv[1]
    procesar_csv(csv_file)
