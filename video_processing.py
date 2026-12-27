try:
    import cv2
    CV2_IMPORT_ERROR = None
except ImportError as import_error:
    cv2 = None
    CV2_IMPORT_ERROR = import_error
import logging
import os
import shutil
import subprocess
import glob
import math
import json
import sys
import time
import threading
import tempfile
import re
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
from typing import List, Dict, Any, Optional, Tuple, Union
from PIL import Image, ImageStat

# --- Optional Dependency Handling ---
try:
    from scenedetect import open_video, SceneManager, FrameTimecode, StatsManager
    from scenedetect.detectors import ContentDetector
    SCENEDETECT_AVAILABLE = True
except ImportError:
    SCENEDETECT_AVAILABLE = False

FFMPEG_BIN = 'ffmpeg'
FFPROBE_BIN = 'ffprobe'
FFPLAY_BIN = 'ffplay'


def recovered_frame_matches_scene(frame, scene):
    decoded_at = frame.get('decoded_timestamp_sec')
    start = scene.get('scene_start_sec')
    end = scene.get('scene_end_sec')
    if decoded_at is None or start is None or end is None:
        return True
    return float(start) <= decoded_at < float(end)


def _ensure_cv2_available(logger: Optional[logging.Logger] = None):
    """Raise a clear runtime error when OpenCV is unavailable."""
    if cv2 is not None:
        return

    message = (
        "OpenCV (cv2) is required for video operations but failed to import. "
        f"Original error: {CV2_IMPORT_ERROR}"
    )
    if logger:
        logger.error(message)
    raise RuntimeError(message)

class VideoUtils:
    """Static utilities for system checks and FFmpeg capability probing."""
    
    _gpu_checked: Optional[bool] = None
    _zscale_checked: Optional[bool] = None

    @staticmethod
    def get_startup_info():
        """Suppress console windows on Windows."""
        if os.name == 'nt':
            startupinfo = subprocess.STARTUPINFO()
            startupinfo.dwFlags |= subprocess.STARTF_USESHOWWINDOW
            return startupinfo
        return None

    @staticmethod
    @lru_cache(maxsize=4)
    def frame_sync_args(executable, mode):
        """FFmpeg replaced the global -vsync option with -fps_mode."""
        try:
            help_result = subprocess.run(
                [executable, '-hide_banner', '-h', 'full'], capture_output=True,
                startupinfo=VideoUtils.get_startup_info(), timeout=10,
            )
            if help_result.returncode == 0 and re.search(rb'^-fps_mode\b', help_result.stdout, re.MULTILINE):
                return ['-fps_mode', mode]
        except (OSError, subprocess.TimeoutExpired):
            pass
        return ['-vsync', '0' if mode == 'passthrough' else mode]

    @staticmethod
    def check_ffmpeg_gpu(logger: logging.Logger) -> bool:
        """Checks if ffmpeg supports CUDA (NVDEC). Cached."""
        if VideoUtils._gpu_checked is not None:
            return VideoUtils._gpu_checked

        if not shutil.which(FFMPEG_BIN):
            VideoUtils._gpu_checked = False
            return False
            
        try:
            result = subprocess.run(
                [FFMPEG_BIN, '-hwaccels'], 
                capture_output=True, 
                text=True, 
                startupinfo=VideoUtils.get_startup_info(), 
                timeout=5
            )
            VideoUtils._gpu_checked = 'cuda' in result.stdout
            if VideoUtils._gpu_checked:
                logger.debug("FFmpeg supports CUDA (NVDEC).")
        except Exception:
            VideoUtils._gpu_checked = False
            
        return VideoUtils._gpu_checked

    @staticmethod
    def check_ffmpeg_zscale(logger: logging.Logger) -> bool:
        """Checks if ffmpeg has zscale support. Cached."""
        if VideoUtils._zscale_checked is not None:
            return VideoUtils._zscale_checked

        if not shutil.which(FFMPEG_BIN):
            VideoUtils._zscale_checked = False
            return False

        try:
            result = subprocess.run(
                [FFMPEG_BIN, '-filters'], 
                capture_output=True, 
                text=True, 
                startupinfo=VideoUtils.get_startup_info(), 
                timeout=5
            )
            VideoUtils._zscale_checked = 'zscale' in result.stdout
            if VideoUtils._zscale_checked:
                logger.debug("FFmpeg supports zscale filter.")
        except Exception:
            VideoUtils._zscale_checked = False
            
        return VideoUtils._zscale_checked

    @staticmethod
    def run_ffmpeg_command(cmd: List[str], logger: logging.Logger,
                           cancel_event=None, timeout: Optional[float] = None) -> bool:
        return VideoUtils.run_ffmpeg_command_with_control(cmd, logger, cancel_event, timeout)

    @staticmethod
    def stop_ffmpeg_process(process):
        # Windows package-manager shims can launch FFmpeg as a child process.
        # Killing only the shim leaves the child holding the output pipes open.
        if os.name == 'nt' and process.poll() is None:
            try:
                subprocess.run(['taskkill', '/PID', str(process.pid), '/T', '/F'],
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                               startupinfo=VideoUtils.get_startup_info(), timeout=5)
            except (OSError, subprocess.TimeoutExpired):
                pass
        if process.poll() is None:
            process.kill()

    @staticmethod
    def run_ffmpeg_command_with_control(cmd: List[str], logger: logging.Logger,
                                        cancel_event=None, timeout: Optional[float] = None, captured_output=None) -> bool:
        process = None
        try:
            process = subprocess.Popen(
                cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                startupinfo=VideoUtils.get_startup_info()
            )
            deadline = time.monotonic() + (timeout or 3600)
            while True:
                if cancel_event is not None and cancel_event.is_set():
                    VideoUtils.stop_ffmpeg_process(process)
                    process.communicate()
                    logger.info("FFmpeg cancelled. Command: %s", ' '.join(cmd))
                    return False
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    VideoUtils.stop_ffmpeg_process(process)
                    process.communicate()
                    logger.error("FFmpeg timed out after %ss. Command: %s", timeout or 3600, ' '.join(cmd))
                    return False
                try:
                    stdout, stderr = process.communicate(timeout=min(0.25, remaining))
                    break
                except subprocess.TimeoutExpired:
                    continue
            if process.returncode == 0:
                if captured_output is not None:
                    captured_output['stdout'] = stdout
                    captured_output['stderr'] = stderr
                return True
            err_msg = (stderr or b'').decode('utf-8', errors='replace') if isinstance(stderr, bytes) else str(stderr or '')
            logger.error("FFmpeg failed.\nCommand: %s\nError tail: %s", ' '.join(cmd), "\n".join(err_msg.splitlines()[-10:]))
            return False
        except Exception as e:
            logger.error("Execution error: %s", e)
            return False
        finally:
            if process is not None:
                if process.poll() is None:
                    VideoUtils.stop_ffmpeg_process(process)
                process.communicate()


