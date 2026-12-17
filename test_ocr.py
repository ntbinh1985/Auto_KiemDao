import time
import re
import cv2
import numpy as np
from ppadb.client import Client as AdbClient
from rapidocr_onnxruntime import RapidOCR

# ==========================================
# CẤU HÌNH 2 VÙNG CẮT ĐỘC LẬP (CHUẨN 1280x720)
# ==========================================
PORT_DEVICE = "127.0.0.1:16416"

# 1. Khung đỏ trên: Chỉ chứa Tên Map ("Điểm Thương Sơn")
MAP_Y1, MAP_Y2 = 2, 28
MAP_X1, MAP_X2 = 1115, 1275

# 2. Khung đỏ dưới: Chỉ chứa Tọa độ ("298,75")
COORD_Y1, COORD_Y2 = 156, 186
COORD_X1, COORD_X2 = 1222, 1275
# ==========================================

ocr_engine = RapidOCR()

def read_text_from_roi(roi_img, scale=3):
    """Phóng to vùng cắt và đọc chữ qua RapidOCR"""
    resized = cv2.resize(roi_img, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
    result, _ = ocr_engine(resized)
    if not result:
        return ""
    return " ".join([line[1] for line in result]).strip()

def parse_location(png_bytes):
    nparr = np.frombuffer(png_bytes, np.uint8)
    img = cv2.imdecode(nparr, cv2.IMREAD_COLOR)
    if img is None:
        return None, None, None, ""

    # 1. Cắt riêng vùng Tên Map và vùng Tọa độ
    roi_map = img[MAP_Y1:MAP_Y2, MAP_X1:MAP_X2]
    roi_coord = img[COORD_Y1:COORD_Y2, COORD_X1:COORD_X2]

    # Lưu 2 ảnh debug để bạn kiểm tra xem đã ôm khít khung đỏ chưa
    cv2.imwrite("debug_map.png", roi_map)
    cv2.imwrite("debug_coord.png", roi_coord)

    # 2. Đọc độc lập từng vùng
    map_name = read_text_from_roi(roi_map, scale=2.5)
    raw_coord = read_text_from_roi(roi_coord, scale=3.0)

    # 3. Chuẩn hóa tọa độ: Bắt cặp số nguyên (X, Y) bất kể OCR nhìn nhầm dấu ',' thành '.'
    # Ví dụ: '298.75' hoặc '298,75' hoặc '298 75' đều tách chuẩn thành X=298, Y=75
    coord_match = re.search(r'(\d+)\s*[,.\s:-]+\s*(\d+)', raw_coord)
    if coord_match:
        x = int(coord_match.group(1))
        y = int(coord_match.group(2))
        return map_name, x, y, raw_coord

    return map_name, None, None, raw_coord

def run_test():
    client = AdbClient(host="127.0.0.1", port=5037)
    device = client.device(PORT_DEVICE)

    if not device:
        print(f"Lỗi: Mất kết nối với {PORT_DEVICE}")
        return

    print("Bắt đầu theo dõi vị trí nhân vật (Nhấn Ctrl + C để dừng)...")
    while True:
        try:
            png_bytes = device.screencap()
            map_name, x, y, raw_coord = parse_location(png_bytes)

            if x is not None and y is not None:
                # Hiển thị chuẩn định dạng dấu phẩy (X, Y)
                print(f"[THÀNH CÔNG] Map: {map_name} | Tọa độ: {x},{y}  (OCR gốc: '{raw_coord}')")
            else:
                print(f"[CHƯA ĐỌC ĐƯỢC] Map: '{map_name}' | Tọa độ thô: '{raw_coord}' -> Mở debug_map.png & debug_coord.png để xem")

            time.sleep(2)
        except KeyboardInterrupt:
            print("\nĐã dừng test.")
            break
        except Exception as e:
            print(f"Lỗi: {e}")
            time.sleep(2)

if __name__ == "__main__":
    run_test()