
import tkinter as tk
from tkinter import ttk, messagebox
import serial
import serial.tools.list_ports
import threading
import time

from app_config import BAUD_RATE, FEED_RATE, X_MAX, Y_MAX
from camera_window import CameraWindow

# ---------------- CONFIGURATION ----------------

cnc = None
connected = False
initializing = False
busy = False
current_x = 0.0
current_y = 0.0
pending_setup_ack = False
camera_window = None

root: tk.Tk
port_combo: ttk.Combobox
connect_button: ttk.Button
home_button: ttk.Button
canvas: tk.Canvas
status_var: tk.StringVar
position_var: tk.StringVar
feed_var: tk.DoubleVar

# ---------------- SERIAL FUNCTIONS ----------------

def refresh_ports():
    ports = serial.tools.list_ports.comports()
    port_list = [
        f"{p.device} - {p.description}" for p in ports
    ]

    port_combo["values"] = port_list

    if port_list and not port_combo.get():
        port_combo.current(0)


def send_command(command, connection=None):
    global pending_setup_ack

    if connection is None:
        connection = cnc

    if connection is None or not connection.is_open:
        raise RuntimeError("Not connected")

    if pending_setup_ack:
        deadline = time.time() + 10
        while time.time() < deadline:
            line = connection.readline().decode(
                errors="ignore"
            ).strip()

            if not line:
                continue

            if line.lower() == "ok":
                pending_setup_ack = False
                break

            if line.lower().startswith("error"):
                pending_setup_ack = False
                raise RuntimeError(
                    "Controller setup failed: " + line
                )
        else:
            pending_setup_ack = False
            raise TimeoutError(
                "No acknowledgement received for controller setup"
            )

    connection.write((command + "\n").encode())
    connection.flush()

    response = []
    deadline = time.time() + 10

    while time.time() < deadline:
        line = connection.readline().decode(
            errors="ignore"
        ).strip()

        if not line:
            continue

        response.append(line)

        if line.lower() == "ok":
            return response

        if line.lower().startswith("error"):
            raise RuntimeError(line)

    raise TimeoutError(
        "No FluidNC acknowledgement received: "
        + command
    )


def run_motion(command, new_x=None, new_y=None, on_complete=None):
    global busy, current_x, current_y

    if not connected or initializing or busy:
        return

    busy = True
    update_controls()

    def worker():
        global busy, current_x, current_y

        error_message = None
        try:
            send_command(command)

            if new_x is not None:
                current_x = new_x

            if new_y is not None:
                current_y = new_y

            root.after(0, update_position)
            root.after(
                0,
                lambda: status_var.set(
                    "Movement completed: " + command
                )
            )

        except Exception as e:
            error_message = str(e)
            root.after(
                0,
                lambda err=error_message: status_var.set(
                    "Error: " + err
                )
            )

        finally:
            busy = False
            root.after(0, update_controls)
            if on_complete is not None:
                root.after(
                    0,
                    lambda error=error_message: on_complete(
                        error is None,
                        error,
                    ),
                )

    threading.Thread(
        target=worker,
        daemon=True
    ).start()


# ---------------- CONNECTION ----------------

def connect_cnc():
    global cnc, connected, initializing, pending_setup_ack

    selected = port_combo.get()

    if not selected:
        messagebox.showwarning(
            "COM Port",
            "Select a COM port first."
        )
        return

    port = selected.split(" - ")[0]

    try:
        connection = serial.Serial(
            port,
            BAUD_RATE,
            timeout=0.5,
            write_timeout=3
        )
        cnc = connection
        connected = True
        initializing = True
        pending_setup_ack = False
        status_var.set("Serial connected - sending setup...")
        update_controls()

        def configure_controller():
            global pending_setup_ack

            try:
                time.sleep(2)
                if not connection.is_open:
                    raise RuntimeError("Serial connection was closed")

                connection.reset_input_buffer()
                connection.write(b"G21 G90 G92 X0 Y0\n")
                connection.flush()
                pending_setup_ack = True
                root.after(
                    0,
                    lambda: finish_connection(connection)
                )
            except Exception as error:
                root.after(
                    0,
                    lambda err=str(error): fail_connection(
                        connection,
                        err
                    )
                )

        threading.Thread(
            target=configure_controller,
            daemon=True
        ).start()

    except Exception as e:
        if cnc and cnc.is_open:
            cnc.close()

        cnc = None
        connected = False
        initializing = False
        pending_setup_ack = False
        update_controls()
        messagebox.showerror("Connection Error", str(e))


