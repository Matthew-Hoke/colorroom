# How the code works

A plain-words tour of Colorroom FABLE 3.8 for anyone who wants to read or change the code.
To use the app, see the [README](README.md) instead.

## The big picture

Colorroom is a Python desktop app. It is built from three kinds of parts:

| Part | Where | What it does |
|---|---|---|
| **The engine** | `src/colorroom/core/` | All the color work: opening files, counting colors, building palettes, recoloring, saving files. It uses NumPy (fast number arrays) and Pillow (pictures). **It has no window code**, so the tests and the command line use it directly. |
| **The bridges** | `src/colorroom/core/bridges/` | Part of the engine. They drive *your own* Photoshop, Illustrator or InDesign through Windows' automation interface (COM), so those programs write the recolored file themselves. |
| **The window** | `src/colorroom/ui/` | Everything you see, built with PySide6 (Qt). It shows what the engine works out and sends your clicks back to it. Slow work runs in the background, so the window never freezes. |

One rule keeps this clean: **`core/` never imports anything from `ui/` or from Qt.** If a
piece of logic could be tested without a window, it belongs in `core/`.

```
 you ──click──▶  ui/ (the window, Qt)
                  │   asks the engine, shows the answer
                  ▼
                core/ (the engine: NumPy + Pillow, no Qt)
                  │   for .psd / .ai / .indd with the program installed:
                  ▼
                core/bridges/ ──COM──▶ your Photoshop / Illustrator / InDesign
                                       (runs a script from bridges/scripts/ on a copy)
```

## What happens when you recolor a file

This is the main job of the app: the **Your project** tab, start to finish.

1. **You open a file.** `ui/project_open.py` takes the file (Open, drag and drop or paste)
   and hands the slow part to a background task (`ui/tasks.py`).
2. **The file is read.** `core/project_file.py` `read_file` picks the right reader:
   - pictures (PNG, JPG, WebP, …) → `core/loader.py`, which also converts color profiles
     to sRGB and turns camera photos the right way up;
   - PDF, Illustrator `.ai`, Photoshop `.psd`/`.psb` → `core/documents.py`, which turns each
     page or artboard into a picture and, for PDFs, reads the exact colors written in the file;
   - InDesign `.indd`/`.idml` → only through InDesign: the InDesign bridge draws the page.
3. **The main colors are found.** `core/project_file.py` `prepare` finds where the photos are
   (`designer.photo_boxes`) and splits the rest of the picture into its main colors
   (`designer.find_layers`, up to 12). In-between shades, like soft edges and gradients, are
   linked to the two colors they sit between, so shading does not break into specks.
4. **A palette is chosen.** `core/project.py` lists the palettes you can pick (yours, the
   Library, and ideas made from the file) and makes a starter palette when you have none.
   `core/palette_fit.py` checks whether the palette has enough colors for the file and offers
   extra ones.
5. **Each file color gets a job.** A role (background, text, primary…), a palette color,
   **By tone** (the palette color of the same lightness), or Keep. Roles come from
   `designer.assign_roles`; the lightness matching is `core/tonemap.py`.
6. **The preview is drawn.** `designer.recolor` paints the new picture. With Photoshop or
   Illustrator installed, **Show exact preview** asks that program to draw it instead
   (`ui/project_preview.py` → `core/app_links.py`).
7. **Before you export**, `core/what_stays.py` reads the Photoshop file and lists the layers
   the export will leave alone, and why.
8. **You press Export.** `ui/project_export.py` decides who writes the file:
   - **the program, when it is installed** → `core/app_links.py` asks the bridge for every
     exact color in the file (`Bridge.read`), works out what each one becomes, and lets the
     program change a copy (`Bridge.apply`). The bridge then opens the saved copy again and
     checks every color (`bridges/base.py` `verify`);
   - **Colorroom itself, otherwise** → `core/file_export.py` writes the same format: a PSD
     with its pixel layers recolored in place (checked layer by layer), a PDF for `.ai`, or a
     full-size picture.
