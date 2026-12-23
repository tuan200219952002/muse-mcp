"""Chạy server thật + client MCP thật, chỉ muse2api là giả lập."""
import asyncio, json, os, sqlite3, subprocess, sys, tempfile, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from mcp import ClientSession
from mcp.client.streamable_http import streamablehttp_client
from PIL import Image

GOC = Path(__file__).resolve().parent.parent
TAM = Path(tempfile.mkdtemp())
viec, dem, nhan, dinh = {}, {}, [], 0
khoa = threading.Lock()

class Muse(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def tra(self, ma, d, kieu="application/json"):
        b = d if isinstance(d, bytes) else json.dumps(d).encode()
        self.send_response(ma); self.send_header("Content-Type", kieu); self.send_header("Content-Length", str(len(b)))
        self.end_headers(); self.wfile.write(b)
    def do_POST(self):
        global dinh
        d = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if self.headers["Authorization"] != "Bearer khoa-test": return self.tra(401, {})
        with khoa:
            i = f"t{len(viec)}"; dem[d["prompt"]] = dem.get(d["prompt"], 0) + 1
            nhan.append((self.path, d, self.headers["Idempotency-Key"]))
            viec[i] = {"p": d["prompt"], "lan": dem[d["prompt"]], "luc": time.time(), "xong": False}
            dinh = max(dinh, sum(not v["xong"] for v in viec.values()))
        self.tra(202, {"id": i, "status": "queued"})
    def do_GET(self):
        if self.path == "/readyz": return self.tra(200, {"status": "ready", "accounts": 1, "idle_video_accounts": 1})
        ph = self.path.split("/"); nd = ph[-1] == "content"; v = viec[ph[-2] if nd else ph[-1]]
        if nd:
            return self.tra(200, *((b"RIFFxxxxWEBPdata", "image/webp") if "/images/" in self.path
                                   else (b"\0\0\0\x18ftypisom" + b"0" * 5000, "video/mp4")))
        if time.time() - v["luc"] < .5: return self.tra(200, {"status": "processing"})
        v["xong"] = True
        loi = {"hetluot": "账号视频/媒体额度已耗尽: x", "loi1": "等待生成超时"}.get(v["p"]) if v["lan"] == 1 else None
        if v["p"] == "tuchoi": loi = "模型未生成媒体，仅返回文本: no"
        self.tra(200, {"status": "failed", "error": loi} if loi else {"status": "completed", "account": "a1"})

gia = ThreadingHTTPServer(("127.0.0.1", 0), Muse); threading.Thread(target=gia.serve_forever, daemon=True).start()
CONG = 18791
env = {**os.environ, "MUSE_URL": f"http://127.0.0.1:{gia.server_port}", "MUSE_KEY": "khoa-test", "THU_MUC_RA": str(TAM / "ra"),
       "MUSE_MCP_DB": str(TAM / "q.db"), "MUSE_MCP_CONG": str(CONG), "NHIP_KIEM_TRA": "0.2", "CHO_THU_LAI": "1",
       "CHO_KHI_HET_LUOT": "2", "VIDEO_MOI_NGAY": "8", "PYTHONUTF8": "1", "SERPAPI_KEY": ""}
nk = open(TAM / "log.txt", "w")
def mo(): return subprocess.Popen([sys.executable, str(GOC / "server.py")], env=env, stdout=nk, stderr=nk)

async def goi(ten, **k):
    for _ in range(60):
        try:
            async with streamablehttp_client(f"http://127.0.0.1:{CONG}/mcp") as (r, w, _x):
                async with ClientSession(r, w) as s:
                    await s.initialize()
                    if ten == "ds": return [t.name for t in (await s.list_tools()).tools]
                    kq = await s.call_tool(ten, k)
                    return kq.content[0].text if kq.isError else json.loads(kq.content[0].text)
        except* Exception as e: loi = e
        await asyncio.sleep(.25)
    raise loi

async def doi(lo, han=25):
    t = time.time()
    while time.time() - t < han:
        k = await goi("kiem_tra", ma_lo=lo)
        if not set(k["dem"]) & {"cho", "dang_gui", "dang_tao"}: return k
        await asyncio.sleep(.3)
    raise AssertionError(k)

async def chinh():
    print(await goi("ds"))
    anh = str(TAM / "a.bmp"); Image.new("RGB", (64, 64), "red").save(anh)
    (TAM / "mat.txt").write_text("bi mat")
    v = [{"prompt": "Cà phê sáng", "so_luong": 2}, {"prompt": "xoay", "anh": [anh], "giay": 10}, {"prompt": "hetluot"},
         {"prompt": "loi1"}, {"prompt": "tuchoi"}]
    k = await goi("tao_video", viec=v); assert not k["da_nhan"] and k["tong_so"] == 6 and not nhan, k
    k = await goi("tao_video", viec=[{"prompt": "x", "anh": [str(TAM / "mat.txt"), "b.jpg", str(TAM / "ko.jpg")]}], xac_nhan=True)
    assert len(k["loi"]) == 3, k; print(k["loi"])
    k = await goi("tao_video", viec=v, xac_nhan=True); kq = await doi(k["ma_lo"]); print(kq["dem"])
    assert kq["dem"] == {"xong": 5, "loi": 1} and dinh <= 2, (kq, dinh)
    assert dem == {"Cà phê sáng": 2, "xoay": 1, "hetluot": 2, "loi1": 2, "tuchoi": 1}, dem
    x = next(d for _, d, _ in nhan if d["prompt"] == "xoay")
    assert x["images"][0].startswith("data:image/jpeg;base64,") and x["duration"] == 10 and x["aspect_ratio"] == "9:16"
    tep = [Path(i["tep"]) for i in kq["viec"] if i["trang_thai"] == "xong"]
    assert len(set(tep)) == 5 and all(t.stat().st_size > 5000 and t.with_suffix(".json").exists() for t in tep); print(tep[0].name)
    # đã dùng 7/8 lượt (lần hết lượt được hoàn): còn 1, phần dư phải chờ, rồi hủy được
    k = await goi("tao_video", viec=[{"prompt": "du", "so_luong": 3}], xac_nhan=True); assert k["luot_con_hom_nay"] == 1, k
    await asyncio.sleep(2); t = await goi("kiem_tra", ma_lo=k["ma_lo"]); assert t["dem"] == {"xong": 1, "cho": 2}, t
    assert (await goi("huy", ma_lo=k["ma_lo"]))["da_huy"] == 2
    k = await goi("tao_anh", viec=[{"prompt": "anh moi"}], xac_nhan=True); kq = await doi(k["ma_lo"]); assert kq["viec"][0]["tep"].endswith(".webp")
    assert nhan[-1][0] == "/v1/images/tasks" and nhan[-1][2]
    print(await goi("tim_anh", tu_khoa="x")); print(await goi("kiem_tra"))
    # server bị tắt đột ngột: ảnh đang gửi phải chạy tiếp, video đang gửi phải báo lỗi chứ không tự gửi lại
    global sv
    sv.kill(); sv.wait(); db = sqlite3.connect(TAM / "q.db")
    for loai in ("video", "anh"):
        db.execute("INSERT INTO viec(lo,loai,ten,prompt,anh,ti_le,giay,trang_thai,tao_luc) VALUES('sap',?,'s',?,'[]','1:1',8,'dang_gui',?)", (loai, "sap" + loai, time.time()))
    db.commit(); db.close(); sv = mo(); kq = await doi("sap")
    assert [i["trang_thai"] for i in kq["viec"]] == ["loi", "xong"] and "sapvideo" not in dem, kq
    p2 = mo(); assert p2.wait(20) != 0  # không cho mở hai server
    print("HANGDOI OK")

sv = mo()
try: asyncio.run(chinh())
finally:
    sv.kill(); nk.close(); s = (TAM / "log.txt").read_text("utf-8", "replace")
    if "Traceback" in s: print("LOG SERVER:", s[-2500:])
