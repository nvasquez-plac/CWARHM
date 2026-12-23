# South America locator basemap

`south_america_countries.geojson` is a regional subset of Natural Earth
1:110 million Admin 0 Countries, version **5.1.2**.

- Source: https://github.com/nvkelso/natural-earth-vector/blob/v5.1.2/geojson/ne_110m_admin_0_countries.geojson
- Dataset description: https://www.naturalearthdata.com/downloads/110m-cultural-vectors/110m-admin-0-countries/
- License: **public domain**, https://www.naturalearthdata.com/about/terms-of-use/
- Coordinates: WGS84 longitude/latitude (GeoJSON).

The source features were intersected with the longitude/latitude rectangle
`[-85, -60, -30, 15]` using Shapely. Empty intersections were removed, and
properties reduced to `name` (source `ADMIN`) and `iso_a3` (source `ADM0_A3`).
The French portion inside this rectangle is labelled **French Guiana**. Features
were selected geographically, preserving French Guiana even though the source
classifies France's continent as Europe. Nearby countries are retained as context.

These generalized country boundaries provide continental context. Catchment
polygons and detailed panels come from the job's prepared shapefiles. Bundling
this subset avoids runtime downloads on ARC compute nodes. Map figures credit
Natural Earth.
