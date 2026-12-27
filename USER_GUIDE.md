# PyMoviePrint User Guide

Instructions for the PyMoviePrint desktop app and command line.

- If you are new, read: **Concepts → GUI Quick Workflow → CLI Quick Recipes**.
- If you are scripting, jump to: **CLI Reference**.

---

## 1) Concepts You Should Know

### 1.1 Extraction Modes

- **Interval**: sample frames periodically (time-based or frame-based).
- **Shot**: detect scene boundaries and extract representative frames.

### 1.2 Layout Modes

- **Grid**: classic contact sheet with fixed columns (and optional fixed rows).
- **Timeline**: thumbnails arranged in rows where width can represent shot duration.

### 1.3 Fixed Output vs Dynamic Output

- **Dynamic (default)**: output size grows from source and layout settings.
- **Fixed output** (`--fit_to_output_params`): force final image dimensions (great for wallpapers, decks, templates).

### 1.4 HDR Handling

PyMoviePrint can detect HDR characteristics and optionally apply tone mapping so outputs don’t look washed out on SDR displays.

---

## 2) Installation & Environment

## 2.1 Prerequisites

- Python 3.10+
- `ffmpeg` and `ffprobe` available in PATH; `ffplay` for audio playback

## 2.2 Install

```bash
python -m venv .venv
source .venv/bin/activate    # Windows: .venv\Scripts\activate
pip install -r requirements.txt
```

## 2.3 Validate

```bash
ffmpeg -version
ffprobe -version
python -c "import cv2, PIL, scenedetect, customtkinter; print('environment ok')"
```

---

## 3) GUI Workflow

Run:

```bash
python movieprint_gui.py
```

### 3.1 Typical Session

1. Click **Add video…** or drop a video into Single Source to start a preview. Use Batch Queue for lists of files or folders.
2. Set extraction and layout settings.
3. Click **Build preview** to sample the video again. Press Enter after pasting a source path.
4. Scrub thumbnails in preview to refine specific cells.
5. Right-click a thumbnail to hide, add, replace, save, set IN/OUT, or expand it.
6. Use **Player** to seek the source and apply its playhead to the selected thumbnail.
7. Add or duplicate sheets; each sheet keeps its own thumbnails and settings.
8. Select **Save next to each video file**, or browse to a destination folder. Save an editable project if needed, then click **Export movieprint**.

Single Source previews only the first selected video; export processes all selected videos. Adding a video asks before replacing existing frame edits.
Use the edge arrows to hide or show either side panel. Changing colours does not reset the preview, zoom, player or queue.

### 3.2 Scrubbing

- Click and drag horizontally over a thumbnail in preview.
- Drag distance maps to time offset.
- Release to lock the chosen frame for that tile.

### 3.3 GUI Reliability Notes

- If drag-and-drop libraries are unavailable, the app still runs with fallback behavior.
- Logs are written under the user profile (`~/.pymovieprint/logs`) to assist debugging.
- Cancel stops further work and interrupts active FFmpeg extraction. A cancelled preview leaves the previous preview intact.
- Fixed Name works for a recursive parent-folder batch when each source video is in a different folder. PyMoviePrint blocks only outputs that resolve to the same final path.

### 3.4 Projects, sheets, and MoviePrint imports

- **Save Project** writes a portable `*.pymovieprint.json` file containing source references, sheet settings, frame times, hidden state, transforms, and IN/OUT points.
- GUI-generated PNG movieprints also embed that project payload and can be reopened directly.
- **Open Project** accepts PyMoviePrint project JSON/PNG and MoviePrint 0.2.x PNG/JSON exports. Frames are reconstructed from the referenced source video, so the video must still be available.
- Use **+ Sheet**, **Duplicate**, and **−** in the library to create, clone, or remove sheets.
- **Sheet tools** includes renaming, EDL export, export of all sheets, automatic IN/OUT and local face matching. Right-click a frame for scene cutting, merging and exploration.
- **Also export individual frames** saves both the contact sheet and separate frame images. **Export individual frames only** omits the contact sheet.
- Fixed names accept `{movie}` and `{sheet}` tokens. Names cannot contain folder or drive components.

Face matching downloads OpenCV models on first use and processes images locally. Treat groups as suggested matches, not confirmed identities. Automatic IN/OUT excludes leading and trailing near-black sections; review dark scenes manually.

### 3.5 Sorting, filtering, and transforms

- Sort by timestamp, reverse timestamp, frame number, duration, detected face count, or manual order.
- **Show hidden** temporarily includes hidden thumbnails for restoration or inspection. Hidden frames do not appear in final generation.
- Crop each video edge by percentage, choose a thumbnail aspect, and rotate without modifying the source video.
- Rounded cards now use antialiased clipping with an 18-at-480px default and balanced 8px gutters/margins.

---

## 4) CLI Quick Recipes

Base command:

```bash
python movieprint_maker.py <input_paths...> <output_dir> [options]
```

### 4.1 Standard 5x5 print

```bash
python movieprint_maker.py input.mp4 ./output --columns 5 --rows 5
```

### 4.2 Exact 1920x1080 wallpaper export

```bash
python movieprint_maker.py input.mp4 ./output \
  --columns 5 --rows 5 \
  --fit_to_output_params --output_width 1920 --output_height 1080
```

