import tkinter as tk
from tkinter import ttk, messagebox
import threading
import subprocess
import shutil
import unicodedata
import json
import os
import time
import math
import re
import cv2
import numpy as np
from ppadb.client import Client as AdbClient
from rapidocr_onnxruntime import RapidOCR

# ==========================================
# 1. CẤU HÌNH TỌA ĐỘ CHUẨN (1280x720)
# ==========================================
# Vùng cắt tọa độ (X,Y) góc trên phải
COORD_Y1, COORD_Y2 = 170, 208
COORD_X1, COORD_X2 = 1190, 1280

# Vùng cắt Tên Map ngay trên góc mini-map ("Tieu Dao Coc", "Tong Kim"...)
MAP_Y1, MAP_Y2 = 2, 26
MAP_X1, MAP_X2 = 1150, 1278

# Vùng cắt Tên Nhân Vật góc trên trái
CHAR_NAME_Y1, CHAR_NAME_Y2 = 12, 38
CHAR_NAME_X1, CHAR_NAME_X2 = 85, 215

# Tọa độ 5 nút thao tác bản đồ
BTN_OPEN_MINIMAP = (1190, 95)   # Điểm bấm vào giữa Mini-map
INPUT_COORD_X    = (404, 616)   # Ô nhập tọa độ X
INPUT_COORD_Y    = (551, 613)   # Ô nhập tọa độ Y
BTN_GO_MOVE      = (693, 612)   # Nút xác nhận "DỊCH" / "Đi tới"
BTN_CLOSE_MAP    = (1078, 125)  # Nút X đóng bảng bản đồ

# Tọa độ nút Auto đánh quái
BTN_AUTO_ATTACK  = (702, 559)

# Cấu hình cần điều khiển ảo (Joystick) cho các map khóa Mini-map
JOYSTICK_CENTER  = (180, 560)   # Tâm vùng điều khiển góc dưới trái (1280x720)
JOYSTICK_RADIUS  = 85           # Bán kính vuốt cần điều khiển

# Danh sách từ khóa tên Map (không dấu, chữ thường) cho phép tự động kéo theo.
# Để trống [] nếu muốn kéo theo ở TẤT CẢ mọi map.
ALLOWED_MAPS     = []           # VD: ["tong kim", "gia du", "bi canh", "bach ho"]

MOVE_THRESHOLD   = 6            # Ngưỡng khoảng cách để đội hình tự chạy theo
PRESET_FILE      = "presets.json"
# ==========================================


