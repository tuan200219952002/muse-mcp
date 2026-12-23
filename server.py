"""MCP server `muse`: cho các agent Claude Code tìm ảnh, tạo ảnh và tạo video hàng loạt."""
import json
import logging
import socket
import time
import uuid
from pathlib import Path
from typing import Annotated, Literal

import anyio
import httpx
from mcp.server.fastmcp import FastMCP, Image
from PIL import Image as AnhPIL
from pydantic import BaseModel, Field

import cauhinh as ch
import hangdoi
import timanh

TiLe = Literal["9:16", "16:9", "1:1", "4:3", "3:4", "21:9"]

mcp = FastMCP("muse", host="127.0.0.1", port=ch.CONG, stateless_http=True, instructions=(
    "Tìm ảnh, tạo ảnh và tạo video hàng loạt bằng Muse. Mỗi video tốn lượt thật: luôn gọi tao_video/tao_anh "
    "lần đầu với xac_nhan=false, báo tổng số cho người dùng, chỉ gửi xac_nhan=true khi họ đồng ý. "
    "Việc chạy nền, không cần ngồi chờ: giữ ma_lo rồi gọi kiem_tra sau."))


class Viec(BaseModel):
    prompt: str = Field(min_length=1, description="Mô tả nội dung. Có nhiều ảnh thì gọi bằng @Image1, @Image2...")
    anh: list[str] = Field(default=[], max_length=10, description=(
        "Đường dẫn tuyệt đối tới ảnh trên máy. Các ảnh trong cùng một việc được GỘP vào một kết quả; "
        "muốn mỗi ảnh ra một kết quả thì tạo mỗi ảnh một việc. Để trống nếu chỉ dùng từ khóa."))
    so_luong: int = Field(default=1, ge=1, le=20, description="Số phiên bản cần tạo")
    ti_le: TiLe = "9:16"
    ten: str = Field(default="", description="Tên file ngắn gọn; bỏ trống thì lấy theo prompt")


class ViecVideo(Viec):
    giay: int = Field(default=8, ge=4, le=30, description="Thời lượng, 4-30 giây")


def _nhan_viec(loai: str, viec: list[Viec], xac_nhan: bool) -> dict:
    loi, ds = [], []
    for i, v in enumerate(viec, 1):
        tong = 0
        for tep in v.anh:
            p = Path(tep)
            try:
                if not p.is_absolute():
                    raise ValueError("cần đường dẫn tuyệt đối")
                with AnhPIL.open(p) as a:  # chỉ cho gửi ảnh thật, không gửi file khác trên máy đi
                    a.verify()
                tong += p.stat().st_size
                if p.stat().st_size > timanh.TOI_DA_BYTE:
                    raise ValueError("lớn hơn 40 MB")
            except FileNotFoundError:
                loi.append(f"Việc {i}: không thấy file {tep}")
            except Exception as e:
                ly_do = str(e) if type(e) is ValueError else "không phải ảnh đọc được"
                loi.append(f"Việc {i}: {tep}: {ly_do}")
        if tong > 100 * 1024 * 1024:
            loi.append(f"Việc {i}: tổng ảnh lớn hơn 100 MB")
        ds += [{"loai": loai, "ten": ch.slug(v.ten or v.prompt), "prompt": v.prompt, "anh": v.anh,
                "ti_le": v.ti_le, "giay": getattr(v, "giay", None)}] * v.so_luong
    if len(ds) > ch.TOI_DA_MOI_LO:
        loi.append(f"Tổng {len(ds)} vượt giới hạn {ch.TOI_DA_MOI_LO} mỗi lô, hãy chia nhỏ")
    if loi:
        return {"da_nhan": False, "loi": loi}

    con = max(0, hangdoi.gioi_han(loai) - hangdoi.da_dung(loai))
    kq = {"tong_so": len(ds), "luot_con_hom_nay": con}
    if len(ds) > con:
        kq["luu_y"] = f"Chỉ còn {con} lượt theo giới hạn ngày, phần dư sẽ tự chạy vào ngày sau"
    if not xac_nhan:
        return {"da_nhan": False, **kq,
                "tiep_theo": "Báo tổng số này cho người dùng; khi họ đồng ý thì gọi lại y hệt với xac_nhan=true"}
    lo = time.strftime("%m%d-%H%M-") + uuid.uuid4().hex[:4]
    hangdoi.them(lo, ds)
    return {"da_nhan": True, "ma_lo": lo, **kq, "thu_muc_ra": str(ch.THU_MUC_RA)}