### 4.3 Shot-detection timeline

```bash
python movieprint_maker.py input.mp4 ./output \
  --extraction_mode shot --layout_mode timeline --target_row_height 120
```

### 4.4 Batch recursive processing with skip policy

```bash
python movieprint_maker.py ./video_root ./output \
  --recursive_scan --overwrite_mode skip
```

### 4.5 HDR tone mapping + GPU decode attempt

```bash
python movieprint_maker.py hdr_input.mkv ./output \
  --hdr_tonemap --hdr_algorithm reinhard --use_gpu
```

---

## 5) CLI Reference (Organized)

## 5.1 Inputs & Output Naming

- `input_paths` (positional): one or more files/directories.
- `output_dir` (positional): destination folder.
- `--naming_mode {suffix,custom}`: filename strategy.
- `--output_filename_suffix`: append to source basename.
- `--output_filename`: explicit fixed name (custom mode).
- `--overwrite_mode {overwrite,skip}`: behavior when output exists.
- `--output_frames_only`: export only the selected frames (no combined MoviePrint image).
- `--individual_frames_output_dir`: optional base folder where `<movieprint_name>_frames/` folders are created.

## 5.2 Batch Controls

- `--video_extensions`: comma-separated extensions, with or without dots (for example, `mkv,mp4,m4v,ts`).
- `--recursive_scan`: recurse into subfolders.

## 5.3 Time Segment

- `--start_time`: accepted examples: `75.5`, `01:15.5`, `00:01:15.5`.
- `--end_time`: same format; processing stops before this timestamp.

## 5.4 Extraction

- `--extraction_mode {interval,shot}`
- `--interval_seconds`
- `--interval_frames`
- `--shot_threshold` (scene detector sensitivity)
- `--exclude_frames` (interval mode)
- `--exclude_shots` (shot mode; 1-based indexing)

## 5.5 Layout

- `--layout_mode {grid,timeline}`
- `--columns`
- `--rows`
- `--target_thumbnail_width`
- `--max_frames_for_print`
- `--target_row_height` (timeline)
- `--fit_to_output_params`
- `--output_width`
- `--output_height`

When interval mode uses a grid without `--rows` or an interval, PyMoviePrint uses five rows so the documented wallpaper workflow works without extra sampling arguments.

## 5.6 Styling & Output

- `--padding`
- `--grid_margin`
- `--background_color`
- `--rounded_corners`
- `--rotate_thumbnails {0,90,180,270}`
- `--crop_top`, `--crop_right`, `--crop_bottom`, `--crop_left` (percent)
- `--thumbnail_aspect_ratio {source,16:9,4:3,1:1,9:16}`
- `--frame_format {jpg,png}`
- `--output_quality`
- `--max_output_filesize_kb`

## 5.7 Metadata, Overlays, and Header

- `--save_metadata_json`
- `--show_header`
- `--show_file_path`
- `--hide_file_path`
- `--show_timecode`
- `--hide_timecode`
- `--show_frame_num`
- `--hide_frame_num`
- `--frame_info_show`
- `--frame_info_timecode_or_frame`
- `--frame_info_position`
- `--frame_info_font_color`
- `--frame_info_bg_color`
- `--frame_info_size`
- `--frame_info_margin`

## 5.8 Performance / Advanced

- `--use_gpu` (CUDA decode when available)
- `--hdr_tonemap`
- `--hdr_algorithm {hable,reinhard,mobius}`
- `--temp_dir`
- `--fast` / `--draft` (preview-oriented extraction)
- `--detect_faces`
- `--haar_cascade_xml`

---

## 6) Suggested Presets

### Archival contact sheet (neutral)
- `--columns 6 --rows 6 --padding 4 --grid_margin 10 --output_quality 95`

### Fast review proof
- `--fast --columns 5 --rows 5 --output_quality 80`

### Presentation-ready clean output
- `--fit_to_output_params --output_width 1920 --output_height 1080 --rounded_corners 12 --padding 10 --show_header`

---

## 7) Troubleshooting

### 7.1 `ffmpeg` not found

Symptoms: extraction fails immediately.

Fix:

```bash
which ffmpeg
which ffprobe
```

Install FFmpeg and ensure PATH is configured.

### 7.2 Colors look flat/washed out

Likely HDR source without tone mapping.

Try:

```bash
--hdr_tonemap --hdr_algorithm hable
```

### 7.3 GPU flag gives no speedup

`--use_gpu` depends on FFmpeg build capabilities.
Use an FFmpeg build with CUDA/NVDEC support.

### 7.4 Shot detection unavailable

Ensure `scenedetect` is installed and importable in the environment.

### 7.5 Output size too large

- Reduce quality: `--output_quality 85`
- Enable size target: `--max_output_filesize_kb 1500`
- Reduce rows/columns or fixed resolution.

---

## 8) Deep-Dive: How Processing Flows Internally

1. Input paths are expanded into valid video files.
2. For each file, a temp directory is prepared.
3. Frames are extracted (manual timestamps / grid timestamps / interval / shot).
4. Optional per-frame transforms are applied (face detect metadata, rotation).
5. Final grid/timeline image is assembled and saved.
6. Optional JSON metadata is written.
7. Temp assets are cleaned unless a custom temp directory is retained.

This layered design keeps extraction, composition, and state management decoupled.
