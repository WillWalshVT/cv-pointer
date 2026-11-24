import cv2
import numpy as np
import pyautogui
import time

#disable delay to run in real(ish) time
pyautogui.PAUSE = 0
pyautogui.FAILSAFE = False

# Config
#TODO need to move detection and math to phone side, or stream live video
vid_src = r"videos/vertical.mp4"
marker_size = 160 # 120 code + 2*20 padding
smoothing = 0.6 # value between 0 and 1 (needs tuning)

# Grab screen size
screen_w, screen_h = pyautogui.size()
smooth_x = screen_w // 2
smooth_y = screen_h // 2

# center coords for each of the markers (known)
half = marker_size/2
screen_pts = np.array([
    [half, half],                        # ID 0: Top-Left center
    [screen_w - half, half],             # ID 1: Top-Right center
    [screen_w - half, screen_h - half],  # ID 2: Bottom-Right center
    [half, screen_h - half]              # ID 3: Bottom-Left center
], dtype=np.float32)

# Init aruco detector
aruco_dict = cv2.aruco.getPredefinedDictionary(cv2.aruco.DICT_4X4_50)
detector = cv2.aruco.ArucoDetector(aruco_dict, cv2.aruco.DetectorParameters())

#TODO temporary grabbing image frames, need to move to phone
cap = cv2.VideoCapture(vid_src)

try:
    #TODO make while true or while paired
    while cap.isOpened():
        ret, frame = cap.read()
        if not ret:
            break

        h, w, _ = frame.shape
        vid_center = np.array([[[w/2.0, h/2.0]]], dtype=np.float32)

        #temp draw crosshair on video to help in debug
        cv2.drawMarker(frame, (w//2, h//2), (255, 0, 0), cv2.MARKER_CROSS, 20, 2)

        #get corners
        corners, ids, _ = detector.detectMarkers(frame)

        if ids is not None:
            cv2.aruco.drawDetectedMarkers(frame, corners, ids)
            ids_flat = ids.flatten()

            if all(m_id in ids_flat for m_id in range(4)):
                cam_pts = []
                
                # loop through detected corners (assuming all 4 are detected) 
                # strict clockwise order: 0 -> 1 -> 2 -> 3
                for m_id in range(4):
                    # Find the exact index where ID == m_id without double brackets
                    matches = np.flatnonzero(ids_flat == m_id)
                    idx = int(matches.item(0))
                    
                    # Reshape marker corners to (4, 2) and average them to get the center
                    marker_corners = corners[idx].reshape(4, 2)
                    center = np.mean(marker_corners, axis=0)
                    cam_pts.append(center)
                
                cam_pts = np.array(cam_pts, dtype= np.float32)

                #Draw polygon around corners for debug
                cv2.polylines(frame, [cam_pts.astype(int)], True, (0, 255, 0), 2)

                #compute homography to map video to coordinates to move mouse
                H, _ = cv2.findHomography(cam_pts, screen_pts)

                if H is not None:
                    # project center of video onto monitor
                    mapped_pt = cv2.perspectiveTransform(vid_center, H)

                    # find target, clip to stay within monitor
                    target_x = np.clip(mapped_pt[0][0][0], 0, screen_w - 1)
                    target_y = np.clip(mapped_pt[0][0][1], 0, screen_h - 1)

                    # apply smoothing to avoid jiggling
                    smooth_x = (smoothing*target_x) + ((1-smoothing)*smooth_x)
                    smooth_y = (smoothing*target_y) + ((1-smoothing)*smooth_y)

                    pyautogui.moveTo(int(smooth_x), int(smooth_y))
                    time.sleep(0.1)

        cv2.imshow("Monitor tracker", frame)
        if cv2.waitKey(10) & 0xFF == ord('q'):
            break

    
finally:
    #clean up on break
    cap.release()
    cv2.destroyAllWindows()
