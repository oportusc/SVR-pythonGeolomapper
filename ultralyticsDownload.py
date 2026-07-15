from ultralytics import YOLO

if __name__ == '__main__':
    model = YOLO("yolov8n.pt")

    results = model.train(
        data="PolePerfil-2/data.yaml",
        epochs=100,
        imgsz=640,
        batch=8,
        device=0,
        workers=0,
    )