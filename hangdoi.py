"""Hàng đợi lưu trong SQLite + một luồng nền gửi việc sang muse2api và tải kết quả về."""
import base64
import io
import json
import logging
import re
import sqlite3
import threading
import time
from pathlib import Path

import httpx
from PIL import Image

import cauhinh as ch

log = logging.getLogger("muse-mcp")

HET_LUOT = re.compile(r"额度已耗尽|额度不足|额度均在冷却|未冷却的可用视频账号")
TU_CHOI = re.compile(r"模型未生成媒体")
QUA_HAN = 3 * 3600
DUONG_DAN = {"video": "/v1/videos", "anh": "/v1/images/tasks"}

BANG = """
CREATE TABLE IF NOT EXISTS viec(
  id INTEGER PRIMARY KEY AUTOINCREMENT, lo TEXT NOT NULL, loai TEXT NOT NULL, ten TEXT NOT NULL,
  prompt TEXT NOT NULL, anh TEXT NOT NULL, ti_le TEXT NOT NULL, giay INTEGER,
  trang_thai TEXT NOT NULL DEFAULT 'cho', muse_id TEXT, lan_thu INTEGER NOT NULL DEFAULT 0,
  chay_sau REAL NOT NULL DEFAULT 0, bat_dau REAL, loi TEXT, tep TEXT, tao_luc REAL NOT NULL);
CREATE INDEX IF NOT EXISTS viec_tt ON viec(trang_thai);
CREATE INDEX IF NOT EXISTS viec_lo ON viec(lo);
CREATE TABLE IF NOT EXISTS luot(ngay TEXT, loai TEXT, so INTEGER NOT NULL, PRIMARY KEY(ngay, loai));
"""
# trang_thai: cho -> dang_gui -> dang_tao -> xong | loi | huy


def ket_noi() -> sqlite3.Connection:
    db = sqlite3.connect(ch.DB, timeout=15, isolation_level=None)
    db.row_factory = sqlite3.Row
    return db


def khoi_tao():
    ch.DB.parent.mkdir(parents=True, exist_ok=True)
    db = ket_noi()
    db.execute("PRAGMA journal_mode=WAL")
    db.executescript(BANG)
    # Server tắt đúng lúc đang gửi. Ảnh có Idempotency-Key nên gửi lại không bị tạo trùng;
    # video thì không, nên báo lỗi để người dùng quyết định thay vì tự tốn thêm lượt.
    db.execute("UPDATE viec SET trang_thai='cho' WHERE trang_thai='dang_gui' AND loai='anh'")
    db.execute("UPDATE viec SET trang_thai='loi', loi=? WHERE trang_thai='dang_gui'",
               ("Server tắt khi đang gửi, không rõ Muse đã nhận chưa. Kiểm tra trang /admin trước khi chạy lại.",))
    db.close()


def them(lo: str, viec: list[dict]):
    db = ket_noi()
    db.execute("BEGIN IMMEDIATE")
    db.executemany(
        "INSERT INTO viec(lo, loai, ten, prompt, anh, ti_le, giay, tao_luc) VALUES(?,?,?,?,?,?,?,?)",
        [(lo, v["loai"], v["ten"], v["prompt"], json.dumps(v["anh"], ensure_ascii=False),
          v["ti_le"], v.get("giay"), time.time()) for v in viec])
    db.execute("COMMIT")
    db.close()


def da_dung(loai: str) -> int:
    db = ket_noi()
    r = db.execute("SELECT so FROM luot WHERE ngay=? AND loai=?", (time.strftime("%Y-%m-%d"), loai)).fetchone()
    db.close()
    return r["so"] if r else 0


def gioi_han(loai: str) -> int:
    return ch.VIDEO_MOI_NGAY if loai == "video" else ch.ANH_MOI_NGAY


def anh_sang_data_url(tep: str) -> str:
    du_lieu = Path(tep).read_bytes()
    anh = Image.open(io.BytesIO(du_lieu))
    if anh.format not in ("JPEG", "PNG", "WEBP", "GIF"):  # bmp, tiff...: đổi sang loại Muse nhận
        ra = io.BytesIO()
        anh.convert("RGB").save(ra, "JPEG", quality=95)
        du_lieu, kieu = ra.getvalue(), "JPEG"
    else:
        kieu = anh.format
    return f"data:image/{kieu.lower()};base64,{base64.b64encode(du_lieu).decode()}"


