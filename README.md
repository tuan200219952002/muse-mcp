# muse-mcp

MCP server để các agent Claude Code tìm ảnh, tạo ảnh và tạo video hàng loạt qua [muse2api](https://github.com/HadesDev99/muse2api).

## Cài đặt

1. Chạy muse2api và thêm ít nhất một tài khoản Muse ở `http://127.0.0.1:18610/admin`.
2. Chép `.env.example` thành `.env`, điền `MUSE_KEY` (chính là `MUSE2API_KEY`), `SERPAPI_KEY` và `THU_MUC_RA`.
3. Bấm đúp `chay.bat`. Giữ cửa sổ này mở, việc trong hàng đợi chỉ chạy khi server đang mở.
4. Nối vào Claude Code, chọn một cách:
   - Mọi dự án: `claude mcp add --transport http --scope user muse http://127.0.0.1:18700/mcp`
   - Một dự án: chép `mau/.mcp.json` vào thư mục dự án.
5. Chép `mau/.claude/agents/lam-video.md` vào `.claude/agents/` của dự án, rồi mở lại Claude Code.

Nên để thư mục này ngoài dự án của các agent, vì `.env` chứa key.

## Các tool

| Tool | Việc |
|---|---|
| `tim_anh` | Tìm ảnh nét trên Google hoặc Pexels, tải bản gốc, trả bảng xem trước |
| `tao_video` | Tạo video từ từ khóa hoặc ảnh, 4-30 giây |
| `tao_anh` | Tạo hoặc sửa ảnh |
| `kiem_tra` | Xem tiến độ một lô hoặc tình trạng chung |
| `huy` | Hủy việc còn đang chờ |
| `chay_lai` | Chạy lại việc lỗi |

## Cách hoạt động

- **Ảnh nét:** `tim_anh` mặc định chỉ giữ ảnh có cạnh ngắn từ 1080 px, đo trên file đã tải chứ không tin số Google khai. Cần nét hơn thì yêu cầu `canh_ngan` 1440 hoặc 2160.
- **Giới hạn ngày** tính chung cho mọi agent, vì server không phân biệt được agent nào đang gọi. Vượt giới hạn thì việc chờ sang ngày sau.
- **Hết lượt Muse:** việc quay lại hàng đợi, cứ 30 phút thử lại.
- **Lỗi khác:** tự thử lại một lần. Muse từ chối nội dung thì không thử lại.
- **Mất kết nối đúng lúc gửi video:** báo lỗi chứ không tự gửi lại, tránh tốn lượt hai lần.
- **Kết quả:** `THU_MUC_RA/<ngày>/<tên>_<số>.mp4`, kèm file `.json` ghi prompt và ảnh gốc.

## Kiểm tra

    .venv\Scripts\python.exe tests\test_timanh.py
    .venv\Scripts\python.exe tests\test_hangdoi.py
