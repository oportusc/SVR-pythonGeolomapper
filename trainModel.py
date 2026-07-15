from ultralytics import YOLO

custom_model = YOLO("runs/detect/train/weights/best.pt")

res = custom_model("Street-Pole-Detection-1/test/images")

res[1].show()