class ThoChay(threading.Thread):
    def __init__(self):
        super().__init__(daemon=True, name="muse-hang-doi")
        self.dung = threading.Event()
        self.nghi_den = {"video": 0.0, "anh": 0.0}

    def run(self):
        self.db = ket_noi()
        self.http = httpx.Client(base_url=ch.MUSE_URL, headers={"Authorization": f"Bearer {ch.MUSE_KEY}"},
                                 timeout=httpx.Timeout(120, connect=5))
        while not self.dung.is_set():
            try:
                self.mot_vong()
            except Exception:
                log.exception("Lỗi trong vòng chạy, sẽ thử lại")
            self.dung.wait(ch.NHIP)

    def dat(self, vid: int, **cot):
        self.db.execute(f"UPDATE viec SET {', '.join(k + '=?' for k in cot)} WHERE id=?", (*cot.values(), vid))

    def mot_vong(self):
        for v in self.db.execute("SELECT * FROM viec WHERE trang_thai='dang_tao' ORDER BY id").fetchall():
            self.kiem_tra(v)
        for loai in ("video", "anh"):
            while self.gui_tiep(loai):
                pass

    # ---- gửi việc ----
    def gui_tiep(self, loai: str) -> bool:
        """Gửi một việc đang chờ. Trả True nếu nên thử gửi thêm việc nữa ngay."""
        now = time.time()
        dang = self.db.execute("SELECT COUNT(*) FROM viec WHERE trang_thai='dang_tao'").fetchone()[0]
        if dang >= ch.CHAY_CUNG_LUC or now < self.nghi_den[loai] or da_dung(loai) >= gioi_han(loai):
            return False
        v = self.db.execute("SELECT * FROM viec WHERE trang_thai='cho' AND loai=? AND chay_sau<=? ORDER BY id LIMIT 1",
                            (loai, now)).fetchone()
        if not v:
            return False
        try:
            anh = [anh_sang_data_url(t) for t in json.loads(v["anh"])]
        except Exception as e:
            self.dat(v["id"], trang_thai="loi", loi=f"Không đọc được ảnh đầu vào ({type(e).__name__})")
            return True
        than = {"prompt": v["prompt"], "aspect_ratio": v["ti_le"],
                "model": "muse-video-2.0" if loai == "video" else "muse-image-2.0"}
        if anh:
            than["images"] = anh
        if loai == "video":
            than["duration"] = v["giay"]
        # Chỉ nhận nếu việc vẫn đang chờ: người dùng có thể vừa hủy trong lúc đọc ảnh.
        if not self.db.execute("UPDATE viec SET trang_thai='dang_gui' WHERE id=? AND trang_thai='cho'",
                               (v["id"],)).rowcount:
            return True
        try:
            r = self.http.post(DUONG_DAN[loai], json=than,
                               headers={"Idempotency-Key": f"{v['lo']}-{v['id']}-{v['lan_thu']}"})
        except (httpx.ConnectError, httpx.ConnectTimeout):
            self.dat(v["id"], trang_thai="cho", loi="Chưa kết nối được muse2api, đang chờ")
            self.nghi_den[loai] = now + 15
            return False
        except httpx.HTTPError as e:
            if loai == "anh":
                self.dat(v["id"], trang_thai="cho", chay_sau=now + 15)
            else:
                self.dat(v["id"], trang_thai="loi", loi=f"Mất kết nối khi đang gửi ({type(e).__name__}), không rõ "
                         "Muse đã nhận chưa. Kiểm tra trang /admin trước khi chạy lại.")
            return False
        if r.status_code in (401, 403, 429) or r.status_code >= 500:
            ly_do = "MUSE_KEY sai" if r.status_code in (401, 403) else f"muse2api bận (HTTP {r.status_code})"
            self.dat(v["id"], trang_thai="cho", loi=f"{ly_do}, đang chờ")
            self.nghi_den[loai] = now + 60
            return False
        if r.status_code >= 300:
            self.dat(v["id"], trang_thai="loi", loi=f"muse2api từ chối (HTTP {r.status_code}): {r.text[:300]}")
            return True
        self.dat(v["id"], trang_thai="dang_tao", muse_id=r.json()["id"], bat_dau=now, loi=None)
        self.db.execute("INSERT INTO luot VALUES(?,?,1) ON CONFLICT(ngay, loai) DO UPDATE SET so=so+1",
                        (time.strftime("%Y-%m-%d"), loai))
        return True

    # ---- theo dõi việc đang tạo ----
    def kiem_tra(self, v: sqlite3.Row):
        goc = f"{DUONG_DAN[v['loai']]}/{v['muse_id']}"
        qua_han = time.time() - v["bat_dau"] > QUA_HAN
        try:
            r = self.http.get(goc)
            if r.status_code == 404:
                self.dat(v["id"], trang_thai="loi", loi="muse2api không còn giữ việc này")
                return
            r.raise_for_status()
            t = r.json()
            if t.get("status") == "completed":
                self.tai_ve(v, goc, t)
            elif t.get("status") == "failed":
                self.xu_ly_loi(v, str(t.get("error") or "Không rõ lý do"))
            elif qua_han:
                self.dat(v["id"], trang_thai="loi", loi="Quá 3 giờ chưa xong")
        except (httpx.HTTPError, OSError, ValueError) as e:
            # Mất mạng, muse2api khởi động lại, ổ Drive chưa sẵn sàng...: vòng sau thử lại.
            loi = f"Chưa lấy được kết quả ({type(e).__name__})"
            self.dat(v["id"], loi=loi, **({"trang_thai": "loi"} if qua_han else {}))

    def xu_ly_loi(self, v: sqlite3.Row, loi: str):
        if HET_LUOT.search(loi):
            self.nghi_den[v["loai"]] = time.time() + ch.CHO_KHI_HET_LUOT
            self.db.execute("UPDATE luot SET so=MAX(so-1,0) WHERE ngay=? AND loai=?",
                            (time.strftime("%Y-%m-%d", time.localtime(v["bat_dau"])), v["loai"]))
            self.dat(v["id"], trang_thai="cho", muse_id=None, lan_thu=v["lan_thu"] + 1,
                     loi="Tài khoản Muse hết lượt, sẽ tự chạy lại khi có lượt")
        elif TU_CHOI.search(loi) or v["lan_thu"] >= 1:
            self.dat(v["id"], trang_thai="loi", loi=loi[:500])
        else:
            self.dat(v["id"], trang_thai="cho", muse_id=None, lan_thu=v["lan_thu"] + 1,
                     chay_sau=time.time() + ch.CHO_THU_LAI, loi=f"Đang thử lại sau lỗi: {loi[:300]}")

    def tai_ve(self, v: sqlite3.Row, goc: str, t: dict):
        thu_muc = ch.THU_MUC_RA / time.strftime("%Y-%m-%d", time.localtime(v["tao_luc"]))
        thu_muc.mkdir(parents=True, exist_ok=True)
        tam = thu_muc / f".{v['id']}.dang-tai"
        with self.http.stream("GET", goc + "/content") as r:
            r.raise_for_status()
            kieu = r.headers.get("content-type", "").split(";")[0]
            with tam.open("wb") as f:
                for manh in r.iter_bytes():
                    f.write(manh)
        with tam.open("rb") as f:
            dau = f.read(12)
        if v["loai"] == "video":
            duoi = ".mp4"
            hong = dau[4:8] != b"ftyp"
        else:
            duoi = {"image/png": ".png", "image/jpeg": ".jpg", "image/webp": ".webp"}.get(kieu, ".webp")
            hong = len(dau) < 12
        if hong:
            tam.unlink()
            self.dat(v["id"], trang_thai="loi", loi="Tệp Muse trả về bị hỏng")
            return
        tep = thu_muc / f"{v['ten']}_{v['id']:05d}{duoi}"
        tam.replace(tep)
        tep.with_suffix(".json").write_text(json.dumps({
            "prompt": v["prompt"], "anh_goc": json.loads(v["anh"]), "ti_le": v["ti_le"], "giay": v["giay"],
            "ma_lo": v["lo"], "muse_id": v["muse_id"], "tai_khoan": t.get("account")},
            ensure_ascii=False, indent=2), "utf-8")
        self.dat(v["id"], trang_thai="xong", tep=str(tep), loi=None)