class VideoExtractor:
    def __init__(self, video_path: str, logger: Optional[logging.Logger] = None):
        _ensure_cv2_available(logger)
        self.video_path = video_path
        self.video_filename = os.path.basename(video_path)
        self.logger = logger or logging.getLogger(__name__)
        self._cap: Optional[cv2.VideoCapture] = None
        self._is_hdr_confirmed = None
        self._hdr_transfer = None
        self._display_aspect_ratio: Optional[float] = None
        
        if not os.path.exists(video_path):
            raise FileNotFoundError(f"Video file not found: {video_path}")

    def __enter__(self):
        self._cap = cv2.VideoCapture(self.video_path)
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        if self._cap: self._cap.release()

    @property
    def properties(self) -> Tuple[float, float, int]:
        cap = self._cap
        local_open = False
        if not cap or not cap.isOpened():
            cap = cv2.VideoCapture(self.video_path)
            local_open = True
        try:
            if not cap.isOpened(): return 24.0, 0.0, 0
            fps = cap.get(cv2.CAP_PROP_FPS)
            if fps <= 0: fps = 24.0
            frames = cap.get(cv2.CAP_PROP_FRAME_COUNT)
            return fps, frames / fps, int(frames)
        finally:
            if local_open: cap.release()

    @property
    def display_aspect_ratio(self) -> Optional[float]:
        """Return the stream's display aspect ratio, including anamorphic SAR."""
        cached_ratio = getattr(self, '_display_aspect_ratio', None)
        if cached_ratio is not None:
            return cached_ratio
        if not shutil.which(FFPROBE_BIN):
            return None

        cmd = [
            FFPROBE_BIN, '-v', 'error', '-select_streams', 'v:0',
            '-show_entries', 'stream=width,height,sample_aspect_ratio,display_aspect_ratio',
            '-of', 'json', self.video_path,
        ]
        try:
            result = subprocess.run(
                cmd, capture_output=True, text=True,
                startupinfo=VideoUtils.get_startup_info(), timeout=10,
            )
            stream = json.loads(result.stdout).get('streams', [{}])[0]

            # DAR is authoritative when present. Otherwise calculate it from
            # coded dimensions and SAR (important for DVD-era 720x480 video).
            ratio_text = stream.get('display_aspect_ratio')
            if ratio_text and ratio_text != 'N/A' and ':' in ratio_text:
                numerator, denominator = ratio_text.split(':', 1)
                ratio = float(numerator) / float(denominator)
            else:
                width = float(stream.get('width') or 0)
                height = float(stream.get('height') or 0)
                sar = stream.get('sample_aspect_ratio')
                if not (width > 0 and height > 0):
                    return None
                sar_ratio = 1.0
                if sar and sar != 'N/A' and ':' in sar:
                    sar_num, sar_den = sar.split(':', 1)
                    sar_ratio = float(sar_num) / float(sar_den)
                ratio = (width / height) * sar_ratio

            self._display_aspect_ratio = ratio if ratio > 0 else None
        except (OSError, ValueError, TypeError, json.JSONDecodeError, IndexError, ZeroDivisionError):
            self._display_aspect_ratio = None
        return self._display_aspect_ratio

    def detect_hdr(self) -> bool:
        """
        Detects if video is HDR based on color transfer/primaries.
        A Main 10 profile alone does not distinguish HDR from 10-bit SDR.
        """
        if self._is_hdr_confirmed is not None:
            return self._is_hdr_confirmed

        if not shutil.which(FFPROBE_BIN): 
            self._is_hdr_confirmed = False
            return False
        
        cmd = [
            FFPROBE_BIN, '-v', 'error', '-select_streams', 'v:0',
            '-show_entries', 'stream=color_transfer,color_space,color_primaries',
            '-of', 'json', self.video_path
        ]
        try:
            res = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                startupinfo=VideoUtils.get_startup_info(),
                timeout=10,
            )
            data = json.loads(res.stdout)
            streams = data.get('streams', [])
            if not streams: 
                self._is_hdr_confirmed = False
                return False
            
            s = streams[0]
            transfer = s.get('color_transfer', '').lower()
            primaries = s.get('color_primaries', '').lower()
            
            self._hdr_transfer = ('arib-std-b67' if 'arib-std-b67' in transfer else
                                  'smpte2084' if 'smpte2084' in transfer else None)
            is_hdr = self._hdr_transfer is not None
            
            self._is_hdr_confirmed = is_hdr
            return is_hdr
        except subprocess.TimeoutExpired:
            self.logger.warning("FFprobe timed out while checking HDR metadata for %s", self.video_path)
            self._is_hdr_confirmed = False
            return False
        except Exception:
            self._is_hdr_confirmed = False
            return False

    def detect_hdr_type(self) -> str:
        """Return PQ, HLG, or SDR based on the stream transfer characteristic."""
        self.detect_hdr()
        if self._hdr_transfer == 'arib-std-b67':
            return 'HLG'
        if self._hdr_transfer == 'smpte2084':
            return 'PQ'
        return 'SDR'

    def extract_single_frame(self, timestamp_sec: float) -> Optional[Any]:
        if self.detect_hdr():
            with tempfile.TemporaryDirectory(prefix='movieprint_hdr_edit_') as directory:
                frames = self.extract_timestamps_optimized([timestamp_sec], directory, hdr_tonemap=True)
                return cv2.imread(frames[0]['frame_path']) if frames else None
        cap = self._cap
        local_open = False
        if not cap or not cap.isOpened():
            cap = cv2.VideoCapture(self.video_path)
            local_open = True
        try:
            if not cap.isOpened(): return None
            cap.set(cv2.CAP_PROP_POS_MSEC, timestamp_sec * 1000)
            ret, frame = cap.read()
            return frame if ret else None
        finally:
            if local_open: cap.release()

    def _build_hdr_filter_chain(self, hdr_algorithm: str, hdr_type: Optional[str] = None) -> str:
        has_zscale = VideoUtils.check_ffmpeg_zscale(self.logger)
        algo = hdr_algorithm.lower() if hdr_algorithm else 'hable'
        
        pre_filter = "format=p010le"

        if has_zscale:
            return (
                f"{pre_filter},"
                f"zscale=tin={'arib-std-b67' if hdr_type == 'HLG' or self._hdr_transfer == 'arib-std-b67' else 'smpte2084'}:pin=bt2020:rin=tv:t=linear:npl=100,format=gbrpf32le,"
                f"tonemap=tonemap={algo}:desat=0,"
                "zscale=p=bt709:m=bt709:t=bt709:r=tv,format=yuv420p"
            )
        else:
            self.logger.warning("Zscale missing. Using native 'tonemap' fallback filter.")
            return (
                f"{pre_filter},"
                "scale=in_color_matrix=bt2020:out_color_matrix=bt2020:out_range=tv,"
                "format=gbrp16le,"
                f"tonemap=tonemap={algo}:desat=0,"
                "format=yuv420p"
            )

    def extract_timestamps_optimized(self, timestamps: List[float], output_folder: str, ext: str = "jpg",
                                      fast_preview: bool = False, hdr_tonemap: bool = False, hdr_algorithm: str = 'hable',
                                      cancel_event=None, *, recover_tail=True) -> List[Dict[str, Any]]:
        """
        Extracts frames using FFmpeg Seeking (-ss).
        Handles BOTH SDR and HDR content.
        """
        if not shutil.which(FFMPEG_BIN):
            self.logger.error("FFmpeg not found.")
            return []

        Path(output_folder).mkdir(parents=True, exist_ok=True)
        
        fps, _, frame_count = self.properties
        if fps <= 0: fps = 24.0
        total_frames = len(timestamps)
        display_aspect_ratio = self.display_aspect_ratio

        # Safety Lock for HDR Tone Mapping
        use_gpu = False
        gpu_preference = os.getenv("PYMOVIEPRINT_TIMESTAMP_GPU", "").strip().lower()
        gpu_disabled = gpu_preference in {"0", "false", "no", "off"}
        gpu_enabled = gpu_preference in {"1", "true", "yes", "on"}
        prefer_gpu = gpu_enabled or (total_frames == 1 and not gpu_disabled)

        if not hdr_tonemap and prefer_gpu and VideoUtils.check_ffmpeg_gpu(self.logger):
             use_gpu = True
             # Log once per batch to avoid spam
             if hasattr(self, '_logged_gpu'): pass
             else: 
                 self.logger.info("  >> GPU Acceleration Enabled.")
                 self._logged_gpu = True
        elif hdr_tonemap:
             # GPU must be disabled for tone mapping to work reliably
             pass

        hdr_type = self.detect_hdr_type() if hdr_tonemap else None
        hdr_filters = self._build_hdr_filter_chain(hdr_algorithm, hdr_type) if hdr_tonemap else ""
        
        filters = [hdr_filters] if hdr_tonemap else []
        if fast_preview:
            filters.append("scale=480:-1")
        if not hdr_tonemap:
            filters.append("format=yuv420p")
        vf_filter = ",".join(filters)
        q_scale = '5' if fast_preview else '2'
        # Use still-image encoders that can close cleanly on an empty seek.
        # Decode WebP intermediates as PNG so this also works with FFmpeg
        # builds without libwebp or with only an animated WebP encoder.
        webp = ext.lower() == 'webp'
        if ext.lower() in {'jpg', 'jpeg'}:
            image_options = ['-pix_fmt', 'yuvj420p']
        else:
            image_options = []
        image_options += ['-q:v', q_scale, '-f', 'image2']

        def cancelled():
            return cancel_event is not None and cancel_event.is_set()

        def frame_path(i, ts):
            return os.path.join(output_folder, f"thumb_{i:03d}_ts{ts:.2f}.{ext}")

        def metadata(i, ts, frame_number):
            return {
                'frame_path': frame_path(i, ts),
                'frame_number': frame_number,
                'timestamp_sec': ts,
                'video_filename': self.video_filename,
                'video_path': os.path.abspath(self.video_path),
                **({'aspect_ratio': display_aspect_ratio} if display_aspect_ratio else {}),
            }

        def extract_one(i, ts):
            if cancelled():
                return None, False
            if not fast_preview:
                self.logger.info(f"  ... Extracting frame {i+1}/{total_frames} at {ts:.2f}s ...")
            final_path = frame_path(i, ts)
            Path(final_path).unlink(missing_ok=True)
            decoded_path = final_path + '.png' if webp else final_path
            if webp:
                Path(decoded_path).unlink(missing_ok=True)
            
            cmd = [FFMPEG_BIN, '-xerror']
            if use_gpu:
                cmd.extend(['-hwaccel', 'cuda'])

            # Input Seeking: Fast and precise
            cmd.extend(['-ss', str(ts)])
            cmd.extend(['-i', self.video_path])

            cmd.extend([
                '-frames:v', '1',
                '-vf', vf_filter,
                *image_options,
                decoded_path,
                '-y', '-hide_banner', '-loglevel', 'error'
            ])

            try:
                if not VideoUtils.run_ffmpeg_command(cmd, self.logger, cancel_event=cancel_event):
                    if not use_gpu or cancelled():
                        return None, False
                    # FFmpeg can list CUDA even when the host has no usable driver.
                    self.logger.warning("CUDA frame extraction failed. Retrying on CPU.")
                    Path(decoded_path).unlink(missing_ok=True)
                    cpu_cmd = cmd[:2] + cmd[4:]  # omit the -hwaccel cuda pair
                    if not VideoUtils.run_ffmpeg_command(cpu_cmd, self.logger, cancel_event=cancel_event):
                        return None, False
                if not os.path.isfile(decoded_path):
                    return None, True
                if webp:
                    with Image.open(decoded_path) as frame:
                        frame.save(final_path, lossless=True)
                return metadata(i, ts, int(ts * fps)), False
            finally:
                if webp:
                    Path(decoded_path).unlink(missing_ok=True)

        max_workers = 1
        if total_frames > 1 and not use_gpu and not hdr_tonemap:
            env_workers = os.getenv("PYMOVIEPRINT_FFMPEG_WORKERS")
            if env_workers:
                try:
                    max_workers = max(1, int(env_workers))
                except ValueError:
                    self.logger.warning("Ignoring invalid PYMOVIEPRINT_FFMPEG_WORKERS value: %s", env_workers)
            else:
                max_workers = min(4, total_frames, os.cpu_count() or 1)

        if max_workers == 1:
            attempts = [extract_one(i, ts) for i, ts in enumerate(timestamps)]
        else:
            self.logger.info(f"  Extracting frames with {max_workers} parallel FFmpeg workers.")
            with ThreadPoolExecutor(max_workers=max_workers) as executor:
                futures = [executor.submit(extract_one, i, ts) for i, ts in enumerate(timestamps)]
                attempts = [future.result() for future in futures]

        results = [item for item, _ in attempts]
        missing = [(i, timestamps[i]) for i, (_, empty_seek) in enumerate(attempts) if empty_seek]
        if missing and recover_tail and not cancelled():
            # Average FPS can't locate EOF on VFR sources. Recover the actual
            # last decoded image once, then fill only requests past its PTS.
            with tempfile.TemporaryDirectory(dir=output_folder) as tail_dir:
                tail_path = os.path.join(tail_dir, 'last.png' if webp else f"last.{ext}")
                last_pts = self._extract_video_tail(tail_path, vf_filter, image_options, cancel_event)
                if last_pts is not None:
                    if webp:
                        with Image.open(tail_path) as frame:
                            tail_path = os.path.join(tail_dir, 'last.webp')
                            frame.save(tail_path, lossless=True)
                    last_number = frame_count - 1 if frame_count > 0 else round(last_pts * fps)
                    for i, ts in missing:
                        if cancelled():
                            break
                        if ts >= last_pts:
                            self.logger.info("  Using final frame at %.3fs for request at %.3fs.", last_pts, ts)
                            shutil.copyfile(tail_path, frame_path(i, ts))
                            results[i] = metadata(i, ts, last_number)
                            results[i]['decoded_timestamp_sec'] = last_pts

        return sorted((item for item in results if item is not None), key=lambda item: item['timestamp_sec'])

    def _extract_video_tail(self, output_path, vf_filter, image_options, cancel_event):
        """Decode to EOF and return the last image's presentation time."""
        # Prefer a short tail seek. Container duration can include trailing
        # audio, or seeking may be unsupported, so allow a full decode retry.
        for seek in (['-sseof', '-2'], []):
            if cancel_event is not None and cancel_event.is_set():
                return None
            Path(output_path).unlink(missing_ok=True)
            output = {}
            cmd = [
                FFMPEG_BIN, '-xerror', '-hide_banner', '-nostats', '-loglevel', 'info',
                '-copyts', '-start_at_zero', *seek, '-i', self.video_path,
                '-vf', f'{vf_filter},showinfo', *VideoUtils.frame_sync_args(FFMPEG_BIN, 'passthrough'),
                *image_options, '-update', '1', '-y', output_path,
            ]
            if not VideoUtils.run_ffmpeg_command_with_control(
                    cmd, self.logger, cancel_event=cancel_event, captured_output=output
            ):
                return None
            if os.path.isfile(output_path):
                # showinfo's display seconds are rounded on long sources.
                # Read the integer PTS and filter time base for scene checks.
                time_base = None
                last_pts = None
                for line in output['stderr'].splitlines():
                    if not line.startswith(b'[Parsed_showinfo_'):
                        continue
                    if match := re.search(rb'config in time_base:\s*(\d+)/(\d+)', line):
                        time_base = tuple(map(int, match.groups()))
                    if time_base and (match := re.search(rb'\bn:\s*\d+\s+pts:\s*(-?\d+)\s+pts_time:', line)):
                        last_pts = int(match[1]) * time_base[0] / time_base[1]
                return last_pts
        return None

    def extract_shots(self, output_folder: str, threshold: float = 27.0, ext: str = "jpg",
                      start_time: float = 0.0, end_time: Optional[float] = None,
                      hdr_tonemap: bool = False, hdr_algorithm: str = 'hable', cancel_event=None) -> List[Dict[str, Any]]:
        if not SCENEDETECT_AVAILABLE:
            self.logger.error("PySceneDetect not installed.")
            return []
            
        Path(output_folder).mkdir(parents=True, exist_ok=True)
        
        detected_shots = []
        try:
            self.logger.info("  Running shot detection (PySceneDetect)...")
            video_manager = open_video(self.video_path)
            stats = StatsManager()
            scene_manager = SceneManager(stats_manager=stats)
            scene_manager.add_detector(ContentDetector(threshold=threshold))
            def check_cancel(frame, frame_num):
                if cancel_event is not None and cancel_event.is_set():
                    scene_manager.stop()
            detection_finished = threading.Event()
            def monitor_cancel():
                while not detection_finished.wait(0.05):
                    if cancel_event is not None and cancel_event.is_set():
                        scene_manager.stop()
                        return
            watcher = threading.Thread(target=monitor_cancel, daemon=True)
            watcher.start()
            try:
                scene_manager.detect_scenes(video=video_manager, callback=check_cancel)
            finally:
                detection_finished.set()
                watcher.join()
            if cancel_event is not None and cancel_event.is_set():
                return []
            
            scenes = scene_manager.get_scene_list(start_in_scene=True)
            self.logger.info(f"  Detected {len(scenes)} shots.")
            
            for i, (start, end) in enumerate(scenes):
                range_start = max(start.get_seconds(), start_time)
                range_end = min(end.get_seconds(), end_time) if end_time is not None else end.get_seconds()
                if range_start >= range_end:
                    continue
                timestamp_sec = (range_start + range_end) / 2

                detected_shots.append({
                    'index': i,
                    'timestamp_sec': timestamp_sec,
                    'frame_number': round(timestamp_sec*self.properties[0]),
                    'duration_frames': round((range_end-range_start)*self.properties[0]),
                    'scene_start_sec': range_start, 'scene_end_sec': range_end,
                    'boundary_score': float(stats.get_metrics(start.get_frames(), ['content_val'])[0] or 0)
                })
        except Exception as e:
            self.logger.error(f"Shot detection error: {e}")
            return []

        if not detected_shots: return []

        timestamps = [s['timestamp_sec'] for s in detected_shots]
        
        if not hdr_tonemap and self.detect_hdr():
             self.logger.info("  [Auto-Detect] HDR content identified in Shot Mode. Enabling Tone Mapping.")
             hdr_tonemap = True

        # Use the optimized extractor for shots too
        extracted_meta = self.extract_timestamps_optimized(
            timestamps=timestamps,
            output_folder=output_folder,
            ext=ext,
            fast_preview=False,
            hdr_tonemap=hdr_tonemap,
            hdr_algorithm=hdr_algorithm,
            cancel_event=cancel_event
        )
        
        final_results = []
        meta_map = {m['timestamp_sec']: m for m in extracted_meta}
        
        for shot in detected_shots:
            meta = meta_map.get(shot['timestamp_sec'])
            if meta:
                if not recovered_frame_matches_scene(meta, shot):
                    self.logger.error("Recovered frame at %.6fs is outside scene %.6fs–%.6fs.",
                                      meta['decoded_timestamp_sec'], shot['scene_start_sec'], shot['scene_end_sec'])
                    continue
                meta['duration_frames'] = shot['duration_frames']
                meta['scene_start_sec'] = shot['scene_start_sec']
                meta['scene_end_sec'] = shot['scene_end_sec']
                meta['boundary_score'] = shot['boundary_score']
                final_results.append(meta)
        
        if len(final_results) != len(detected_shots):
            self.logger.error("Extracted %d of %d detected scenes.", len(final_results), len(detected_shots))
            return []
        return final_results

    def extract_via_ffmpeg(self, output_folder: str,
                          interval_sec: Optional[float] = None, interval_frames: Optional[int] = None,
                          ext: str = "jpg", use_gpu: bool = False, start_time: float = 0.0, end_time: Optional[float] = None,
                          fast_preview: bool = False,
                          hdr_tonemap: bool = False, hdr_algorithm: str = 'hable', cancel_event=None) -> List[Dict[str, Any]]:
        # This function handles the 'Interval' mode where we output many frames at once.
        # We leave this mostly as-is but ensuring GPU logic is safe.
        if not shutil.which(FFMPEG_BIN):
            self.logger.error("FFmpeg not found.")
            return []

        results = []
        Path(output_folder).mkdir(parents=True, exist_ok=True)
        fps, _, _ = self.properties
        if fps <= 0: fps = 24.0
        display_aspect_ratio = self.display_aspect_ratio

        if interval_sec is None and interval_frames is None:
            interval_sec = 1.0
        filters = []
        use_variable_frame_rate = False
        if interval_sec:
            # Keep the initial sample even if the clip ends before half an
            # interval, when the FPS filter would round its duration to zero.
            filters.append(f"fps=1/{interval_sec:.5f}:eof_action=pass")
        elif interval_frames:
            filters.append(f"select='not(mod(n,{interval_frames}))'")
            use_variable_frame_rate = True
        else: filters.append("fps=1")

        if hdr_tonemap: 
            filters.append(self._build_hdr_filter_chain(hdr_algorithm))
        
        if fast_preview: 
            filters.append("scale=480:-1")
        
        if not hdr_tonemap:
             filters.append("format=yuv420p")

        vf_filter = ",".join(filters)
        q_scale = '5' if fast_preview else '2'

        webp = ext.lower() == 'webp'
        decoded_ext = 'png' if webp else ext
        output_pattern = os.path.join(output_folder, f"ffmpeg_out_%05d.{decoded_ext}")
        base_cmd = [FFMPEG_BIN]
        
        if hdr_tonemap: use_gpu = False
             
        if use_gpu and VideoUtils.check_ffmpeg_gpu(self.logger):
            base_cmd.extend(['-hwaccel', 'cuda'])

        effective_start_time = 0.0 if start_time is None else start_time
        input_args = ['-ss', str(effective_start_time), '-i', self.video_path, '-sn', '-an', '-dn']
        if end_time and (end_time - effective_start_time > 0):
            input_args.extend(['-t', str(end_time - effective_start_time)])

        output_args = [
            '-vf', vf_filter,
        ]
        if use_variable_frame_rate:
            output_args.extend(VideoUtils.frame_sync_args(FFMPEG_BIN, 'vfr'))
        output_args.extend([
            '-frame_pts', '1',
            '-q:v', q_scale,
            output_pattern,
            '-y', '-hide_banner', '-loglevel', 'error'
        ])

        if not VideoUtils.run_ffmpeg_command(base_cmd + input_args + output_args, self.logger, cancel_event=cancel_event):
            return []

        generated_files = sorted(glob.glob(os.path.join(output_folder, f"ffmpeg_out_*.{decoded_ext}")))
        for i, file_path in enumerate(generated_files):
            est_time = effective_start_time + (
                (i * interval_sec)
                if interval_sec
                else (i * interval_frames / fps if interval_frames else 0)
            )
            est_frame = int(est_time * fps)
            final_path = os.path.join(output_folder, f"frame_{i:05d}_absFN{est_frame}.{ext}")
            try:
                if webp:
                    with Image.open(file_path) as frame:
                        frame.save(final_path, lossless=True)
                    os.unlink(file_path)
                else:
                    os.rename(file_path, final_path)
                results.append({
                    'frame_path': final_path, 
                    'frame_number': est_frame, 
                    'timestamp_sec': round(est_time, 3), 
                    'video_filename': self.video_filename,
                    'video_path': os.path.abspath(self.video_path),
                    **({'aspect_ratio': display_aspect_ratio} if display_aspect_ratio else {}),
                })
            except OSError as e:
                self.logger.warning(f"Could not finalize extracted frame '{file_path}': {e}")

        return results

