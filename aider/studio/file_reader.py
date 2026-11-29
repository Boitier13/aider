"""Lecture universelle des fichiers et images importés dans BOITIER-CODE (100 % léger)."""

import io
import re
import struct
import xml.etree.ElementTree as ET
import zipfile
import zlib
from pathlib import Path
from typing import Dict

IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp", ".gif"}
PREVIEW_IMAGE_EXTENSIONS = IMAGE_EXTENSIONS | {".svg", ".ico"}

TEXT_EXTENSIONS = {
    ".txt",
    ".md",
    ".csv",
    ".tsv",
    ".json",
    ".xml",
    ".yaml",
    ".yml",
    ".html",
    ".htm",
    ".css",
    ".scss",
    ".js",
    ".ts",
    ".jsx",
    ".tsx",
    ".py",
    ".bat",
    ".sh",
    ".sql",
    ".ini",
    ".toml",
    ".cfg",
    ".log",
    ".svg",
}

SUPPORTED_UPLOAD_EXTENSIONS = (
    IMAGE_EXTENSIONS | TEXT_EXTENSIONS | {".docx", ".pdf", ".ico"}
)


def inspect_image_dimensions(binary: bytes, ext: str) -> str:
    """Extrait les dimensions (largeur × hauteur) d'une image PNG, JPG, GIF ou WEBP."""
    low = (ext or "").lower()
    try:
        if low == ".png" and len(binary) >= 24 and binary[:8] == b"\x89PNG\r\n\x1a\n":
            w, h = struct.unpack(">II", binary[16:24])
            return f"{w} × {h} px"

        if low == ".gif" and len(binary) >= 10 and binary[:3] == b"GIF":
            w, h = struct.unpack("<HH", binary[6:10])
            return f"{w} × {h} px"

        if low == ".webp" and len(binary) >= 30 and binary[:4] == b"RIFF":
            chunk = binary[12:16]
            if chunk == b"VP8 " and len(binary) >= 30:
                w, h = struct.unpack("<HH", binary[26:30])
                return f"{w & 0x3FFF} × {h & 0x3FFF} px"
            if chunk == b"VP8L" and len(binary) >= 25:
                bits = struct.unpack("<I", binary[21:25])[0]
                w = (bits & 0x3FFF) + 1
                h = ((bits >> 14) & 0x3FFF) + 1
                return f"{w} × {h} px"
            if chunk == b"VP8X" and len(binary) >= 30:
                w = int.from_bytes(binary[24:27], "little") + 1
                h = int.from_bytes(binary[27:30], "little") + 1
                return f"{w} × {h} px"

        if low in (".jpg", ".jpeg") and len(binary) > 4 and binary[:2] == b"\xff\xd8":
            idx = 2
            size = len(binary)
            sof_markers = {0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB}
            while idx + 9 < size:
                if binary[idx] != 0xFF:
                    idx += 1
                    continue
                marker = binary[idx + 1]
                while marker == 0xFF and idx + 2 < size:
                    idx += 1
                    marker = binary[idx + 1]
                if marker in (0xD8, 0xD9):
                    idx += 2
                    continue
                seg_len = struct.unpack(">H", binary[idx + 2 : idx + 4])[0]
                if marker in sof_markers and idx + 9 <= size:
                    h, w = struct.unpack(">HH", binary[idx + 5 : idx + 9])
                    return f"{w} × {h} px"
                if seg_len < 2:
                    break
                idx += 2 + seg_len
    except Exception:
        pass
    return ""


def decode_text_bytes(binary: bytes, max_chars: int = 24000) -> str:
    """Décode un fichier texte avec prise en charge UTF-8 et Windows-1252 (accents français)."""
    for enc in ("utf-8-sig", "utf-8", "cp1252", "latin-1"):
        try:
            return binary.decode(enc)[:max_chars]
        except UnicodeDecodeError:
            continue
    return binary.decode("utf-8", errors="replace")[:max_chars]