9. **The result is saved beside your file**, as `name - Colorroom` (`file_export.default_target`)
   or, when a program writes it, `name - Colorroom A` (`bridges/base.py` `output_path`). An
   existing file is never replaced: a number is added instead. The original is never
   opened for writing. A report card says what changed and what was left alone.

The other tabs are simpler: **Image** builds a color index of a picture (`core/index.py`) and
palettes from it (`core/palettes.py`); **My palette** and **Library** work on palettes with the
tools in `core/designer.py`.

## Every folder and file

### Top level

| Path | What it is |
|---|---|
| `README.md` | What the app does and how to download and use it. |
| `CODEBASE.md` | This file. |
| `CHANGELOG.md` | What is new in each version. |
| `ROADMAP.md` | What works, the known limits and what comes next. |
| `SECURITY.md` | How to report a security problem privately. |
| `LICENSE` | MIT licence. |
| `pyproject.toml` | The project's name, version (3.8.0), the packages it needs, and settings for pytest, ruff and mypy. |
| `Run Colorroom FABLE.bat` | Double-click to start the app from the source code (needs the `.venv` from the README). |
| `.vscode/` | VS Code tasks: run the app, run the tests, build the `.exe`; F5 starts it. |
| `legacy/index.html` | The original Colorroom 1.7 web page. The tests check the Python engine against it. |
| `packaging/` | The app icon (`colorroom.ico`, `colorroom.png`) and `launch.py`, the start file PyInstaller builds the `.exe` from. |
| `docs/screenshots/` | Pictures of the app, made by `tools/screenshots.py`. |

### `src/colorroom/` (the app)

| File | What it does |
|---|---|
| `__init__.py` | The version number (`__version__`) and the app name. |
| `__main__.py` | Starts the app: the window, or the command line for `analyze` and `vectorize`. `--screenshot out.png` draws the window into a file without showing it, then quits (the build uses this to prove the `.exe` starts). |
| `cli.py` | The command-line tool: analyze an image or trace it to vector, no window. |
| `logs.py` | The error log on your computer. Catches unexpected errors so the window can show "Something went wrong". Never sends anything. |

### `src/colorroom/core/` (the engine, no window code)

| File | What it does |
|---|---|
| `loader.py` | Opens picture files with Pillow and gives back plain 8-bit sRGB pixels. Limit: 24 megapixels. |
| `documents.py` | Files with pages: PDF (with pypdfium2), Illustrator `.ai` (its built-in PDF part), Photoshop (with psd-tools, artboards become pages), animated GIFs and multi-page TIFFs. Also reads the exact fill and stroke colors of PDFs. |
| `index.py` | **The color index**: every distinct color in a picture, how often it appears and where, in NumPy arrays. Replaces the web version's background worker. |
| `colorspace.py` | Color math: HEX, sRGB, Oklab (a color space where distances match what eyes see), HSL and the artist's color wheel. |
| `palettes.py` | The 13 palette styles of the Image tab (Balanced, Dominant, six color-wheel harmonies, Neutral, Pastel, Vibrant, Seasonal, Custom brand). |
| `shades.py` | Related shades: the colors in an image from the same family as the one you clicked. |
| `exporters.py` | Saves the color list as CSV and palettes as CSS, JSON, `.ase`, `.gpl` and a PNG sheet. |
| `sample.py` | Draws the built-in sample picture, "Dusk at Mesa Valley". |
| `designer.py` | The palette toolbox: palettes you collect (`NamedPalette`, `Project`, saved as `.colorroom`), the Library, contrast checks, color-blindness simulation, tints and shades, CMYK, swatches and tokens for design apps, roles, and the recoloring itself (`find_layers`, `recolor`, `photo_boxes`). |
| `palette_fit.py` | "Enough colors": how many colors the file needs, extra colors to add, the By tone job, the Photos switch and the greyscale view. |
| `tonemap.py` | Tone-first recoloring: matches colors to the palette by lightness, so gradients keep their dark-to-light order and photos never turn negative. |
| `project.py` | The rules of the Your project tab: which file came in, what the Export button says, the palette choices, the starter palette, the contrast line, the file facts line. |
| `project_file.py` | The slow part of Your project (reading the file, finding photos and main colors), made to run on a background thread. |
| `file_export.py` | Saves the recolored file in the format it came in when Colorroom writes it itself, and checks each saved PSD against the preview. |
| `what_stays.py` | Lists the layers an export will leave as they are, read from the Photoshop file before you export. |
| `app_links.py` | Connects the Export button to the bridges: reads the file's exact colors, decides what each becomes, asks the program to write the copy, and draws exact previews. |
| `manifest.py` | The format of a design file's layers and exact colors (the "manifest"), as a program reports it, and of the color mapping Colorroom sends back. The bridges use it; it was first made for companion plugins, which are not part of this repository. |
| `vectorize.py` | Trace to vector: turns flat artwork into one compound shape per color and writes SVG or PDF. |

