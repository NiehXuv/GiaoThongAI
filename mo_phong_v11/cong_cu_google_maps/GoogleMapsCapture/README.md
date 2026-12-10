# Google Maps Traffic Capture cho Cốc Cốc

## Bản 2.5.0: sửa lỗi ảnh cũ (đọc trước)

**Lỗi của bản 2.4.0:** tab Google Maps chạy nền không tự cập nhật lớp giao thông, nên tiện ích chụp lại đúng một hình cũ nhiều lần. Dữ liệu 17–19/11/2026 có 264 ảnh nhưng chỉ 30 ảnh khác nhau. Ví dụ ảnh lúc 09:56 ngày 19/11 bị chụp lặp lại tới 12:46, nên bảng theo giờ cho 10h, 11h, 12h thực chất là cùng một ảnh.

**Bản 2.5.0 sửa như sau:**

- Trước mỗi lần chụp định kỳ, tiện ích **tải lại tab Maps**. Nó đợi trang tải xong, khôi phục đúng vị trí và zoom nếu Maps đổi URL, rồi **đợi thêm 15 giây** (chỉnh được 5–25 giây) cho lớp giao thông hiện xong mới chụp. Có thể tắt bằng ô "Tải lại trang trước mỗi lần chụp" trong popup.
- Tab Maps được đánh dấu **không cho trình duyệt tự đóng băng** (`autoDiscardable: false`) trong lúc chụp nền.
- File JSON đi kèm mỗi ảnh có thêm các trường:
  - `refreshedBeforeCapture`: ảnh có được tải mới không.
  - `captureTrigger`: `alarm` (định kỳ), `start` (ảnh đầu khi bấm Bắt đầu) hoặc `manual` (Chụp ngay).
  - `refreshWaitSeconds`, `refreshMilliseconds`: thời gian đợi và thời gian tải lại.
  - `frameHash`: mã nhận dạng ảnh.
  - `sameAsPreviousFrame`: ảnh giống hệt ảnh trước.
  - `extensionVersion`.
- Nếu ảnh giống hệt ảnh trước **mà trang chưa được tải lại**, popup báo "có thể là ảnh cũ". Ảnh giống hệt nhau **sau khi đã tải lại** vẫn hợp lệ, ví dụ ban đêm màu không đổi.
- Mô phỏng v11 (`gmaps_data.py import`) đọc các trường này. Ảnh đã tải lại được giữ kể cả khi giống ảnh trước; ảnh lặp không tải lại thì bị bỏ.

**Kiểm tra sau khi cài:** bấm Bắt đầu, đợi 2–3 chu kỳ chụp, rồi mở popup.

- Nếu không có lỗi và các file JSON mới có `"refreshedBeforeCapture": true`, mọi thứ đã chạy đúng.
- Nếu popup báo "Luồng chụp tab đã kết thúc… đúng lúc tải lại trang", trình duyệt của bạn không giữ luồng chụp khi tải lại. Khi đó bỏ chọn ô "Tải lại trang trước mỗi lần chụp" và **để cửa sổ Maps luôn hiện trên màn hình** (không thu nhỏ, không che bằng tab khác trong cùng cửa sổ; có thể kéo tab Maps ra thành một cửa sổ riêng).

Mỗi lần tải lại, trang Maps tải lại bản đồ, tốn khoảng vài MB. Với chu kỳ 5 phút là khoảng 300 lần mỗi ngày.


Tiện ích chụp nội dung của một tab Google Maps theo chu kỳ, kể cả khi bạn chuyển sang tab khác hoặc làm việc trong ứng dụng khác. Tiện ích dùng luồng tab do Chromium cung cấp; không chụp toàn bộ màn hình, không cần API key, và lưu ảnh cùng metadata vào máy qua thư mục Downloads.

## Cài vào Cốc Cốc

1. Mở `coccoc://extensions` (nếu không mở được, thử `chrome://extensions`).
2. Bật **Chế độ dành cho nhà phát triển**.
3. Chọn **Tải tiện ích đã giải nén** / **Load unpacked**.
4. Chọn thư mục `GoogleMapsCapture`.
5. Ghim **Google Maps Traffic Capture** lên thanh công cụ.

## Thiết lập và chụp nền

1. Mở URL camera chuẩn mới: `https://www.google.com/maps/@10.7797183,106.7024896,17.25z/data=!5m1!1e1`. Bật lớp giao thông nếu cần và kiểm tra sáu đỉnh đa giác đều xuất hiện trong ảnh. Nếu chưa thấy đủ sáu điểm, điều chỉnh tâm/zoom trước khi hiệu chuẩn; tiện ích sẽ lưu và khôi phục đúng góc nhìn đó.
2. Nhấn biểu tượng tiện ích khi tab Maps đang được chọn. Kiểm tra tọa độ và chu kỳ (mặc định 5 phút).
3. Nếu chưa có hiệu chuẩn cho camera chuẩn hiện tại, chọn **Hiệu chuẩn**, rồi nhấp đủ sáu điểm theo thứ tự trên ảnh. Hiệu chuẩn hợp lệ của camera hiện tại vẫn dùng được; thay đổi cách cắt ảnh không yêu cầu hiệu chuẩn lại.
4. Chọn **Bắt đầu chụp tab nền**. Nếu tab Maps đang ở đúng góc nhìn đã hiệu chuẩn, tiện ích không tải lại trang; nó bắt đầu luồng nền và chụp ngay ảnh đầu tiên làm ảnh chuẩn vào `Downloads\GoogleMapsTraffic`. JSON của ảnh sẽ có `"isReferenceCapture": true` và thông tin `mapView`.
5. Sau khi bắt đầu, có thể chuyển tab hoặc dùng ứng dụng khác, nhưng không di chuyển/zoom bản đồ. Nếu khung Maps thay đổi, tiện ích tự dừng để tránh ghi ảnh lệch vị trí. Cốc Cốc phải tiếp tục chạy, máy không được sleep, và không được đóng tab Maps đang chụp. Chọn **Dừng** để kết thúc.