def extract_docx_text(binary: bytes, max_chars: int = 24000) -> str:
    """Extrait les paragraphes d'un document Word (.docx) uniquement avec la bibliothèque Python."""
    try:
        with zipfile.ZipFile(io.BytesIO(binary)) as zf:
            if "word/document.xml" not in zf.namelist():
                return ""
            xml_bytes = zf.read("word/document.xml")
        root = ET.fromstring(xml_bytes)
        paragraphs = []
        for elem in root.iter():
            tag = elem.tag.rsplit("}", 1)[-1]
            if tag == "p":
                parts = []
                for sub in elem.iter():
                    sub_tag = sub.tag.rsplit("}", 1)[-1]
                    if sub_tag == "t" and sub.text:
                        parts.append(sub.text)
                    elif sub_tag == "tab":
                        parts.append("\t")
                    elif sub_tag == "br":
                        parts.append("\n")
                line = "".join(parts).strip()
                if line:
                    paragraphs.append(line)
        return "\n".join(paragraphs)[:max_chars]
    except Exception:
        return ""


def _unescape_pdf_string(raw: bytes) -> str:
    out = bytearray()
    i = 0
    n = len(raw)
    while i < n:
        ch = raw[i]
        if ch == 0x5C and i + 1 < n:
            nxt = raw[i + 1]
            escapes = {
                ord("n"): 10,
                ord("r"): 13,
                ord("t"): 9,
                ord("("): ord("("),
                ord(")"): ord(")"),
                ord("\\"): ord("\\"),
            }
            if nxt in escapes:
                out.append(escapes[nxt])
                i += 2
                continue
        out.append(ch)
        i += 1
    if len(out) >= 2 and out[:2] == b"\xfe\xff":
        return bytes(out[2:]).decode("utf-16-be", errors="ignore")
    return bytes(out).decode("cp1252", errors="ignore")


def extract_pdf_text(binary: bytes, max_chars: int = 24000) -> str:
    """Extrait le texte d'un PDF (via pypdf si présent, sinon lecteur léger intégré)."""
    for pkg_name in ("pypdf", "PyPDF2"):
        try:
            mod = __import__(pkg_name)
            reader = mod.PdfReader(io.BytesIO(binary))
            pages_txt = []
            for page in reader.pages[:25]:
                txt = (page.extract_text() or "").strip()
                if txt:
                    pages_txt.append(txt)
            if pages_txt:
                return "\n\n".join(pages_txt)[:max_chars]
        except Exception:
            pass

    chunks = []
    for match in re.finditer(rb"stream\r?\n(.*?)\r?\nendstream", binary, flags=re.DOTALL):
        stream_data = match.group(1)
        for candidate in (stream_data,):
            try:
                decomp = zlib.decompress(candidate)
            except Exception:
                decomp = candidate
            if b"BT" not in decomp:
                continue
            for bt_block in re.findall(rb"BT(.*?)ET", decomp, flags=re.DOTALL):
                for lit in re.findall(rb"\((?:\\.|[^\\()])*\)", bt_block):
                    txt = _unescape_pdf_string(lit[1:-1]).strip()
                    if txt:
                        chunks.append(txt)
        if sum(len(c) for c in chunks) >= max_chars:
            break

    return " ".join(chunks)[:max_chars].strip()


def classify_and_read_upload(filename: str, binary: bytes) -> Dict:
    """Analyse un fichier envoyé et renvoie ses métadonnées ainsi que son texte éventuel."""
    ext = Path(filename).suffix.lower()
    size_kb = max(1, round(len(binary) / 1024))

    if ext in IMAGE_EXTENSIONS or ext == ".ico":
        dims = inspect_image_dimensions(binary, ext)
        return {
            "kind": "image",
            "ext": ext,
            "size_kb": size_kb,
            "dimensions": dims,
            "extracted_text": "",
        }

    if ext == ".svg":
        svg_text = decode_text_bytes(binary, max_chars=18000)
        return {
            "kind": "image",
            "ext": ext,
            "size_kb": size_kb,
            "dimensions": "Vectoriel SVG",
            "extracted_text": svg_text,
        }

    if ext == ".docx":
        doc_text = extract_docx_text(binary)
        return {
            "kind": "document",
            "ext": ext,
            "size_kb": size_kb,
            "dimensions": "",
            "extracted_text": doc_text,
        }

    if ext == ".pdf":
        pdf_text = extract_pdf_text(binary)
        return {
            "kind": "document",
            "ext": ext,
            "size_kb": size_kb,
            "dimensions": "",
            "extracted_text": pdf_text,
        }

    txt = decode_text_bytes(binary)
    return {
        "kind": "document",
        "ext": ext,
        "size_kb": size_kb,
        "dimensions": "",
        "extracted_text": txt,
    }