@mcp.tool()
async def tim_anh(
    tu_khoa: str,
    so_luong: Annotated[int, Field(ge=1, le=30)] = 10,
    nguon: Literal["google", "pexels"] = "google",
    ti_le: Literal["doc", "ngang", "vuong", "bat_ky"] = "bat_ky",
    canh_ngan: Annotated[int, Field(ge=480, le=4000, description="Cạnh ngắn tối thiểu (pixel)")] = 1080,
) -> list:
    """Tìm ảnh chất lượng cao và tải bản gốc về máy. Ảnh nhỏ hơn canh_ngan, ảnh hỏng, ảnh trùng bị loại.

    Trả về đường dẫn từng ảnh, trang nguồn và một bảng xem trước đánh số. Cho người dùng duyệt ảnh rồi mới
    đưa đường dẫn vào tao_video. Muốn tìm theo ảnh mẫu: tự xem ảnh đó, viết từ khóa mô tả rồi gọi tool này.
    Ảnh google thường có bản quyền; làm nội dung đăng công khai thì nên dùng nguon="pexels".
    """
    try:
        kq, bang = await anyio.to_thread.run_sync(timanh.tim, tu_khoa, so_luong, nguon, ti_le, canh_ngan)
    except timanh.LoiTimAnh as e:
        raise ValueError(str(e)) from None
    chu = json.dumps(kq, ensure_ascii=False, indent=1)
    return [chu, Image(data=bang, format="jpeg")] if bang else [chu]


@mcp.tool()
def tao_video(viec: Annotated[list[ViecVideo], Field(min_length=1)], xac_nhan: bool = False) -> dict:
    """Tạo một hoặc nhiều video từ từ khóa hoặc ảnh. xac_nhan=false chỉ đếm và kiểm tra, chưa tạo gì."""
    return _nhan_viec("video", viec, xac_nhan)


@mcp.tool()
def tao_anh(viec: Annotated[list[Viec], Field(min_length=1)], xac_nhan: bool = False) -> dict:
    """Tạo ảnh mới từ từ khóa, hoặc sửa/biến tấu từ ảnh có sẵn. xac_nhan=false chỉ đếm và kiểm tra."""
    return _nhan_viec("anh", viec, xac_nhan)


@mcp.tool()
def kiem_tra(ma_lo: str = "") -> dict:
    """Xem tiến độ một lô kèm đường dẫn file đã xong. Bỏ trống ma_lo để xem tình trạng chung và các lô gần đây."""
    db = hangdoi.ket_noi()
    try:
        if ma_lo:
            ds = db.execute("SELECT * FROM viec WHERE lo=? ORDER BY id", (ma_lo,)).fetchall()
            if not ds:
                raise ValueError(f"Không có lô {ma_lo}")
            dem: dict[str, int] = {}
            for v in ds:
                dem[v["trang_thai"]] = dem.get(v["trang_thai"], 0) + 1
            return {"ma_lo": ma_lo, "tong": len(ds), "dem": dem,
                    "viec": [{k: v[k] for k in ("id", "ten", "trang_thai", "tep", "loi") if v[k]} for v in ds]}
        lo = db.execute("SELECT lo, COUNT(*) tong, SUM(trang_thai='xong') xong, SUM(trang_thai='loi') loi, "
                        "SUM(trang_thai IN ('cho','dang_gui','dang_tao')) con_lai "
                        "FROM viec GROUP BY lo ORDER BY MAX(id) DESC LIMIT 10").fetchall()
    finally:
        db.close()
    try:
        r = httpx.get(ch.MUSE_URL + "/readyz", timeout=5).json()
        muse = {"trang_thai": r.get("status"), "tai_khoan": r.get("accounts"),
                "tai_khoan_ranh_video": r.get("idle_video_accounts")}
    except (httpx.HTTPError, ValueError):
        muse = {"trang_thai": f"không kết nối được {ch.MUSE_URL}"}
    return {"muse2api": muse, "hom_nay": {x: f"{hangdoi.da_dung(x)}/{hangdoi.gioi_han(x)}" for x in ("video", "anh")},
            "lo_gan_day": [dict(x) for x in lo]}


@mcp.tool()
def huy(ma_lo: str) -> dict:
    """Hủy các việc còn đang chờ trong lô. Việc Muse đang tạo thì không dừng được."""
    db = hangdoi.ket_noi()
    n = db.execute("UPDATE viec SET trang_thai='huy' WHERE lo=? AND trang_thai='cho'", (ma_lo,)).rowcount
    db.close()
    return {"da_huy": n}


@mcp.tool()
def chay_lai(ma_lo: str) -> dict:
    """Chạy lại các việc bị lỗi trong lô (tốn thêm lượt). Chỉ gọi khi người dùng yêu cầu."""
    db = hangdoi.ket_noi()
    n = db.execute("UPDATE viec SET trang_thai='cho', muse_id=NULL, chay_sau=0, loi=NULL, lan_thu=lan_thu+1 "
                   "WHERE lo=? AND trang_thai='loi'", (ma_lo,)).rowcount
    db.close()
    return {"chay_lai": n}


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)  # log của httpx in cả URL có API key
    if not ch.MUSE_KEY:
        raise SystemExit("Chưa có MUSE_KEY. Chép .env.example thành .env rồi điền vào.")
    with socket.socket() as s:  # mở hai server trên cùng hàng đợi sẽ gửi việc lộn xộn
        if s.connect_ex(("127.0.0.1", ch.CONG)) == 0:
            raise SystemExit(f"Cổng {ch.CONG} đang được dùng, có thể server đã chạy rồi.")
    hangdoi.khoi_tao()
    hangdoi.ThoChay().start()
    mcp.run(transport="streamable-http")