def finish_connection(connection):
    global current_x, current_y, initializing

    if cnc is not connection or not connection.is_open:
        return

    current_x = 0
    current_y = 0
    initializing = False
    status_var.set("Connected - setup sent; units are mm")
    update_position()
    update_controls()


def fail_connection(connection, error):
    global cnc, connected, initializing, pending_setup_ack

    if cnc is not connection:
        return

    if connection.is_open:
        connection.close()
    cnc = None
    connected = False
    initializing = False
    pending_setup_ack = False

    status_var.set("Connection setup failed: " + error)
    update_controls()
    messagebox.showerror("Connection Error", error)


def disconnect_cnc():
    global cnc, connected, initializing, pending_setup_ack

    try:
        if cnc and cnc.is_open:
            cnc.close()
    except Exception:
        pass

    cnc = None
    connected = False
    initializing = False
    pending_setup_ack = False

    status_var.set("Disconnected")
    update_controls()


def toggle_connection():
    if connected:
        disconnect_cnc()
    else:
        connect_cnc()


# ---------------- XY MOVEMENT ----------------

def move_to(x, y, on_complete=None):
    global current_x, current_y

    if initializing:
        status_var.set("Wait for FluidNC setup to complete.")
        return False

    if not connected or busy:
        return False

    if not (0 <= x <= X_MAX and 0 <= y <= Y_MAX):
        messagebox.showwarning(
            "Out of Range",
            "Position exceeds the configured work area."
        )
        return False

    feed = feed_var.get()

    if feed <= 0:
        messagebox.showwarning(
            "Feed Rate",
            "Feed rate must be greater than zero."
        )
        return False

    command = f"G1 X{x:.2f} Y{y:.2f} F{feed:.0f}"

    run_motion(command, x, y, on_complete)
    return True


def home_machine():
    if not connected:
        return

    move_to(0, 0)


def camera_move_ready():
    return connected and not initializing and not busy


def open_camera():
    global camera_window

    if camera_window is not None:
        try:
            if camera_window.window.winfo_exists():
                camera_window.window.lift()
                return
        except tk.TclError:
            camera_window = None

    camera_window = CameraWindow(
        root,
        on_move=move_to,
        can_move=camera_move_ready,
        on_close=lambda: camera_window_closed(),
    )


def camera_window_closed():
    global camera_window
    camera_window = None


def close_app():
    if camera_window is not None and not camera_window.close():
        return

    disconnect_cnc()
    root.destroy()


# ---------------- GUI UPDATE ----------------

def update_position():
    position_var.set(
        f"X: {current_x:.2f} mm     "
        f"Y: {current_y:.2f} mm"
    )

    draw_machine_position()


def update_controls():
    if initializing:
        connect_button.config(text="DISCONNECT", state="normal")
        home_button.config(state="disabled")
        canvas.config(cursor="arrow")
    elif connected:
        connect_button.config(text="DISCONNECT")
        connect_button.config(state="normal")
        home_button.config(state="disabled" if busy else "normal")
        canvas.config(cursor="crosshair")
    else:
        connect_button.config(text="CONNECT")
        connect_button.config(state="normal")
        home_button.config(state="disabled")
        canvas.config(cursor="arrow")


# ---------------- RECTANGLE CANVAS ----------------

