# Sample data for the tests

Small extracts used only by the tests. Rebuild them with `python -m seasonal.data.sample --domain ethiopia`.

| File | Contents | Source and licence |
| --- | --- | --- |
| `chirps_sample.zarr` | CHIRPS v3.0 monthly rainfall, 1993 to 2004, averaged to 1 degree over 3 to 15° N, 33 to 48° E | Climate Hazards Center, UC Santa Barbara. CHIRPS is in the public domain (CC0); please cite Funk et al. (2015), Scientific Data 2, 150066 |
| `country_mask_sample.zarr` | Share of each 1 degree cell inside the national border, and the cells with at least half inside | Derived from the geoBoundaries gbOpen ADM0 boundary of Ethiopia (www.geoboundaries.org; Runfola et al. (2020), PLoS ONE 15(4), e0231866). Licensed under the Open Database License (ODbL) 1.0; this derived file is offered under the same licence |
| `indices_sample.parquet` | The ten monthly predictor indices of `config/predictors.yaml`, December 1992 to December 2004, copied unchanged from `python -m seasonal.predictors.indices` | Six SST indices from NOAA ERSST v5 (NOAA National Centers for Environmental Information, doi:10.7289/V5T72FNM; Huang et al. (2017), Journal of Climate 30, 8179-8205). NOAA data are in the public domain. Four wind and pressure indices from ERA5 monthly averaged data on pressure levels (doi:10.24381/cds.6860a573) and on single levels (doi:10.24381/cds.f17050d7); Hersbach et al. (2020), Quarterly Journal of the Royal Meteorological Society 146, 1999-2049. Licensed under CC-BY 4.0. Generated using Copernicus Climate Change Service information 2026; neither the European Commission nor ECMWF is responsible for any use of this information |
