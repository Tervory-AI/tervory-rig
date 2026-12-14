# Store capture kit for 3D product views

What a store needs to photograph a product for Rig's 3D view, and how the
Workspace capture page (`/rig/admin/three-d/capture`) guides the photos. The
photos go to photogrammetry (Meshroom, open source); nothing is sent to an
outside scanning service. Use generic equipment; no brand is required.

## Safety

Firearms: unload, remove the magazine, check the chamber twice, and keep the
muzzle pointed in a safe direction. Never photograph a loaded firearm. The
capture page shows this before the first photo.

## Kit

| Item | Why |
| --- | --- |
| Turntable or lazy susan, marked every 15° | Even, repeatable angles |
| Two LED panels with diffusers, on stands | Soft light without hard shadows |
| Polarising film for the lamps and a polarising filter for the camera | Removes reflections from black and shiny metal |
| Temporary matte scanning spray (vanishing type) | For very shiny parts only; it fades or wipes off |
| Matte grey or white card for the backdrop | Clean edges behind the product, no patterns |
| Printed random-pattern base mat, matte, larger than the product's footprint, taped flat on the turntable | Gives the 3D build a flat floor to stand the model on; without it the hidden underside comes out wider than the product and the forge rejects the size |
| Phone or camera on a tripod | Same distance for every photo in a ring |
| Tape measure or calipers | Width, height and depth in millimetres set real size in 3D and AR |

## Shot plan: 64 photos

| Ring | Camera | Photos | Turn between photos |
| --- | --- | --- | --- |
| 1 | Low, level with the middle of the product | 24 | 15° |
| 2 | Higher, looking down about 30° | 24 | 15° |
| 3 | High, looking down about 60° | 16 | 22.5° |

The forge needs 50 to 150 photos and Rig accepts up to 70 per job; 64 leaves
room for retakes. Keep the product filling about two thirds of the frame, do
not zoom, and switch off ceiling lights.

## What the capture page does

1. Shows the kit and safety list, then asks for the product code.
2. Opens the phone camera (or takes photos from a camera's card), shrinks each
   to at most 3000 px JPEG in the browser, warns when a photo looks dark, too
   bright, small or blurred, and uploads it straight away as
   `<product>-r<ring>-<nn>.jpg`.
3. Shows the ring, the photo number and which way to turn, with a retake button.
4. From 50 photos, offers the usual "Prepare product view" form with the file
   names filled in; the administrator adds measurements and attachment points.
5. The prepared model comes back for review with studio photos and a turntable
   video. Approval is still required before shoppers see anything.