class MultiAccountNavigatorGUI:
    def __init__(self, root):
        self.root = root
        self.root.title("KDVS Multi-Acc Navigator")
        self.root.geometry("530x680")
        self.root.resizable(True, True)

        self.topmost_var = tk.BooleanVar(value=True)
        self.close_map_var = tk.BooleanVar(value=True)
        self.use_joystick_var = tk.BooleanVar(value=False)
        self.root.attributes("-topmost", True)

        self.client = AdbClient(host="127.0.0.1", port=5037)
        self.ocr_engine = None
        self.is_following = False
        self.stop_follow_event = threading.Event()
        self.state_lock = threading.Lock()

        self.device_list = []
        self.follower_vars = {}
        self.adb_locks = {}
        self.target_state = {"x": None, "y": None}
        self.presets = self._load_presets()

        self._build_ui()
        threading.Thread(target=self._init_ocr_and_scan, daemon=True).start()

        self.root.protocol("WM_DELETE_WINDOW", self.on_close)

    def _load_presets(self):
        if os.path.exists(PRESET_FILE):
            try:
                with open(PRESET_FILE, "r", encoding="utf-8") as f:
                    data = json.load(f)
                    if isinstance(data, list) and len(data) == 3:
                        return data
            except Exception:
                pass
        return ["250,180", "350,220", "450,300"]

    def _save_presets_to_disk(self):
        try:
            with open(PRESET_FILE, "w", encoding="utf-8") as f:
                json.dump(self.presets, f)
        except Exception:
            pass

    def _build_ui(self):
        pad_x = 12

        # --- PHẦN 1: CHỌN ACC DẪN ĐƯỜNG ---
        frame_leader = ttk.LabelFrame(self.root, text=" 1. Cửa sổ Dẫn Đường (Acc A) ", padding=8)
        frame_leader.pack(fill="x", padx=pad_x, pady=(8, 4))

        self.combo_leader = ttk.Combobox(frame_leader, width=36, state="readonly")
        self.combo_leader.pack(side="left", padx=(0, 6), fill="x", expand=True)
        self.combo_leader.bind("<<ComboboxSelected>>", lambda e: self._render_device_rows())

        btn_refresh = ttk.Button(frame_leader, text="Quét lại", width=10, command=self.refresh_devices)
        btn_refresh.pack(side="right")

        # --- PHẦN 2: BẢNG ĐIỀU KHIỂN RIÊNG TỪNG CỬA SỔ ---
        frame_devices = ttk.LabelFrame(self.root, text=" 2. Điều khiển từng cửa sổ (Tích chọn để chạy nhóm) ", padding=8)
        frame_devices.pack(fill="x", padx=pad_x, pady=4)

        self.device_rows_container = ttk.Frame(frame_devices)
        self.device_rows_container.pack(fill="x")

        # --- PHẦN 3: BẬT/TẮT TỰ ĐỘNG KÉO ĐỘI HÌNH ---
        frame_auto = ttk.LabelFrame(self.root, text=" 3. Tự động kéo nhóm đã tích chọn theo Acc Dẫn Đường ", padding=8)
        frame_auto.pack(fill="x", padx=pad_x, pady=4)

        self.lbl_leader_pos = ttk.Label(frame_auto, text="Vị trí Dẫn đường: Đang chờ...", font=("Arial", 11, "bold"), foreground="#0052cc")
        self.lbl_leader_pos.pack(anchor="w", pady=(0, 4))

        chk_joystick = ttk.Checkbutton(
            frame_auto,
            text="Dùng Joystick (Map khóa Mini-map — không mở bản đồ)",
            variable=self.use_joystick_var
        )
        chk_joystick.pack(anchor="w", pady=(0, 6))

        self.btn_toggle_follow = ttk.Button(frame_auto, text="▶ BẬT KÉO ĐỘI HÌNH TỰ ĐỘNG", command=self.toggle_follow)
        self.btn_toggle_follow.pack(fill="x", ipady=4)

        # --- PHẦN 4: NHẬP TỌA ĐỘ & THAO TÁC NHÓM ---
        frame_manual = ttk.LabelFrame(self.root, text=" 4. Nhập tọa độ (Để trống = Theo Acc A) ", padding=8)
        frame_manual.pack(fill="x", padx=pad_x, pady=4)

        row_input = ttk.Frame(frame_manual)
        row_input.pack(fill="x", pady=(0, 6))

        ttk.Label(row_input, text="Tọa độ:").pack(side="left")
        self.entry_coord = ttk.Entry(row_input, width=12)
        self.entry_coord.pack(side="left", padx=6)
        self.entry_coord.bind("<Return>", lambda e: self.on_group_go())

        btn_group_go = ttk.Button(row_input, text="Chạy cả nhóm", width=13, command=self.on_group_go)
        btn_group_go.pack(side="left", padx=(0, 4))

        btn_group_atk = ttk.Button(row_input, text="⚔ Đánh cả nhóm", width=14, command=self.on_group_attack)
        btn_group_atk.pack(side="left")

        row_preset = ttk.Frame(frame_manual)
        row_preset.pack(fill="x", pady=(0, 6))
        ttk.Label(row_preset, text="Nhớ nhanh:").pack(side="left", padx=(0, 4))

        self.preset_buttons = []
        for idx, val in enumerate(self.presets):
            btn = ttk.Button(row_preset, text=val, width=9, command=lambda i=idx: self.use_preset(i))
            btn.pack(side="left", padx=2)
            self.preset_buttons.append(btn)

        btn_save_preset = ttk.Button(row_preset, text="Lưu", width=6, command=self.save_current_to_preset)
        btn_save_preset.pack(side="right")

        chk_close_map = ttk.Checkbutton(
            frame_manual,
            text="Bấm nút X đóng bảng bản đồ sau khi chọn tọa độ",
            variable=self.close_map_var
        )
        chk_close_map.pack(anchor="w")

        # --- PHẦN 5: NHẬT KÝ HOẠT ĐỘNG ---
        frame_log = ttk.LabelFrame(self.root, text=" Nhật ký hoạt động ", padding=6)
        frame_log.pack(fill="both", expand=True, padx=pad_x, pady=4)

        self.txt_log = tk.Text(frame_log, height=6, font=("Menlo", 10), state="disabled")
        self.txt_log.pack(fill="both", expand=True)

        bottom_bar = ttk.Frame(self.root)
        bottom_bar.pack(fill="x", padx=pad_x, pady=(0, 6))
        chk_top = ttk.Checkbutton(
            bottom_bar,
            text="Luôn hiển thị trên cùng (Always on top)",
            variable=self.topmost_var,
            command=lambda: self.root.attributes("-topmost", self.topmost_var.get())
        )
        chk_top.pack(side="left")

    # ==========================================
    # TỰ ĐỘNG KHỞI ĐỘNG ADB & QUẢN LÝ THIẾT BỊ
    # ==========================================
    def log(self, msg):
        timestamp = time.strftime("%H:%M:%S")
        self.txt_log.config(state="normal")
        self.txt_log.insert("end", f"[{timestamp}] {msg}\n")
        self.txt_log.see("end")
        self.txt_log.config(state="disabled")

    def _init_ocr_and_scan(self):
        self.root.after(0, lambda: self.log("Đang khởi tạo OCR & kết nối ADB..."))
        self.ocr_engine = RapidOCR()
        self.root.after(0, self.refresh_devices)

    def _ensure_adb_running_and_connect(self):
        """Tự tìm adb trên máy (macOS/Windows), bật server 5037 và connect sẵn các cổng"""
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

    def _normalize_text(self, text):
        text = unicodedata.normalize('NFD', text)
        text = ''.join(c for c in text if unicodedata.category(c) != 'Mn')
        return text.lower().replace('đ', 'd').strip()

    def _is_map_allowed(self, img):
        if not ALLOWED_MAPS:
            return True
        roi_map = img[MAP_Y1:MAP_Y2, MAP_X1:MAP_X2]
        resized = cv2.resize(roi_map, None, fx=2.5, fy=2.5, interpolation=cv2.INTER_CUBIC)
        result, _ = self.ocr_engine(resized)
        if not result:
            return False
        raw_map = self._normalize_text(" ".join([line[1] for line in result]))
        return any(m in raw_map for m in ALLOWED_MAPS)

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

    def refresh_devices(self):
        self._ensure_adb_running_and_connect()
        try:
            raw_devices = self.client.devices()
            all_serials = [d.serial for d in raw_devices]
            tcp_serials = [s for s in all_serials if s.startswith("127.0.0.1:")]
            clean_serials = tcp_serials if tcp_serials else all_serials

            self.device_list = []
            for serial in clean_serials:
                port_num = serial.split(":")[-1]
                dev = self.client.device(serial)
                char_name = self._read_char_name(dev)

                display_title = char_name if char_name else f"Giả lập {port_num}"
                label = f"{display_title} [{port_num}]"

                self.device_list.append({"port": serial, "label": label, "short": display_title})
                if serial not in self.adb_locks:
                    self.adb_locks[serial] = threading.Lock()

            labels = [d["label"] for d in self.device_list]
            self.combo_leader["values"] = labels

            if labels:
                if self.combo_leader.get() not in labels:
                    self.combo_leader.current(0)
                self.log(f"Tìm thấy {len(labels)} cửa sổ: {', '.join(labels)}")
            else:
                self.combo_leader.set("")
                self.log("Không tìm thấy giả lập nào đang kết nối ADB.")

            self._render_device_rows()
        except Exception as e:
            self.log(f"Lỗi quét thiết bị: {e}")

    def _get_selected_leader_port(self):
        selected_label = self.combo_leader.get()
        for d in self.device_list:
            if d["label"] == selected_label:
                return d["port"]
        return None

    def _get_short_name(self, port):
        for d in self.device_list:
            if d["port"] == port:
                return d["short"]
        return port.split(":")[-1]

    def _render_device_rows(self):
        for widget in self.device_rows_container.winfo_children():
            widget.destroy()

        leader_port = self._get_selected_leader_port()
        old_states = {p: var.get() for p, var in self.follower_vars.items()}
        self.follower_vars.clear()

        if not self.device_list:
            ttk.Label(self.device_rows_container, text="Mở giả lập và bấm 'Quét lại'...", foreground="gray").pack(anchor="w")
            return

        for d in self.device_list:
            port = d["port"]
            row = ttk.Frame(self.device_rows_container)
            row.pack(fill="x", pady=2)

            is_leader = (port == leader_port) and (len(self.device_list) > 1)
            default_val = False if is_leader else old_states.get(port, True)

            var = tk.BooleanVar(value=default_val)
            self.follower_vars[port] = var

            chk = ttk.Checkbutton(row, text=d["label"], variable=var)
            chk.pack(side="left")

            btn_atk = ttk.Button(
                row,
                text="⚔ Đánh",
                width=8,
                command=lambda p=port: self.on_single_attack(p)
            )
            btn_atk.pack(side="right", padx=(4, 0))

            btn_go = ttk.Button(
                row,
                text="Chạy tới",
                width=9,
                command=lambda p=port: self.on_single_go(p)
            )
            btn_go.pack(side="right")

    def _get_checked_ports(self):
        return [port for port, var in self.follower_vars.items() if var.get()]

    def _resolve_target_coords(self):
        raw = self.entry_coord.get().strip()
        if raw:
            match = re.search(r'(\d+)\s*[,.\s:-]+\s*(\d+)', raw)
            if not match:
                self.log("Tọa độ nhập sai định dạng (VD đúng: 364,178)")
                return None, None
            return int(match.group(1)), int(match.group(2))

        leader_port = self._get_selected_leader_port()
        if not leader_port:
            self.log("Chưa chọn cửa sổ Dẫn đường!")
            return None, None

        dev_leader = self.client.device(leader_port)
        x, y = self._read_coords_from_device(dev_leader)
        if x is not None and y is not None:
            return x, y

        self.log("Không đọc được tọa độ Acc Dẫn Đường! Hãy nhập tay vào ô (X,Y).")
        return None, None

    # ==========================================
    # XỬ LÝ ĐIỀU KHIỂN RIÊNG LẺ & THEO NHÓM
    # ==========================================
    def _dispatch_move_for_port(self, port, x, y):
        if self.use_joystick_var.get():
            self._move_by_joystick(port, x, y)
        else:
            self._execute_move(port, x, y)

    def on_single_go(self, port):
        def task():
            x, y = self._resolve_target_coords()
            if x is not None:
                self._dispatch_move_for_port(port, x, y)
        threading.Thread(target=task, daemon=True).start()

    def on_single_attack(self, port):
        threading.Thread(target=self._execute_attack, args=(port,), daemon=True).start()

    def on_group_go(self):
        ports = self._get_checked_ports()
        if not ports:
            messagebox.showwarning("Chưa chọn Acc", "Hãy tích chọn ít nhất 1 cửa sổ ở mục 2!")
            return

        def task():
            x, y = self._resolve_target_coords()
            if x is not None:
                self.root.after(0, lambda: self.log(f"Lệnh chạy cả nhóm ({len(ports)} Acc) tới ({x},{y})..."))
                for port in ports:
                    threading.Thread(target=self._dispatch_move_for_port, args=(port, x, y), daemon=True).start()
        threading.Thread(target=task, daemon=True).start()

    def on_group_attack(self):
        ports = self._get_checked_ports()
        if not ports:
            messagebox.showwarning("Chưa chọn Acc", "Hãy tích chọn ít nhất 1 cửa sổ ở mục 2!")
            return
        for port in ports:
            threading.Thread(target=self._execute_attack, args=(port,), daemon=True).start()

    def use_preset(self, idx):
        coord_str = self.presets[idx]
        self.entry_coord.delete(0, "end")
        self.entry_coord.insert(0, coord_str)
        self.on_group_go()

    def save_current_to_preset(self):
        raw = self.entry_coord.get().strip()
        match = re.search(r'(\d+)\s*[,.\s:-]+\s*(\d+)', raw)
        if not match:
            self.log("Gõ tọa độ hợp lệ vào ô 'Tọa độ' trước khi bấm Lưu!")
            return
        formatted = f"{match.group(1)},{match.group(2)}"
        self.presets = [formatted] + self.presets[:2]
        for i, val in enumerate(self.presets):
            self.preset_buttons[i].config(text=val)
        self._save_presets_to_disk()
        self.log(f"Đã lưu '{formatted}' vào nút nhớ nhanh số 1.")

    def toggle_follow(self):
        if not self.is_following:
            leader_port = self._get_selected_leader_port()
            follower_ports = [p for p in self._get_checked_ports() if p != leader_port]

            if not leader_port:
                messagebox.showwarning("Thiếu thiết bị", "Chưa chọn cửa sổ Dẫn đường!")
                return
            if not follower_ports:
                messagebox.showwarning("Thiếu Acc chạy theo", "Hãy tích chọn ít nhất 1 cửa sổ khác (không trùng Acc Dẫn đường) ở mục 2!")
                return

            self.is_following = True
            self.stop_follow_event.clear()
            self.btn_toggle_follow.config(text="⏹ DỪNG KÉO ĐỘI HÌNH")
            mode_str = "Joystick" if self.use_joystick_var.get() else "Mini-map"
            self.log(f"Bật kéo {len(follower_ports)} Acc theo [{self._get_short_name(leader_port)}] ({mode_str})")

            threading.Thread(target=self._loop_tracker_leader, args=(leader_port,), daemon=True).start()
            threading.Thread(target=self._loop_dispatcher_followers, daemon=True).start()
        else:
            self.is_following = False
            self.stop_follow_event.set()
            self.btn_toggle_follow.config(text="▶ BẬT KÉO ĐỘI HÌNH TỰ ĐỘNG")
            self.lbl_leader_pos.config(text="Vị trí Dẫn đường: Đã tạm dừng")
            self.log("Đã dừng chế độ kéo đội hình.")

    # ==========================================
    # THAO TÁC ADB: ĐÁNH QUÁI, MINI-MAP & JOYSTICK
    # ==========================================
    def _execute_attack(self, port):
        name = self._get_short_name(port)
        dev = self.client.device(port)
        if dev:
            dev.shell(f"input swipe {BTN_AUTO_ATTACK[0]} {BTN_AUTO_ATTACK[1]} {BTN_AUTO_ATTACK[0]} {BTN_AUTO_ATTACK[1]} 120")
            self.root.after(0, lambda: self.log(f"[{name}] Đã bấm nút Auto đánh (702,559)"))

    def _move_by_joystick(self, port, target_x, target_y):
        lock = self.adb_locks.get(port)
        if not lock:
            return

        name = self._get_short_name(port)
        with lock:
            try:
                dev = self.client.device(port)
                if not dev:
                    return

                bx, by = self._read_coords_from_device(dev)
                if bx is None or by is None:
                    self.root.after(0, lambda: self.log(f"[{name}] Không đọc được tọa độ hiện tại để vuốt Joystick."))
                    return

                dx = target_x - bx
                dy = target_y - by
                dist = math.hypot(dx, dy)

                if dist <= 4:
                    return

                angle = math.atan2(-dy, dx)
                end_x = int(JOYSTICK_CENTER[0] + JOYSTICK_RADIUS * math.cos(angle))
                end_y = int(JOYSTICK_CENTER[1] + JOYSTICK_RADIUS * math.sin(angle))

                duration_ms = int(min(1500, max(450, dist * 45)))
                self.root.after(0, lambda: self.log(f"[{name}] Joystick ({bx},{by}) -> ({target_x},{target_y}) [{duration_ms}ms]"))
                dev.shell(f"input swipe {JOYSTICK_CENTER[0]} {JOYSTICK_CENTER[1]} {end_x} {end_y} {duration_ms}")

            except Exception as e:
                self.root.after(0, lambda: self.log(f"[{name}] Lỗi Joystick: {e}"))

    def _execute_move(self, port, x, y):
        lock = self.adb_locks.get(port)
        if not lock:
            return

        name = self._get_short_name(port)
        with lock:
            try:
                dev = self.client.device(port)
                if not dev:
                    self.root.after(0, lambda: self.log(f"[{name}] Mất kết nối ADB"))
                    return

                self.root.after(0, lambda: self.log(f"[{name}] Chạy tới ({x}, {y})..."))

                def smart_tap(pt, hold_ms=120, delay=0.5):
                    dev.shell(f"input swipe {pt[0]} {pt[1]} {pt[0]} {pt[1]} {hold_ms}")
                    time.sleep(delay)

                def input_num(pt, num):
                    smart_tap(pt, hold_ms=100, delay=0.6)
                    dev.shell("input keyevent 67 67 67 67 67")
                    time.sleep(0.25)
                    dev.shell(f"input text {num}")
                    time.sleep(0.45)
                    smart_tap((640, 125), hold_ms=80, delay=0.4)

                smart_tap(BTN_OPEN_MINIMAP, hold_ms=120, delay=1.0)
                input_num(INPUT_COORD_X, x)
                input_num(INPUT_COORD_Y, y)
                smart_tap(BTN_GO_MOVE, hold_ms=150, delay=0.6)

                if self.close_map_var.get():
                    smart_tap(BTN_CLOSE_MAP, hold_ms=100, delay=0.3)

            except Exception as e:
                self.root.after(0, lambda: self.log(f"[{name}] Lỗi: {e}"))

    def _extract_coords_from_image(self, img):
        roi_coord = img[COORD_Y1:COORD_Y2, COORD_X1:COORD_X2]
        resized = cv2.resize(roi_coord, None, fx=3.0, fy=3.0, interpolation=cv2.INTER_CUBIC)
        result, _ = self.ocr_engine(resized)
        if not result:
            gray = cv2.cvtColor(resized, cv2.COLOR_BGR2GRAY)
            _, thresh = cv2.threshold(gray, 160, 255, cv2.THRESH_BINARY)
            result, _ = self.ocr_engine(thresh)
            if not result:
                return None, None

        raw_coord = " ".join([line[1] for line in result]).strip()
        match = re.search(r'(\d+)\s*[,.\s:-]+\s*(\d+)', raw_coord)
        if match:
            return int(match.group(1)), int(match.group(2))
        return None, None

    def _read_coords_from_device(self, device):
        if self.ocr_engine is None or device is None:
            return None, None
        png_bytes = device.screencap()
        nparr = np.frombuffer(png_bytes, np.uint8)
        img = cv2.imdecode(nparr, cv2.IMREAD_COLOR)
        if img is None:
            return None, None

        h, w = img.shape[:2]
        if w != 1280 or h != 720:
            img = cv2.resize(img, (1280, 720), interpolation=cv2.INTER_AREA)

        return self._extract_coords_from_image(img)

    def _loop_tracker_leader(self, leader_port):
        while not self.stop_follow_event.is_set() and self.is_following:
            try:
                dev_leader = self.client.device(leader_port)
                if not dev_leader:
                    self.root.after(0, lambda: self.lbl_leader_pos.config(text="Vị trí Dẫn đường: Mất kết nối ADB!"))
                    time.sleep(2.0)
                    continue

                png_bytes = dev_leader.screencap()
                nparr = np.frombuffer(png_bytes, np.uint8)
                img = cv2.imdecode(nparr, cv2.IMREAD_COLOR)
                if img is None:
                    time.sleep(1.5)
                    continue

                h, w = img.shape[:2]
                if w != 1280 or h != 720:
                    img = cv2.resize(img, (1280, 720), interpolation=cv2.INTER_AREA)

                if not self._is_map_allowed(img):
                    with self.state_lock:
                        self.target_state["x"] = None
                        self.target_state["y"] = None
                    self.root.after(0, lambda: self.lbl_leader_pos.config(text="Vị trí Dẫn đường: Ngoài map theo dõi (Tạm nghỉ)"))
                    time.sleep(2.5)
                    continue

                x, y = self._extract_coords_from_image(img)
                if x is not None and y is not None:
                    with self.state_lock:
                        self.target_state["x"] = x
                        self.target_state["y"] = y
                    self.root.after(0, lambda cx=x, cy=y: self.lbl_leader_pos.config(text=f"Vị trí Dẫn đường: {cx}, {cy}"))
                else:
                    self.root.after(0, lambda: self.lbl_leader_pos.config(text="Vị trí Dẫn đường: Đang quét lại số..."))

                time.sleep(1.5)
            except Exception as e:
                self.root.after(0, lambda err=str(e): self.log(f"Lỗi theo dõi: {err}"))
                time.sleep(2.0)

    def _loop_dispatcher_followers(self):
        last_x, last_y = None, None
        while not self.stop_follow_event.is_set() and self.is_following:
            with self.state_lock:
                tx = self.target_state["x"]
                ty = self.target_state["y"]

            if tx is None or ty is None:
                time.sleep(0.5)
                continue

            is_joystick = self.use_joystick_var.get()
            dist = 999 if (last_x is None or last_y is None) else math.hypot(tx - last_x, ty - last_y)

            if is_joystick or dist > MOVE_THRESHOLD:
                leader_port = self._get_selected_leader_port()
                targets = [p for p in self._get_checked_ports() if p != leader_port]

                for port in targets:
                    threading.Thread(target=self._dispatch_move_for_port, args=(port, tx, ty), daemon=True).start()

                last_x, last_y = tx, ty
                time.sleep(1.8 if is_joystick else 3.5)
            else:
                time.sleep(1.0)

    def on_close(self):
        self.stop_follow_event.set()
        self.root.destroy()


if __name__ == "__main__":
    root = tk.Tk()
    app = MultiAccountNavigatorGUI(root)
    root.mainloop()
