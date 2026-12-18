import queue
import threading
import time
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

import cv2
from PIL import Image, ImageTk

from app_config import MAX_CAMERA_INDEX, X_MAX, Y_MAX
from calibration_profile import (
    LAST_PROFILE_PATH,
    PROFILE_VERSION,
    load_last_profile,
    load_profile,
    save_last_profile,
    save_profile,
)
from camera_capture import CameraCapture, discover_cameras
from camera_mapping import (
    WorkAreaCalibration,
    detect_red_marker,
    generate_calibration_grid,
)


GRID_ROWS = 3
GRID_COLUMNS = 3
GRID_MARGIN_MM = 3.0
GRID_STABLE_FRAMES = 8
GRID_SAMPLE_INTERVAL_MS = 50
GRID_MOVE_TIMEOUT_SECONDS = 30.0
GRID_MISSING_MARKER_SECONDS = 3.0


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
        self._active_camera_index = None
        self._profile_restore_attempted = False
        self._photo = None
        self._latest_frame = None
        self._frame_sequence = 0
        self._grid_calibration_active = False
        self._grid_points = ()
        self._grid_sample_points = []
        self._grid_point_index = 0
        self._grid_point_started_at = None
        self._grid_last_marker_at = None
        self._grid_last_frame_sequence = 0
        self._grid_centers = []
        self._target_image_point = None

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
        self.save_profile_button = ttk.Button(
            calibration_controls,
            text="Save profile",
            command=self.save_calibration_profile,
            state="disabled",
        )
        self.save_profile_button.pack(side="left", padx=4)
        self.load_profile_button = ttk.Button(
            calibration_controls,
            text="Load profile",
            command=self.load_calibration_profile,
            state="disabled",
        )
        self.load_profile_button.pack(side="left", padx=4)
        self.grid_calibrate_button = ttk.Button(
            calibration_controls,
            text="Calibrate 3x3 grid",
            command=self.begin_grid_calibration,
            state="disabled",
        )
        self.grid_calibrate_button.pack(side="left", padx=4)
        self.cancel_grid_button = ttk.Button(
            calibration_controls,
            text="Cancel grid",
            command=self.cancel_grid_calibration,
            state="disabled",
        )
        self.cancel_grid_button.pack(side="left", padx=4)

        offset_controls = ttk.Frame(self.window, padding=(10, 0, 10, 8))
        offset_controls.pack(fill="x")
        self.offset_x_var = tk.StringVar(value="0.0")
        self.offset_y_var = tk.StringVar(value="0.0")
        ttk.Label(offset_controls, text="X offset (mm):").pack(side="left")
        ttk.Spinbox(
            offset_controls,
            from_=-X_MAX,
            to=X_MAX,
            increment=0.01,
            textvariable=self.offset_x_var,
            width=7,
        ).pack(side="left", padx=(4, 10))
        ttk.Label(offset_controls, text="Y offset (mm):").pack(side="left")
        ttk.Spinbox(
            offset_controls,
            from_=-Y_MAX,
            to=Y_MAX,
            increment=0.01,
            textvariable=self.offset_y_var,
            width=7,
        ).pack(side="left", padx=(4, 10))
        self.apply_offsets_button = ttk.Button(
            offset_controls,
            text="Apply offsets",
            command=self.apply_offsets,
            state="disabled",
        )
        self.apply_offsets_button.pack(side="left", padx=4)
        ttk.Button(
            offset_controls,
            text="Reset",
            command=self.reset_offsets,
        ).pack(side="left", padx=4)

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
        self._target_image_point = None
        if camera_index != self._calibrated_camera_index:
            self.clear_calibration()

        self._active_camera_index = camera_index
        self._profile_restore_attempted = False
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
        self.load_profile_button.config(state="disabled")
        self.grid_calibrate_button.config(state="disabled")
        self.status_var.set(f"Opening camera {camera_index}...")

    def stop_camera(self):
        if self._grid_calibration_active:
            self.cancel_grid_calibration()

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
        self.load_profile_button.config(state="disabled")
        self.grid_calibrate_button.config(state="disabled")
        self.status_var.set("Camera stopped.")

    def begin_calibration(self):
        if not self._streaming or self._frame_size is None:
            self.status_var.set("Wait for the camera live view before calibrating.")
            return

        self._calibration = None
        self._target_image_point = None
        self._calibration_points = []
        self._calibrated_camera_index = None
        self.grid_calibrate_button.config(state="disabled")
        self.clear_button.config(state="disabled")
        self.save_profile_button.config(state="disabled")
        self.apply_offsets_button.config(state="disabled")
        self.status_var.set(
            "Click the work-area corners clockwise: top-left, top-right, "
            "bottom-right, then bottom-left."
        )

    def clear_calibration(self):
        if getattr(self, "_grid_calibration_active", False):
            self.cancel_grid_calibration()
        self._calibration = None
        self._target_image_point = None
        self._calibrated_camera_index = None
        self._calibration_points = []
        if hasattr(self, "clear_button"):
            self.clear_button.config(state="disabled")
            self.save_profile_button.config(state="disabled")
            self.apply_offsets_button.config(state="disabled")
        if hasattr(self, "status_var"):
            self.status_var.set("Calibration cleared.")
        if hasattr(self, "grid_calibrate_button"):
            self._update_calibration_controls()

    def _update_calibration_controls(self):
        calibrated = self._calibration is not None
        active = self._grid_calibration_active
        self.calibrate_button.config(
            state="normal" if self._streaming and not active else "disabled"
        )
        self.clear_button.config(
            state="normal" if calibrated and not active else "disabled"
        )
        self.save_profile_button.config(
            state="normal" if calibrated and not active else "disabled"
        )
        self.apply_offsets_button.config(
            state="normal" if calibrated and not active else "disabled"
        )
        self.load_profile_button.config(
            state="normal" if self._streaming and not active else "disabled"
        )
        self.grid_calibrate_button.config(
            state=(
                "normal"
                if self._streaming and calibrated and not active
                else "disabled"
            )
        )
        self.cancel_grid_button.config(
            state="normal" if active else "disabled"
        )

    def _read_offsets(self):
        try:
            offset_x = float(self.offset_x_var.get())
            offset_y = float(self.offset_y_var.get())
        except (tk.TclError, ValueError) as error:
            raise ValueError("Enter valid numeric X and Y offsets.") from error
        return offset_x, offset_y

    def apply_offsets(self):
        if self._calibration is None:
            self.status_var.set("Calibrate or load a profile before applying offsets.")
            return

        try:
            self._calibration.set_offsets(*self._read_offsets())
        except ValueError as error:
            self.status_var.set(str(error))
            return

        self.status_var.set(
            f"Offsets applied: X {self._calibration.offset_x:+.2f}, "
            f"Y {self._calibration.offset_y:+.2f} mm."
        )

    def reset_offsets(self):
        self.offset_x_var.set("0.0")
        self.offset_y_var.set("0.0")
        if self._calibration is not None:
            self.apply_offsets()

    def _profile_data(self):
        if self._calibration is None or self._active_camera_index is None:
            raise ValueError("Calibrate the work area before saving a profile.")
        return {
            "version": PROFILE_VERSION,
            "camera_index": self._active_camera_index,
            "frame_size": list(self._calibration.frame_size),
            "corners": [list(point) for point in self._calibration.corners],
            "offset_x": self._calibration.offset_x,
            "offset_y": self._calibration.offset_y,
            "mapping_points": [
                {
                    "image": list(image_point),
                    "machine": list(machine_point),
                }
                for image_point, machine_point in self._calibration.mapping_points
            ],
        }

    def save_calibration_profile(self):
        if self._calibration is None:
            self.status_var.set("Calibrate the work area before saving a profile.")
            return

        path = filedialog.asksaveasfilename(
            parent=self.window,
            title="Save calibration profile",
            initialfile="camera_calibration.json",
            defaultextension=".json",
            filetypes=[("Calibration profiles", "*.json"), ("All files", "*.*")],
        )
        if not path:
            return

        try:
            self._calibration.set_offsets(*self._read_offsets())
            profile = self._profile_data()
        except ValueError as error:
            self.status_var.set(str(error))
            return

        try:
            save_profile(profile, path)
            save_last_profile(profile)
        except (OSError, ValueError) as error:
            self.status_var.set(f"Could not save calibration profile: {error}")
            messagebox.showerror(
                "Profile save failed",
                str(error),
                parent=self.window,
            )
            return

        self.status_var.set(f"Profile saved and set as the default: {path}")

    def _apply_profile(self, profile):
        if self._active_camera_index is None or self._frame_size is None:
            raise ValueError("Start the camera and wait for its live view first.")
        if profile["camera_index"] != self._active_camera_index:
            raise ValueError(
                "This profile belongs to a different camera. Select that "
                "camera and start it before loading the profile."
            )
        if profile["frame_size"] != list(self._frame_size):
            raise ValueError(
                "This profile was saved at a different camera resolution. "
                "Calibrate this camera again."
            )

        calibration = WorkAreaCalibration(
            self._frame_size,
            profile["corners"],
            profile["offset_x"],
            profile["offset_y"],
            [
                (point["image"], point["machine"])
                for point in profile["mapping_points"]
            ],
        )
        self._calibration = calibration
        self._calibration_points = list(calibration.corners)
        self._calibrated_camera_index = profile["camera_index"]
        self.offset_x_var.set(str(calibration.offset_x))
        self.offset_y_var.set(str(calibration.offset_y))
        self._update_calibration_controls()
        self.render_latest_frame()

    def load_calibration_profile(self):
        path = filedialog.askopenfilename(
            parent=self.window,
            title="Load calibration profile",
            filetypes=[("Calibration profiles", "*.json"), ("All files", "*.*")],
        )
        if not path:
            return

        try:
            profile = load_profile(path)
            self._apply_profile(profile)
        except (OSError, ValueError) as error:
            self.status_var.set(f"Could not load calibration profile: {error}")
            messagebox.showerror(
                "Profile load failed",
                str(error),
                parent=self.window,
            )
            return

        try:
            save_last_profile(profile)
        except (OSError, ValueError) as error:
            self.status_var.set(
                f"Profile loaded, but could not set it as the default: {error}"
            )
            messagebox.showerror(
                "Default profile update failed",
                str(error),
                parent=self.window,
            )
            return

        self.status_var.set(f"Calibration profile loaded: {path}")

    def _restore_last_profile(self):
        self._profile_restore_attempted = True
        try:
            profile = load_last_profile()
            if profile is None:
                return
            self._apply_profile(profile)
        except (OSError, ValueError) as error:
            self.status_var.set(f"Could not restore saved calibration: {error}")
            return

        self.status_var.set(
            "Last saved calibration loaded. Check the work area before moving."
        )

    def on_preview_click(self, event):
        if self._grid_calibration_active:
            self.status_var.set("Wait for or cancel the grid calibration.")
            return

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
                    *self._read_offsets(),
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
            self._update_calibration_controls()
            self.status_var.set(
                "Work area set. Run the 3x3 grid calibration to learn tool offsets."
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

        self._target_image_point = (image_x, image_y)
        self.render_latest_frame()
        if self._on_move(round(x, 2), round(y, 2)) is False:
            return
        self.status_var.set(
            f"Moving to camera target X {x:.2f}, Y {y:.2f} mm."
        )

    def begin_grid_calibration(self):
        if not self._streaming or self._frame_size is None:
            self.status_var.set("Start the camera before grid calibration.")
            return
        if self._calibration is None:
            self.status_var.set("Calibrate the four work-area corners first.")
            return
        if not self._can_move():
            self.status_var.set(
                "Connect the robot controller and wait until it is idle."
            )
            return

        self._grid_points = generate_calibration_grid(
            GRID_ROWS,
            GRID_COLUMNS,
            GRID_MARGIN_MM,
        )
        self._grid_sample_points = []
        self._grid_point_index = 0
        self._grid_calibration_active = True
        self._grid_centers = []
        self._target_image_point = None
        self._update_calibration_controls()
        self.render_latest_frame()
        self._move_to_grid_point()

    def cancel_grid_calibration(self):
        if not self._grid_calibration_active:
            return
        self._end_grid_calibration(
            "Grid calibration cancelled. The current move may finish, "
            "but no new grid points will be visited."
        )

    def _move_to_grid_point(self):
        if not self._grid_calibration_active:
            return
        if self._grid_point_index >= len(self._grid_points):
            self._complete_grid_calibration()
            return

        machine_point = self._grid_points[self._grid_point_index]
        try:
            self._target_image_point = self._calibration.map_machine_to_image(
                *machine_point
            )
        except ValueError as error:
            self._end_grid_calibration(
                "Could not map the grid target into the camera view: "
                + str(error)
            )
            return
        self._grid_point_started_at = time.monotonic()
        self._grid_last_frame_sequence = self._frame_sequence
        self.status_var.set(
            f"Grid point {self._grid_point_index + 1}/{len(self._grid_points)}: "
            f"moving to X {machine_point[0]:.2f}, Y {machine_point[1]:.2f} mm."
        )
        if self._on_move(
            round(machine_point[0], 2),
            round(machine_point[1], 2),
            self._grid_move_complete,
        ) is False:
            self._end_grid_calibration(
                "Could not start the grid calibration movement."
            )

    def _grid_move_complete(self, succeeded, error=None):
        if self._closed or not self._grid_calibration_active:
            return
        if not succeeded:
            message = "Grid calibration movement failed"
            if error:
                message += ": " + error
            self._end_grid_calibration(message + ".")
            return

        self._grid_point_started_at = time.monotonic()
        self._grid_last_marker_at = self._grid_point_started_at
        self._grid_last_frame_sequence = self._frame_sequence
        self._grid_centers = []
        self.window.after(
            GRID_SAMPLE_INTERVAL_MS,
            self._sample_grid_marker,
        )

    def _sample_grid_marker(self):
        if self._closed or not self._grid_calibration_active:
            return

        now = time.monotonic()
        if now - self._grid_point_started_at >= GRID_MOVE_TIMEOUT_SECONDS:
            self._end_grid_calibration(
                "Grid calibration timed out waiting for the red mark to settle."
            )
            return
        if self._frame_sequence == self._grid_last_frame_sequence:
            self.window.after(GRID_SAMPLE_INTERVAL_MS, self._sample_grid_marker)
            return
        self._grid_last_frame_sequence = self._frame_sequence

        try:
            marker = detect_red_marker(self._latest_frame)
        except ValueError as error:
            self._end_grid_calibration(
                "Could not read the camera image: " + str(error)
            )
            return

        if marker is None:
            self._grid_centers = []
            if now - self._grid_last_marker_at >= GRID_MISSING_MARKER_SECONDS:
                self._end_grid_calibration(
                    "Red mark not found. Check that it is visible, then run "
                    "grid calibration again."
                )
                return
            self.status_var.set(
                f"Grid point {self._grid_point_index + 1}/"
                f"{len(self._grid_points)}: looking for the red mark."
            )
            self.window.after(GRID_SAMPLE_INTERVAL_MS, self._sample_grid_marker)
            return

        self._grid_last_marker_at = now
        self._grid_centers.append(marker)
        self._grid_centers = self._grid_centers[-GRID_STABLE_FRAMES:]
        if len(self._grid_centers) < GRID_STABLE_FRAMES:
            self.window.after(GRID_SAMPLE_INTERVAL_MS, self._sample_grid_marker)
            return

        first_x, first_y = self._grid_centers[0]
        if any(
            max(abs(x - first_x), abs(y - first_y)) > 4.0
            for x, y in self._grid_centers[1:]
        ):
            self._grid_centers = self._grid_centers[-2:]
            self.window.after(GRID_SAMPLE_INTERVAL_MS, self._sample_grid_marker)
            return

        marker_center = (
            sum(point[0] for point in self._grid_centers)
            / len(self._grid_centers),
            sum(point[1] for point in self._grid_centers)
            / len(self._grid_centers),
        )
        machine_point = self._grid_points[self._grid_point_index]
        self._grid_sample_points.append((marker_center, machine_point))
        self._grid_point_index += 1
        self._grid_centers = []
        self.render_latest_frame()
        self._move_to_grid_point()

    def _complete_grid_calibration(self):
        try:
            self._calibration.set_mapping_points(self._grid_sample_points)
        except ValueError as error:
            self._end_grid_calibration(
                "Grid calibration failed: " + str(error)
            )
            return

        self._calibration.set_offsets(0.0, 0.0)
        self.offset_x_var.set("0.0")
        self.offset_y_var.set("0.0")
        try:
            save_last_profile(self._profile_data())
        except (OSError, ValueError) as error:
            self._end_grid_calibration(
                "Grid mapping learned, but could not save the default profile: "
                + str(error)
            )
            messagebox.showerror(
                "Grid profile save failed",
                str(error),
                parent=self.window,
            )
            return

        mapping_error = self._calibration.mapping_error
        self._end_grid_calibration(
            f"3x3 grid learned and saved. Fit error: {mapping_error:.2f} mm. "
            "Normal camera clicks now use the saved mapping."
        )

    def _end_grid_calibration(self, message):
        self._grid_calibration_active = False
        self._grid_point_started_at = None
        self._grid_last_marker_at = None
        self._grid_centers = []
        self._update_calibration_controls()
        self.render_latest_frame()
        self.status_var.set(message)

    def render_latest_frame(self, _=None):
        frame = self._camera.latest_frame()
        if frame is None or self._closed:
            return

        self._latest_frame = frame
        self._frame_sequence += 1
        frame_height, frame_width = frame.shape[:2]
        new_frame_size = (frame_width, frame_height)
        if self._frame_size is not None and new_frame_size != self._frame_size:
            self.clear_calibration()
            self.status_var.set(
                "Camera resolution changed; calibrate or load a matching profile."
            )
        self._frame_size = new_frame_size
        if self._streaming and not self._profile_restore_attempted:
            self._restore_last_profile()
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

        if self._grid_calibration_active:
            marker = detect_red_marker(frame)
            marker_status = (
                "RED MARK: TRACKED" if marker is not None else "RED MARK: NOT FOUND"
            )
            marker_color = "#86EFAC" if marker is not None else "#FCA5A5"
            self.preview.create_text(
                offset_x + 10,
                offset_y + 10,
                text=marker_status,
                fill=marker_color,
                anchor="nw",
                font=("Arial", 10, "bold"),
                tags="camera-frame",
            )
        else:
            marker = None

        if marker is not None:
            marker_x = offset_x + marker[0] / (frame_width - 1) * display_width
            marker_y = offset_y + marker[1] / (frame_height - 1) * display_height
            self.preview.create_oval(
                marker_x - 15,
                marker_y - 15,
                marker_x + 15,
                marker_y + 15,
                outline="#FDE047",
                width=3,
                tags="camera-frame",
            )
            self.preview.create_line(
                marker_x - 21,
                marker_y,
                marker_x + 21,
                marker_y,
                fill="#FDE047",
                width=2,
                tags="camera-frame",
            )
            self.preview.create_line(
                marker_x,
                marker_y - 21,
                marker_x,
                marker_y + 21,
                fill="#FDE047",
                width=2,
                tags="camera-frame",
            )
            self.preview.create_text(
                marker_x + 18,
                marker_y - 18,
                text="RED MARK",
                fill="#FDE047",
                anchor="sw",
                font=("Arial", 9, "bold"),
                tags="camera-frame",
            )

        if self._target_image_point is not None:
            target_x = (
                offset_x
                + self._target_image_point[0] / (frame_width - 1) * display_width
            )
            target_y = (
                offset_y
                + self._target_image_point[1] / (frame_height - 1) * display_height
            )
            self.preview.create_oval(
                target_x - 9,
                target_y - 9,
                target_x + 9,
                target_y + 9,
                outline="#22D3EE",
                width=2,
                tags="camera-frame",
            )
            self.preview.create_line(
                target_x - 13,
                target_y,
                target_x + 13,
                target_y,
                fill="#22D3EE",
                width=2,
                tags="camera-frame",
            )
            self.preview.create_line(
                target_x,
                target_y - 13,
                target_x,
                target_y + 13,
                fill="#22D3EE",
                width=2,
                tags="camera-frame",
            )
            self.preview.create_text(
                target_x + 15,
                target_y + 15,
                text=(
                    "GRID TARGET"
                    if self._grid_calibration_active
                    else "CLICK TARGET"
                ),
                fill="#22D3EE",
                anchor="nw",
                font=("Arial", 9, "bold"),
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
                self._update_calibration_controls()
                self.status_var.set(details)
            elif event_type == "error":
                if self._grid_calibration_active:
                    self.cancel_grid_calibration()
                self._streaming = False
                self.status_var.set(details)
                self.start_button.config(state="normal")
                self.stop_button.config(state="disabled")
                self.camera_combo.config(state="readonly")
                self.refresh_button.config(state="normal")
                self.calibrate_button.config(state="disabled")
                self.load_profile_button.config(state="disabled")
                self.grid_calibrate_button.config(state="disabled")
            elif event_type == "stopped":
                if self._grid_calibration_active:
                    self.cancel_grid_calibration()
                self._streaming = False
                self.start_button.config(state="normal")
                self.stop_button.config(state="disabled")
                self.camera_combo.config(state="readonly")
                self.refresh_button.config(state="normal")
                self.calibrate_button.config(state="disabled")
                self.load_profile_button.config(state="disabled")
                self.grid_calibrate_button.config(state="disabled")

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
