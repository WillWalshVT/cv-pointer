import cv2
import tkinter as tk
from PIL import Image, ImageTk

# Generates the 4 Aruco tags for the camera to pick up
marker_size = 120
border_size = 20
total_size = marker_size + 2*border_size

# Load aruco dict
aruco_dict = cv2.aruco.getPredefinedDictionary(cv2.aruco.DICT_4X4_50)

root = tk.Tk()
root.withdraw() # get rid of empty root window

screen_w = root.winfo_screenwidth()
screen_h = root.winfo_screenheight()

# Coordinates for each of the tags
corner_pos = {0: (0,0), 
              1: (screen_w - total_size, 0),
              2: (screen_w-total_size, screen_h-total_size),
              3: (0, screen_h-total_size)
              }

windows = []
images = []

for marker, (x,y) in corner_pos.items():
    #generate marker and add padding (required for aruco to work)
    marker_img = cv2.aruco.generateImageMarker(aruco_dict, marker, marker_size)
    bordered = cv2.copyMakeBorder(marker_img, border_size, border_size, border_size, border_size, cv2.BORDER_CONSTANT, value = 255)

    # place tags as always on top
    win = tk.Toplevel(root)
    win.overrideredirect(True)
    win.attributes("-topmost", True)
    win.geometry(f"{total_size}x{total_size}+{x}+{y}")

    tk_img = ImageTk.PhotoImage(Image.fromarray(bordered))
    images.append(tk_img)

    label = tk.Label(win, image=tk_img, borderwidth=0, highlightthickness=0)
    label.pack()
    windows.append(win)

print("displaying corner markers")
root.mainloop()