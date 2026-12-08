# Dive Log

A static website for my scuba diving logbook. It is generated from my
[Subsurface](https://subsurface-divelog.org/) log and hosted on GitHub Pages.

- **Overview**: shows totals, a world map of dive sites, records and trips. It also
  has per-dive statistics charts that you can switch on and off: depth, air consumption,
  surface GF, ascent and descent rates, ppO₂/ppN₂, NDL, CNS, temperature, duration,
  surface interval, weight, dives per year and depth distribution.
- **Logbook**: a table you can search and sort, with filters for year, country, tag and trip.
- **Safety checks**: each dive is checked for a 3-minute safety stop, ascent rate, gas reserve,
  no-deco margin, surfacing GF and ppO₂, shown on the dive page, in the logbook and as a grid on
  the overview.
- **Dive plan**: a printable plan sheet that combines no-deco limit, gas, MOD, turn pressure,
  rock bottom, weight and what your log says about the site.
- **Calculators**: nitrox (MOD, best mix, EAD, CNS), weight check (with a short explanation and
  a comparison with your logged weights), no-deco limits with repetitive dives, gas plan and
  rock bottom, air time remaining, SAC from a dive, and checklists (buddy check, briefing,
  before and after the dive, and an editable packing list).
- **Dive pages**: a depth profile plus curves you can switch on and off, overlaid on the profile or shown as separate charts, for tank pressure,
  air consumption (SAC), vertical speed, ppO₂, ppN₂, surface GF, a tissue nitrogen
  heatmap, NDL and temperature. All charts share one time axis. Move the pointer along
  any of them to see every value at that moment in one box, including the mean depth up
  to that point. Each dive page also has the conditions, gear, a satellite map of the
  site, notes and a photo gallery.

## How the values are computed

The site computes these values in the browser from the logged profile (`docs/calc.js`):

| Value | Method |
|---|---|
| ppO₂, ppN₂ | ambient pressure × gas fraction (Nitrox mix taken from the cylinder) |
| Vertical speed | depth change over a 1-minute window |
| SAC | tank pressure drop over a 2-minute window × cylinder size ÷ ambient pressure |
| Tissue N₂, surface GF, NDL, ceiling | Bühlmann ZHL-16C, 16 compartments, GF high 85 % |

Residual nitrogen is carried from one dive to the next when the surface interval is
shorter than 48 hours. The dive computer uses its own model, so its numbers differ.
**Not for dive planning.** Dives entered by hand have a rectangular profile, so their
values are only estimates. The charts show them as hollow dots.

## Layout

```
vvinod.xml          Subsurface log (the source of truth)
photos/             original photos (not committed)
scripts/build.py    turns the log + photos into docs/data/dives.js and docs/photos/
docs/               the website (GitHub Pages serves this folder)
  calc.js           decompression / gas calculations
  app.js            pages and charts
  vendor/leaflet/   map library (bundled, no CDN)
```

## Updating after new dives

1. Download the dives in Subsurface and save (`File → Save`) to `vvinod.xml`.
2. Rebuild and publish:

   ```bash
   python3 scripts/build.py
   git add -A && git commit -m "Add dives" && git push
   ```

To preview locally, open `docs/index.html` or run `python3 -m http.server -d docs`
and go to http://localhost:8000.

The **Sept 2012 trip** holds junk dives left over on the dive computer, and the
build skips it. To skip other trips, pass `--exclude-trip <date prefix>`. The flag can be
repeated. It replaces the default, so add `--exclude-trip 2012-09` as well.
Dives are renumbered 1…N by date.

## Photos

A dive can get photos in two ways:

- **Linked in Subsurface**: select the dive, then *Media → Load media files*.
  Keep the files in `photos/`.
- **One folder per dive**: put the images in `photos/<date>_<HHMM>/`, for example
  `photos/2026-02-11_0942/`. The dive page's URL ends with the same id
  (`#/dive/2026-02-11_0942`).

Captions are optional. Put them in `photos/captions.json`: `{"IMG_1234.jpg": "Turtle at the wreck"}`.

The build writes a 1800 px web copy and a thumbnail of each photo to `docs/photos/`.
It strips the metadata, including GPS. This needs Pillow (`pip install pillow`).

## Privacy

The site is public. It shows buddy and guide names and the dive notes. Pass
`--hide-people` to leave the names out.

## Hosting (GitHub Pages, standalone repo)

1. Create an empty repository on GitHub, for example `dive-log`.
2. Push this folder:
   ```bash
   git add -A && git commit -m "Dive log site"
   git remote add origin git@github.com:<user>/dive-log.git
   git push -u origin main
   ```
3. On GitHub, go to *Settings → Pages → Build and deployment*. Choose *Deploy from a branch*,
   then select `main` and `/docs`.

The site will be at `https://<user>.github.io/dive-log/`. It sits alongside your existing
`<user>.github.io` site without affecting it.

Maps use Esri basemap tiles (no API key needed).
