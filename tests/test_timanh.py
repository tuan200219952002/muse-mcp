"""Kết quả tìm kiếm giả, nhưng tải ảnh thật từ picsum.photos."""
import json, os, sys, tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.update(THU_MUC_RA=tempfile.mkdtemp(), SERPAPI_KEY="bi-mat-123", PEXELS_KEY="x")
import httpx
import timanh
from PIL import Image

P = "https://picsum.photos/id/"
def a(u, w=0, h=0): return {"original": u, "original_width": w, "original_height": h, "link": "https://vd/", "source": "vd"}
goi = []
def gia(ten, url, params, headers=None):
    goi.append(params)
    if params["ijn"]: return {"images_results": []}
    return {"images_results": [
        a("http://127.0.0.1:18610/x.jpg", 4000, 3000),   # nội bộ -> chặn
        a(P + "10/300/200", 4000, 3000),                 # khai to nhưng thật ra nhỏ -> loại
        a(P + "11/200/200", 200, 200),                   # khai nhỏ -> không tải
        a("https://picsum.photos/khong-co", 4000, 3000), # 404
        a(P + "12/1200/1800"),                           # dọc -> loại khi cần ngang
        a(P + "13/1920/1200", 1920, 1200), a(P + "14/1920/1200"), a(P + "15/1920/1200")]}
that = timanh._goi_api
timanh._goi_api = gia
kq, bang = timanh.tim("Biển Đà Nẵng", 5, "google", "ngang", 1080)
print(json.dumps(kq, ensure_ascii=False)[:700])
assert kq["tim_thay"] == 3 and goi[0]["imgsz"] == "2mp" and goi[0]["imgar"] == "w"
for x in kq["anh"]:
    with Image.open(x["tep"]) as i: assert min(i.size) >= 1080 and i.size[0] > i.size[1]
assert bang[:2] == b"\xff\xd8" and "bien-da-nang" in kq["thu_muc"]
kq, _ = timanh.tim("x", 1, "google", "bat_ky", 1080); assert kq["tim_thay"] == 1
# lỗi không được lộ key
timanh._goi_api = that
def hong(*a, **k): raise httpx.ConnectError("https://serpapi.com/?api_key=bi-mat-123")
httpx.get = hong
try: timanh.tim("x", 1, "google", "bat_ky", 1080); assert 0
except timanh.LoiTimAnh as e: assert "bi-mat" not in str(e); print("lỗi hiện ra:", e)
print("TIMANH OK")
