import argparse
import json
import os
import subprocess
import sys
import time
import cv2
from collections import defaultdict
from datetime import datetime, timezone


def log_event(log_file, level, event, **kwargs):
    entry = {"ts": datetime.now(timezone.utc).isoformat(), "level": level, "event": event, **kwargs}
    log_file.write(json.dumps(entry) + "\n")
    log_file.flush()


def reencode_to_h264(raw_path, output_path, log_file):
    """Re-encodea el mp4v intermedio a H.264 con ffmpeg y borra el intermedio."""
    try:
        subprocess.run(
            ["ffmpeg", "-y", "-i", raw_path, "-c:v", "libx264", "-crf", "23", "-preset", "fast", output_path],
            check=True, capture_output=True,
        )
        os.remove(raw_path)
        log_event(log_file, "info", "annotated_video_reencoded", path=output_path)
    except Exception as e:
        log_event(log_file, "warn", "annotated_video_reencode_failed", error=str(e))
        # Fallback: dejar el mp4v intermedio como resultado final para no perder el video.
        os.replace(raw_path, output_path)


def main():
    parser = argparse.ArgumentParser(description="Detecta y trackea postes en un video con YOLOv8.")
    parser.add_argument("--video",          required=True,              help="Ruta al MP4 de entrada.")
    parser.add_argument("--output-json",    required=True,              help="Ruta donde escribir output.json.")
    parser.add_argument("--output-video",   default=None,               help="Ruta donde escribir el MP4 anotado (opcional).")
    parser.add_argument("--frames-dir",     required=True,              help="Carpeta para los JPGs de referencia.")
    parser.add_argument("--log",            required=True,              help="Ruta del log estructurado JSON-per-line.")
    parser.add_argument("--model",          required=True,              help="Ruta al modelo .pt fine-tuned.")
    parser.add_argument("--tracker",        default="botsort",          help="botsort | bytetrack")
    parser.add_argument("--confidence",     type=float, default=0.5,    help="Confianza mínima (0-1).")
    parser.add_argument("--frame-skip",     type=int,   default=1,      help="Procesar 1 de cada N frames.")
    parser.add_argument("--inference-size", type=int,   default=640,    help="Resolución de inferencia YOLO.")
    parser.add_argument("--warmup-seconds", type=int,   default=2,      help="Segundos iniciales a descartar.")
    parser.add_argument("--bbox-padding",   type=float, default=0.10,   help="Padding alrededor del bbox al recortar JPG.")
    parser.add_argument("--jpeg-quality",   type=int,   default=85,     help="Calidad del JPG de referencia (1-100).")
    parser.add_argument("--progress-every", type=int,   default=30,     help="Frames entre cada PROGRESS: en stdout.")
    parser.add_argument("--debug",          action="store_true",        help="Logging verboso, conserva archivos intermedios.")
    args = parser.parse_args()

    os.makedirs(args.frames_dir, exist_ok=True)

    log_file = open(args.log, "w", encoding="utf-8")
    start_time = time.time()

    log_event(log_file, "info", "start", videoPath=args.video, modelPath=args.model)

    # ── Abrir video ───────────────────────────────────────────────────────────
    cap = cv2.VideoCapture(args.video)
    if not cap.isOpened():
        print(f"[ERROR] No se pudo abrir el video: {args.video}", file=sys.stderr)
        log_file.close()
        sys.exit(2)

    fps          = cap.get(cv2.CAP_PROP_FPS) or 30.0
    width        = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
    height       = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
    duration_ms  = int(total_frames / fps * 1000) if fps > 0 else 0
    warmup_frames = int(args.warmup_seconds * fps)

    # ── Cargar modelo ─────────────────────────────────────────────────────────
    try:
        from ultralytics import YOLO
        model = YOLO(args.model)
    except Exception as e:
        print(f"[ERROR] No se pudo cargar el modelo: {e}", file=sys.stderr)
        cap.release()
        log_file.close()
        sys.exit(3)

    log_event(log_file, "info", "model_loaded",
              elapsedMs=int((time.time() - start_time) * 1000))

    tracker_cfg = f"{args.tracker}.yaml"

    # ── Video anotado (opcional) ──────────────────────────────────────────────
    # opencv-python-headless no trae el encoder H.264 (licencia), así que se escribe
    # con mp4v a un archivo intermedio y se re-encodea a H.264 con ffmpeg al final
    # (mucho más liviano, clave para no llenar el disco en despliegues de larga vida).
    video_writer = None
    annotated_raw_path = None
    if args.output_video:
        os.makedirs(os.path.dirname(args.output_video), exist_ok=True)
        annotated_raw_path = args.output_video + ".raw.mp4"
        video_writer = cv2.VideoWriter(
            annotated_raw_path,
            cv2.VideoWriter_fourcc(*"mp4v"),
            fps,
            (width, height),
        )

    # track_id → lista de mediciones
    track_measurements = defaultdict(list)
    # track_id → mejor frame (mayor confianza) con su imagen
    track_best = {}

    frame_num       = -1
    processed_count = 0

    print("PROGRESS: 0", flush=True)

    # ── Loop principal ────────────────────────────────────────────────────────
    try:
        while True:
            offset_ms = cap.get(cv2.CAP_PROP_POS_MSEC)
            ret, frame = cap.read()
            if not ret:
                break

            frame_num += 1

            if frame_num < warmup_frames:
                continue

            if (frame_num - warmup_frames) % args.frame_skip != 0:
                continue

            results = model.track(
                frame,
                persist=True,
                conf=args.confidence,
                imgsz=args.inference_size,
                tracker=tracker_cfg,
                verbose=False,
            )
            processed_count += 1

            if video_writer is not None:
                video_writer.write(results[0].plot())

            detections_this_frame = 0

            if results and results[0].boxes is not None and results[0].boxes.id is not None:
                boxes  = results[0].boxes
                names  = results[0].names  # {0: 'PolePerfil', ...}
                for i in range(len(boxes)):
                    cls_id   = int(boxes.cls[i].item())
                    cls_name = names.get(cls_id, '').lower()
                    # Ignorar clases que no sean postes
                    if cls_name not in ('pole', 'poleperfil', 'poste'):
                        continue
                    track_id = int(boxes.id[i].item())
                    conf     = float(boxes.conf[i].item())
                    x1, y1, x2, y2 = [round(v, 1) for v in boxes.xyxy[i].tolist()]

                    track_measurements[track_id].append({
                        "frameNumber": frame_num,
                        "offsetMs":    round(offset_ms),
                        "confidence":  round(conf, 4),
                        "bbox":        [x1, y1, x2, y2],
                    })
                    detections_this_frame += 1

                    if track_id not in track_best or conf > track_best[track_id]["confidence"]:
                        track_best[track_id] = {
                            "frameNumber": frame_num,
                            "offsetMs":    round(offset_ms),
                            "confidence":  conf,
                            "bbox":        [x1, y1, x2, y2],
                            "frame_img":   frame.copy(),
                        }

                    if args.debug:
                        log_event(log_file, "debug", "detection",
                                  frame=frame_num, trackId=track_id,
                                  confidence=round(conf, 4),
                                  bbox=[x1, y1, x2, y2])

            if detections_this_frame > 0 or args.debug:
                log_event(log_file, "info", "frame",
                          frame=frame_num,
                          detections=detections_this_frame,
                          elapsedMs=int((time.time() - start_time) * 1000))

            # Emitir progreso
            if processed_count % args.progress_every == 0 and total_frames > 0:
                progress = min(int(frame_num / total_frames * 100), 99)
                print(f"PROGRESS: {progress}", flush=True)

    except MemoryError:
        print("[ERROR] Out of memory durante inferencia.", file=sys.stderr)
        cap.release()
        if video_writer is not None:
            video_writer.release()
            if annotated_raw_path and os.path.exists(annotated_raw_path):
                os.remove(annotated_raw_path)
        log_file.close()
        sys.exit(4)
    except Exception as e:
        msg = str(e).lower()
        if "out of memory" in msg or "cuda" in msg:
            print(f"[ERROR] GPU OOM: {e}", file=sys.stderr)
            cap.release()
            if video_writer is not None:
                video_writer.release()
                if annotated_raw_path and os.path.exists(annotated_raw_path):
                    os.remove(annotated_raw_path)
            log_file.close()
            sys.exit(4)
        print(f"[ERROR] Error inesperado en frame {frame_num}: {e}", file=sys.stderr)
        cap.release()
        if video_writer is not None:
            video_writer.release()
            if annotated_raw_path and os.path.exists(annotated_raw_path):
                os.remove(annotated_raw_path)
        log_file.close()
        sys.exit(2)

    cap.release()
    if video_writer is not None:
        video_writer.release()
        reencode_to_h264(annotated_raw_path, args.output_video, log_file)

    # ── Guardar frames de referencia y construir output ───────────────────────
    poles = []
    for track_id, measurements in track_measurements.items():
        best = track_best[track_id]
        img  = best["frame_img"]
        h, w = img.shape[:2]
        x1, y1, x2, y2 = best["bbox"]

        pad_x = (x2 - x1) * args.bbox_padding
        pad_y = (y2 - y1) * args.bbox_padding
        cx1 = max(0, int(x1 - pad_x))
        cy1 = max(0, int(y1 - pad_y))
        cx2 = min(w, int(x2 + pad_x))
        cy2 = min(h, int(y2 + pad_y))

        ref_path = os.path.join(args.frames_dir, f"pole_{track_id}.jpg")
        cv2.imwrite(ref_path, img[cy1:cy2, cx1:cx2],
                    [cv2.IMWRITE_JPEG_QUALITY, args.jpeg_quality])

        log_event(log_file, "info", "reference_frame_saved",
                  trackId=track_id, frame=best["frameNumber"], path=ref_path)

        frame_nums = [m["frameNumber"] for m in measurements]
        poles.append({
            "trackId":                    track_id,
            "firstFrameNum":              min(frame_nums),
            "lastFrameNum":               max(frame_nums),
            "referenceFramePath":         ref_path,
            "referenceFrameFrameNum":     best["frameNumber"],
            "referenceFrameConfidence":   round(best["confidence"], 4),
            "measurements":               measurements,
        })

    elapsed_ms = int((time.time() - start_time) * 1000)

    output = {
        "schemaVersion": "1.0",
        "videoMetadata": {
            "durationMs":      duration_ms,
            "fps":             round(fps, 2),
            "width":           width,
            "height":          height,
            "totalFrames":     total_frames,
            "processedFrames": processed_count,
        },
        "processingMetadata": {
            "modelPath":           args.model,
            "tracker":             args.tracker,
            "confidenceThreshold": args.confidence,
            "frameSkip":           args.frame_skip,
            "inferenceSize":       args.inference_size,
            "warmupSeconds":       args.warmup_seconds,
            "elapsedMs":           elapsed_ms,
        },
        "poles": poles,
    }

    with open(args.output_json, "w", encoding="utf-8") as f:
        json.dump(output, f, indent=2)

    log_event(log_file, "info", "end",
              totalFrames=total_frames,
              polesDetected=len(poles),
              totalElapsedMs=elapsed_ms)
    log_file.close()

    print("PROGRESS: 100", flush=True)
    sys.exit(0)


if __name__ == "__main__":
    main()
