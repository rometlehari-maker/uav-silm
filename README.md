# uav-silm
UAV SILM project website (www.uavsilm.eu), served by GitHub Pages.

- `index.html`: the page
- `images/`: photos, renders and charts
- `fonts/`: self-hosted Bricolage Grotesque and IBM Plex Mono
- `assets/silm3d.js`: the 3D viewers (three.js, bundled; no external requests)
- `assets/silm.bin(.gz)`, `assets/silm.json`: airframe model, OpenFOAM surface pressure and streamlines

## Brand colours

| Name | Hex | Use |
|---|---|---|
| Bone | `#E8E4DA` | logo bird, accent |
| Red | `#FF3D3D` | logo eye, accent |
| Slate | `#3A494D` | background |
| Graphite | `#595959` | neutral; dark text on light backgrounds, print |

CSS variables in `assets/site.css`: `--cyan` (bone), `--signal` (red), `--bg` (slate), `--graphite`.
Font: Bricolage Grotesque.
