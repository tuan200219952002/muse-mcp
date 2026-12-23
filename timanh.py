"""Tìm ảnh nét trên Google Images (qua SerpApi) hoặc Pexels rồi tải bản gốc về máy."""
import hashlib
import io
import ipaddress
import json
import socket
import time
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urljoin, urlsplit

import httpx
from PIL import Image, ImageDraw, ImageOps

import cauhinh as ch

DUOI = {"JPEG": ".jpg", "PNG": ".png", "WEBP": ".webp"}
TOI_DA_BYTE = 40 * 1024 * 1024  # giới hạn mỗi tệp của muse2api
TRINH_DUYET = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
               "Accept": "image/webp,image/png,image/jpeg,*/*;q=0.5"}


class LoiTimAnh(Exception):
    pass


def _goi_api(ten: str, url: str, params: dict, headers: dict | None = None) -> dict:
    # Không đưa lỗi gốc của httpx ra ngoài: nó chứa URL có kèm API key.
    try:
        r = httpx.get(url, params=params, headers=headers, timeout=40)
    except httpx.HTTPError as e:
        raise LoiTimAnh(f"Không gọi được {ten} ({type(e).__name__})") from None
    if r.status_code in (401, 403):
        raise LoiTimAnh(f"{ten} từ chối API key, kiểm tra lại file .env")
    if r.status_code == 429:
        raise LoiTimAnh(f"{ten} báo hết lượt tìm")
    if r.status_code != 200:
        raise LoiTimAnh(f"{ten} trả lỗi HTTP {r.status_code}")
    return r.json()


def _google(tu_khoa: str, ti_le: str, trang: int, canh_ngan: int) -> list[dict]:
    if not ch.SERPAPI_KEY:
        raise LoiTimAnh("Chưa có SERPAPI_KEY trong file .env")
    params = {"engine": "google_images", "q": tu_khoa, "ijn": trang, "hl": "vi", "gl": "vn",
              "safe": "active", "imgsz": "4mp" if canh_ngan >= 1440 else "2mp" if canh_ngan >= 1080 else "xga",
              "api_key": ch.SERPAPI_KEY}
    if ti_le in ("doc", "ngang", "vuong"):
        params["imgar"] = {"doc": "t", "ngang": "w", "vuong": "s"}[ti_le]
    kq = _goi_api("SerpApi", ch.SERPAPI_URL, params)
    return [{"url": a["original"], "rong": a.get("original_width") or 0, "cao": a.get("original_height") or 0,
             "trang_nguon": a.get("link") or "", "tac_gia": a.get("source") or ""}
            for a in kq.get("images_results") or [] if a.get("original")]


def _pexels(tu_khoa: str, ti_le: str, trang: int, canh_ngan: int) -> list[dict]:
    if not ch.PEXELS_KEY:
        raise LoiTimAnh("Chưa có PEXELS_KEY trong file .env")
    params = {"query": tu_khoa, "per_page": 80, "page": trang + 1, "size": "medium", "locale": "vi-VN"}
    if ti_le in ("doc", "ngang", "vuong"):
        params["orientation"] = {"doc": "portrait", "ngang": "landscape", "vuong": "square"}[ti_le]
    kq = _goi_api("Pexels", ch.PEXELS_URL, params, {"Authorization": ch.PEXELS_KEY})
    return [{"url": a["src"]["original"], "rong": a["width"], "cao": a["height"],
             "trang_nguon": a["url"], "tac_gia": a.get("photographer") or ""}
            for a in kq.get("photos") or []]


def _la_cong_khai(url: str) -> bool:
    """Chặn link kết quả tìm kiếm trỏ vào máy này hoặc mạng nội bộ."""
    p = urlsplit(url)
    if p.scheme not in ("http", "https") or not p.hostname:
        return False
    try:
        ds = socket.getaddrinfo(p.hostname, None)
    except OSError:
        return False
    return all(ipaddress.ip_address(d[4][0].split("%")[0]).is_global for d in ds)


def _dung_huong(rong: int, cao: int, ti_le: str) -> bool:
    if ti_le == "doc":
        return cao > rong
    if ti_le == "ngang":
        return rong > cao
    if ti_le == "vuong":
        return 0.9 <= rong / cao <= 1.1
    return True


