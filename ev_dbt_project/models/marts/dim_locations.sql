select distinct
    location_key, state, county, city, postal_code
from {{ ref('stg_ev_registrations') }}
