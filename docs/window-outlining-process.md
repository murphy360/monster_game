# Window Outlining Process

This document explains how window detection works today.

## Short answer

Windows are found by color, not by a vision model. The image model paints every window in one key color. The code finds the regions of that color, checks their shape, and returns their boxes. It is plain Python with Pillow. There is no OpenCV and no segmentation model.

## Key colors

There are two key colors:

- fuchsia `#FF00FF`, the default;
- lime `#A7EF46`.

They are listed in `KEY_COLOR_CANDIDATES` in `backend/ai/window_outline.py` and in `WINDOW_KEY_COLORS` in `backend/ai/gemini_adapter.py`.

## 1) The prompt

- File: `backend/ai/gemini_adapter.py`
- Method: `generate_background(theme)`

The prompt asks for a 16:9 scene with a few empty windows. It names one key color. Attempts 1 and 2 ask for fuchsia. Any later attempt asks for lime. The text model does not choose the color.

The prompt asks the image model to:

- fill each window with the key color, as a flat block;
- draw a 2 px black outline around each window;
- paint a border band of the key color, 10 to 15 px wide, around the whole image;
- draw a 2 px black line just inside that border;
- use the key color nowhere else.

The image is requested at 16:9. It is then fitted to 1280x720: when its shape is off by more than 2%, it is cropped around its centre first. It is never stretched.

## 2) Detection

- File: `backend/ai/window_outline.py`
- Function: `outline_windows_from_image(image_url, key_color, force_key_color=False)`

Detection runs in a worker thread, once per attempt: `outline_windows_from_image` decodes the image and hands it to `outline_windows_from_bytes` through `asyncio.to_thread`, and the route reuses the generator's result.

The steps are:

1. **Measure the border.** The middle of each edge is sampled. If the edge has one uniform color, and that color is a key color, it is the border. A uniform edge in any other color, such as a plain sky, is scene, not border.
2. **Crop the border.** The border band and the thin black line inside it are cropped away. A dark scene, such as a night sky, is never read as border.
3. **Decide the key color.** In this order:
   - `force_key_color=True`: the requested color, exactly.
   - A border was found: the border's measured color.
   - Otherwise: the color painted in the windows. Pixels that match the requested color are collected inside regions shaped like windows, and their most common color is used. If too few pixels match, the requested color is used.
4. **Match pixels.** One rule, in `_is_key_color`, is used for every key color. A pixel matches when each channel is within 30 of the key color. It also matches when its hue is within 12 degrees of the key color's hue, its saturation is at least 0.6, and its value is at least 0.7. The second path accepts a painted color that drifted. The floors reject dull scene colors such as grass, wood, skin and purple shadows.
5. **Find regions.** Matching pixels are grouped into connected regions. Regions that are too small or touch the image edge are dropped.
6. **Check the shape.** A region passes when matching pixels fill at least 75% of its box. A stray patch, such as haze or a shadow, fails.
7. **Check the color.** A region that passed the shape check is a playable window when at least 75% of its inside is within 10 of the key color.

Every region that passes the shape check is painted dark in the background, so no raw key color is left on screen. Only regions that also pass the color check are returned as windows.

The function returns the windows, the cropped and processed backgrounds, an overlay and a mask image, the board size, the key color used, the border color (or none), and the crop box. `candidate_key_colors` holds one entry: the key color used.

## 3) Normalization

- File: `backend/routes/generate_level.py`
- Function: `_normalize_windows(...)`

Values are made integers, clamped inside the board, sorted, and given ids.

## Who calls it

- `POST /generate-level` (`backend/routes/generate_level.py`): during generation, once per attempt in the adapter. The route reuses the result for the returned attempt.
- `POST /serve-assets` (`backend/routes/serve_assets.py`): the Test page, for any uploaded image.
- `backend/routes/levels.py`: the Review page's preview, apply and reprocess actions on saved levels.

## Frontend

- `frontend/src/components/GameBoard.jsx` draws the background as an image and places windows in the same board coordinates.
- `frontend/src/components/TestPage.jsx` (`/test`) uploads an image, outlines it, and shows the boxes.
- `frontend/src/components/ReviewPage.jsx` shows the color decision for a saved level and lets the owner pick a key color by hand.

## Known limits

- The image model does not always follow the prompt. It may skip the border, tint the key color, or paint too many windows.
- Detection runs in pure Python and takes a few seconds per image. It runs in a worker thread, so the server stays responsive meanwhile.
- Saved levels made with the old orange key color still load. They can be detected again from the Review page.
