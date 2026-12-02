# -*- coding: utf-8 -*-
"""
Created on Thu Nov 19 19:51:56 2026

@author: micro
"""





import h5py


fn='Bfield_20230113_060432.h5'


hh = h5py.File( fn, 'r')

kk = list( hh.keys() )

data = hh[ kk[0] ]

data.shape

dd = data[0]
### tuple
da = dd.item()
dd.dtype
dd.dtype.names





from astropy.io import fits






fn = 'dn_magn-l2-hires_g19_d20261114_v1-0-3.nc'
from netCDF4 import Dataset
       # with Dataset(path) as nc:

nc = Dataset( fn )

print(list(nc.variables))   

b_gse = nc.variables['b_gse']










fn = 'wi_h0_mfi_20261107_v03.cdf'
import cdflib

cdf = cdflib.CDF( fn )
info = cdf.cdf_info()
data = cdf.varget('BGSM')
epoch = cdflib.cdfepoch.to_datetime(cdf.varget('Epoch'))






















