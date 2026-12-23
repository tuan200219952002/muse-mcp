"""Đọc cấu hình từ file .env nằm cạnh mã nguồn."""
import os
import re
import unicodedata
from pathlib import Path

from dotenv import load_dotenv

GOC = Path(__file__).resolve().parent
load_dotenv(GOC / ".env")


def _so(ten: str, mac_dinh: int) -> int:
    return int(os.environ.get(ten) or mac_dinh)


MUSE_URL = (os.environ.get("MUSE_URL") or "http://127.0.0.1:18610").rstrip("/")
MUSE_KEY = os.environ.get("MUSE_KEY") or ""
SERPAPI_KEY = os.environ.get("SERPAPI_KEY") or ""
PEXELS_KEY = os.environ.get("PEXELS_KEY") or ""

SERPAPI_URL = os.environ.get("SERPAPI_URL") or "https://serpapi.com/search.json"
PEXELS_URL = os.environ.get("PEXELS_URL") or "https://api.pexels.com/v1/search"

THU_MUC_RA = Path(os.environ.get("THU_MUC_RA") or GOC / "output")
DB = Path(os.environ.get("MUSE_MCP_DB") or GOC / "hang_doi.db")
CONG = _so("MUSE_MCP_CONG", 18700)

CHAY_CUNG_LUC = _so("CHAY_CUNG_LUC", 2)
VIDEO_MOI_NGAY = _so("VIDEO_MOI_NGAY", 30)
ANH_MOI_NGAY = _so("ANH_MOI_NGAY", 100)
TOI_DA_MOI_LO = _so("TOI_DA_MOI_LO", 100)
CHO_KHI_HET_LUOT = _so("CHO_KHI_HET_LUOT", 1800)
NHIP = float(os.environ.get("NHIP_KIEM_TRA") or 5)
CHO_THU_LAI = _so("CHO_THU_LAI", 30)


def slug(chuoi: str, dai: int = 40) -> str:
    """'Cà phê sáng Đà Lạt' -> 'ca-phe-sang-da-lat' (an toàn cho tên file)."""
    chuoi = chuoi.replace("đ", "d").replace("Đ", "D")
    chuoi = unicodedata.normalize("NFKD", chuoi).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", chuoi.lower()).strip("-")[:dai].strip("-") or "muse"
