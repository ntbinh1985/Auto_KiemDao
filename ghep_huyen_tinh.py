import tkinter as tk
from tkinter import ttk, messagebox
import threading
import subprocess
import shutil
import os
import re
import time
import cv2
import numpy as np
from ppadb.client import Client as AdbClient
from rapidocr_onnxruntime import RapidOCR

# ==========================================
# 1. CẤU HÌNH TỌA ĐỘ CHUẨN (1280x720)
# ==========================================
# Lưới Túi đồ bên phải (4 hàng x 5 cột = 20 ô) -> Dùng cho Ghép HT & Cất vào rương
BAG_START_X, BAG_START_Y = 709, 145
BAG_STEP_X, BAG_STEP_Y   = 80, 78
BAG_ROWS, BAG_COLS       = 4, 5

# Lưới Thương Khố / Rương bên trái (5 hàng x 5 cột = 25 ô) -> Dùng cho Lấy đồ ra
CHEST_START_X, CHEST_START_Y = 242, 134
CHEST_STEP_X, CHEST_STEP_Y   = 80, 77
CHEST_ROWS, CHEST_COLS       = 5, 5

# Nút hành động cố định ("Đặt lên", "Cất vào", "Lấy ra" đều nằm tại đây)
BTN_ACTION_FIXED = (868, 283)
BTN_COMBINE      = (800, 616)  # Nút "Ghép" màu xanh ở bảng Ghép Huyền Tinh

# Vùng cắt Tên Nhân Vật góc trên trái
CHAR_NAME_Y1, CHAR_NAME_Y2 = 12, 38
CHAR_NAME_X1, CHAR_NAME_X2 = 85, 215

# Khoảng dừng giữa mỗi lần click (giây)
CLICK_DELAY = 0.5
# ==========================================