def get_bounds():
    width = max(canvas.winfo_width(), 1)
    height = max(canvas.winfo_height(), 1)

    left_margin = 42
    right_margin = 15
    top_margin = 15
    bottom_margin = 42
    available_width = max(width - left_margin - right_margin, 1)
    available_height = max(height - top_margin - bottom_margin, 1)
    scale = min(
        available_width / Y_MAX,
        available_height / X_MAX
    )

    plot_width = scale * Y_MAX
    plot_height = scale * X_MAX
    left = left_margin + (available_width - plot_width) / 2
    top = top_margin + (available_height - plot_height) / 2

    return left, top, left + plot_width, top + plot_height


def draw_grid():
    if canvas.winfo_width() <= 1 or canvas.winfo_height() <= 1:
        return

    canvas.delete("all")

    left, top, right, bottom = get_bounds()
    canvas_height = canvas.winfo_height()

    # Work rectangle
    canvas.create_rectangle(
        left, top, right, bottom,
        outline="#16A34A",
        width=3,
        fill="#F1F8F2"
    )

    # Horizontal axis is Y; vertical axis is X.
    y_ticks = list(range(0, int(Y_MAX) + 1, 50))
    if int(Y_MAX) not in y_ticks:
        y_ticks.append(int(Y_MAX))

    for y in y_ticks:
        px = left + (y / Y_MAX) * (right - left)
        canvas.create_line(
            px, top, px, bottom,
            fill="#C8D9CC"
        )

        canvas.create_text(
            px, bottom + 18,
            text=str(y),
            fill="black"
        )

    x_ticks = list(range(0, int(X_MAX) + 1, 50))
    if int(X_MAX) not in x_ticks:
        x_ticks.append(int(X_MAX))

    for x in x_ticks:
        py = bottom - (x / X_MAX) * (bottom - top)

        canvas.create_line(
            left, py, right, py,
            fill="#C8D9CC"
        )

        canvas.create_text(
            left - 25, py,
            text=str(x),
            fill="black"
        )

    canvas.create_text(
        (left + right) / 2,
        canvas_height - 10,
        text="Y AXIS (mm)",
        font=("Arial", 11, "bold")
    )

    canvas.create_text(
        12,
        (top + bottom) / 2,
        text="X AXIS (mm)",
        angle=90,
        font=("Arial", 11, "bold")
    )

    canvas.create_text(
        left, bottom + 35,
        text="HOME (0,0)",
        anchor="w",
        fill="#15803D"
    )

    draw_machine_position()


def draw_machine_position():
    canvas.delete("position")

    left, top, right, bottom = get_bounds()

    px = left + (
        current_y / Y_MAX
    ) * (right - left)

    py = bottom - (
        current_x / X_MAX
    ) * (bottom - top)

    canvas.create_oval(
        px - 8, py - 8,
        px + 8, py + 8,
        fill="red",
        outline="white",
        width=2,
        tags="position"
    )

    canvas.create_text(
        px + 35,
        py - 15,
        text=f"({current_x:.2f}, {current_y:.2f}) mm",
        fill="red",
        tags="position"
    )


def canvas_point_to_machine(canvas_x, canvas_y, bounds):
    left, top, right, bottom = bounds
    y = ((canvas_x - left) / (right - left)) * Y_MAX
    x = ((bottom - canvas_y) / (bottom - top)) * X_MAX
    return round(x, 2), round(y, 2)


def canvas_click(event):
    if initializing:
        status_var.set("Wait for FluidNC setup to complete.")
        return

    if not connected:
        status_var.set("Connect FluidNC first.")
        return

    if busy:
        return

    bounds = get_bounds()
    left, top, right, bottom = bounds

    if not (
        left <= event.x <= right
        and top <= event.y <= bottom
    ):
        return

    x, y = canvas_point_to_machine(event.x, event.y, bounds)
    move_to(x, y)


