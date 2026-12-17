from ppadb.client import Client as AdbClient

PORT_DEVICE = "127.0.0.1:16416"

def capture_sample():
    client = AdbClient(host="127.0.0.1", port=5037)
    device = client.device(PORT_DEVICE)

    if device is None:
        print(f"Không tìm thấy thiết bị {PORT_DEVICE}!")
        return

    png_bytes = device.screencap()
    with open("sample_1280x720.png", "wb") as f:
        f.write(png_bytes)
        
    print("Đã lưu xong file 'sample_1280x720.png'!")

if __name__ == "__main__":
    capture_sample()