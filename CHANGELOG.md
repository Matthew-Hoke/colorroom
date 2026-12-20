# What is new in each version

The newest version is at the top. To download the app, see the [README](README.md#download).

## What is new in 3.8

- **Know what stays before you export.** For Photoshop files, the Project tab now says which
  layers the export will leave as they are, before you export: layers locked in Photoshop,
  layers inside a locked group, adjustment layers and pictures. **Show the layers** names each
  one and says why. When Colorroom writes the Photoshop file itself (no Photoshop on the
  computer), the list shows what it cannot change: text, shapes, fill layers, smart objects,
  effects and hidden layers.

## What is new in 3.7

- **Exact preview for Photoshop files with artboards.** **Show exact preview** now works for
  every artboard of a `.psd` or `.psb`: Photoshop makes the export's changes on a temporary
  copy, draws the artboard you are looking at and saves nothing. Change the artboard and the
  picture follows.

## What is new in 3.6

- **Exact preview for Illustrator files.** **Show exact preview** now works for `.ai` files too:
  Illustrator makes the export's changes on a temporary copy, draws the artboard you are
  looking at and saves nothing. Gradients, swatches, and locked or hidden objects show exactly
  as the exported file will have them.

## What is new in 3.5.1

- **Save to My palette**: a palette that exists only for the open file (the starter palette, an
  idea made from the file, or your palette with added colors) can be kept with one click. It
  becomes a palette on the My palette tab, and every choice you made for the file stays.

## What is new in 3.5

- **Illustrator gradients keep their shape.** Each gradient in your `.ai` file is now recolored
  as a whole: every stop takes a palette color by its lightness, so a gradient keeps its
  dark-to-light order, never goes flat, and no old color is left in it. Flat colors, text and
  swatches change as before. The gradients no object uses are left alone.
- Reading an Illustrator file is steadier: when Illustrator refuses a just-opened document
  for a moment, Colorroom asks again instead of stopping.

## What is new in 3.4.1

- **The window no longer freezes** while a file opens, a page changes, or a box you drew is
  worked out: the main colors are found in the background, and the box shows at once.
  Before and After switch without recoloring again.

## What is new in 3.4

- **Preview = export for Photoshop files.** Press **Show exact preview** under the picture and
  Photoshop draws the result itself, on a temporary copy that is never saved. The picture is
  pixel for pixel what the exported file looks like, also in the Greyscale view, and it is
  drawn again after every change.

## What is new in 3.3

- **Pictures are left to Photoshop.** A Photoshop export now changes only shapes, fill layers,
  strokes, layer effects, gradients and text colors. Pixel layers, smart objects and adjustment
  layers stay exactly as they are, and Colorroom no longer adds Black & White or Gradient Map
  layers to your file. The report lists what was left alone.
- **The preview leaves the same areas alone**, so it shows what the export will change. The
  Photos switch is hidden for files a design program writes, and photos keep their colors by
  default everywhere else.
- Line art and patterns colored by a layer effect (a Color or Gradient Overlay, an inside
  Stroke) count as artwork, not pictures, so their effect colors change.

## What is new in 3.2

- **Enough colors for complex files**: files are read into as many main colors as they really
  have, Colorroom tells you when your palette is short and offers extra colors to add, and colors
  without a role go **By tone** to a palette color of the same lightness instead of all becoming
  one color.
- **Photos: Keep, Greyscale or Palette tones**, the same in the preview and in the exported file.
  (Since 3.3, Photoshop exports leave pictures as they are.) Photos under patterns and text in layered Photoshop files are now
  found.
- **Greyscale view and greyscale copy** of your design, photos left out.
- **Visual pickers**: swatches with full HEX codes, the current color at the top.
- **The palette under every tab**, one click to copy a HEX.

## What is new in 3.1.1

- **When something goes wrong, you see it.** An unexpected error now opens a plain "Something
  went wrong" window with **Copy details** for a bug report, instead of failing silently. The
  details are also kept in a log on your computer (see Privacy and security);
  **Help › Open log folder** opens it.
- **File names with a "%" sign** (like `Poster 100%.psd`) now reach Photoshop, Illustrator and
  InDesign exactly. Before, a name such as `My%20Poster.psd` could be read by the program as a
  different file. Every export also checks that the program worked on the very copy Colorroom
  made, and fails clearly if not.

![The window for unexpected errors, with its details open](docs/screenshots/37-something-went-wrong.png)

## What is new in 3.1

- **Trace to vector**: turn a logo, icon or flat illustration into clean shapes, one compound
  shape per color, and save it as **SVG** or **PDF** that opens in Illustrator as editable paths.
  Use the colors Colorroom finds or your palette's exact HEX codes, set the detail and how sharp
  corners stay, drop small specks, and leave out the background. Straight edges stay straight,
  curves come out as a few smooth Bezier curves. Also on the command line:
  `python -m colorroom vectorize logo.png -o logo.svg`.
- Saving a trace never replaces the file you opened.

![Trace to vector: flat artwork traced into one shape per color](docs/screenshots/36-trace-to-vector.png)

## What is new in 3.0

- **Your project**, a new first tab: open your own design file, try palettes on it, and export
  it in the same format. It works with no palette of your own (a starter palette is made from
  the file), fits small screens, and has one Export button that follows your file.
- **Export to Photoshop, Illustrator and InDesign**: Colorroom asks the program on your
  computer to change the exact colors on the real layers, vectors and swatches of a copy, then
  reopens the saved copy and checks every color. Size, resolution, layers and text stay as they
  were. Tested on real files made in Photoshop 2026, Illustrator 2026 and InDesign 2026.
- **InDesign**: `.indd` and `.idml` files open through InDesign, and IDML swatches can also be
  rewritten without InDesign.
- **Smoother recoloring**: in-between shades (pencil shading, soft gradients, the soft edges of
  text) follow their two end colors instead of getting a role of their own, so shading no longer
  breaks into specks and text edges no longer get a colored fringe.
- **Photos in Photoshop files**: a layer counts as a photo only when its own pixels look like
  one, so a full-page paper or background layer is recolored and the photo on it is left alone.
- Exports keep the file's resolution (ppi) in every format.
- The app is under the MIT license.

## What is new in 2.5

- **Export as…** in Previews > Your image saves the recolored file at full size, in the format
  it came in: a PNG comes back as a PNG, a Photoshop file as a Photoshop file. The save window
  also offers the other formats that make sense (PNG, JPEG, TIFF, WebP, PSD, PDF).
- Your original is never written over. The suggested name is `name - Colorroom` beside it.
- **Photoshop files** (8-bit RGB), written without Photoshop and checked on every save:
  - Pixel layers are recolored in place. Names, order, groups, masks, opacity and blend modes
    are kept.
  - A flat file (only a Background) stays flat, with the new colors.
  - When the colors come from text, shapes, fill or adjustment layers, effects or blending,
    Colorroom does not touch those layers. It adds the recolored picture as one new top layer,
    "Colorroom colors", and says why. Changing those layers for real needs Photoshop itself
    and is planned next.
  - Each saved file is read back and compared with the original before Colorroom says it worked.
  - Not yet confirmed in Photoshop on a real Photoshop-made file: treat this as experimental.
- Illustrator files are saved as a PDF holding the artwork as one picture. Illustrator's own
  format can only be written by Illustrator.
- The palette button is now called **Export palette…**, and saving an `.ase` swatch file says
  how to load it (Swatches panel menu > Import Swatches). An `.ase` file holds colors, not a
  picture, so File > Open in Photoshop cannot open it.

## What is new in 2.4

- Photoshop files open (`.psd`, `.psb`), for looking and for palette work.
- "Your image" accepts PDF, Illustrator and Photoshop files, with a page chooser.
- "Include photos and images" checkbox: off by default, so photos are not recolored.
- Drag a box on the picture to leave any area out.

In 2.4 Colorroom did not write Photoshop, Illustrator or InDesign files. Version 2.5 writes
Photoshop files in the cases where that is safe, and 3.0 lets the programs themselves write them.

## What is new in 2.3

- Opens PDF and Illustrator files, with a page strip and a color bar for every page.
- Reads the exact colors defined in those files.
- A whole-document view that finds repeated, one-off and nearly identical colors.
- Animated GIFs and multi-page TIFFs get pages.

Not supported yet: SVG and Figma (planned). An Illustrator file saved without
PDF compatibility cannot be opened; the app explains how to re-save it.

## What is new in 2.2

- **Your image** preview: upload any picture and try the palette on it, role by role.
- Roles (background, text, primary and so on) can be set by hand.
- A **Library** tab: saved palettes in folders, favorites and search.
- Contrast results can be copied and exported.
- Tick boxes, an × on every color, "Delete all" and undo.
- A dark mode button in the header.
- Fixed: small stray windows no longer appear while dragging sliders.

## What is new in 2.1

- A **My palette** tab: collect, name, lock and reorder colors, and keep several palettes in one file.
- Select several rows in the color table and add them to your palette in one go.
- Contrast checker, color-blindness preview, tints and shades, and CMYK values.
- Six previews: web page, app UI, game UI, logo, poster and a gradient map of your image.
- Copy as swatches for Figma and Illustrator, copy as image, SVG and design-token exports.
- Zoom and pan in the image, and a highlight that shows every pixel of one color.
- A dark theme.

## What changed from Colorroom 1.7

- Runs as a desktop app, with menus, drag and drop, paste and recent files.
- The Shade range feature that existed in the page but was never connected now works
  (the Maximum difference slider), and tones can be filtered.
- Related shades are instant: colors are converted to Oklab once instead of on every click.
- Palette colors are matched against every image color, however many there are.
- Embedded color profiles (Display P3, Adobe RGB, CMYK) are converted to sRGB, and camera
  rotation is applied.
- Monochromatic and Seasonal palettes follow the Colors setting.
- The color table scrolls through every color without paging, and adds RGB and HSL columns.
- New exports: Adobe `.ase`, GIMP `.gpl`, JSON, PNG swatch sheet.
- An eyedropper magnifier for picking exact pixels.

