from ultralytics import YOLO
import cv2

model = YOLO("runs/detect/train/weights/best.pt")
cap = cv2.VideoCapture(0)

while cap.isOpened():
    ret, frame = cap.read()
    if not ret:
        # print("Can't receive frame (stream end?). Exiting ...")
        break

    result = model(frame)

    annotated_frame = result[0].plot()

    cv2.imshow('YOLO Inference', annotated_frame)
    
    if cv2.waitKey(1) & 0xFF == 27:  # Press 'ESC' to exit
        break
cap.release()
cv2.destroyAllWindows()