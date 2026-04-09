from __future__ import annotations

import io
import math
import re
import zipfile
from collections import Counter
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from statistics import median

import fitz
from fastapi import FastAPI, File, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

BASE_DIR = Path(__file__).resolve().parent.parent
STATIC_DIR = BASE_DIR / "app" / "static"
TEMPLATE_DIR = BASE_DIR / "app" / "templates"
OUTPUT_DIR = BASE_DIR / "output"
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

MAX_FILES = 50
CHUNK_SIZE = 5
RENDER_SCALE = 3.0

app = FastAPI(title="PDF A4 to ZIP")
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")
templates = Jinja2Templates(directory=str(TEMPLATE_DIR))


@dataclass
class ParsedOrder:
    original_name: str
    order_no: str
    eta: datetime | None
    category: str
    image_files: list[tuple[str, bytes]]
    line_values: list[str]


def clean_filename(value: str) -> str:
    value = re.sub(r"[^A-Za-z0-9_.-]+", "_", value.strip())
    return value.strip("._") or "file"


def extract_order_no(text: str, fallback_name: str) -> str:
    match = re.search(r"ASN\s*No\s*:\s*([A-Z]{2}\d{7,})", text, re.I)
    if match:
        return match.group(1).upper()
    match = re.search(r"\b([A-Z]{2}\d{7,})\b", Path(fallback_name).stem, re.I)
    if match:
        return match.group(1).upper()
    return clean_filename(Path(fallback_name).stem).upper()


def extract_eta(text: str) -> datetime | None:
    match = re.search(r"ETA\s*:\s*(\d{4}-\d{2}-\d{2}\s+\d{2}:\d{2})", text, re.I)
    if not match:
        return None
    try:
        return datetime.strptime(match.group(1), "%Y-%m-%d %H:%M")
    except ValueError:
        return None


def extract_line_values(text: str) -> list[str]:
    upper = re.sub(r"[\t\r]+", " ", text.upper())
    compact = re.sub(r"\s+", "", upper)

    found: list[str] = []
    if "GPJOB" in compact:
        found.append("GP JOB")
    if "D2JOB" in compact:
        found.append("D2 JOB")

    line_tokens = re.findall(r"\b([CD]\s*\d\s*[-/]?\s*[0-9A-Z]*)\b", upper)
    for token in line_tokens:
        normalized = re.sub(r"\s+", "", token)
        if normalized:
            found.append(normalized)

    seen = set()
    unique = []
    for item in found:
        if item not in seen:
            seen.add(item)
            unique.append(item)
    return unique


def categorize_from_lines(line_values: list[str]) -> str:
    compact_values = [re.sub(r"\s+", "", item.upper()) for item in line_values]
    whole = "|".join(compact_values)
    if "GPJOB" in whole or "D2JOB" in whole:
        return "JOB"
    if re.search(r"\bC1", whole):
        return "OP"
    if re.search(r"\bC2", whole):
        return "CPT"
    if re.search(r"\bD2", whole):
        return "JOB"
    return "JOB"


def render_full_page_png(page: fitz.Page) -> bytes:
    matrix = fitz.Matrix(RENDER_SCALE, RENDER_SCALE)
    pix = page.get_pixmap(matrix=matrix, alpha=False)
    return pix.tobytes("png")


def choose_reference_eta(etas: list[datetime | None]) -> datetime | None:
    valid = [eta for eta in etas if eta is not None]
    if not valid:
        return None
    counts = Counter(valid)
    top_count = max(counts.values())
    top_etas = [eta for eta, count in counts.items() if count == top_count]
    if len(top_etas) == 1:
        return top_etas[0]
    mid = median([eta.timestamp() for eta in valid])
    return min(top_etas, key=lambda eta: abs(eta.timestamp() - mid))


def eta_folder_name(eta: datetime | None) -> str:
    if eta is None:
        return "ETA_UNKNOWN"
    return eta.strftime("ETA_%Y-%m-%d_%H-%M")


