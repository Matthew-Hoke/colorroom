# Colorroom FABLE

**Recolor your own design file with a new palette, and get the same file back, ready to edit.**

Open a Photoshop, Illustrator, InDesign, PDF or image file. Try palettes on it. Export it in
the same format with the new colors on its real layers. Colorroom also finds every color in a
picture and builds design palettes from them.

Everything runs on your computer. Files are never uploaded, and the app never goes online.

![Your project tab: a layered Photoshop file with a starter palette, ready to export](docs/screenshots/32-your-project-file.png)

**Version 3.8, for Windows.** macOS is planned. What works today, the known limits and what
comes next are in [ROADMAP.md](ROADMAP.md).

## Download

1. Open the [latest release](https://github.com/Matthew-Hoke/colorroom/releases/latest) and
   download **`Colorroom-FABLE-3.8.0-win-x64.zip`** (about 57 MB).
2. Right-click the zip and choose **Extract All…**.
3. Open the **`Colorroom FABLE`** folder and double-click **`Colorroom FABLE.exe`**.
4. The first time, Windows may say "Windows protected your PC", because the app is not signed.
   Click **More info**, then **Run anyway**.

You do not need Python or anything else. Keep the `.exe` next to its `_internal` folder: it
needs the files in there. To remove the app, delete the folder. (Your saved palettes and
settings are kept separately in your user profile; [CODEBASE.md](CODEBASE.md#where-your-things-are-kept)
says where.)

## What you can do

- **Recolor your own design and get the same file back.** Photoshop (`.psd`, `.psb`),
  Illustrator (`.ai`), InDesign (`.indd`, `.idml`), PDF and images. When Photoshop,
  Illustrator or InDesign is installed, Colorroom asks that program to make the change, so
  text stays text and vectors stay vectors. Then it checks every color in the saved file.
- **Find every color in a picture**: each distinct HEX shade, how much of it there is, and
  where it sits in the image.
- **Build palettes** in 13 styles, from colors taken straight from the image to color-wheel
  harmonies and presets.
- **Get a palette ready for real work**: readable-text checks (WCAG contrast), how it looks
  with color blindness, tints and shades, and previews on a web page, an app, a game UI, a logo
  and a poster.
- **Keep palettes** in a Library, in folders, with favorites and search.
- **Trace a logo to vector**: flat artwork becomes clean SVG or PDF shapes for Illustrator.
- **Take the colors anywhere**: swatches for Figma and Illustrator, `.ase` files for Adobe
  apps, design tokens, CSS, JSON and more.

## Pictures of the app

| | |
|---|---|
| ![Image tab: the sample picture, its palette and the shade inspector](docs/screenshots/03-inspect-swatch.png) | ![My palette tab: every color pair as text, with its contrast grade](docs/screenshots/15-my-palette-contrast.png) |
| **Image**: every color in a picture, palettes and related shades | **My palette**: contrast, color vision, tints, previews and values |
| ![Library tab: saved palettes in folders](docs/screenshots/28-library.png) | ![Your project in dark mode](docs/screenshots/35-dark-your-project.png) |
| **Library**: palettes you want to come back to | **Dark mode** (Ctrl+D) |

All pictures are in [docs/screenshots](docs/screenshots). They are made with
`tools/screenshots.py`, which draws the real window without showing it on screen.

## How to use it

1. **Open a file.** On the **Your project** tab, click **Open file…**, drag a file onto the
   window, or paste one. No file at hand? Click **Try sample**.
2. **Pick a palette.** Use the **Palette** menu at the top of the right-hand panel. You don't
   need one of your own: Colorroom makes a starter palette from the file, so the first result
   needs no settings.
3. **Check each color.** The list "Colors in your file" shows each main color and what it
   becomes. Change any of them. Click **Before**, **After** or **Greyscale** to compare.
4. **Export** (Ctrl+E). The new file is saved beside your original, as `name - Colorroom`
   (or `name - Colorroom A` when Photoshop, Illustrator or InDesign writes it). Your original
   is never changed.

The other tabs work the same way: open something, pick, copy or export. Every part is
described below.

## What you need

- 64-bit Windows. The app is built and tested on Windows 11.
- About 135 MB of disk space once unzipped.
- Optional: Photoshop, Illustrator or InDesign on the same computer, so the export changes
  the real layers. Tested with the 2026 versions. Without them, Colorroom writes the file
  itself (see the table under [Your project tab](#your-project-tab)).

## The four tabs in detail

The window has four tabs. **Your project** recolors your own design file and gives it back.
**Image** finds the colors in a picture. **My palette** is where you collect colors and get them
ready for real work. **Library** keeps the palettes you want to come back to, in folders.

### Your project tab

- **Open your file**: Open file…, drag and drop, or paste. Photoshop (`.psd`, `.psb`),
  Illustrator (`.ai`), InDesign (`.indd`, `.idml`, through InDesign), PDF, PNG, JPG, WebP, GIF,
  BMP, AVIF and TIFF. The header shows its size, layers, color mode and resolution.
- **Try palettes on it**: pick one of your palettes, a Library palette, or an idea made from
  the file's own colors. With no palette of your own, a starter palette is made from the file,
  so the first result needs no settings.
- **Colors in your file**: each main color of the file (as many as it really has, up to 12),
  how much of it there is, and what it becomes: a role, any palette color, **By tone** (the
  palette color as light or dark as it, so every palette color gets used), or Keep. The pickers
  are swatches: the current choice sits at the top with its HEX, and clicking the color a file
  color becomes opens the same picker. "Try another arrangement" asks for a different automatic
  choice; "Change which color plays each role…" sets roles by hand.
- **Enough colors**: Colorroom counts the color groups of your file. When your palette has fewer,
  it says how many more you need and offers three sets of extra colors made from your palette
  (in-between tones, lighter and darker, matched to your file). **Add** tries the palette with
  them; nothing is added without you. **Save to My palette** keeps a palette made for the file
  (one with added colors, or the starter palette) as a palette of your own.
- **Show exact preview** (Photoshop and Illustrator files, with the program installed): the
  program tries your colors on a temporary copy and sends back the picture, so the preview is
  what the export will be. Nothing is saved. Once you have asked, it follows every change you
  make; Colorroom's own quick picture shows for the few seconds the program needs. Both
  programs draw the artboard you are looking at.
- **Before / After / Greyscale** (or the `\` key for Before and After) compares with the
  original without losing your choices. Greyscale shows your design in gray, each color at its
  own lightness, with photos left out; **Export greyscale copy…** saves that as a file to test
  palettes on.
- **Pictures stay yours**: when Photoshop, Illustrator or InDesign writes the export, pictures are
  left exactly as they are. In a Photoshop file that means every pixel layer, smart object and
  adjustment layer: Colorroom changes only shapes, fill layers, strokes, layer effects, gradients
  and text colors, and adds nothing to your file. The preview leaves the same areas alone, pixel
  by pixel, so artwork on top of a picture is still recolored.
- **Stays as it is** (Photoshop files): before you export, a line under the colors counts the
  layers the export will leave alone, and **Show the layers** names each one with the reason
  (locked in Photoshop, inside a locked group, adjustment layer, picture). It is read from the
  file itself, so Photoshop does not have to open.
- **Photos: Keep · Greyscale · Palette tones** (for images and files Colorroom writes itself):
  photos never take the palette's colors directly. Keep (the default) leaves them as they are;
  Greyscale makes them black and white; Palette tones maps their light and dark onto your
  palette like a duotone. In a flat image Colorroom makes a best guess where the photos are.
  Drag a box on the picture to leave any area alone.
- **HEX codes at hand**: the palette you are working with sits under every tab; click a color to
  copy its HEX, or Copy all. Every HEX in the colors table copies on click too.
- **Readable text**: a line under the picture says how readable the text color is on the
  background.
- **Export** (Ctrl+E), one button that follows your file:

  | Your file | The button | What happens |
  |---|---|---|
  | `.psd`, `.psb` with Photoshop installed | **Export to Photoshop** | Photoshop changes the colors on the real layers of a copy (text, shapes, fill layers, gradient maps, gradients, layer effects); Colorroom checks every color in the saved file |
  | `.ai` with Illustrator installed | **Export to Illustrator** | Illustrator sets the exact HEX on fills, strokes, text, gradients and swatches of a copy; still vectors |
  | `.indd`, `.idml` with InDesign installed | **Export to InDesign** | InDesign changes the swatches of a copy, so every frame, text run, tint and gradient follows |
  | `.psd` without Photoshop | **Export as PSD…** | Colorroom writes the PSD: pixel layers recolored in place; colors held by text or shapes go on one extra layer on top |
  | `.ai` without Illustrator | **Export as PDF…** | A PDF that Illustrator opens, with the artwork as one picture |
  | anything else | **Export as PNG…**, **JPEG…** and so on | The same format at full size and resolution |

  The arrow beside the button offers the other formats and the palette as swatches. Your
  original is never changed: the copy is saved beside it as `name - Colorroom` (`name -
  Colorroom A` when a design program writes it), never over another file. The first
  time Colorroom would start one of your programs it asks you first. Afterwards a report says
  what changed, what was left alone and why, and that every color was checked.

  InDesign files open only through InDesign. Without it, Colorroom explains how to export a
  PDF from InDesign and open that instead.

![What the export leaves as it is, named before you export](docs/screenshots/35-your-project-what-stays.png)

### Image tab

- **Open an image**: the Open button, drag and drop, paste from the clipboard (Ctrl+V), or "Try sample".
  PNG, JPG, WebP, GIF, BMP, AVIF and TIFF, up to 24 megapixels.
- **Open a document**: PDF files, Illustrator `.ai` files saved with "Create PDF Compatible
  File" (Illustrator's default), and Photoshop `.psd` and `.psb` files. Every page or artboard
  becomes a page. Animated GIFs and multi-page TIFFs get pages too.
- **Pages**: a strip of thumbnails down the left, each with a bar of that page's main colors, so
  you can see where the palette changes. Click a page, use the arrows or Page Up / Page Down, or
  type a page number. Page 1 shows first and the rest fill in behind it.
- **Exact colors**: for PDF and Illustrator files Colorroom also reads the fill and stroke colors
  written in the file, which are more truthful than sampled pixels. CMYK and spot colors are
  shown converted to screen colors, so treat those as close matches.
- **Whole document**: one palette across all pages: which colors are on every page, which appear
  on one page only, and which are nearly the same (often one brand color typed two ways). Send
  the result to My palette.
- **Look closer**: scroll to zoom, drag to move around, double-click to fit. **Highlight** (H) dims
  the picture except for the pixels of the color you are inspecting, so you see where it lives.
- **Design palette**: 13 styles. Balanced and Dominant come straight from the image. Six are
  color-wheel harmonies. The rest are Neutral, Pastel, Vibrant, Seasonal presets and a Custom
  brand palette with 60/30/10 roles. Hover a swatch to see where that color is in the image.
- **Pick colors**: turn on "Pick from image" for an eyedropper with a magnifier, or use the Pick
  buttons in the table. Your first pick is the base color for the color-wheel styles.
- **Shade inspector**: click any color to list its related shades from the image. Filter by tone
  (Deep to Light) and by maximum difference.
- **Image colors table**: every distinct color with HEX, RGB, HSL, pixel count and share. Sort by
  variety, frequency or HEX, filter by a HEX prefix, and use the slider to show fewer, more distinct shades.
- **Trace to vector** ("To vector…" above the picture, File > Trace Image to Vector, Ctrl+Shift+T):
  turns a logo or other flat artwork into clean shapes, one compound shape per color, saved as
  **SVG** or **PDF**. Both open in Illustrator as editable paths (File > Open, or drag in). Choose
  how many colors to find, or "Use the palette" so every shape gets one of your palette's exact
  HEX codes. Sliders set detail and how sharp corners stay; specks below a size are dropped, and
  "Leave out the background" makes the background and holes (the inside of an O) transparent.
  Straight edges come out perfectly straight, curves as a few smooth Bezier curves. Works best on
  logos, icons and flat illustrations; photos turn into many small shapes.
- **Send colors to My palette**: Ctrl-click or Shift-click rows in the table and choose
  "Add selected to My palette" (Ctrl+Enter), or send a whole design palette with "Add to My palette".

### My palette tab

- **Collect**: up to 24 colors per palette. Add them from the image, type or paste HEX codes, drag
  to reorder, name them, lock the ones you want to keep, and sort by hue, lightness or vividness.
  Keep several named palettes side by side and save them all in one `.colorroom` file. The app also
  remembers your palettes between sessions.
- **Delete**: tick the box on each row you want gone and choose "Delete selected", click the × on a
  row to delete just that color, or "Delete all". Locked colors are kept. Undo (Ctrl+Z) brings back
  what you deleted.
- **Contrast**: every color as text on every other color, with its WCAG contrast ratio and level
  (AAA, AA, large text only, or fail), so you know which pairs are readable. Copy the results as a
  table or a picture, or export them as CSV, text, Markdown, JSON, CSS, SVG or PNG.
- **Color vision**: the palette and the open image as seen with protanopia, deuteranopia,
  tritanopia and in grayscale, with a warning when two colors become hard to tell apart.
- **Tints & shades**: an 11-step scale (50 to 950) from any color. Copy it as CSS variables or
  for Tailwind, or save it as a new palette.
- **Previews**: the palette at work on a web page, an app UI, a game UI, a logo sheet, a poster,
  and as a gradient map of your image. Copy or save any preview as a picture. To try the
  palette on your own file, use the Your project tab.
- **Roles**: Colorroom decides which color is the background, surface, text, primary, secondary
  and accent. Set any of them yourself with the Roles row; "Try another arrangement" asks for a
  different automatic choice.
- **Values**: HEX, RGB, HSL and approximate CMYK for every color. Click a value to copy it.

### Library tab

- **Save** a palette from My palette with Library > "Save this palette to the library".
- **Favorite in one click**: the ☆ Favorite button at the top of Palette tools saves the current
  palette to the Library as a favorite. Click it again to remove the star.
- **Folders**: create folders for clients, projects or styles and drag palettes into them.
- **Favorites**: star the palettes you use most; filter the list to favorites only.
- **Find**: search by name, folder or HEX code.
- **Use**: click a swatch to copy its HEX code, copy all codes, or open the palette in My palette.
- The library is saved on your computer as soon as you change it.

### Getting colors into your design app

| Where | How |
|---|---|
| Figma, Illustrator | **Copy as swatches**, then paste. It puts vector squares on the clipboard, one per color. |
| Photoshop, documents, chat | **Copy as image**, then paste a picture of the swatches. |
| Photoshop, Illustrator, InDesign | **Export palette… > Adobe Swatch Exchange (`.ase`)**, then load it from the Swatches panel menu (Import Swatches in Photoshop). It holds colors, not a picture, so File > Open cannot open it. |
| Figma variables or styles | **Export palette… > Design tokens (`.tokens.json`)** and import it with a tokens plugin. |
| Anywhere | **Copy HEX codes**, or export CSS variables, JSON, SVG, a GIMP palette, a PNG sheet or plain text. |

Copy as swatches and the tokens file follow the formats those apps document. They have not been
tried in every version of every app, so check the result the first time you use them.

CMYK values are the plain arithmetic conversion. Real print values depend on the printer and paper
profile, so check a proof before sending anything to press.

### Other

- **Dark mode**: the "Dark mode" button at the top right, or Ctrl+D.
- **Export the full color list** as CSV from the Image tab.
- **The original browser version**, Colorroom 1.7, is still here: download
  [`legacy/index.html`](legacy/index.html) and open it in a browser.

## Run it from the source code

This part is for people who want to change the code. To just use the app, see
[Download](#download).

You need Windows and [Python](https://www.python.org/downloads/) 3.11 or newer.

```powershell
git clone https://github.com/Matthew-Hoke/colorroom.git
cd colorroom
python -m venv .venv
.venv\Scripts\python -m pip install -e ".[dev,adobe]"
```

`adobe` installs pywin32, which lets Colorroom drive Photoshop, Illustrator and InDesign on
Windows. Leave it out and everything else still works; Colorroom then writes the files itself.

| How to start it | What to do |
|---|---|
| Easiest | Double-click **`Run Colorroom FABLE.bat`** in the project folder. |
| From a terminal | `.venv\Scripts\python -m colorroom` (add an image path to open it directly). |
| From VS Code | Open the folder, then **Terminal > Run Task… > Run Colorroom FABLE**, or press **F5**. |

**Check that everything works:**

```powershell
.venv\Scripts\python -m pytest -q
```

The tests compare the Python engine with what the original JavaScript produced for eight test
images (`tests/fixtures`), check the new features, and drive the real window without showing it.
Tests that drive Photoshop, Illustrator or InDesign are skipped unless you ask for them:
`$env:COLORROOM_LIVE = "1"` before running pytest. They work only on test documents they build
themselves and on copies of files in `test-kit/real/` (which is not part of the repository).

**Use it from the command line** (no window):

```powershell
.venv\Scripts\python -m colorroom analyze photo.jpg
.venv\Scripts\python -m colorroom analyze photo.jpg --palette triadic --pick "#B47A3C"
.venv\Scripts\python -m colorroom analyze photo.jpg -n 8 --export palette.ase --csv all-colors.csv
.venv\Scripts\python -m colorroom analyze sample --json
.venv\Scripts\python -m colorroom vectorize logo.png -o logo.svg -n 3 --no-background
.venv\Scripts\python -m colorroom vectorize logo.png -o logo.pdf --use "#1F3A5F" --use "#FFFFFF"
```

**Build the standalone app** (the same thing the Download gives you):

```powershell
.venv\Scripts\python tools\build_app.py
```

This creates the folder `dist\Colorroom FABLE`, then starts the built app once without showing
it, to prove it works. Zip the whole folder to share it; the `.exe` needs the files beside it.
The computer running it does not need Python.

## How the code is organized

The app has two layers:

- **`src/colorroom/core/`**, the engine. All the color work lives here: opening files, counting
  colors, palettes, recoloring, saving, and talking to Photoshop, Illustrator and InDesign. It
  has no window code, so the tests and the command line use it directly.
- **`src/colorroom/ui/`**, the window, built with PySide6 (Qt). It shows what the engine
  works out and passes your clicks back to it.

```
src/colorroom/   the app (core/ = engine, ui/ = window)
tests/           automated checks, with small test images in tests/fixtures
tools/           helper scripts: screenshots, test images, building the .exe
packaging/       the app icon and the start file for the .exe
legacy/          the original Colorroom 1.7 web page
docs/screenshots pictures of the app
```

**[CODEBASE.md](CODEBASE.md)** walks through every folder and file in plain words: what happens
when you open a file and press Export, where your settings are kept, and where to look to
change something.

## Privacy and security

Colorroom FABLE has no network code. Files are opened, analyzed and exported on your own
computer. The only things it remembers are your window layout, recent-files list and palettes,
which stay in your user profile.

It also keeps a small log of unexpected errors in `%LOCALAPPDATA%\ColorroomFABLE\logs` (at most
about 4 MB), so a problem can be explained later. Error messages in it can name files you
opened. The log is never sent anywhere; **Help › Open log folder** shows it, and you decide
whether to share it.

When you press **Export to Photoshop** (or Illustrator, InDesign), Colorroom talks to that
program on your own computer through Windows' automation interface (COM). It asks before it
starts a program the first time, works only on a copy of your file, and never writes over the
original. Set the environment variable `COLORROOM_NO_APPS=1` to turn these links off.

To report a security problem, see [SECURITY.md](SECURITY.md).

## What is new in 3.8

- **Know what stays before you export.** For Photoshop files, the Project tab now says which
  layers the export will leave as they are, before you export: layers locked in Photoshop,
  layers inside a locked group, adjustment layers and pictures. **Show the layers** names each
  one and says why. When Colorroom writes the Photoshop file itself (no Photoshop on the
  computer), the list shows what it cannot change: text, shapes, fill layers, smart objects,
  effects and hidden layers.

Every earlier version is in [CHANGELOG.md](CHANGELOG.md).

## License

MIT. See [LICENSE](LICENSE).
