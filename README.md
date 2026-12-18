# iPhone Automation Controller

## Setup

Install the Python dependencies and start the app:

```powershell
python -m pip install -r requirements.txt
python main.py
```

## Camera targeting

1. Select **Select camera and target**, refresh the camera list, and start the
   fixed overhead camera.
2. Select **Calibrate work area** and click the visible work-area corners in
   this order: top-left, top-right, bottom-right, bottom-left. The existing XY
   work area remains 34 × 34 mm; the camera calibration maps its four corners
   to that same area.
3. Connect the robot controller. Click the intended target inside the
   calibrated camera view to send its XY position to the controller.
4. Use the X/Y offset controls for small machine-coordinate corrections, then
   choose **Apply offsets**. Positive offsets add to the mapped coordinate;
   negative offsets subtract from it. Results remain limited to the configured
   work area.
5. Choose **Save profile** to save the corners and offsets as a JSON profile.
   The latest saved profile is restored automatically the next time the same
   camera at the same resolution is started. Use **Load profile** to load a
   previously saved JSON profile explicitly.

The camera view must show the entire work area, and the camera must not move
after calibration. Recalibrate after moving the camera or changing cameras.
Camera targeting is disabled while the controller is disconnected, starting,
or already moving. The original XY work-area canvas and its click behavior are
unchanged.
