# PDF A4 to ZIP Tool

Deploy thẳng lên GitHub + Render.

## Render
- Root Directory: để trống
- Build Command: `pip install -r requirements.txt`
- Start Command: `gunicorn app.main:app -k uvicorn.workers.UvicornWorker --bind 0.0.0.0:$PORT`

## Tính năng
- Upload tối đa 50 PDF
- Render full A4 toàn bộ nội dung mỗi trang
- Tên ảnh theo số CR / CH trên đơn
- Phân loại vào CPT / OP / JOB
- Đóng ZIP theo ETA tham chiếu
- Xử lý theo nhóm nhỏ để hợp Render Free