def _tai(ung_vien: dict, ti_le: str, canh_ngan: int) -> dict | None:
    """Tải một ảnh; trả None nếu hỏng, sai hướng hoặc nhỏ hơn yêu cầu."""
    url, han = ung_vien["url"], time.monotonic() + 30
    try:
        with httpx.Client(timeout=12, headers=TRINH_DUYET) as c:
            for _ in range(5):
                if not _la_cong_khai(url):
                    return None
                with c.stream("GET", url) as r:
                    if r.is_redirect:
                        url = urljoin(url, r.headers.get("location", ""))
                        continue
                    if r.status_code != 200:
                        return None
                    du_lieu = bytearray()
                    for manh in r.iter_bytes():
                        du_lieu += manh
                        if len(du_lieu) > TOI_DA_BYTE or time.monotonic() > han:
                            return None
                break
            else:
                return None
        anh = Image.open(io.BytesIO(du_lieu))
        if anh.format not in DUOI:
            return None
        dinh_dang = anh.format
        anh = ImageOps.exif_transpose(anh)  # đọc hết ảnh, nên tệp tải dở cũng bị loại ở đây
        rong, cao = anh.size
        if min(rong, cao) < canh_ngan or not _dung_huong(rong, cao, ti_le):
            return None
        nho = anh.convert("RGB")
        nho.thumbnail((320, 320))
    except Exception:  # ảnh lạ trên mạng có thể hỏng theo đủ kiểu: bỏ qua, lấy ảnh kế tiếp
        return None
    return {**ung_vien, "rong": rong, "cao": cao, "du_lieu": bytes(du_lieu), "duoi": DUOI[dinh_dang],
            "bam": hashlib.sha256(du_lieu).hexdigest(), "nho": nho}


def _bang_xem_truoc(anh: list[dict]) -> bytes:
    cot = min(5, len(anh))
    bang = Image.new("RGB", (cot * 330, -(-len(anh) // cot) * 330), "white")
    ve = ImageDraw.Draw(bang)
    for i, a in enumerate(anh):
        x, y = i % cot * 330 + 5, i // cot * 330 + 5
        bang.paste(a["nho"], (x, y))
        ve.rectangle((x, y, x + 34, y + 24), fill="black")
        ve.text((x + 6, y + 4), str(i + 1), fill="white", font_size=16)
    ra = io.BytesIO()
    bang.save(ra, "JPEG", quality=80)
    return ra.getvalue()


def tim(tu_khoa: str, so_luong: int, nguon: str, ti_le: str, canh_ngan: int) -> tuple[dict, bytes | None]:
    ham = {"google": _google, "pexels": _pexels}[nguon]
    dat: list[dict] = []
    da_xem, da_co, da_thu = set(), set(), 0
    for trang in range(3):
        ds = []
        for a in ham(tu_khoa, ti_le, trang, canh_ngan):
            # Bỏ sớm những ảnh mà nguồn đã khai là nhỏ, đỡ phải tải.
            if a["url"] in da_xem or (a["rong"] and a["cao"] and min(a["rong"], a["cao"]) < canh_ngan):
                continue
            da_xem.add(a["url"])
            ds.append(a)
        if not ds and trang:
            break
        with ThreadPoolExecutor(8) as nhom:
            for i in range(0, len(ds), 16):
                if len(dat) >= so_luong:
                    break
                dot = ds[i:i + 16]
                da_thu += len(dot)
                for a in nhom.map(lambda a: _tai(a, ti_le, canh_ngan), dot):
                    if a and a["bam"] not in da_co and len(dat) < so_luong:
                        da_co.add(a["bam"])
                        dat.append(a)
        if len(dat) >= so_luong:
            break
    if not dat:
        return {"tim_thay": 0, "da_thu": da_thu,
                "ghi_chu": "Không có ảnh nào đủ nét. Thử từ khóa khác hoặc giảm canh_ngan."}, None

    thu_muc = ch.THU_MUC_RA / "_anh-tim" / f"{time.strftime('%Y-%m-%d_%H%M%S')}_{ch.slug(tu_khoa)}"
    thu_muc.mkdir(parents=True, exist_ok=True)
    ket_qua = []
    for i, a in enumerate(dat, 1):
        tep = thu_muc / f"{i:03d}{a['duoi']}"
        tep.write_bytes(a["du_lieu"])
        ket_qua.append({"so": i, "tep": str(tep), "kich_thuoc": f"{a['rong']}x{a['cao']}",
                        "trang_nguon": a["trang_nguon"], "tac_gia": a["tac_gia"]})
    (thu_muc / "nguon.json").write_text(
        json.dumps({"tu_khoa": tu_khoa, "nguon": nguon, "anh": ket_qua}, ensure_ascii=False, indent=2), "utf-8")
    return {"tim_thay": len(dat), "yeu_cau": so_luong, "thu_muc": str(thu_muc), "anh": ket_qua}, _bang_xem_truoc(dat)
