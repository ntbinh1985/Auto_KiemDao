import tkinter as tk
from tkinter import ttk, messagebox
import threading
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
# 1. CẤU HÌNH TỌA ĐỘ CHUẨN CỦA BẠN (1280x720)
# ==========================================
COORD_Y1, COORD_Y2 = 175, 202
COORD_X1, COORD_X2 = 1205, 1278

CHAR_NAME_Y1, CHAR_NAME_Y2 = 12, 38
CHAR_NAME_X1, CHAR_NAME_X2 = 85, 215

# Tọa độ 5 nút thao tác bản đồ
BTN_OPEN_MINIMAP = (1190, 95)   # Điểm bấm vào giữa Mini-map
INPUT_COORD_X    = (404, 616)   # Ô nhập tọa độ X
INPUT_COORD_Y    = (551, 613)   # Ô nhập tọa độ Y
BTN_GO_MOVE      = (693, 612)   # Nút xác nhận "Đi tới"
BTN_CLOSE_MAP    = (1078, 125)  # Nút X đóng bảng bản đồ

# Tọa độ nút Auto đánh quái
BTN_AUTO_ATTACK  = (702, 559)

MOVE_THRESHOLD   = 10           # Ngưỡng khoảng cách để đội hình tự chạy theo
PRESET_FILE      = "presets.json"
# ==========================================