### `src/colorroom/core/bridges/` (links to your design programs)

| File | What it does |
|---|---|
| `base.py` | What every bridge shares: the four steps (`available`, `active_document`, `read`, `apply`), the errors, the report, and the safety rules (never write over the original; only report success after the saved copy was read back and every color compared). |
| `photoshop_win.py` | Drives Photoshop through COM. |
| `illustrator_win.py` | Drives Illustrator through COM. |
| `indesign_win.py` | Drives InDesign through COM; also draws `.indd`/`.idml` pages, which Colorroom cannot draw itself. |
| `idml.py` | Reads and rewrites the swatches of an InDesign IDML file without InDesign. The engine can do this, but in 3.8 the window still opens IDML files only through InDesign. |
| `scripts/*.jsx` | The small scripts sent into each program, one per job (read the colors, apply the new colors, draw a picture, save, close…). They run inside Photoshop, Illustrator or InDesign. |

pywin32, the package that speaks COM, is only loaded when a bridge is actually used, so the
app also runs without it.

### `src/colorroom/ui/` (the window)

| File | What it does |
|---|---|
| `main_window.py` | Builds the window: the header, the four tabs, the menus, shortcuts and settings. Also the Image tab's panels and actions. |
| `project_tab.py` | The Your project tab: layout, palette picker, the colors list and their jobs. |
| `project_open.py` | Your project: opening a file, its pages, and finding its main colors in the background. |
| `project_canvas.py` | Your project: the picture (drag a box to leave an area alone) and the empty "drop a file" state. |
| `project_preview.py` | Your project: the exact preview drawn by Photoshop or Illustrator. |
| `project_export.py` | Your project: the Export button and the report card that follows. |
| `studio.py` | The My palette tab and its five tools (Previews, Contrast, Color vision, Tints & shades, Values). The biggest file. |
| `library.py` | The Library tab: saved palettes in folders, favorites, search. |
| `image_view.py` | The picture on the Image tab: zoom, pan, highlight, markers and the eyedropper magnifier. |
| `palette_panel.py` | The Design palette panel (style, number of colors, swatches). |
| `inspector.py` | The Shade inspector panel. |
| `inventory.py` | The Image colors table, which scrolls through every color without paging. |
| `page_strip.py` | The page thumbnails down the left of a multi-page file. |
| `document_view.py` | The Whole document window: one palette across all pages. |
| `vectorize_dialog.py` | The Trace to vector window. |
| `color_picker.py` | The swatch pickers used in the colors list. |
| `error_dialog.py` | The "Something went wrong" window, with Copy details. |
| `widgets.py` | Small reusable parts: chips, swatches, panels, toasts, a wrapping layout. |
| `theme.py` | The look: colors, fonts, the app icon and the style sheet, in light and dark. |
| `tasks.py` | Runs slow work on a background thread and reports back, so the window never freezes. |

### `tests/`