Sau khi cập nhật tiện ích, hãy mở `coccoc://extensions` và nhấn **Tải lại** trước khi dùng. Tọa độ đa giác, chu kỳ chụp và dữ liệu hiệu chuẩn được lưu bằng `chrome.storage.local`, nên vẫn còn sau khi tắt/mở máy hoặc Cốc Cốc. Nếu trình duyệt báo thiếu quyền Storage, tải lại tiện ích để áp dụng mục `storage` trong manifest.

Ảnh được cắt theo khung chữ nhật bao quanh đa giác trong ảnh tab gốc; ảnh không bị xoay, nắn phối cảnh hay đổi tỷ lệ. Kích thước khung được khóa theo ảnh chuẩn đầu tiên. Các ảnh sau chỉ được lưu nếu khung cắt còn khớp (sai khác tối đa 2 px); nếu đổi kích thước cửa sổ hoặc góc nhìn làm khung lệch nhiều hơn, tiện ích báo lỗi thay vì tự di chuyển khung. Camera chuẩn hiện là 2D tại zoom 17.25, thay cho camera vệ tinh nghiêng trước đây. Có thể tắt máy giữa các ngày; bật máy, mở URL camera chuẩn và bấm **Bắt đầu** lại vào ngày/khung giờ cần thu thập. Màu giao thông thay đổi theo thời gian nên ảnh không thể giống hệt từng pixel.

Ảnh PNG và JSON đi kèm được lưu trong `Downloads\GoogleMapsTraffic`. PNG giữ nguyên hướng của ảnh tab, chỉ chứa khung chữ nhật quanh đa giác; phần bên ngoài đường biên đa giác trong suốt. Ảnh không có viền, số thứ tự hay lớp phủ đỏ, để màu giao thông gốc không bị che. JSON ghi vị trí đa giác trong ảnh và khung cắt tương ứng trên ảnh tab gốc.

Để ảnh mới tự xuất hiện trong TrafficAnalysis của gói D:, đặt thư mục Downloads của Cốc Cốc thành `D:\TrafficDensityAnalysis\data`; tiện ích lưu vào thư mục con `GoogleMapsTraffic`. Nếu Downloads đang ở vị trí khác, hãy chuyển cả cặp PNG + JSON vào thư mục theo dõi của analyzer.

Tiện ích dùng dữ liệu hiệu chuẩn mới cùng sáu điểm và kích thước từ ảnh tab đã hiệu chuẩn. Nếu dữ liệu hiệu chuẩn bị xóa hoặc đa giác thay đổi, hãy hiệu chuẩn lại; các ảnh đã có không bị thay đổi.

Mỗi lần lưu hiệu chuẩn mới, ảnh chuẩn cũ được đánh dấu hết hiệu lực. Lần bấm **Bắt đầu chụp tab nền** kế tiếp sẽ lưu ảnh đầu tiên theo hiệu chuẩn mới làm ảnh chuẩn.

## Lưu ý và giới hạn

- Cốc Cốc cần hỗ trợ các API Chromium `tabCapture` và `offscreen` cho Manifest V3. Nếu hiện lỗi API không hỗ trợ, hãy cập nhật Cốc Cốc; không có phương án chụp tab nền nếu trình duyệt không cung cấp API này.
- Nếu trình duyệt báo `Cannot capture a tab with an active stream`, tiện ích sẽ thử dừng luồng cũ rồi khởi động lại một lần. Nếu vẫn còn lỗi, chọn **Dừng**, tải lại tiện ích trong `coccoc://extensions`, rồi thử bắt đầu lại. Một tiện ích khác đang ghi hình tab cũng có thể giữ luồng này.
- Việc chuyển tab không cần giữ Maps ở phía trước sau khi bắt đầu, nhưng Google Maps có thể hạn chế cập nhật dữ liệu khi tab chạy nền; ảnh là ảnh chụp hiển thị, không phải dữ liệu mật độ xe định lượng.
- Không đóng tab Maps hoặc thoát Cốc Cốc trong lúc chụp. Sau khi khởi động lại trình duyệt, hãy bắt đầu lại phiên chụp.
- Ảnh giữ nguyên nội dung và thông tin ghi công Google Maps. Việc sử dụng/chia sẻ cần tuân theo điều khoản Google Maps.
- Chụp chỉ bắt đầu sau khi bạn bấm nút trong tiện ích. Không có ảnh nào được gửi lên máy chủ bên ngoài.
