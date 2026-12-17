import queue
import threading
import tkinter as tk
from tkinter import messagebox, ttk

import cv2
from PIL import Image, ImageTk

from app_config import MAX_CAMERA_INDEX
from camera_capture import CameraCapture, discover_cameras
from camera_mapping import WorkAreaCalibration


class CameraWindow:
    def __init__(self, parent, on_move, can_move, on_close):
        self.window = tk.Toplevel(parent)
        self.window.title("Camera-assisted iPhone targeting")
        self.window.geometry("900x700")
        self.window.minsize(640, 480)

        self._on_move = on_move
        self._can_move = can_move
        self._on_close = on_close
        self._camera = CameraCapture()
        self._closed = False
        self._streaming = False
        self._camera_indices = []
        self._scan_results = queue.Queue(maxsize=1)
        self._calibration = None
        self._calibrated_camera_index = None
        self._calibration_points = []
        self._frame_size = None
        self._display_bounds = None
        self._photo = None

        toolbar = ttk.Frame(self.window, padding=10)
        toolbar.pack(fill="x")

        ttk.Label(toolbar, text="Camera:").pack(side="left")
        self.camera_var = tk.StringVar()
        self.camera_combo = ttk.Combobox(
            toolbar,
            textvariable=self.camera_var,
            state="readonly",
            width=18,
        )
        self.camera_combo.pack(side="left", padx=(6, 8))

        self.refresh_button = ttk.Button(
            toolbar,
            text="Refresh cameras",
            command=self.refresh_cameras,
        )
        self.refresh_button.pack(side="left", padx=4)

        self.start_button = ttk.Button(
            toolbar,
            text="Start camera",
            command=self.start_camera,
        )
        self.start_button.pack(side="left", padx=4)

        self.stop_button = ttk.Button(
            toolbar,
            text="Stop",
            command=self.stop_camera,
            state="disabled",
        )
        self.stop_button.pack(side="left", padx=4)

        calibration_controls = ttk.Frame(self.window, padding=(10, 0, 10, 8))
        calibration_controls.pack(fill="x")
        self.calibrate_button = ttk.Button(
            calibration_controls,
            text="Calibrate work area",
            command=self.begin_calibration,
            state="disabled",
        )
        self.calibrate_button.pack(side="left")
        self.clear_button = ttk.Button(
            calibration_controls,
            text="Clear calibration",
            command=self.clear_calibration,
            state="disabled",
        )
        self.clear_button.pack(side="left", padx=6)

        self.preview = tk.Canvas(
            self.window,
            background="#171717",
            highlightthickness=0,
            cursor="crosshair",
        )
        self.preview.pack(fill="both", expand=True, padx=10, pady=(0, 8))
        self.preview.bind("<Button-1>", self.on_preview_click)
        self.preview.bind("<Configure>", self.render_latest_frame)

        self.status_var = tk.StringVar(
            value="Select a camera, then start the live view."
        )
        ttk.Label(
            self.window,
            textvariable=self.status_var,
            padding=(10, 4, 10, 10),
            wraplength=850,
        ).pack(fill="x")

        self.window.protocol("WM_DELETE_WINDOW", self.close)
        self.refresh_cameras()
        self._poll_camera()

    def refresh_cameras(self):
        self.refresh_button.config(state="disabled")
        self.status_var.set("Searching for cameras...")

        def scan():
            try:
                cameras = discover_cameras(MAX_CAMERA_INDEX)
                result = (cameras, None)
            except Exception as error:
                result = ([], str(error))
            self._scan_results.put(result)

        threading.Thread(target=scan, daemon=True).start()

    def _finish_scan(self, cameras, error):
        if self._closed:
            return

        self.refresh_button.config(state="normal")
        if error:
            self.status_var.set("Camera scan failed: " + error)
            return

        self._camera_indices = cameras
        self.camera_combo["values"] = [
            f"Camera {camera_index}" for camera_index in cameras
        ]
        if cameras:
            self.camera_combo.current(0)
            self.status_var.set(
                f"Found {len(cameras)} camera(s). Select one and start it."
            )
        else:
            self.camera_var.set("")
            self.status_var.set(
                f"No cameras found (checked indexes 0-{MAX_CAMERA_INDEX})."
            )

    def start_camera(self):
        selection = self.camera_combo.current()
        if selection < 0 or selection >= len(self._camera_indices):
            self.status_var.set("Refresh cameras and select an available camera.")
            return

        camera_index = self._camera_indices[selection]
        if camera_index != self._calibrated_camera_index:
            self.clear_calibration()

        try:
            self._camera.start(camera_index)
        except RuntimeError as error:
            self.status_var.set(str(error))
            return

        self.start_button.config(state="disabled")
        self.stop_button.config(state="normal")
        self.camera_combo.config(state="disabled")
        self.refresh_button.config(state="disabled")
        self.calibrate_button.config(state="disabled")
        self.status_var.set(f"Opening camera {camera_index}...")

    def stop_camera(self):
        try:
            self._camera.stop()
        except TimeoutError as error:
            self.status_var.set(str(error))
            messagebox.showerror("Camera stop failed", str(error), parent=self.window)
            return

        self.start_button.config(state="normal")
        self.stop_button.config(state="disabled")
        self.camera_combo.config(state="readonly")
        self.refresh_button.config(state="normal")
        self.calibrate_button.config(state="disabled")
        self.status_var.set("Camera stopped.")

    def begin_calibration(self):
        if not self._streaming or self._frame_size is None:
            self.status_var.set("Wait for the camera live view before calibrating.")
            return

        self._calibration = None
        self._calibration_points = []
        self._calibrated_camera_index = None
        self.clear_button.config(state="disabled")
        self.status_var.set(
            "Click the work-area corners clockwise: top-left, top-right, "
            "bottom-right, then bottom-left."
        )

    def clear_calibration(self):
        self._calibration = None
        self._calibrated_camera_index = None
        self._calibration_points = []
        if hasattr(self, "clear_button"):
            self.clear_button.config(state="disabled")
        if hasattr(self, "status_var"):
            self.status_var.set("Calibration cleared.")

    def on_preview_click(self, event):
        if not self._streaming:
            self.status_var.set("Start the camera before selecting a target.")
            return

        if self._frame_size is None or self._display_bounds is None:
            return

        offset_x, offset_y, display_width, display_height = self._display_bounds
        if not (
            offset_x <= event.x <= offset_x + display_width
            and offset_y <= event.y <= offset_y + display_height
        ):
            return

        frame_width, frame_height = self._frame_size
        image_x = (
            (event.x - offset_x) / display_width
        ) * (frame_width - 1)
        image_y = (
            (event.y - offset_y) / display_height
        ) * (frame_height - 1)

        if len(self._calibration_points) < 4:
            self._calibration_points.append((image_x, image_y))
            point_number = len(self._calibration_points)
            if point_number < 4:
                self.status_var.set(
                    f"Corner {point_number} selected. Click corner "
                    f"{point_number + 1} of 4."
                )
                self.render_latest_frame()
                return

            try:
                self._calibration = WorkAreaCalibration(
                    self._frame_size,
                    self._calibration_points,
                )
            except ValueError as error:
                self._calibration_points = []
                messagebox.showerror(
                    "Calibration failed",
                    str(error) + " Please select the four corners again.",
                    parent=self.window,
                )
                self.status_var.set("Calibration failed; select four corners again.")
                return

            self._calibrated_camera_index = self._camera_indices[
                self.camera_combo.current()
            ]
            self.clear_button.config(state="normal")
            self.status_var.set(
                "Calibrated. Click inside the work area to move the arm."
            )
            self.render_latest_frame()
            return

        if self._calibration is None:
            return
        if not self._can_move():
            self.status_var.set(
                "Connect the robot controller and wait until it is idle."
            )
            return

        try:
            x, y = self._calibration.map_to_machine(
                image_x,
                image_y,
                self._frame_size,
            )
        except ValueError as error:
            self.status_var.set(str(error))
            return

        if self._on_move(round(x, 2), round(y, 2)) is False:
            return
        self.status_var.set(f"Moving to camera target X {x:.2f}, Y {y:.2f} mm.")

    def render_latest_frame(self, _=None):
        frame = self._camera.latest_frame()
        if frame is None or self._closed:
            return

        frame_height, frame_width = frame.shape[:2]
        self._frame_size = (frame_width, frame_height)
        canvas_width = max(self.preview.winfo_width(), 1)
        canvas_height = max(self.preview.winfo_height(), 1)
        scale = min(canvas_width / frame_width, canvas_height / frame_height)
        display_width = max(1, int(frame_width * scale))
        display_height = max(1, int(frame_height * scale))
        offset_x = (canvas_width - display_width) / 2
        offset_y = (canvas_height - display_height) / 2
        self._display_bounds = (
            offset_x,
            offset_y,
            display_width,
            display_height,
        )

        resized = cv2.resize(frame, (display_width, display_height))
        rgb_frame = cv2.cvtColor(resized, cv2.COLOR_BGR2RGB)
        self._photo = ImageTk.PhotoImage(Image.fromarray(rgb_frame))
        self.preview.delete("camera-frame")
        self.preview.create_image(
            offset_x,
            offset_y,
            image=self._photo,
            anchor="nw",
            tags="camera-frame",
        )

        points = self._calibration_points
        for index, (image_x, image_y) in enumerate(points):
            point_x = offset_x + image_x / (frame_width - 1) * display_width
            point_y = offset_y + image_y / (frame_height - 1) * display_height
            self.preview.create_oval(
                point_x - 5,
                point_y - 5,
                point_x + 5,
                point_y + 5,
                fill="#F97316",
                outline="white",
                tags="camera-frame",
            )
            self.preview.create_text(
                point_x + 10,
                point_y,
                text=str(index + 1),
                fill="white",
                anchor="w",
                tags="camera-frame",
            )

        if self._calibration is not None:
            polygon = []
            for image_x, image_y in self._calibration.corners:
                polygon.extend(
                    [
                        offset_x + image_x / (frame_width - 1) * display_width,
                        offset_y + image_y / (frame_height - 1) * display_height,
                    ]
                )
            self.preview.create_polygon(
                *polygon,
                outline="#22C55E",
                fill="",
                width=2,
                tags="camera-frame",
            )

    def _poll_camera(self):
        if self._closed:
            return

        self.render_latest_frame()
        try:
            scan_result = self._scan_results.get_nowait()
        except queue.Empty:
            scan_result = None
        if scan_result is not None:
            self._finish_scan(*scan_result)

        while True:
            event = self._camera.next_event()
            if event is None:
                break

            event_type, details = event
            if event_type == "started":
                self._streaming = True
                self.calibrate_button.config(state="normal")
                self.status_var.set(details)
            elif event_type == "error":
                self._streaming = False
                self.status_var.set(details)
                self.start_button.config(state="normal")
                self.stop_button.config(state="disabled")
                self.camera_combo.config(state="readonly")
                self.refresh_button.config(state="normal")
                self.calibrate_button.config(state="disabled")
            elif event_type == "stopped":
                self._streaming = False
                self.start_button.config(state="normal")
                self.stop_button.config(state="disabled")
                self.camera_combo.config(state="readonly")
                self.refresh_button.config(state="normal")
                self.calibrate_button.config(state="disabled")

        self.window.after(30, self._poll_camera)

    def close(self):
        try:
            self._camera.stop()
        except TimeoutError as error:
            self.status_var.set(str(error))
            messagebox.showerror("Camera stop failed", str(error), parent=self.window)
            return False

        self._closed = True
        self.window.destroy()
        self._on_close()
        return True