| Path | What it is |
|---|---|
| `test_parity.py`, `test_suggest_parity.py` | **Parity tests**: the Python engine must give the same answers as the original JavaScript (exact counts, orders and picks) for eight test images. |
| `fixtures/images/` | The eight small test images. |
| `fixtures/expected/` | What the original JavaScript produced for them. Don't edit these by hand. |
| `test_window.py`, `test_project_tab.py`, `test_studio.py`, … | Drive the real window without showing it. |
| `test_bridge_*.py`, `test_app_links_live.py` | The Photoshop, Illustrator and InDesign links. The live ones are skipped unless you set `COLORROOM_LIVE=1`. |
| the other `test_*.py` | One file per engine part: loader, documents, file export, palette fit, tone map, vectorize, what stays, logs… |
| `conftest.py`, `make_pdf.py` | Shared helpers, and a maker of small test PDFs. |
| `fixtures/*.jsx`, `fixtures/indesign/` | Scripts that build test documents inside the real programs for the live tests. |

### `tools/`

| File | What it does |
|---|---|
| `build_app.py` | Builds the standalone `.exe` with PyInstaller into `dist\Colorroom FABLE`, removes unused Qt parts, then starts the built app once without showing it to prove it works. |
| `screenshots.py` | Draws the real window off-screen with made-up example data and saves every picture in `docs/screenshots/`. `--only project,dark` saves only some. |
| `make_test_images.py` | Makes the eight test images. |
| `make_fixtures.mjs` | Runs the original JavaScript from `legacy/index.html` under Node and saves its answers to `tests/fixtures/expected/`. |
| `make_version_folder.py` | Saves one version as its own folder (the app, its source and a launcher) next to the project, so old versions stay easy to start. |

## Where your things are kept

Nothing is sent anywhere. On Windows:

| What | Where |
|---|---|
| Window layout, recent files, your palettes, the Library, dark or light, "don't ask again" for each design program | `%APPDATA%\ColorroomFABLE\ColorroomFABLE.ini` (Qt's settings file) |
| Palettes you save yourself | wherever you save the `.colorroom` file |
| The error log (at most about 4 MB) | `%LOCALAPPDATA%\ColorroomFABLE\logs` |
| Temporary copies the design programs work on | `%TEMP%\Colorroom` |
| Your exported files | beside the original, as `name - Colorroom` or `name - Colorroom A` |

## How the tests run

```powershell
.venv\Scripts\python -m pytest -q
```

- The whole suite takes about a minute and a half. Windows are drawn off-screen, so nothing
  pops up.
- **The parity tests must keep passing.** They prove the engine still matches Colorroom 1.7.
  If a change makes them fail, the change is wrong, not the test.
- Tests that drive the real Photoshop, Illustrator or InDesign run only with
  `$env:COLORROOM_LIVE = "1"`, and only on documents they build themselves.
- `ruff check .` and `mypy` are set up in `pyproject.toml` for style and type checks.

## To change something, look here

| You want to change… | Look at |
|---|---|
| A palette style on the Image tab | `core/palettes.py` (and `ui/palette_panel.py` for its controls) |
| How the main colors of a file are found | `core/designer.py` `find_layers`, called from `core/project_file.py` |
| Which color plays which role | `core/designer.py` `assign_roles` |
| How colors match by lightness (By tone, gradients) | `core/tonemap.py` |
| What the Export button says or does | `core/project.py` `export_label`, then `ui/project_export.py` |
| How a file is saved when Colorroom writes it | `core/file_export.py` |
| What Photoshop, Illustrator or InDesign is asked to do | the bridge in `core/bridges/` and its script in `core/bridges/scripts/` |
| A new file type to open | `core/loader.py` (pictures) or `core/documents.py` (files with pages) |
| A palette export format | `core/exporters.py` or `core/designer.py` |
| The look: colors, fonts, spacing | `ui/theme.py` |
| Anything on the My palette tab | `ui/studio.py` |
| Wording on the Your project tab | `core/project.py` (most lines are there, not in the window code) |
| The version number | `src/colorroom/__init__.py` and `pyproject.toml` |

After a change that alters the look, run `tools/screenshots.py` and check the pictures. After a
change to the app, run the tests, then `tools/build_app.py` for a new `.exe`.