def is_blank_frame(path):
    """Detect nearly uniform black (including limited-range black), not dark scenes."""
    with Image.open(path) as image:
        image.draft('L', (320, 180))
        gray = image.convert('L')
        gray.thumbnail((320, 180))
        w, h = gray.size
        # Ignore borders, but require little variation across the picture.
        center = gray.crop((w // 10, h // 10, w - w // 10, h - h // 10))
        stats = ImageStat.Stat(center)
        return stats.mean[0] <= 24 and stats.stddev[0] <= 2.5


def _nearby_times(timestamp, lower, upper, fps):
    """Search both directions, scaling the step down for short clips."""
    if not math.isfinite(upper):
        upper = timestamp + 31
    frame = 1 / max(fps, 1)
    step = max(frame, min(2.0, (upper - lower) / 20))
    seen = {round(timestamp / frame)}
    for distance in (step, step * 3, step * 7.5, step * 15,
                     (upper - lower) * .4):
        for sign in (1, -1):
            candidate = timestamp + sign * distance
            number = round(candidate / frame)
            if lower <= candidate < upper and number not in seen:
                seen.add(number)
                yield candidate


def avoid_blank_frames(video_path, frames, output_folder, logger, *,
                       start=None, end=None, fast_preview=False, hdr_tonemap=False,
                       hdr_algorithm='hable', cancel_event=None):
    """Replace only blank automatic captures, preserving shot data and frame order."""
    def cancelled():
        return cancel_event is not None and cancel_event.is_set()

    blanks = []
    for index, item in enumerate(frames):
        if cancelled():
            return
        if is_blank_frame(item['frame_path']):
            blanks.append(index)
    if not blanks:
        return

    with VideoExtractor(video_path, logger) as extractor, tempfile.TemporaryDirectory(dir=output_folder) as scratch:
        fps, duration, _ = extractor.properties
        tone_map = hdr_tonemap or extractor.detect_hdr()
        for index in blanks:
            if cancelled():
                return
            item = frames[index]
            timestamp = item['timestamp_sec']
            lower = max(start or 0, item.get('scene_start_sec', 0))
            upper = min(end if end is not None else math.inf, item.get('scene_end_sec', math.inf))
            if duration > 0:
                upper = min(upper, duration)
            if index:
                lower = max(lower, frames[index - 1]['timestamp_sec'] + 1 / max(fps, 1))
            if index + 1 < len(frames):
                upper = min(upper, frames[index + 1]['timestamp_sec'])
            path = Path(item['frame_path'])
            for candidate in _nearby_times(timestamp, lower, upper, fps):
                if cancelled():
                    return
                found = extractor.extract_timestamps_optimized(
                    [candidate], scratch, path.suffix[1:], fast_preview, tone_map,
                    hdr_algorithm, cancel_event, recover_tail=False)
                if cancelled():
                    return
                if not found or is_blank_frame(found[0]['frame_path']):
                    continue
                replacement = found[0]
                os.replace(replacement['frame_path'], path)
                item.pop('decoded_timestamp_sec', None)
                item.update(replacement, frame_path=str(path))
                logger.info("Replaced blank frame at %.3fs with %.3fs.", timestamp, candidate)
                break
            else:
                logger.warning("No suitable nearby image for blank frame at %.3fs. Keeping original.", timestamp)


# Legacy Wrappers
def detect_content_range(video_path, logger, cancel_event=None):
    """Suggest IN/OUT by excluding leading/trailing near-black sections."""
    with VideoExtractor(video_path, logger) as extractor:
        fps, duration, _ = extractor.properties
    output = {}
    command = [FFMPEG_BIN, '-hide_banner', '-i', video_path, '-vf',
               'scale=320:-2,blackdetect=d=0.1:pix_th=0.1:pic_th=0.98', '-an', '-f', 'null', '-']
    if not VideoUtils.run_ffmpeg_command_with_control(command, logger, cancel_event, 600, output):
        if cancel_event is not None and cancel_event.is_set():
            raise InterruptedError('Automatic IN/OUT cancelled.')
        raise ValueError('Could not analyse the video for automatic IN/OUT.')
    log_text = output.get('stderr', b'').decode('utf-8', errors='replace')
    intervals = [(float(a), float(b)) for a, b in re.findall(r'black_start:([\d.]+)\s+black_end:([\d.]+)', log_text)]
    start, end = 0.0, duration
    tolerance = 2/max(fps, 1)
    for a, b in intervals:
        if a <= tolerance:
            start = max(start, b)
        if b >= duration-tolerance:
            end = min(end, a)
    if start >= end:
        raise ValueError('No non-black section was found. Set IN/OUT manually.')
    return start, end


def extract_frames_from_timestamps(video_path, timestamps, output_folder, logger, output_format="jpg", fast_preview=False, hdr_tonemap=False, hdr_algorithm='hable', cancel_event=None):
    _ensure_cv2_available(logger)
    """
    Unified entry point for Grid/Manual timestamp extraction.
    Now uses FFmpeg 'Seek & Snap' for ALL videos (SDR and HDR) for consistent performance.
    """
    with VideoExtractor(video_path, logger) as ex: 
        # Only enable tone mapping if not forced AND detected correctly
        if not hdr_tonemap and ex.detect_hdr():
            logger.info("  [Auto-Detect] HDR content identified. Enabling Tone Mapping.")
            hdr_tonemap = True
        
        # We now use the optimized FFmpeg extractor for EVERYTHING.
        # It handles SDR (by not adding tone map filters) and HDR (by adding them) efficiently.
        result = ex.extract_timestamps_optimized(
            timestamps, output_folder, output_format, fast_preview, hdr_tonemap, hdr_algorithm, cancel_event
        )
        return bool(result) and len(result) == len(timestamps), result

def extract_shot_boundary_frames(video_path, output_folder, logger, detector_threshold=27.0, output_format="jpg", start_time_sec=0.0, end_time_sec=None, hdr_tonemap=False, hdr_algorithm='hable', cancel_event=None):
    _ensure_cv2_available(logger)
    with VideoExtractor(video_path, logger) as ex:
        frames = ex.extract_shots(
            output_folder,
            detector_threshold,
            output_format,
            start_time=start_time_sec or 0.0,
            end_time=end_time_sec,
            hdr_tonemap=hdr_tonemap,
            hdr_algorithm=hdr_algorithm, cancel_event=cancel_event
        )
        return bool(frames), frames

def extract_frames(video_path, output_folder, logger, interval_seconds=None, interval_frames=None, output_format="jpg", start_time_sec=0.0, end_time_sec=None, use_gpu=False, fast_preview=False, hdr_tonemap=False, hdr_algorithm='hable', cancel_event=None):
    _ensure_cv2_available(logger)
    with VideoExtractor(video_path, logger) as ex:
        if not hdr_tonemap and ex.detect_hdr():
             logger.info("  [Auto-Detect] HDR content identified. Enabling Tone Mapping.")
             hdr_tonemap = True
        meta = ex.extract_via_ffmpeg(output_folder, interval_seconds, interval_frames, output_format, use_gpu, start_time_sec, end_time_sec, fast_preview, hdr_tonemap, hdr_algorithm, cancel_event)
    return True, meta
