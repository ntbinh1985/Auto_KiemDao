import cv2
import numpy as np
from ppadb.client import Client as AdbClient

# Chọn cổng giả lập đang mở sẵn bảng Ghép Huyền Tinh (5555 hoặc 5565 trên Mac; 16416 trên Win)
PORT = "127.0.0.1:5575"

def click_event(event, x, y, flags, params):
    if event == cv2.EVENT_LBUTTONDOWN:
        print(f"Tọa độ vừa click: ({x}, {y})")
        # Chấm một điểm đỏ lên ảnh để biết mình vừa đo chỗ nào
        cv2.circle(params["img"], (x, y), 4, (0, 0, 255), -1)
        cv2.putText(params["img"], f"{x},{y}", (x + 6, y - 6), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (0, 255, 255), 1)
        cv2.imshow("Lay Toa Do (1280x720) - Nhan Q de thoat", params["img"])

def main():
    client = AdbClient(host="127.0.0.1", port=5037)
    dev = client.device(PORT)
    if not dev:
        print(f"Không tìm thấy thiết bị {PORT}! Kiểm tra lại adb connect.")
        return

    png_bytes = dev.screencap()
    nparr = np.frombuffer(png_bytes, np.uint8)
    img = cv2.imdecode(nparr, cv2.IMREAD_COLOR)

    # Chuẩn hóa về đúng 1280x720
    h, w = img.shape[:2]
    if w != 1280 or h != 720:
        img = cv2.resize(img, (1280, 720), interpolation=cv2.INTER_AREA)

    cv2.imwrite("mau_ghep_ht.png", img)
    print("Đã chụp ảnh chuẩn 1280x720! Hãy click chuột lên ảnh để lấy tọa độ (Nhấn phím Q để thoát):")

    cv2.imshow("Lay Toa Do (1280x720) - Nhan Q de thoat", img)
    cv2.setMouseCallback("Lay Toa Do (1280x720) - Nhan Q de thoat", click_event, {"img": img})

    while True:
        if cv2.waitKey(1) & 0xFF == ord('q'):
            break
    cv2.destroyAllWindows()

if __name__ == "__main__":
    main()