class MultiUtilityToolGUI:
    def __init__(self, root):
        self.root = root
        self.root.title("KDVS Auto Ghép HT & Thương Khố")
        self.root.geometry("460x560")
        self.root.resizable(True, True)

        self.topmost_var = tk.BooleanVar(value=True)
        self.auto_press_ghep_var = tk.BooleanVar(value=False)
        self.chest_mode_var = tk.StringVar(value="store")  # "store" = Cất vào, "take" = Lấy ra
        self.root.attributes("-topmost", True)

        self.client = AdbClient(host="127.0.0.1", port=5037)
        self.ocr_engine = None
        self.is_running = False
        self.stop_event = threading.Event()
        self.device_vars = {}   # {port: tk.BooleanVar}
        self.device_names = {}  # {port: "TenNhanVat"}

        # Tạo lưới 20 ô Túi đồ (bên phải)
        self.bag_coords = [
            (BAG_START_X + c * BAG_STEP_X, BAG_START_Y + r * BAG_STEP_Y)
            for r in range(BAG_ROWS) for c in range(BAG_COLS)
        ]

        # Tạo lưới 25 ô Rương Thương Khố (bên trái)
        self.chest_coords = [
            (CHEST_START_X + c * CHEST_STEP_X, CHEST_START_Y + r * CHEST_STEP_Y)
            for r in range(CHEST_ROWS) for c in range(CHEST_COLS)
        ]

        self._build_ui()
        threading.Thread(target=self._init_ocr_and_scan, daemon=True).start()
        self.root.protocol("WM_DELETE_WINDOW", self.on_close)

    def _build_ui(self):
        pad_x = 12

        # --- PHẦN CHUNG 1: CHỌN NHÂN VẬT THỰC HIỆN ---
        frame_dev = ttk.LabelFrame(self.root, text=" 1. Chọn nhân vật thực hiện (Hỗ trợ nhiều Acc) ", padding=8)
        frame_dev.pack(fill="x", padx=pad_x, pady=(8, 4))

        top_dev_bar = ttk.Frame(frame_dev)
        top_dev_bar.pack(fill="x", pady=(0, 4))
        ttk.Label(top_dev_bar, text="Danh sách nhân vật đang mở:").pack(side="left")
        ttk.Button(top_dev_bar, text="Quét lại", width=10, command=self.trigger_refresh).pack(side="right")

        self.dev_container = ttk.Frame(frame_dev)
        self.dev_container.pack(fill="x")

        # --- PHẦN CHUNG 2: NOTEBOOK CHIA 2 TÍNH NĂNG RIÊNG BIỆT ---
        self.notebook = ttk.Notebook(self.root)
        self.notebook.pack(fill="x", padx=pad_x, pady=4)

        # === TAB 1: GHÉP HUYỀN TINH ===
        tab_ht = ttk.Frame(self.notebook, padding=10)
        self.notebook.add(tab_ht, text="  💎 Ghép Huyền Tinh  ")

        row_ht_count = ttk.Frame(tab_ht)
        row_ht_count.pack(fill="x", pady=(0, 6))
        ttk.Label(row_ht_count, text="Số viên đặt lên mỗi lượt (1 - 20):").pack(side="left")
        self.spin_ht_count = ttk.Spinbox(row_ht_count, from_=1, to=20, width=7, font=("Arial", 11, "bold"))
        self.spin_ht_count.set(15)
        self.spin_ht_count.pack(side="left", padx=8)

        row_ht_loops = ttk.Frame(tab_ht)
        row_ht_loops.pack(fill="x", pady=(0, 6))
        ttk.Label(row_ht_loops, text="Số lượt lặp lại liên tiếp:").pack(side="left")
        self.spin_ht_loops = ttk.Spinbox(row_ht_loops, from_=1, to=50, width=7, font=("Arial", 11))
        self.spin_ht_loops.set(1)
        self.spin_ht_loops.pack(side="left", padx=8)

        ttk.Checkbutton(
            tab_ht,
            text=f"Tự bấm nút 'Ghép' ({BTN_COMBINE[0]},{BTN_COMBINE[1]}) sau khi đặt đủ số viên",
            variable=self.auto_press_ghep_var
        ).pack(anchor="w", pady=(2, 8))

        self.btn_start_ht = ttk.Button(tab_ht, text="▶ BẮT ĐẦU GHÉP HUYỀN TINH", command=self.toggle_start_ht)
        self.btn_start_ht.pack(fill="x", ipady=5)

        # === TAB 2: CẤT ĐỒ / LẤY ĐỒ RƯƠNG ===
        tab_chest = ttk.Frame(self.notebook, padding=10)
        self.notebook.add(tab_chest, text="  📦 Cất / Lấy Đồ Rương  ")

        row_mode = ttk.Frame(tab_chest)
        row_mode.pack(fill="x", pady=(0, 8))
        ttk.Radiobutton(
            row_mode,
            text="Cất vào rương (Quét Túi bên phải 1-20)",
            variable=self.chest_mode_var,
            value="store",
            command=self._on_chest_mode_change
        ).pack(anchor="w", pady=2)

        ttk.Radiobutton(
            row_mode,
            text="Lấy từ rương ra (Quét Rương bên trái 1-25)",
            variable=self.chest_mode_var,
            value="take",
            command=self._on_chest_mode_change
        ).pack(anchor="w", pady=2)

        row_chest_count = ttk.Frame(tab_chest)
        row_chest_count.pack(fill="x", pady=(2, 8))
        ttk.Label(row_chest_count, text="Số ô muốn thao tác (tính từ ô 1):").pack(side="left")
        self.spin_chest_count = ttk.Spinbox(row_chest_count, from_=1, to=25, width=7, font=("Arial", 11, "bold"))
        self.spin_chest_count.set(20)
        self.spin_chest_count.pack(side="left", padx=8)

        self.btn_start_chest = ttk.Button(tab_chest, text="▶ BẮT ĐẦU CẤT / LẤY ĐỒ", command=self.toggle_start_chest)
        self.btn_start_chest.pack(fill="x", ipady=5)

        # --- PHẦN CHUNG 3: NHẬT KÝ HOẠT ĐỘNG ---
        frame_log = ttk.LabelFrame(self.root, text=" Nhật ký hoạt động ", padding=6)
        frame_log.pack(fill="both", expand=True, padx=pad_x, pady=4)

        self.txt_log = tk.Text(frame_log, height=6, font=("Menlo", 10), state="disabled")
        self.txt_log.pack(fill="both", expand=True)

        bottom_bar = ttk.Frame(self.root)
        bottom_bar.pack(fill="x", padx=pad_x, pady=(0, 6))
        ttk.Checkbutton(
            bottom_bar,
            text="Luôn hiển thị trên cùng (Always on top)",
            variable=self.topmost_var,
            command=lambda: self.root.attributes("-topmost", self.topmost_var.get())
        ).pack(side="left")

    def _on_chest_mode_change(self):
        if self.chest_mode_var.get() == "store":
            self.spin_chest_count.config(to=20)
            if int(self.spin_chest_count.get()) > 20:
                self.spin_chest_count.set(20)
        else:
            self.spin_chest_count.config(to=25)
            self.spin_chest_count.set(25)

    # ==========================================
    # KẾT NỐI ADB & ĐỌC TÊN NHÂN VẬT
    # ==========================================
    def log(self, msg):
        timestamp = time.strftime("%H:%M:%S")
        self.txt_log.config(state="normal")
        self.txt_log.insert("end", f"[{timestamp}] {msg}\n")
        self.txt_log.see("end")
        self.txt_log.config(state="disabled")

    def _init_ocr_and_scan(self):
        self.root.after(0, lambda: self.log("Đang khởi tạo OCR & quét tên nhân vật..."))
        self.ocr_engine = RapidOCR()
        self._scan_devices_worker()

    def trigger_refresh(self):
        threading.Thread(target=self._scan_devices_worker, daemon=True).start()

    def _ensure_adb_connected(self):
        adb_cmd = shutil.which("adb")
        if not adb_cmd:
            possible_paths = [
                "/Applications/BlueStacks.app/Contents/MacOS/hd-adb",
                "/opt/homebrew/bin/adb",
                "/usr/local/bin/adb",
                r"C:\Program Files\Netease\MuMuPlayer\nx_main\adb.exe"
            ]
            adb_cmd = next((p for p in possible_paths if os.path.exists(p)), None)

        if not adb_cmd:
            return

        try:
            subprocess.run([adb_cmd, "start-server"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=5)
            for port in ["5555", "5565", "5575", "5585", "16384", "16416", "16448"]:
                subprocess.run([adb_cmd, "connect", f"127.0.0.1:{port}"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=2)
        except Exception:
            pass

    def _read_char_name(self, device):
        if self.ocr_engine is None or device is None:
            return None
        try:
            png_bytes = device.screencap()
            nparr = np.frombuffer(png_bytes, np.uint8)
            img = cv2.imdecode(nparr, cv2.IMREAD_COLOR)
            if img is None:
                return None

            h, w = img.shape[:2]
            if w != 1280 or h != 720:
                img = cv2.resize(img, (1280, 720), interpolation=cv2.INTER_AREA)

            roi_name = img[CHAR_NAME_Y1:CHAR_NAME_Y2, CHAR_NAME_X1:CHAR_NAME_X2]
            resized = cv2.resize(roi_name, None, fx=2.5, fy=2.5, interpolation=cv2.INTER_CUBIC)
            result, _ = self.ocr_engine(resized)
            if result:
                name = "".join([line[1] for line in result]).strip()
                clean_name = re.sub(r'[^a-zA-Z0-9À-ỹ]', '', name)
                if len(clean_name) >= 2:
                    return clean_name
        except Exception:
            pass
        return None

    def _scan_devices_worker(self):
        self._ensure_adb_connected()
        try:
            raw_devices = self.client.devices()
            all_serials = [d.serial for d in raw_devices]
            tcp_serials = [s for s in all_serials if s.startswith("127.0.0.1:")]
            clean_serials = tcp_serials if tcp_serials else all_serials

            found_items = []
            for serial in clean_serials:
                port_num = serial.split(":")[-1]
                dev = self.client.device(serial)
                char_name = self._read_char_name(dev)
                display_name = char_name if char_name else f"Giả lập {port_num}"
                found_items.append((serial, port_num, display_name))

            self.root.after(0, lambda: self._render_device_list(found_items))
        except Exception as e:
            self.root.after(0, lambda err=str(e): self.log(f"Lỗi quét ADB: {err}"))

    def _render_device_list(self, found_items):
        for widget in self.dev_container.winfo_children():
            widget.destroy()

        old_states = {p: var.get() for p, var in self.device_vars.items()}
        self.device_vars.clear()
        self.device_names.clear()

        if not found_items:
            ttk.Label(self.dev_container, text="Không tìm thấy giả lập nào. Hãy mở giả lập rồi bấm Quét lại.", foreground="red").pack(anchor="w")
            return

        labels_log = []
        for serial, port_num, display_name in found_items:
            # Mặc định không tích chọn sẵn (False) khi mở tool
            var = tk.BooleanVar(value=old_states.get(serial, False))
            self.device_vars[serial] = var
            self.device_names[serial] = display_name

            label_text = f"{display_name} [{port_num}]"
            labels_log.append(label_text)
            ttk.Checkbutton(self.dev_container, text=label_text, variable=var).pack(anchor="w", pady=1)

        self.log(f"Tìm thấy {len(found_items)} Acc: {', '.join(labels_log)}")

    # ==========================================
    # THAO TÁC CHUNG & LUỒNG XỬ LÝ TỪNG TAB
    # ==========================================
    def _smart_tap(self, dev, pt, delay=CLICK_DELAY):
        dev.shell(f"input swipe {pt[0]} {pt[1]} {pt[0]} {pt[1]} 100")
        time.sleep(delay)

    def _set_running_ui(self, running):
        self.is_running = running
        if running:
            self.btn_start_ht.config(text="⏹ DỪNG KHẨN CẤP")
            self.btn_start_chest.config(text="⏹ DỪNG KHẨN CẤP")
        else:
            self.btn_start_ht.config(text="▶ BẮT ĐẦU GHÉP HUYỀN TINH")
            self.btn_start_chest.config(text="▶ BẮT ĐẦU CẤT / LẤY ĐỒ")

    def _stop_all(self):
        self.stop_event.set()
        self._set_running_ui(False)
        self.log("Đã gửi lệnh dừng thao tác.")

    # --- TAB 1: GHÉP HUYỀN TINH ---
    def toggle_start_ht(self):
        if self.is_running:
            self._stop_all()
            return

        selected_ports = [p for p, var in self.device_vars.items() if var.get()]
        if not selected_ports:
            messagebox.showwarning("Chưa chọn Acc", "Vui lòng tích chọn ít nhất 1 nhân vật!")
            return

        try:
            items_per_round = int(self.spin_ht_count.get())
            total_rounds = int(self.spin_ht_loops.get())
        except ValueError:
            messagebox.showwarning("Sai số liệu", "Số viên và số lượt phải là số nguyên!")
            return

        self.stop_event.clear()
        self._set_running_ui(True)
        self.log(f"[Ghép HT] Chạy trên {len(selected_ports)} Acc: {items_per_round} viên/lượt x {total_rounds} lượt.")

        for port in selected_ports:
            threading.Thread(
                target=self._worker_combine_ht,
                args=(port, items_per_round, total_rounds),
                daemon=True
            ).start()

    def _worker_combine_ht(self, port, items_per_round, total_rounds):
        acc_name = self.device_names.get(port, port.split(":")[-1])
        dev = self.client.device(port)
        if not dev:
            self.root.after(0, lambda: self.log(f"[{acc_name}] Mất kết nối ADB!"))
            return

        do_ghep = self.auto_press_ghep_var.get()

        for r in range(total_rounds):
            if self.stop_event.is_set():
                break

            self.root.after(0, lambda cr=r+1: self.log(f"[{acc_name}] Đặt HT lượt {cr}/{total_rounds} ({items_per_round} viên)..."))

            for i in range(items_per_round):
                if self.stop_event.is_set():
                    break
                target_slot = self.bag_coords[i % len(self.bag_coords)]
                self._smart_tap(dev, target_slot, delay=CLICK_DELAY)
                self._smart_tap(dev, BTN_ACTION_FIXED, delay=CLICK_DELAY)

            if self.stop_event.is_set():
                break

            if do_ghep:
                time.sleep(0.3)
                self._smart_tap(dev, BTN_COMBINE, delay=0.8)
                self.root.after(0, lambda: self.log(f"[{acc_name}] Đã bấm nút Ghép!"))

        self.root.after(0, self._on_worker_finished, acc_name)

    # --- TAB 2: CẤT ĐỒ / LẤY ĐỒ RƯƠNG ---
    def toggle_start_chest(self):
        if self.is_running:
            self._stop_all()
            return

        selected_ports = [p for p, var in self.device_vars.items() if var.get()]
        if not selected_ports:
            messagebox.showwarning("Chưa chọn Acc", "Vui lòng tích chọn ít nhất 1 nhân vật!")
            return

        try:
            slot_count = int(self.spin_chest_count.get())
        except ValueError:
            messagebox.showwarning("Sai số liệu", "Số ô thao tác phải là số nguyên!")
            return

        mode = self.chest_mode_var.get()
        mode_label = "Cất vào rương" if mode == "store" else "Lấy từ rương ra"

        self.stop_event.clear()
        self._set_running_ui(True)
        self.log(f"[{mode_label}] Chạy trên {len(selected_ports)} Acc ({slot_count} ô)...")

        for port in selected_ports:
            threading.Thread(
                target=self._worker_chest_transfer,
                args=(port, mode, slot_count),
                daemon=True
            ).start()

    def _worker_chest_transfer(self, port, mode, slot_count):
        acc_name = self.device_names.get(port, port.split(":")[-1])
        dev = self.client.device(port)
        if not dev:
            self.root.after(0, lambda: self.log(f"[{acc_name}] Mất kết nối ADB!"))
            return

        grid = self.bag_coords if mode == "store" else self.chest_coords
        action_text = "Cất vào" if mode == "store" else "Lấy ra"

        for i in range(slot_count):
            if self.stop_event.is_set():
                break
            target_slot = grid[i % len(grid)]
            self._smart_tap(dev, target_slot, delay=CLICK_DELAY)
            self._smart_tap(dev, BTN_ACTION_FIXED, delay=CLICK_DELAY)

        self.root.after(0, self._on_worker_finished, f"{acc_name} ({action_text} xong)")

    def _on_worker_finished(self, label):
        if self.is_running:
            self._set_running_ui(False)
            self.log(f"[{label}] Hoàn tất!")

    def on_close(self):
        self.stop_event.set()
        self.root.destroy()


if __name__ == "__main__":
    root = tk.Tk()
    app = MultiUtilityToolGUI(root)
    root.mainloop()