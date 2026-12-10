# Gói công cụ phân tích mật độ giao thông

## Nội dung

- `GoogleMapsCapture`: mã nguồn tiện ích chụp tab Google Maps.
- `TrafficAnalysis`: mã nguồn phân tích ảnh, dashboard, tests và cấu hình 21 vùng.
- `data\GoogleMapsTraffic`: bộ ảnh mới mà analyzer đang dùng, kèm CSV hiện tại.

Dữ liệu ảnh cũ và mô hình SUMO riêng không nằm trong gói này. Các tệp gốc trên `E:\COS40005` không bị di chuyển hoặc sửa đổi.

## Chạy tool phân tích

```powershell
cd D:\TrafficDensityAnalysis\TrafficAnalysis
python -m pip install -r requirements.txt
python .\traffic_analyzer.py
```

Analyzer theo dõi `D:\TrafficDensityAnalysis\data\GoogleMapsTraffic` và ghi CSV vào thư mục `analysis_output` bên trong đó.

## Chụp ảnh mới

Nạp thư mục `D:\TrafficDensityAnalysis\GoogleMapsCapture` dưới dạng extension unpacked trong Cốc Cốc. Đặt thư mục Downloads của Cốc Cốc thành `D:\TrafficDensityAnalysis\data`; extension lưu ảnh vào thư mục con `GoogleMapsTraffic`.

Hiệu chuẩn extension được lưu trong hồ sơ Cốc Cốc (`chrome.storage.local`), không nằm trong folder này. Sau khi nạp extension từ D:, kiểm tra hiệu chuẩn và hiệu chuẩn lại nếu extension báo thiếu.

## Dashboard và tests

```powershell
cd D:\TrafficDensityAnalysis\TrafficAnalysis
python .\dashboard_server.py
python -m unittest discover -s tests -p "test_*.py" -v
```

Dashboard mở tại `http://127.0.0.1:8765`.
