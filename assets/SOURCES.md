# Map boundary source

`wa_counties.geojson` contains the 39 Washington county features (FIPS state prefix `53`) selected from:

https://raw.githubusercontent.com/plotly/datasets/master/geojson-counties-fips.json

These are Census-derived geographic boundaries distributed in Plotly's datasets repository. The application matches the county `NAME` property to the county name in the registration data. Records with unknown county names remain in overall totals but cannot be mapped.