async def parse_upload(upload: UploadFile) -> ParsedOrder:
    data = await upload.read()
    if not data:
        raise HTTPException(status_code=400, detail=f"File rỗng: {upload.filename}")

    try:
        doc = fitz.open(stream=data, filetype="pdf")
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Không đọc được PDF: {upload.filename}") from exc

    try:
        all_text_parts: list[str] = []
        page_images: list[tuple[str, bytes]] = []

        for page_index, page in enumerate(doc, start=1):
            text = page.get_text("text") or page.get_text() or ""
            all_text_parts.append(text)
            image_name = ""
            page_images.append((str(page_index), render_full_page_png(page)))

        merged_text = "\n".join(all_text_parts)
        order_no = extract_order_no(merged_text, upload.filename or "order.pdf")
        eta = extract_eta(merged_text)
        line_values = extract_line_values(merged_text)
        category = categorize_from_lines(line_values)

        image_files: list[tuple[str, bytes]] = []
        for page_index, (_, image_bytes) in enumerate(page_images, start=1):
            if len(page_images) == 1:
                image_name = f"{order_no}.png"
            else:
                image_name = f"{order_no}_P{page_index:02d}.png"
            image_files.append((image_name, image_bytes))

        return ParsedOrder(
            original_name=upload.filename or f"{order_no}.pdf",
            order_no=order_no,
            eta=eta,
            category=category,
            image_files=image_files,
            line_values=line_values,
        )
    finally:
        doc.close()


def build_zip_bytes(parsed_orders: list[ParsedOrder]) -> bytes:
    ref_eta = choose_reference_eta([order.eta for order in parsed_orders])
    eta_root = eta_folder_name(ref_eta)

    memory = io.BytesIO()
    with zipfile.ZipFile(memory, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for folder in ("CPT", "OP", "JOB"):
            zf.writestr(f"{eta_root}/{folder}/", "")

        for order in parsed_orders:
            for image_name, image_bytes in order.image_files:
                zf.writestr(f"{eta_root}/{order.category}/{image_name}", image_bytes)

        summary = [
            f"Reference ETA: {ref_eta.strftime('%Y-%m-%d %H:%M') if ref_eta else 'UNKNOWN'}",
            f"Total orders: {len(parsed_orders)}",
            "",
        ]
        for idx, order in enumerate(parsed_orders, start=1):
            summary.append(
                f"{idx}. {order.order_no} | {order.category} | ETA {order.eta.strftime('%Y-%m-%d %H:%M') if order.eta else 'UNKNOWN'} | Lines: {', '.join(order.line_values) if order.line_values else 'UNKNOWN'}"
            )
        zf.writestr(f"{eta_root}/SUMMARY.txt", "\n".join(summary))

    memory.seek(0)
    return memory.getvalue()


@app.get("/", response_class=HTMLResponse)
async def home(request: Request):
    return templates.TemplateResponse("index.html", {"request": request, "max_files": MAX_FILES})


@app.get("/health")
async def health() -> dict[str, bool]:
    return {"ok": True}


@app.post("/api/process")
async def process_pdfs(files: list[UploadFile] = File(...)):
    pdfs = [file for file in files if (file.filename or "").lower().endswith(".pdf")]
    if not pdfs:
        raise HTTPException(status_code=400, detail="Hãy tải lên ít nhất 1 file PDF.")
    if len(pdfs) > MAX_FILES:
        raise HTTPException(status_code=400, detail=f"Tối đa {MAX_FILES} file PDF mỗi lần.")

    parsed_orders: list[ParsedOrder] = []
    total_chunks = math.ceil(len(pdfs) / CHUNK_SIZE)
    for chunk_index in range(total_chunks):
        chunk = pdfs[chunk_index * CHUNK_SIZE:(chunk_index + 1) * CHUNK_SIZE]
        for upload in chunk:
            parsed_orders.append(await parse_upload(upload))

    zip_bytes = build_zip_bytes(parsed_orders)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    zip_name = f"orders_{stamp}.zip"
    out_path = OUTPUT_DIR / zip_name
    out_path.write_bytes(zip_bytes)

    counts = Counter(order.category for order in parsed_orders)
    ref_eta = choose_reference_eta([order.eta for order in parsed_orders])

    return JSONResponse({
        "success": True,
        "file_name": zip_name,
        "download_url": f"/download/{zip_name}",
        "total_orders": len(parsed_orders),
        "chunks": total_chunks,
        "reference_eta": ref_eta.strftime("%Y-%m-%d %H:%M") if ref_eta else "UNKNOWN",
        "categories": {
            "CPT": counts.get("CPT", 0),
            "OP": counts.get("OP", 0),
            "JOB": counts.get("JOB", 0),
        },
    })


@app.get("/download/{file_name}")
async def download(file_name: str):
    safe_name = Path(file_name).name
    path = OUTPUT_DIR / safe_name
    if not path.exists():
        raise HTTPException(status_code=404, detail="Không tìm thấy file ZIP.")
    return FileResponse(path, media_type="application/zip", filename=safe_name)
