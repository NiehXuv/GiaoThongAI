# Công cụ phân tích màu giao thông theo vùng ảnh

Ứng dụng Windows cho phép đánh dấu trực tiếp mỗi đoạn đường bằng bốn góc trên ảnh Google Maps, đọc màu giao thông trong vùng đó và tổng hợp theo từng ảnh/khung giờ. Công cụ không cần mạng SUMO và không căn chỉnh địa lý.

## Chạy

Mở PowerShell:

```powershell
cd D:\TrafficDensityAnalysis\TrafficAnalysis
python -m pip install -r requirements.txt
python .\traffic_analyzer.py
```

Tool luôn theo dõi các cặp PNG + JSON trong thư mục:

`D:\TrafficDensityAnalysis\data\GoogleMapsTraffic`

Thư mục này cố định, không cần chọn lại trong giao diện.

## Đánh dấu đoạn đường

1. Mở tool. Ảnh mới nhất được nạp từ thư mục cố định; có thể chọn ảnh khác trong danh sách để đánh dấu.
2. Nhập tên đoạn, ví dụ `Lê Duẩn - đoạn trước Dinh Độc Lập`, rồi nhấn **Tạo đoạn**.
3. Nhấp lần lượt bốn góc bao quanh phần đường cần phân tích, theo thứ tự vòng quanh vùng (ví dụ trên-trái, trên-phải, dưới-phải, dưới-trái). Không nhấp chéo hai cạnh.
4. Vùng được tô màu và đánh số 1–4. Mỗi vùng bốn điểm là một đoạn độc lập. Nhấn **Hoàn tác điểm** để bỏ điểm cuối, hoặc **Xóa đoạn** để tạo lại.
5. Lặp lại cho các đoạn đường khác. Vùng và điểm được lưu trong `traffic_segments.json`, nên vẫn còn khi đóng/mở lại công cụ.
6. Giữ tool mở. Cứ mỗi 5 giây tool kiểm tra thư mục; khi một cặp PNG + JSON mới đã ghi xong, tool tự phân tích và cập nhật CSV. Việc phân tích chạy nền để giao diện vẫn phản hồi khi phải xử lý nhiều ảnh. Nút **Phân tích tất cả ảnh và xuất CSV** vẫn có thể dùng để chạy lại.

Sau khi đã đánh dấu xong, lần sau chỉ cần để tiện ích chụp ảnh vào thư mục trên. Tool phân tích phải đang mở để cập nhật gần như tự động; nếu tool đóng hoặc máy tắt trong lúc có ảnh mới, mở lại tool và chọn **Tải / làm mới** hoặc **Phân tích tất cả ảnh và xuất CSV**. Tool sẽ đọc toàn bộ cặp ảnh hợp lệ hiện có và cập nhật kết quả.

Các vùng được xác định theo tọa độ pixel trên ảnh chuẩn được ghi trong `traffic_segments.json`. Kích thước ảnh chuẩn được lấy từ PNG của capture chuẩn mới, không còn giả định cố định 1066 × 961 px. Ảnh khác kích thước chuẩn sẽ bị bỏ qua. Với ảnh cùng kích thước nhưng bị lệch khung do hiệu chuẩn chụp thay đổi, tool dùng ORB/RANSAC để tìm điểm chung và tự căn ảnh mới trong bộ nhớ về ảnh chuẩn trước khi phủ vùng và phân tích màu. Tool chỉ biến đổi khi độ lệch lớn hơn 2 px; nếu điểm khớp không đủ tin cậy, ảnh được bỏ qua thay vì ghi kết quả có thể sai. Ảnh gốc PNG + JSON không bị sửa. CSV chi tiết ghi trạng thái và mức dịch căn chỉnh của từng ảnh.

Ảnh chuẩn đang được chọn là `traffic_map_2026-11-17T13-55-34-104Z.png` trong thư mục trên (736 × 880 px, `cameraPresetVersion: 3`, `coordinateFrameVersion: 3`). Có 21 vùng đường; Alexandre, Lê Duẩn, Hai Bà Trưng, Nguyễn Thị Minh Khai và Nguyễn Văn Chiêm được chia thành các nửa theo vị trí trên ảnh. Đây là vùng đo màu ảnh, không khẳng định hướng lưu thông hay chiều SUMO. Bảng đối chiếu hình học với các edge/lane SUMO nằm tại `traffic_segments_sumo_map.csv`; các mục trong bảng vẫn là ứng viên cần xác nhận và không ảnh hưởng tới phân tích ảnh.

## Kết quả

CSV được lưu trong `D:\TrafficDensityAnalysis\data\GoogleMapsTraffic\analysis_output` và được ghi lại khi phát hiện ảnh mới:

- `traffic_by_capture.csv`: điểm màu, tỷ lệ màu và độ phủ cho mỗi đoạn trong từng ảnh.
- `traffic_by_period.csv`: trung bình theo đoạn và nhóm giờ.

## Dashboard web

Khởi động web dashboard từ PowerShell:

```powershell
cd D:\TrafficDensityAnalysis\TrafficAnalysis
python .\dashboard_server.py
```

Mở `http://127.0.0.1:8765` trong trình duyệt. Dashboard hiển thị thẻ tổng quan, biểu đồ diễn biến theo thời gian, ảnh mới nhất có phủ các vùng đã đánh dấu, bảng so sánh khung giờ và bảng chi tiết. Có thể lọc theo ngày, khung giờ và đoạn đường. Dữ liệu được tải lại tự động mỗi 10 giây; nhấn nút làm mới để tải ngay.

Web server chỉ lắng nghe trên máy hiện tại (`127.0.0.1`) và không gửi dữ liệu ra dịch vụ bên ngoài. Giữ cửa sổ PowerShell chạy để dashboard hoạt động; nhấn `Ctrl+C` để dừng.

Thời gian chụp được đổi sang `Asia/Ho_Chi_Minh`. Cao điểm: 07:00–09:00, 11:30–13:30, 17:00–19:00; thời gian còn lại là giờ thường.

Mức màu nhận diện: xanh = thông thoáng, vàng = chậm, cam = ùn tắc, đỏ = ùn tắc nặng. `color_coverage_percent` là tỷ lệ pixel trong vùng có màu giao thông nhận diện được; độ phủ thấp nghĩa là phần lớn vùng không có màu đủ rõ để phân loại. Các tỷ lệ màu xanh/vàng/cam/đỏ tính trên số pixel đã phân loại.

Đây là ước lượng tương đối từ màu hiển thị trên Google Maps, không phải số xe, xe/km, tốc độ đo được hay dữ liệu giao thông thực tế. Kiểm tra overlay vùng đánh dấu và một số kết quả trước khi dùng trong báo cáo. Cần ảnh ở cả khung cao điểm và giờ thường, nhiều ngày, để so sánh các khoảng thời gian.