def run_app():
    global root, port_combo, connect_button, home_button
    global canvas, status_var, position_var, feed_var

    root = tk.Tk()
    root.title("iPhone Automation Controller")
    screen_width = root.winfo_screenwidth()
    screen_height = root.winfo_screenheight()
    window_width = min(1100, max(1, int(screen_width * 0.9)))
    window_height = min(800, max(1, int(screen_height * 0.85)))
    root.geometry(f"{window_width}x{window_height}")
    root.minsize(
        min(620, window_width),
        min(440, window_height)
    )

    style = ttk.Style()
    style.theme_use("clam")

    main = ttk.Frame(root, padding=15)
    main.pack(fill="both", expand=True)

    title = ttk.Label(
        main,
        text="iPhone Automation Controller",
        font=("Arial", 20, "bold")
    )
    title.pack(pady=10)

    content_frame = ttk.Frame(main)
    content_frame.pack(fill="both", expand=True)
    content_frame.grid_columnconfigure(1, weight=1)
    content_frame.grid_rowconfigure(0, weight=1)

    control_panel = ttk.Frame(content_frame, width=230)
    control_panel.grid(row=0, column=0, sticky="ns", padx=(0, 10))
    control_panel.grid_propagate(False)

    connection_frame = ttk.LabelFrame(
        control_panel,
        text="Serial Connection",
        padding=10
    )
    connection_frame.pack(fill="x", pady=(0, 8))

    port_combo = ttk.Combobox(
        connection_frame,
        state="readonly"
    )
    port_combo.pack(fill="x", pady=(0, 6))

    connection_buttons = ttk.Frame(connection_frame)
    connection_buttons.pack(fill="x")

    refresh_button = ttk.Button(
        connection_buttons,
        text="Refresh",
        command=refresh_ports
    )
    refresh_button.pack(side="left", fill="x", expand=True, padx=(0, 4))

    connect_button = ttk.Button(
        connection_buttons,
        text="CONNECT",
        command=toggle_connection
    )
    connect_button.pack(side="left", fill="x", expand=True, padx=(4, 0))

    position_frame = ttk.LabelFrame(
        control_panel,
        text="Machine Position",
        padding=10
    )
    position_frame.pack(fill="x", pady=8)

    position_var = tk.StringVar(
        value="X: 0.00 mm     Y: 0.00 mm"
    )
    ttk.Label(
        position_frame,
        textvariable=position_var,
        font=("Arial", 12, "bold")
    ).pack()

    movement_frame = ttk.LabelFrame(
        control_panel,
        text="Movement",
        padding=10
    )
    movement_frame.pack(fill="x", pady=8)

    feed_var = tk.DoubleVar(value=FEED_RATE)
    ttk.Label(
        movement_frame,
        text="Feed Rate (mm/min):"
    ).pack(anchor="w", pady=(0, 4))

    ttk.Entry(
        movement_frame,
        textvariable=feed_var
    ).pack(fill="x", pady=(0, 8))

    home_button = ttk.Button(
        movement_frame,
        text="HOME  (X0 Y0)",
        command=home_machine,
        state="disabled"
    )
    home_button.pack(fill="x")

    camera_frame = ttk.LabelFrame(
        control_panel,
        text="Camera Targeting",
        padding=10
    )
    camera_frame.pack(fill="x", pady=8)
    ttk.Button(
        camera_frame,
        text="Select camera and target",
        command=open_camera
    ).pack(fill="x")

    work_frame = ttk.LabelFrame(
        content_frame,
        text="Click Anywhere to Move XY",
        padding=8
    )
    work_frame.grid(row=0, column=1, sticky="nsew")

    canvas = tk.Canvas(
        work_frame,
        bg="white",
        highlightthickness=0
    )
    canvas.pack(fill="both", expand=True)
    canvas.bind("<Button-1>", canvas_click)
    canvas.bind("<Configure>", lambda event: draw_grid())

    status_var = tk.StringVar(
        value="Disconnected - select a COM port"
    )
    ttk.Label(
        control_panel,
        textvariable=status_var,
        foreground="blue",
        wraplength=210,
        justify="left"
    ).pack(fill="x", pady=5)

    refresh_ports()
    root.after_idle(draw_grid)
    root.protocol("WM_DELETE_WINDOW", close_app)
    root.mainloop()