class MultiAccountNavigatorGUI:
    def __init__(self, root):
        self.root = root
        self.root.title("KDVS Multi-Acc Navigator")
        self.root.geometry("450x620")
        self.root.resizable(False, False)

        self.topmost_var = tk.BooleanVar(value=True)
        self.close_map_var = tk.BooleanVar(value=True)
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

        self.combo_leader = ttk.Combobox(frame_leader, width=34, state="readonly")
        self.combo_leader.pack(side="left", padx=(0, 6), fill="x", expand=True)
        self.combo_leader.bind("<<ComboboxSelected>>", lambda e: self._render_device_rows())

        btn_refresh = ttk.Button(frame_leader, text="Quét lại", width=9, command=self.refresh_devices)
        btn_refresh.pack(side="right")

        # --- PHẦN 2: BẢNG ĐIỀU KHIỂN RIÊNG TỪNG CỬA SỔ ---
        frame_devices = ttk.LabelFrame(self.root, text=" 2. Điều khiển từng cửa sổ (Tích chọn để chạy nhóm) ", padding=8)
        frame_devices.pack(fill="x", padx=pad_x, pady=4)

        self.device_rows_container = ttk.Frame(frame_devices)
        self.device_rows_container.pack(fill="x")

        # --- PHẦN 3: BẬT/TẮT TỰ ĐỘNG KÉO ĐỘI HÌNH ---
        frame_auto = ttk.LabelFrame(self.root, text=" 3. Tự động kéo nhóm đã tích chọn theo Acc Dẫn Đường ", padding=8)
        frame_auto.pack(fill="x", padx=pad_x, pady=4)

        self.lbl_leader_pos = ttk.Label(frame_auto, text="Vị trí Dẫn đường: Đang chờ...", font=("Segoe UI", 9, "bold"), foreground="#0052cc")
        self.lbl_leader_pos.pack(anchor="w", pady=(0, 6))

        self.btn_toggle_follow = ttk.Button(frame_auto, text="▶ BẬT KÉO ĐỘI HÌNH TỰ ĐỘNG", command=self.toggle_follow)
        self.btn_toggle_follow.pack(fill="x", ipady=4)

        # --- PHẦN 4: NHẬP TỌA ĐỘ & THAO TÁC NHÓM ---
        frame_manual = ttk.LabelFrame(self.root, text=" 4. Nhập tọa độ & Thao tác đồng loạt ", padding=8)
        frame_manual.pack(fill="x", padx=pad_x, pady=4)

        row_input = ttk.Frame(frame_manual)
        row_input.pack(fill="x", pady=(0, 6))

        ttk.Label(row_input, text="Tọa độ (X,Y):").pack(side="left")
        self.entry_coord = ttk.Entry(row_input, width=13, font=("Segoe UI", 10))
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

        btn_save_preset = ttk.Button(row_preset, text="Lưu", width=5, command=self.save_current_to_preset)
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

        self.txt_log = tk.Text(frame_log, height=6, font=("Consolas", 8), state="disabled", bg="#f4f4f4")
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
    # QUẢN LÝ THIẾT BỊ & DỰNG HÀNG NÚT BẤM RIÊNG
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
        self.root.after(0, self.refresh_devices)

    def _read_char_name(self, device):
        if self.ocr_engine is None or device is None:
            return None
        try:
            png_bytes = device.screencap()
            nparr = np.frombuffer(png_bytes, np.uint8)
            img = cv2.imdecode(nparr, cv2.IMREAD_COLOR)
            if img is None:
                return None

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
        """Vẽ mỗi cửa sổ thành 1 hàng riêng có: Checkbox + Tên + Nút Chạy riêng + Nút Đánh riêng"""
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

            # Mặc định bỏ tích Acc đang làm Dẫn đường (trừ khi chỉ có 1 cửa sổ duy nhất)
            is_leader = (port == leader_port) and (len(self.device_list) > 1)
            default_val = False if is_leader else old_states.get(port, True)

            var = tk.BooleanVar(value=default_val)
            self.follower_vars[port] = var

            chk = ttk.Checkbutton(row, text=d["label"], variable=var)
            chk.pack(side="left")

            # Nút Đánh riêng cho cửa sổ này
            btn_atk = ttk.Button(
                row,
                text="⚔ Đánh",
                width=8,
                command=lambda p=port: self.on_single_attack(p)
            )
            btn_atk.pack(side="right", padx=(3, 0))

            # Nút Chạy tới riêng cho cửa sổ này (lấy tọa độ từ ô nhập ở mục 4)
            btn_go = ttk.Button(
                row,
                text="Chạy tới",
                width=8,
                command=lambda p=port: self.on_single_go(p)
            )
            btn_go.pack(side="right")

    def _get_checked_ports(self):
        return [port for port, var in self.follower_vars.items() if var.get()]

    def _parse_input_coords(self):
        raw = self.entry_coord.get().strip()
        match = re.search(r'(\d+)\s*[,.\s:-]+\s*(\d+)', raw)
        if not match:
            self.log("Hãy nhập tọa độ hợp lệ vào ô 'Tọa độ (X,Y)' (VD: 242,197)")
            return None, None
        return int(match.group(1)), int(match.group(2))

    # ==========================================
    # XỬ LÝ ĐIỀU KHIỂN RIÊNG LẺ & THEO NHÓM
    # ==========================================
    def on_single_go(self, port):
        """Điều khiển duy nhất 1 cửa sổ chạy tới tọa độ đang nhập"""
        x, y = self._parse_input_coords()
        if x is not None:
            threading.Thread(target=self._execute_move, args=(port, x, y), daemon=True).start()

    def on_single_attack(self, port):
        """Bật/tắt Auto đánh cho duy nhất 1 cửa sổ"""
        threading.Thread(target=self._execute_attack, args=(port,), daemon=True).start()

    def on_group_go(self):
        """Điều khiển toàn bộ các cửa sổ đã tích chọn chạy tới tọa độ"""
        ports = self._get_checked_ports()
        if not ports:
            messagebox.showwarning("Chưa chọn Acc", "Hãy tích chọn ít nhất 1 cửa sổ ở mục 2!")
            return
        x, y = self._parse_input_coords()
        if x is not None:
            self.log(f"Lệnh chạy cả nhóm ({len(ports)} Acc) tới ({x},{y})...")
            for port in ports:
                threading.Thread(target=self._execute_move, args=(port, x, y), daemon=True).start()

    def on_group_attack(self):
        """Bật/tắt Auto đánh cho toàn bộ các cửa sổ đã tích chọn"""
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
        x, y = self._parse_input_coords()
        if x is None:
            return
        formatted = f"{x},{y}"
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
            self.log(f"Bật kéo {len(follower_ports)} Acc theo [{self._get_short_name(leader_port)}]")

            threading.Thread(target=self._loop_tracker_leader, args=(leader_port,), daemon=True).start()
            threading.Thread(target=self._loop_dispatcher_followers, daemon=True).start()
        else:
            self.is_following = False
            self.stop_follow_event.set()
            self.btn_toggle_follow.config(text="▶ BẬT KÉO ĐỘI HÌNH TỰ ĐỘNG")
            self.lbl_leader_pos.config(text="Vị trí Dẫn đường: Đã tạm dừng")
            self.log("Đã dừng chế độ kéo đội hình.")

    # ==========================================
    # THAO TÁC ADB GỌN NHẸ (KHÔNG GÂY NGHẼN)
    # ==========================================
    def _execute_attack(self, port):
        name = self._get_short_name(port)
        dev = self.client.device(port)
        if dev:
            dev.shell(f"input tap {BTN_AUTO_ATTACK[0]} {BTN_AUTO_ATTACK[1]}")
            self.root.after(0, lambda: self.log(f"[{name}] Đã bấm nút Auto đánh (702,559)"))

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

                def tap(pt, delay=0.35):
                    dev.shell(f"input tap {pt[0]} {pt[1]}")
                    time.sleep(delay)

                def input_num(pt, num):
                    tap(pt, 0.3)
                    dev.shell("input keyevent 67 67 67 67 67")
                    time.sleep(0.2)
                    dev.shell(f"input text {num}")
                    time.sleep(0.3)

                tap(BTN_OPEN_MINIMAP, 0.75)
                input_num(INPUT_COORD_X, x)
                input_num(INPUT_COORD_Y, y)
                tap(BTN_GO_MOVE, 0.45)
                if self.close_map_var.get():
                    tap(BTN_CLOSE_MAP, 0.3)

            except Exception as e:
                self.root.after(0, lambda: self.log(f"[{name}] Lỗi: {e}"))

    def _read_coords_from_device(self, device):
        if self.ocr_engine is None or device is None:
            return None, None
        png_bytes = device.screencap()
        nparr = np.frombuffer(png_bytes, np.uint8)
        img = cv2.imdecode(nparr, cv2.IMREAD_COLOR)
        if img is None:
            return None, None

        roi_coord = img[COORD_Y1:COORD_Y2, COORD_X1:COORD_X2]
        resized = cv2.resize(roi_coord, None, fx=3.0, fy=3.0, interpolation=cv2.INTER_CUBIC)
        result, _ = self.ocr_engine(resized)
        if not result:
            return None, None

        raw_coord = " ".join([line[1] for line in result]).strip()
        match = re.search(r'(\d+)\s*[,.\s:-]+\s*(\d+)', raw_coord)
        if match:
            return int(match.group(1)), int(match.group(2))
        return None, None

    def _loop_tracker_leader(self, leader_port):
        dev_leader = self.client.device(leader_port)
        while not self.stop_follow_event.is_set() and self.is_following:
            try:
                if not dev_leader:
                    dev_leader = self.client.device(leader_port)
                x, y = self._read_coords_from_device(dev_leader)
                if x is not None and y is not None:
                    with self.state_lock:
                        self.target_state["x"] = x
                        self.target_state["y"] = y
                    self.root.after(0, lambda cx=x, cy=y: self.lbl_leader_pos.config(text=f"Vị trí Dẫn đường: {cx}, {cy}"))
                time.sleep(2.0)
            except Exception:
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

            dist = 999 if (last_x is None or last_y is None) else math.hypot(tx - last_x, ty - last_y)
            if dist > MOVE_THRESHOLD:
                leader_port = self._get_selected_leader_port()
                targets = [p for p in self._get_checked_ports() if p != leader_port]

                for port in targets:
                    threading.Thread(target=self._execute_move, args=(port, tx, ty), daemon=True).start()

                last_x, last_y = tx, ty
                time.sleep(3.5)
            else:
                time.sleep(1.0)

    def on_close(self):
        self.stop_follow_event.set()
        self.root.destroy()


if __name__ == "__main__":
    root = tk.Tk()
    style = ttk.Style()
    if "vista" in style.theme_names():
        style.theme_use("vista")
    app = MultiAccountNavigatorGUI(root)
    root.mainloop()