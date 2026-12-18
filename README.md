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
3. Connect the robot controller, then select **Calibrate 3x3 grid**. The arm
   visits nine points inside the work area, 3 mm in from each edge. Keep the
   red mark visible; the camera outlines it while calibration is running.
   The app learns the camera-to-machine mapping and saves it as the default
   profile automatically. Use **Cancel grid** to stop after the current move.
4. Click the intended target inside the camera view. Normal clicks use the
   learned mapping and do not track or correct against the red mark.
5. Use the X/Y offset controls for any small additional machine-coordinate
   correction, then choose **Apply offsets**. Positive offsets add to the
   mapped coordinate; negative offsets subtract from it. Results remain
   limited to the configured work area.
6. Choose **Save profile** to save the corners and offsets as a JSON profile.
   The learned grid points are included. The latest saved profile is restored
   automatically the next time the same camera at the same resolution is
   started. Use **Load profile** to load a previously saved JSON profile
   explicitly.

The camera view must show the entire work area, and the camera must not move
after calibration. Recalibrate after moving the camera or changing cameras.
Camera targeting is disabled while the controller is disconnected, starting,
or already moving. Grid calibration physically moves the arm; clear the path
and use a conservative feed rate for the first run. Older profiles without
learned grid points remain usable with their original corner mapping. The
original XY work-area canvas and its click behavior are unchanged.
