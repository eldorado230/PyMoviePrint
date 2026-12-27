# PyMoviePrint

PyMoviePrint creates contact sheets from video files.
It ships with both:

- a desktop GUI (`movieprint_gui.py`) for interactive workflows, and
- a CLI (`movieprint_maker.py`) for repeatable automation and batch jobs.

Current development version: **1.2.1**.

---

## Why PyMoviePrint

PyMoviePrint is designed for editors, archivists, assistants, and reviewers who need a visual summary of footage.
Compared to simple “every N seconds” contact-sheet scripts, it adds:

- **Multiple extraction strategies**: interval-based and shot-boundary-aware.
- **Layout control**: classic fixed-column grids and timeline-style rows.
- **HDR-aware processing**: optional tone mapping for cleaner SDR outputs from HDR sources.
- **Usable GUI workflow**: preview, iterative tuning, and per-thumbnail scrubbing.
- **Editable workspaces**: project round-tripping, multiple sheets, and embedded PNG project data.
- **Frame editing**: hide, add, replace and save frames; cut and merge scenes; set IN/OUT points; sort and reorder thumbnails.
- **Workspace tools**: source library, collapsible side panels, scene exploration, EDL export and export of all sheets.
- **Local face matching**: group similar faces and find their occurrences across a sheet.
- **Integrated player and transforms**: seek video beside the sheet, then crop, rotate, or constrain aspect ratio.
- **Automation-first CLI**: deterministic output settings for batch pipelines.

---

## Core Feature Set

### Extraction
- **Interval mode**: extract at `--interval_seconds` or `--interval_frames`.
- **Shot mode**: use PySceneDetect to detect scene changes.
- **Range limiting**: process only a time span via `--start_time` and `--end_time`.

### Layout
- **Grid layout**: rows/columns with adjustable padding, margins, and thumbnail width.
- **Timeline layout**: shot-based rows with variable thumbnail widths.
- **Wallpaper mode**: `--fit_to_output_params` to force exact output dimensions.

### Visual Styling
- Background color, spacing, antialiased MoviePrint-style rounded cards, thumbnail rotation.
- Non-destructive edge cropping and source/16:9/4:3/1:1/9:16 thumbnail aspect choices.
- Optional overlays (timecode/frame labels) and optional header.
- JPEG quality controls and post-save max filesize reduction.
- Optional **frames-only export** (`--output_frames_only`) to save selected thumbnails as individual files into a folder.

### Performance & Compatibility
- FFmpeg-based extraction pipeline.
- Optional CUDA hardware decode path when available.
- Optional HDR→SDR tone mapping (Hable / Reinhard / Mobius).

---

## Installation

### 1) Requirements
- Python **3.10+**
- FFmpeg + ffprobe in `PATH`; FFplay for audio playback

### 2) Setup

```bash
python -m venv .venv
source .venv/bin/activate    # Windows: .venv\Scripts\activate
pip install -r requirements.txt
```

### 3) Verify runtime tools

```bash
ffmpeg -version
ffprobe -version
python -c "import cv2, PIL, customtkinter; print('deps ok')"
```

---

## Quick Start

### GUI

On Windows, launch the source version with `run.bat`. It prefers the project virtual environment and checks imports before installing missing dependencies. Use `run.bat --check` to verify imports and FFmpeg tools without installing anything or opening the GUI.

```bash
python movieprint_gui.py
```

Recommended GUI flow:
1. Click **Add video…** or drop a video into **Single Source**. A preview starts automatically.
2. Adjust settings and click **Build preview** to resample the video. Pasted paths can be previewed with Enter.
3. Scrub specific thumbnails by click-dragging, or right-click for the full edit menu.
4. Use **Player** to seek and replace the selected thumbnail precisely.
5. Add or duplicate sheets and tune layout/styling/transforms per sheet.
6. Choose **Save next to each video file** or browse to an output folder. Click **Export movieprint** to save the result.

**Open project…** opens saved work, not a new video. **Save project** writes an editable `*.pymovieprint.json` file.
The arrows beside the preview hide or show the side panels. Theme changes preserve the workspace.

For multiple videos, use **Batch Queue** to add files or folders. Single Source also accepts multiple files, but previews only the first; export processes all selected files. Colliding output names are blocked before generation.

PNG outputs created by the GUI contain compressed project metadata and can be reopened with **Open Project**. The importer also understands MoviePrint 0.2.x PNG/JSON frame lists when their source video is available.

### CLI

```bash
python movieprint_maker.py <input_paths...> <output_dir> [options]
```

Examples:

```bash
# 5x5 grid, default naming suffix
python movieprint_maker.py clip.mp4 ./out --columns 5 --rows 5

# Shot-detected timeline print
python movieprint_maker.py movie.mov ./out \
  --extraction_mode shot --layout_mode timeline --target_row_height 120

# Fixed 1920x1080 output with HDR tone mapping
python movieprint_maker.py hdr_source.mkv ./out \
  --fit_to_output_params --output_width 1920 --output_height 1080 \
  --hdr_tonemap --hdr_algorithm hable

# Recursive batch, five rows by default. Keep existing outputs.
python movieprint_maker.py ./dailies ./out --recursive_scan --overwrite_mode skip
```

---

## Documentation Map

- **User Guide**: full GUI + CLI walkthrough and option reference in `USER_GUIDE.md`.
- **macOS packaging**: PyInstaller workflow in `BUILD_MACOS.md`.

---

## Project Architecture (Deep-Dive Summary)

- `movieprint_gui.py`: full CustomTkinter application, preview workflow, scrubbing handler, queued worker pattern.
- `movieprint_maker.py`: orchestration layer; argument parsing, input discovery, extraction mode routing, metadata output.
- `video_processing.py`: frame extraction engines (FFmpeg/OpenCV), shot detection integration, HDR probing/tone mapping path.
- `image_grid.py`: rendering engine for grid/timeline compositing, overlays, rounding, and file export.
- `state_manager.py`: GUI state dataclasses plus undo/redo snapshots.
- `project_io.py`: versioned JSON projects, embedded PNG data, and MoviePrint 0.2.x import compatibility.
- `movieprint_gui.spec` + `build_macos.sh`: packaging recipe for standalone macOS app.

---

## Known Operational Notes

- FFmpeg availability is critical; most extraction paths rely on it.
- Shot mode depends on PySceneDetect support in the environment.
- PQ and HLG inputs use their respective transfer characteristics for HDR tone mapping. Check the result against the source when colour accuracy matters.
- Face matching runs locally. Its first use downloads approximately 39 MB of OpenCV models into `~/.pymovieprint/models`. Suggested groups are not guaranteed identities.
- For best deterministic outputs in automation, pin explicit values (rows/columns, dimensions, naming, overwrite mode).

---

## License

MIT
