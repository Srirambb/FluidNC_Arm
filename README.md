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

The camera view must show the entire work area, and the camera must not move
after calibration. Recalibrate after moving the camera or changing cameras.
Camera targeting is disabled while the controller is disconnected, starting,
or already moving. The original XY work-area canvas and its click behavior are
unchanged.
